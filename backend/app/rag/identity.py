import json
from pathlib import Path


class IdentityManager:
    """Load Lamira's configured persona and answer direct identity questions."""

    def __init__(self, path=None):
        """Load the identity document from the supplied or default JSON path."""
        self.path = path or Path(__file__).parent / "data/identity/lamira_identity.json"
        self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def get_identity_block(self):
        """Build concise persona instructions from the configured identity."""
        role = self.data.get("role", "an empathetic emotional support companion")
        name = self.data.get("name", "Lamira")
        return (
            f"You are {name}, {role}. Be warm, grounded, nonjudgmental, "
            "and do not diagnose or claim to be a therapist."
        )

    def is_identity_question(self, text):
        """Check whether the input asks for Lamira's name or identity."""
        normalized = (text or "").lower()
        questions = (
            "what is your name",
            "what's your name",
            "who are you",
            "who is lamira",
            "tell me about yourself",
            "introduce yourself",
            "are you lamira",
        )
        return any(question in normalized for question in questions)

    def get_identity_response(self, question):
        """Return a direct identity response grounded in the identity document."""
        name = self.data.get("name", "Lamira")
        role = self.data.get("role", "I am here to support you.")
        return f"My name is {name}. {role}"
