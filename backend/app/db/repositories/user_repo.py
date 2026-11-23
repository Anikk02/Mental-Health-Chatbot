from bson import ObjectId
from ..connection import database


class UserRepository:
    """Provide database operations for user records."""

    def __init__(self, collection=None):
        """Use an injected collection or the application's users collection."""
        self.collection = collection or database.users

    async def find_by_id(self, uid):
        """Find a user by BSON identifier, returning ``None`` for invalid IDs."""
        try:
            return await self.collection.find_one({"_id": ObjectId(str(uid))})
        except Exception:
            return None

    async def find_by_username(self, username):
        """Find a user by their exact username."""
        return await self.collection.find_one({"username": username})

    async def find_by_email(self, email):
        """Find a user using the application's lowercase email convention."""
        return await self.collection.find_one({"email": str(email).lower()})

    async def resolve_user(self, identifier):
        """Resolve an identifier by trying BSON ID, username, then email."""
        if not identifier:
            return None
        return (
            await self.find_by_id(identifier)
            or await self.find_by_username(identifier)
            or await self.find_by_email(identifier)
        )

    async def create(self, doc):
        """Insert a new user document."""
        return await self.collection.insert_one(doc)

    async def update(self, uid, fields):
        """Apply the supplied field updates to a user document."""
        return await self.collection.update_one(
            {"_id": ObjectId(str(uid))}, {"$set": fields}
        )

    async def change_password(self, uid, password_hash):
        """Change a password and invalidate access tokens issued earlier."""
        return await self.collection.update_one(
            {"_id": uid},
            {
                "$set": {"hashed_password": password_hash},
                "$inc": {"token_version": 1},
            },
        )

    async def increment_token_version(self, uid):
        """Invalidate all access tokens by advancing the user's token version."""
        return await self.collection.update_one(
            {"_id": uid}, {"$inc": {"token_version": 1}}
        )

    async def set_two_factor_secret(self, uid, encrypted_secret):
        """Enable two-factor authentication and remove any legacy plaintext secret."""
        return await self.collection.update_one(
            {"_id": uid},
            {
                "$set": {
                    "two_fa_enabled": True,
                    "two_fa_secret_encrypted": encrypted_secret,
                },
                "$unset": {"two_fa_secret": ""},
            },
        )

    async def clear_two_factor_secret(self, uid):
        """Disable two-factor authentication and remove its stored secrets."""
        return await self.collection.update_one(
            {"_id": uid},
            {
                "$set": {"two_fa_enabled": False},
                "$unset": {"two_fa_secret_encrypted": "", "two_fa_secret": ""},
            },
        )
