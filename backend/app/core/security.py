import hashlib
import base64
from datetime import datetime, timedelta
from jose import jwt
from passlib.context import CryptContext
from cryptography.fernet import Fernet
from ..config import settings
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(value):
    """Hash a password using the configured bcrypt context."""
    return pwd_context.hash(value)


def verify_password(value, hashed):
    """Verify a password, returning false for malformed stored hashes."""
    try:
        return bool(pwd_context.verify(value, hashed))
    except (ValueError, TypeError):
        return False


def hash_token(value):
    """Return a one-way digest suitable for storing temporary tokens."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _fernet():
    """Build the Fernet cipher from configured, stable application key material."""
    material = settings.data_encryption_key or settings.jwt_secret_key
    if len(material) < 32:
        raise RuntimeError(
            "A stable data encryption key of at least 32 characters is required"
        )
    key = base64.urlsafe_b64encode(hashlib.sha256(material.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_secret(value):
    """Encrypt a secret before persisting it."""
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value):
    """Decrypt a value previously returned by :func:`encrypt_secret`."""
    return _fernet().decrypt(value.encode("ascii")).decode("utf-8")


def create_access_token(data, expires_delta=None):
    """Sign an access token with an expiry and the current JWT configuration."""
    claims = dict(data)
    claims["exp"] = datetime.utcnow() + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    if len(settings.jwt_secret_key) < 32:
        raise RuntimeError(
            "JWT_SECRET_KEY must contain at least 32 characters before issuing tokens"
        )
    return jwt.encode(claims, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
