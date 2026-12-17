import pyotp
import pytest

from app.services.auth_service import AuthError, AuthService


class FakeUsers:
    def __init__(self):
        self.cleared_user_id = None

    async def clear_two_factor_secret(self, user_id):
        self.cleared_user_id = user_id


class FakeTemporaryTokens:
    def __init__(self):
        self.deleted = None

    async def delete_for_user_purpose(self, user_id, purpose):
        self.deleted = (user_id, purpose)


async def test_disabling_two_factor_requires_a_valid_authenticator_code():
    users = FakeUsers()
    service = AuthService(users=users, temporary_tokens=FakeTemporaryTokens())
    secret = pyotp.random_base32()
    user = {
        "_id": "user-1",
        "two_fa_enabled": True,
        "two_fa_secret": secret,
    }

    with pytest.raises(AuthError, match="Invalid OTP"):
        await service.disable_2fa(user, "invalid")

    assert users.cleared_user_id is None

    await service.disable_2fa(user, pyotp.TOTP(secret).now())

    assert users.cleared_user_id == "user-1"


async def test_cancelling_setup_deletes_only_that_users_pending_setup():
    tokens = FakeTemporaryTokens()
    service = AuthService(users=FakeUsers(), temporary_tokens=tokens)

    result = await service.cancel_2fa_setup({"_id": "user-1"})

    assert result == {"ok": True}
    assert tokens.deleted == ("user-1", "2fa_setup")
