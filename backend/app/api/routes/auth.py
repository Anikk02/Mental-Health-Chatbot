"""HTTP endpoints for account authentication and recovery workflows."""
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel

from ...api.deps import get_current_user, get_current_user_optional
from ...config import FRONTEND_BASE
from ...core.email_templates import password_reset_message, verify_email_message
from ...models.schemas.auth import (
    PasswordResetConfirm,
    PasswordResetRequest,
    TwoFASetupResponse,
    TwoFAToggleRequest,
    TwoFAVerifyRequest,
    UserCreate,
    UserOut,
)
from ...services.auth_service import AuthError, AuthService
from ...services.mail_service import MailService

router = APIRouter(prefix="/api/auth", tags=["auth"])
auth = AuthService()
mail = MailService()


class RefreshRequest(BaseModel):
    """Request body containing the single-use refresh token."""

    refresh_token: Optional[str] = None


class LogoutRequest(BaseModel):
    """Request body containing the refresh token to revoke."""

    refresh_token: Optional[str] = None


async def translate(awaitable):
    """Convert domain authentication errors into matching HTTP exceptions."""
    try:
        return await awaitable
    except AuthError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.post("/signup", response_model=UserOut)
async def signup(payload: UserCreate, background: BackgroundTasks):
    """Register a user and queue the verification message after the response."""
    result, mail_info = await translate(auth.signup(payload))
    email, token, user_id, username = mail_info
    verification_link = (
        f"{auth_frontend()}/verify-email?token={token}&uid={user_id}"
    )
    background.add_task(
        mail.send_email,
        email,
        "Verify your Lamira account",
        verify_email_message(username, verification_link),
    )
    return result


@router.post("/login")
async def login(form_data: OAuth2PasswordRequestForm = Depends()):
    """Authenticate credentials using the OAuth2 form payload."""
    return await translate(auth.login(form_data.username, form_data.password))


@router.get("/me")
async def current_account(user=Depends(get_current_user)):
    """Return only the current authenticated user's public account details."""
    return {
        "id": str(user["_id"]),
        "username": user["username"],
        "email": user["email"],
        "is_email_verified": bool(user.get("is_email_verified", False)),
        "two_fa_enabled": bool(user.get("two_fa_enabled", False)),
    }


@router.post("/refresh")
async def refresh(payload: RefreshRequest):
    """Exchange a single-use refresh token for a new token pair."""
    return await translate(auth.refresh(payload.refresh_token))


@router.post("/logout")
async def logout(payload: LogoutRequest):
    """Revoke the refresh-token family associated with the request token."""
    return await auth.logout(payload.refresh_token)


@router.get("/verify-email")
async def verify_email(token: str, uid: str):
    """Verify the account bound to the supplied one-time token."""
    return await translate(auth.verify_email(token, uid))


@router.post("/resend-verification")
async def resend_verification(email: str, background: BackgroundTasks):
    """Queue another verification message when the account needs one."""
    mail_info = await auth.request_verification(email)
    if mail_info:
        recipient, token, user_id, username = mail_info
        verification_link = (
            f"{auth_frontend()}/verify-email?token={token}&uid={user_id}"
        )
        background.add_task(
            mail.send_email,
            recipient,
            "Verify your Lamira account",
            verify_email_message(username, verification_link),
        )
    return {"ok": True}


@router.post("/password-reset/request")
async def request_reset(payload: PasswordResetRequest, background: BackgroundTasks):
    """Queue a password-reset email without revealing whether an account exists."""
    mail_info = await auth.request_password_reset(payload.email)
    if mail_info:
        recipient, token, user_id, username = mail_info
        reset_link = (
            f"{auth_frontend()}/password-reset/confirm?token={token}&uid={user_id}"
        )
        background.add_task(
            mail.send_email,
            recipient,
            "Reset your Lamira password",
            password_reset_message(username, reset_link),
        )
    return {"ok": True}


@router.post("/password-reset/confirm")
async def reset_confirm(payload: PasswordResetConfirm):
    """Consume a reset token and apply the new password."""
    return await translate(
        auth.confirm_password_reset(payload.token, payload.new_password)
    )


@router.post("/2fa/setup", response_model=TwoFASetupResponse)
async def twofa_setup(user=Depends(get_current_user)):
    """Start an authenticated user's two-factor setup flow."""
    return await translate(auth.setup_2fa(user))


@router.delete("/2fa/setup")
async def cancel_twofa_setup(user=Depends(get_current_user)):
    """Cancel an authenticated user's pending two-factor setup flow."""
    return await translate(auth.cancel_2fa_setup(user))


@router.post("/2fa/verify")
async def twofa_verify(
    payload: TwoFAVerifyRequest,
    user = Depends(get_current_user_optional),
):
    """Complete 2FA setup or authenticate a login challenge."""
    return await translate(
        auth.verify_2fa(
            payload.username,
            payload.otp_code,
            payload.otp_code_secret,
            user,
        )
    )


@router.post("/2fa/disable")
async def twofa_disable(
    payload: TwoFAToggleRequest,
    user = Depends(get_current_user),
):
    """Disable 2FA after the current authenticator code is verified."""
    return await translate(auth.disable_2fa(user, payload.otp_code))


def auth_frontend():
    """Return the configured frontend base URL for verification links."""
    return FRONTEND_BASE
