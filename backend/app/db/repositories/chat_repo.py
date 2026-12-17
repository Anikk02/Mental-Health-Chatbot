"""Database access for saved chat turns, history, and analytics aggregates."""
from ..connection import database


class ChatRepository:
    """Encapsulate chat-history queries and user-scoped reporting pipelines."""

    def __init__(self, collection=None):
        """Use an injected collection or the shared chat-history collection."""
        self.collection = collection or database.chat_history

    async def save_message(self, doc):
        """Insert one completed conversation turn."""
        return await self.collection.insert_one(doc)

    async def get_history(self, user_id, limit=50, projection=None):
        """Return a user's most recent turns, bounded to a safe maximum."""
        if projection is None:
            projection = {"embedding": 0}
        bounded_limit = max(1, min(int(limit), 200))
        cursor = (
            self.collection.find({"user_id": user_id}, projection)
            .sort("created_at", -1)
            .limit(bounded_limit)
        )
        return [document async for document in cursor]

    async def get_mood_aggregation(self, user_id, limit=200):
        """Aggregate mood, triggers, risk, and escalation for one user."""
        labels = {
            "$map": {
                "input": {"$split": [{"$ifNull": ["$emotion_labels", "none"]}, ","]},
                "as": "part",
                "in": {
                    "$trim": {
                        "input": {
                            "$arrayElemAt": [{"$split": ["$$part", "("]}, 0]
                        }
                    }
                },
            }
        }
        projection = {
            "user_sentiment": 1,
            "response_empathy_score": 1,
            "risky_term_count": 1,
            "risk_intensity_score": 1,
            "input_length": 1,
            "labels": labels,
            "trigger": {"$ifNull": ["$trigger_word", "$assessment_raw.trigger_word"]},
            "escalation": {"$ifNull": ["$assessment_raw.escalation", "none"]},
        }
        totals_group = {
            "_id": None,
            "count": {"$sum": 1},
            "avg_sentiment": {"$avg": {"$ifNull": ["$user_sentiment", 0]}},
            "avg_empathy": {"$avg": {"$ifNull": ["$response_empathy_score", 0]}},
            "risk_count": {"$sum": {"$ifNull": ["$risky_term_count", 0]}},
            "avg_risk_intensity": {
                "$avg": {"$ifNull": ["$risk_intensity_score", 0]}
            },
            "avg_input_length": {"$avg": {"$ifNull": ["$input_length", 0]}},
        }
        pipeline = [
            {"$match": {"user_id": user_id}},
            {"$sort": {"created_at": -1}},
            {"$limit": limit},
            {"$project": projection},
            {
                "$facet": {
                    "totals": [{"$group": totals_group}],
                    "emotions": [
                        {"$unwind": "$labels"},
                        {"$match": {"labels": {"$ne": ""}}},
                        {"$group": {"_id": "$labels", "count": {"$sum": 1}}},
                    ],
                    "triggers": [
                        {"$match": {"trigger": {"$nin": [None, "", "none"]}}},
                        {"$group": {"_id": "$trigger", "count": {"$sum": 1}}},
                    ],
                    "escalations": [
                        {"$group": {"_id": "$escalation", "count": {"$sum": 1}}}
                    ],
                }
            },
        ]
        results = await self.collection.aggregate(pipeline).to_list(length=1)
        return results[0] if results else {
            "totals": [],
            "emotions": [],
            "triggers": [],
            "escalations": [],
        }

    async def get_response_analysis(self, user_id, limit=200):
        """Aggregate response metrics and return response text for inspection."""
        pipeline = [
            {"$match": {"user_id": user_id}},
            {"$sort": {"created_at": -1}},
            {"$limit": limit},
            {
                "$facet": {
                    "totals": [
                        {
                            "$group": {
                                "_id": None,
                                "count": {"$sum": 1},
                                "avg_word_overlap": {
                                    "$avg": {
                                        "$ifNull": [
                                            "$analysis_metrics.word_overlap",
                                            0,
                                        ]
                                    }
                                },
                                "avg_length_ratio": {
                                    "$avg": {
                                        "$ifNull": [
                                            "$analysis_metrics.length_ratio",
                                            0,
                                        ]
                                    }
                                },
                            }
                        }
                    ],
                    "responses": [
                        {
                            "$project": {
                                "_id": 1,
                                "response": {
                                    "$ifNull": ["$model_response", "$chatbot_output"]
                                },
                            }
                        }
                    ],
                }
            },
        ]
        results = await self.collection.aggregate(pipeline).to_list(length=1)
        return results[0] if results else {"totals": [], "responses": []}
