"""Persistence operations for short-lived authentication tokens."""
from datetime import datetime, timedelta

from ..connection import database
from ...core.security import hash_token


class AuthTempRepository:
    """Store and consume hashed verification, reset, and refresh tokens."""

    def __init__(self, collection=None):
        """Use an injected collection or the application's temporary-token store."""
        self.collection = collection or database.auth_temp

    async def store_token(
        self, user_id, purpose, token, ttl_hours=24, metadata=None
    ):
        """Persist a token digest and expiry, never the submitted token itself."""
        now = datetime.utcnow()
        document = {
            "user_id": user_id,
            "purpose": purpose,
            "token_hash": hash_token(token),
            "created_at": now,
            "expireAt": now + timedelta(hours=ttl_hours),
        }
        if metadata:
            document.update(metadata)
        return await self.collection.insert_one(document)

    async def find_token(self, purpose, token):
        """Find a valid token by digest, with legacy plaintext lookup as fallback."""
        query = {
            "purpose": purpose,
            "expireAt": {"$gt": datetime.utcnow()},
        }
        hashed = await self.collection.find_one(
            {**query, "token_hash": hash_token(token)}
        )
        if hashed:
            return hashed
        return await self.collection.find_one({**query, "token": token})

    async def consume_token(self, purpose, token):
        """Atomically find and delete a valid token so it cannot be reused."""
        query = {
            "purpose": purpose,
            "expireAt": {"$gt": datetime.utcnow()},
        }
        hashed = await self.collection.find_one_and_delete(
            {**query, "token_hash": hash_token(token)}
        )
        if hashed:
            return hashed
        return await self.collection.find_one_and_delete(
            {**query, "token": token}
        )

    async def delete_token(self, doc_id):
        """Delete a temporary-token record by MongoDB document ID."""
        return await self.collection.delete_one({"_id": doc_id})

    async def delete_by_token(self, token):
        """Delete all matching hashed or legacy plaintext token records."""
        return await self.collection.delete_many(
            {
                "$or": [
                    {"token_hash": hash_token(token)},
                    {"token": token},
                ]
            }
        )

    async def delete_for_user_purpose(self, user_id, purpose):
        """Delete a user's temporary tokens for one authentication purpose."""
        return await self.collection.delete_many(
            {"user_id": user_id, "purpose": purpose}
        )
