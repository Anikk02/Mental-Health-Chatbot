from ..config.constants import RECENT_TURN_LIMIT, SIMILAR_TURN_LIMIT


class ConversationRetriever:
    """Read recent and semantically similar turns through the chat repository."""

    def __init__(self, chat_repo):
        """Store the repository used for user-scoped conversation retrieval."""
        self.chat_repo = chat_repo

    async def get_recent_turns(
        self, user_id, session_id, limit=RECENT_TURN_LIMIT
    ):
        """Fetch the most recent turns from one user's active session."""
        return await self.chat_repo.get_recent_session_turns(
            user_id, session_id, limit
        )

    async def get_similar_turns(
        self, user_id, query_embedding, top_k=SIMILAR_TURN_LIMIT
    ):
        """Fetch prior turns whose stored embeddings resemble the current input."""
        return await self.chat_repo.search_by_embedding(
            user_id, query_embedding, top_k
        )
