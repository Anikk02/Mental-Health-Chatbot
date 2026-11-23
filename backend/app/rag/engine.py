"""Coordinate identity, safety, and conversation retrieval for each model input."""
import json
from pathlib import Path

from ..config.constants import SIMILAR_TURN_LIMIT
from .context_builder import ContextBuilder
from .conversation_retriever import ConversationRetriever
from .greeting import GreetingManager
from .identity import IdentityManager


class RAGEngine:
    """Retrieve useful conversation context and build input for Lamira's model."""

    def __init__(self, chat_repo, embedder):
        """Wire repositories, embedding, persona, safety, and prompt components."""
        self.chat_repo = chat_repo
        self.embedder = embedder
        self.retriever = ConversationRetriever(chat_repo)
        self.identity = IdentityManager()
        self.greetings = GreetingManager(self.identity.data)
        self.builder = ContextBuilder()

        safety_path = Path(__file__).parent / "data/knowledge/safety_guidelines.json"
        self.safety = json.loads(safety_path.read_text(encoding="utf-8"))

    def crisis_fallback(self):
        """Build a safe response if the model fails during an active crisis turn."""
        help_lines = self.safety.get("india_mental_health_helplines", [])
        contacts = "\n".join(
            f"- {item.get('service')}: {item.get('contact')} ({item.get('hours')})"
            for item in help_lines[:4]
        )
        india_guidance = (
            f"If you’re in India, you can also contact:\n{contacts}\n"
            if contacts
            else ""
        )
        return (
            "I’m really sorry this feels so difficult, and I’m glad you told me. "
            "Your safety matters. If you might hurt yourself or someone else now, "
            "contact your local emergency service or go to the nearest emergency "
            "department. If you can, ask someone you trust to stay with you while "
            "you get help. "
            + india_guidance
            + "Are you in immediate danger right now?"
        )

    async def augment_prompt(
        self, user_id, session_id, user_input, analysis, severity
    ):
        """Build model context, bypassing memory retrieval for high-severity turns."""
        is_crisis = severity != "none"  # identity-question short-circuit only
        identity = self.identity.get_identity_block()
        is_greeting = self.greetings.is_greeting(user_input)
        if not is_crisis and self.identity.is_identity_question(user_input):
            facts = self.identity.get_identity_response(user_input)
            return (
                f"{identity}\n"
                "Answer the user's identity question directly using these facts: "
                f"{facts}\nUser says: {user_input}"
            )

        if severity == "medium":
            identity = identity + (
                "\nNote: the user may be in emotional distress. Be warm, "
                "validating, and gently check in on their safety without "
                "assuming an immediate crisis.\n"
            )

        recent_turns = []
        similar_turns = []
        if user_id and severity != "high":
            if session_id:
                recent_turns = await self.retriever.get_recent_turns(
                    user_id, session_id
                )
            try:
                vectors = await self.embedder.embed([user_input])
                candidate_limit = SIMILAR_TURN_LIMIT + len(recent_turns)
                candidates = await self.retriever.get_similar_turns(
                    user_id,
                    vectors[0],
                    candidate_limit,
                )
                recent_ids = {row.get("_id") for row in recent_turns}
                similar_turns = [
                    row for row in candidates if row.get("_id") not in recent_ids
                ][:SIMILAR_TURN_LIMIT]
            except Exception:
                # Memory is optional context; retrieval failure must not block chat.
                similar_turns = []

        help_lines = self.safety.get("india_mental_health_helplines", [])
        contacts = "; ".join(
            f"{item.get('service')}: {item.get('contact')} ({item.get('hours')})"
            for item in help_lines[:4]
        )
        safety_text = (
            self.safety.get("crisis_acknowledgment", "Your safety matters.")
            + " "
            + contacts
        )

        greeting_context = ""
        if is_greeting and severity != "high":
            greeting_context = (
                "Greeting intent and response examples from Lamira's RAG knowledge:\n"
                + self.greetings.get_instruction()
                + "\n"
                + self.greetings.get_rag_examples()
            )

        return self.builder.build(
            identity,
            recent_turns,
            similar_turns,
            user_input,
            analysis.get("emotion", ""),
            severity,
            safety_text,
            greeting_context,
        )
