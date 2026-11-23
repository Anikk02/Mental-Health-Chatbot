from motor.motor_asyncio import AsyncIOMotorClient
import asyncio
import logging
from ..config import settings

client = AsyncIOMotorClient(
    settings.mongo_uri,
    maxPoolSize=20,
    minPoolSize=1,
    serverSelectionTimeoutMS=5000,
)
database = client[settings.mongo_db]


async def get_database():
    """Return the shared application database handle."""
    return database


async def check_database():
    """Verify MongoDB connectivity with a lightweight ping command."""
    await database.command("ping")
    return True


async def ensure_indexes():
    """Create indexes required for uniqueness, expiry, and user-scoped retrieval."""
    indexes = [
        database.users.create_index(
            "username", unique=True, name="users_username_unique"
        ),
        database.users.create_index("email", unique=True, name="users_email_unique"),
        database.auth_temp.create_index(
            "expireAt", expireAfterSeconds=0, name="auth_temp_expiry"
        ),
        database.auth_temp.create_index(
            [("purpose", 1), ("token_hash", 1)],
            name="auth_temp_token_lookup",
        ),
        database.chat_history.create_index(
            [("user_id", 1), ("session_id", 1), ("created_at", -1)],
            name="chat_user_session_recent",
        ),
        database.chat_history.create_index(
            [("user_id", 1), ("created_at", -1)],
            name="chat_user_recent",
        ),
    ]
    results = await asyncio.gather(*indexes, return_exceptions=True)
    failures = sum(isinstance(result, Exception) for result in results)
    if failures:
        logging.getLogger(__name__).warning(
            "Database index initialization had %s failure(s)", failures
        )
    return failures == 0
