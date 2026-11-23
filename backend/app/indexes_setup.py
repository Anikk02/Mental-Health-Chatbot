"""Create MongoDB indexes for local setup and one-off maintenance runs.

Run from the repository root with ``python -m backend.app.indexes_setup``.
The application also creates its operational indexes during startup.
"""
import asyncio

from motor.motor_asyncio import AsyncIOMotorClient

from .config import (
    AUTH_TEMP_COLLECTION,
    MONGO_DB,
    MONGO_URI,
    RATE_LIMIT_COLLECTION,
)


async def create_indexes():
    """Create the indexes needed by authentication and conversation queries."""
    client = AsyncIOMotorClient(MONGO_URI)
    try:
        database = client[MONGO_DB]

        await database["users"].create_index(
            "username",
            unique=True,
            name="users_username_unique",
        )
        await database["users"].create_index(
            "email",
            unique=True,
            name="users_email_unique",
        )
        await database[AUTH_TEMP_COLLECTION].create_index(
            [("purpose", 1), ("token_hash", 1)],
            name="auth_temp_token_lookup",
        )
        await database["chat_history"].create_index(
            [("user_id", 1), ("session_id", 1), ("created_at", -1)],
            name="chat_user_session_recent",
        )
        await database["chat_history"].create_index(
            [("user_id", 1), ("created_at", -1)],
            name="chat_user_recent",
        )
        await database[RATE_LIMIT_COLLECTION].create_index(
            [("key", 1), ("created_at", -1)]
        )
        await database[AUTH_TEMP_COLLECTION].create_index(
            "expireAt",
            expireAfterSeconds=0,
            name="auth_temp_expiry",
        )
        await database[RATE_LIMIT_COLLECTION].create_index(
            "expireAt",
            expireAfterSeconds=0,
            name="rate_limits_expiry",
        )
    finally:
        client.close()


if __name__ == "__main__":
    asyncio.run(create_indexes())
