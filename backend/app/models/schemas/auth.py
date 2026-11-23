from typing import Optional
from pydantic import BaseModel, EmailStr, Field


class UserCreate(BaseModel):
    """Validated public fields required to register an account."""

    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=6, max_length=72)
    email: EmailStr


class UserOut(BaseModel):
    """Safe user fields returned by account endpoints."""

    id: Optional[str]
    username: str
    email: EmailStr
    is_email_verified: bool = False


class Token(BaseModel):
    """OAuth-style access token response."""

    access_token: str
    token_type: str = "bearer"


class RefreshTokenResponse(BaseModel):
    """Response containing the access and refresh token pair."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class TokenData(BaseModel):
    """Decoded token subject used by authentication dependencies."""

    username: Optional[str] = None


class PasswordResetRequest(BaseModel):
    """Validated email address for password reset requests."""

    email: EmailStr


class PasswordResetConfirm(BaseModel):
    """One-time reset token and replacement password."""

    token: str
    new_password: str = Field(..., min_length=6, max_length=72)


class TwoFASetupResponse(BaseModel):
    """Authenticator provisioning details shown during 2FA setup."""

    otp_auth_url: str
    secret: str


class TwoFAVerifyRequest(BaseModel):
    """Username and one-time code for setup completion or login."""

    username: str
    otp_code: str
    otp_code_secret: Optional[str] = None


class TwoFAToggleRequest(BaseModel):
    """Requested enabled state for the legacy two-factor toggle endpoint."""

    enable: bool
