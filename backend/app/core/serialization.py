from datetime import datetime, timezone
from typing import Any
from bson import ObjectId


def to_str_id(doc):
    """Convert MongoDB values to JSON-safe values and rename ``_id`` to ``id``."""
    def convert(value: Any):
        """Recursively serialize BSON identifiers and nested containers."""
        if isinstance(value, ObjectId):
            return str(value)
        if isinstance(value, datetime):
            timestamp = value
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            return timestamp.isoformat()
        if isinstance(value, list):
            return [convert(item) for item in value]
        if isinstance(value, dict):
            return {key: convert(item) for key, item in value.items()}
        return value

    if not doc:
        return doc
    return {
        ("id" if key == "_id" else key): convert(value)
        for key, value in doc.items()
    }
