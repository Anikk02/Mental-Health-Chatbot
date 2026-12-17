"""Authentication use cases separated from HTTP request and response handling."""
import secrets
from datetime import datetime

import pyotp
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from ..config import settings
from ..core.security import (
    create_access_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    verify_password,
)
from ..db.repositories import AuthTempRepository, UserRepository


class AuthError(Exception):
    """An authentication failure with an HTTP-compatible status and detail."""

    def __init__(self, status_code, detail):
        """Record the response information for translation by the API layer."""
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class AuthService:
    """Implement registration, session, recovery, and 2FA workflows."""

    def __init__(self, users=None, temporary_tokens=None):
        """Accept repositories for testing or use the application's defaults."""
        self.users = users or UserRepository()
        self.temporary_tokens = temporary_tokens or AuthTempRepository()

    async def signup(self, payload):
        """Create an unverified account and prepare its verification email data."""
        email = str(payload.email).lower()
        existing_user = await self.users.find_by_username(payload.username)
        existing_email = await self.users.find_by_email(email)
        if existing_user or existing_email:
            raise AuthError(400, "Username or email already registered")

        document = {
            "username": payload.username,
            "email": email,
            "hashed_password": self._hash_password(payload.password),
            "is_email_verified": False,
            "two_fa_enabled": False,
            "created_at": datetime.utcnow(),
        }
        try:
            result = await self.users.create(document)
        except DuplicateKeyError as exc:
            # The unique database indexes close the race between the lookups above.
            raise AuthError(400, "Username or email already registered") from exc

        user_id = result.inserted_id
        token = secrets.token_urlsafe(48)
        await self._store_token(user_id, "verify_email", token, 24)
        public_user = {
            "id": str(user_id),
            "username": payload.username,
            "email": email,
            "is_email_verified": False,
        }
        email_data = (email, token, str(user_id), payload.username)
        return public_user, email_data

    async def login(self, username, password):
        """Authenticate credentials and require a separate step when 2FA is on."""
        user = await self.users.find_by_username(username)
        password_hash = user.get("hashed_password", "") if user else ""
        if not user or not verify_password(password, password_hash):
            raise AuthError(401, "Invalid credentials")
        if user.get("two_fa_enabled"):
            raise AuthError(403, "two_factor_required")
        return await self._issue_pair(user)

    async def _issue_pair(self, user):
        """Issue an access JWT and a single-use, persisted refresh token."""
        version = int(user.get("token_version", 0))
        try:
            access_token = create_access_token(
                {"sub": user["username"], "ver": version}
            )
        except RuntimeError as exc:
            raise AuthError(503, "Authentication is not configured") from exc

        refresh_token = secrets.token_urlsafe(48)
        refresh_ttl_hours = 24 * settings.refresh_token_expire_days
        await self._store_token(
            user["_id"],
            "refresh_token",
            refresh_token,
            refresh_ttl_hours,
            metadata={"token_version": version},
        )
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
        }

    async def refresh(self, token):
        """Consume a refresh token once and issue a replacement token pair."""
        if not token:
            raise AuthError(400, "Missing refresh token")
        token_doc = await self.temporary_tokens.consume_token("refresh_token", token)
        if not token_doc:
            raise AuthError(401, "Invalid refresh token")

        user = await self.users.find_by_id(token_doc["user_id"])
        if not user:
            raise AuthError(401, "Invalid user")
        token_version = int(token_doc.get("token_version", 0))
        user_version = int(user.get("token_version", 0))
        if token_version != user_version:
            raise AuthError(401, "Invalid refresh token")
        return await self._issue_pair(user)

    async def logout(self, token):
        """Revoke the refresh-token family associated with the supplied token."""
        if token:
            token_doc = await self.temporary_tokens.consume_token(
                "refresh_token", token
            )
            if token_doc:
                user = await self.users.find_by_id(token_doc["user_id"])
                token_version = int(token_doc.get("token_version", 0))
                user_version = int(user.get("token_version", 0)) if user else -1
                if user and token_version == user_version:
                    await self.temporary_tokens.delete_for_user_purpose(
                        token_doc["user_id"], "refresh_token"
                    )
                    await self.users.increment_token_version(token_doc["user_id"])
        return {"ok": True}

    async def verify_email(self, token, uid):
        """Verify an account using a valid, user-bound, single-use token."""
        try:
            user_id = ObjectId(uid)
        except Exception as exc:
            raise AuthError(400, "Invalid or expired token") from exc

        token_doc = await self._find_token("verify_email", token)
        if not token_doc or token_doc.get("user_id") != user_id:
            raise AuthError(400, "Invalid or expired token")
        if not await self.users.find_by_id(user_id):
            raise AuthError(400, "Invalid or expired token")
        consumed = await self.temporary_tokens.consume_token("verify_email", token)
        if not consumed:
            raise AuthError(400, "Invalid or expired token")

        await self.users.update(user_id, {"is_email_verified": True})
        return {"ok": True, "message": "Email verified"}

    async def request_verification(self, email):
        """Create verification email data when an account needs verification."""
        user = await self.users.find_by_email(email)
        if not user or user.get("is_email_verified"):
            return None
        token = secrets.token_urlsafe(48)
        await self._store_token(user["_id"], "verify_email", token, 24)
        return email, token, str(user["_id"]), user["username"]

    async def request_password_reset(self, email):
        """Create short-lived password-reset email data for an existing account."""
        user = await self.users.find_by_email(email)
        if not user:
            return None
        token = secrets.token_urlsafe(48)
        await self._store_token(user["_id"], "password_reset", token, 2)
        return email, token, str(user["_id"]), user["username"]

    async def confirm_password_reset(self, token, new_password):
        """Consume a reset token, set a new password, and revoke refresh sessions."""
        token_doc = await self.temporary_tokens.consume_token("password_reset", token)
        if not token_doc or not await self.users.find_by_id(token_doc["user_id"]):
            raise AuthError(400, "Invalid or expired token")

        password_hash = self._hash_password(new_password)
        await self.users.change_password(token_doc["user_id"], password_hash)
        await self.temporary_tokens.delete_for_user_purpose(
            token_doc["user_id"], "refresh_token"
        )
        return {"ok": True}

    async def disable_2fa(self, user, otp_code):
        """Disable 2FA only after verifying a current authenticator code."""
        encrypted_secret = user.get("two_fa_secret_encrypted")
        secret = (
            decrypt_secret(encrypted_secret)
            if encrypted_secret
            else user.get("two_fa_secret")
        )
        if not user.get("two_fa_enabled") or not secret:
            raise AuthError(400, "2FA not enabled")
        if not pyotp.TOTP(secret).verify(otp_code, valid_window=1):
            raise AuthError(400, "Invalid OTP")
        await self.users.clear_two_factor_secret(user["_id"])
        return {"ok": True}

    async def setup_2fa(self, user):
        """Create encrypted pending 2FA setup data and its authenticator URI."""
        secret = pyotp.random_base32()
        await self._store_token(user["_id"], "2fa_setup", secret, 24, secret=secret)
        uri = pyotp.TOTP(secret).provisioning_uri(
            name=user["username"], issuer_name="Lamira"
        )
        return {"otp_auth_url": uri, "secret": secret}

    async def cancel_2fa_setup(self, user):
        """Remove an authenticated user's pending two-factor setup secret."""
        await self.temporary_tokens.delete_for_user_purpose(
            user["_id"], "2fa_setup"
        )
        return {"ok": True}

    async def verify_2fa(
        self,
        username,
        otp_code,
        setup_token=None,
        authenticated_user=None,
    ):
        """Complete 2FA setup or issue tokens after verifying a login code."""
        user = await self.users.find_by_username(username)
        if not user:
            raise AuthError(404, "User not found")

        if setup_token:
            return await self._confirm_2fa_setup(
                user, otp_code, setup_token, authenticated_user
            )
        return await self._complete_2fa_login(user, otp_code)

    async def _confirm_2fa_setup(
        self, user, otp_code, setup_token, authenticated_user
    ):
        """Verify an authenticated setup challenge and enable encrypted 2FA."""
        if not authenticated_user or authenticated_user["_id"] != user["_id"]:
            raise AuthError(401, "Authentication required for 2FA setup")

        token_doc = await self._find_token("2fa_setup", setup_token)
        if not token_doc or token_doc.get("user_id") != user["_id"]:
            raise AuthError(400, "No pending 2FA setup")
        secret = (
            decrypt_secret(token_doc["secret_encrypted"])
            if token_doc.get("secret_encrypted")
            else token_doc.get("secret") or token_doc.get("token")
        )
        if not secret or not pyotp.TOTP(secret).verify(otp_code, valid_window=1):
            raise AuthError(400, "Invalid OTP")
        if not await self.temporary_tokens.consume_token("2fa_setup", setup_token):
            raise AuthError(400, "No pending 2FA setup")

        await self.users.set_two_factor_secret(user["_id"], encrypt_secret(secret))
        return {"ok": True, "mode": "setup"}

    async def _complete_2fa_login(self, user, otp_code):
        """Verify an enabled account's one-time code and issue a token pair."""
        encrypted_secret = user.get("two_fa_secret_encrypted")
        secret = (
            decrypt_secret(encrypted_secret)
            if encrypted_secret
            else user.get("two_fa_secret")
        )
        if not user.get("two_fa_enabled") or not secret:
            raise AuthError(400, "2FA not enabled")
        if not pyotp.TOTP(secret).verify(otp_code, valid_window=1):
            raise AuthError(400, "Invalid OTP")
        if not encrypted_secret:
            # Migrate secrets created before encrypted storage was introduced.
            await self.users.set_two_factor_secret(user["_id"], encrypt_secret(secret))

        pair = await self._issue_pair(user)
        return {
            "ok": True,
            "mode": "login",
            "token": pair["access_token"],
            **pair,
        }

    async def _store_token(
        self, user_id, purpose, token, hours, secret=None, metadata=None
    ):
        """Encrypt optional secret data and save an expiring token record."""
        fields = dict(metadata or {})
        if secret is not None:
            fields["secret_encrypted"] = encrypt_secret(secret)
        await self.temporary_tokens.store_token(
            user_id,
            purpose,
            token,
            ttl_hours=hours,
            metadata=fields,
        )

    async def _find_token(self, purpose, token):
        """Delegate token lookup to the temporary-token repository."""
        return await self.temporary_tokens.find_token(purpose, token)

    @staticmethod
    def _hash_password(password):
        """Hash a password after enforcing bcrypt's 72-byte input limit."""
        if len(password.encode("utf-8")) > 72:
            raise AuthError(422, "Password must be at most 72 UTF-8 bytes")
        return hash_password(password)
