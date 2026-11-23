"""Greeting intent detection and small, curated RAG demonstrations."""
import json
import re
from pathlib import Path


class GreetingManager:
    """Recognize simple greetings and render persona-based RAG examples."""

    _PATTERN = re.compile(
        r"^(?:(?:hey|hi|hello|hello there|hey there|good morning|good afternoon|"
        r"good evening|good night|what's up|whats up|howdy)(?:\s+there)?[!.?, ]*)"
        r"(?:(?:how are you|how are you doing|how's it going|hows it going|"
        r"are you there|can we talk|i wanted to talk)?[!.?, ]*)$",
        re.IGNORECASE,
    )

    def __init__(self, identity_data=None):
        """Load greeting demonstrations and the identity source of truth."""
        path = (
            Path(__file__).parent / "data/knowledge/greeting_examples.json"
        )
        self.examples = json.loads(path.read_text(encoding="utf-8"))
        self.identity_data = identity_data or {}

    def _identity_values(self):
        """Return name and purpose values used to fill curated examples."""
        purpose = self.identity_data.get(
            "role", "a supportive companion who listens patiently"
        ).strip()
        if purpose:
            purpose = purpose[0].lower() + purpose[1:]
        return {
            "name": self.identity_data.get("name", "Lamira"),
            "purpose": purpose,
        }

    def is_greeting(self, text: str) -> bool:
        """Match greeting-only messages so mixed emotional content is preserved."""
        return bool(self._PATTERN.fullmatch((text or "").strip()))

    def get_rag_examples(self) -> str:
        """Render saved greeting examples with the configured identity details."""
        pairs = self.examples.get("examples", [])
        identity = self._identity_values()
        rendered_pairs = []
        for item in pairs:
            user_text = item.get("user")
            assistant_text = item.get("assistant")
            if not user_text or not assistant_text:
                continue
            assistant_text = assistant_text.replace("{name}", identity["name"])
            assistant_text = assistant_text.replace(
                "{purpose}", identity["purpose"]
            )
            rendered_pairs.append(
                f"User: {user_text}\n{identity['name']}: {assistant_text}"
            )
        return "\n".join(rendered_pairs)

    def get_instruction(self) -> str:
        """Return greeting guidance with persona placeholders resolved."""
        instruction = self.examples.get(
            "instruction",
            "Respond naturally to the greeting, then gently invite the user "
            "to share what is on their mind.",
        )
        identity = self._identity_values()
        instruction = instruction.replace("{name}", identity["name"])
        return instruction.replace("{purpose}", identity["purpose"])
