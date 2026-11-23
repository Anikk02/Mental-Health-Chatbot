"""Transform repository aggregation results into API-facing analytics objects."""
from ..db.repositories import ChatRepository


class AnalyticsService:
    """Provide user-scoped mood and response-quality analytics."""

    def __init__(self, repo=None):
        """Use the provided repository or construct the default chat repository."""
        self.repo = repo or ChatRepository()

    async def get_mood_stats(self, user_id, limit=200):
        """Return normalized mood, risk, trigger, and escalation summaries."""
        result = await self.repo.get_mood_aggregation(user_id, limit)
        totals = (result.get("totals") or [{}])[0]

        def counts(name):
            """Convert one aggregation facet into a label-to-count mapping."""
            return {
                str(row["_id"]): int(row["count"])
                for row in result.get(name, [])
                if row.get("_id") is not None
            }

        return {
            "count": int(totals.get("count", 0)),
            "avg_sentiment": round(float(totals.get("avg_sentiment", 0) or 0), 4),
            "avg_empathy": round(float(totals.get("avg_empathy", 0) or 0), 4),
            "emotion_counts": counts("emotions"),
            "risk_count": int(totals.get("risk_count", 0) or 0),
            "avg_risk_intensity": round(
                float(totals.get("avg_risk_intensity", 0) or 0), 4
            ),
            "trigger_counts": counts("triggers"),
            "escalation_counts": counts("escalations"),
            "avg_input_length": round(
                float(totals.get("avg_input_length", 0) or 0), 2
            ),
        }

    async def get_response_analysis(self, user_id, limit=200):
        """Return response metrics and the responses flagged as very short."""
        result = await self.repo.get_response_analysis(user_id, limit)
        totals = (result.get("totals") or [{}])[0]
        short_responses = []
        for row in result.get("responses", []):
            response = str(row.get("response") or "")
            if len(response.split()) < 3:
                short_responses.append(
                    {"id": str(row["_id"]), "response": response}
                )

        return {
            "count": int(totals.get("count", 0)),
            "avg_word_overlap": round(
                float(totals.get("avg_word_overlap", 0) or 0), 4
            ),
            "avg_length_ratio": round(
                float(totals.get("avg_length_ratio", 0) or 0), 4
            ),
            "short_responses": short_responses,
        }
