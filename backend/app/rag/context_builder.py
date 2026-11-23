"""Build bounded model input from identity, safety, and conversation context."""
from ..config.constants import MAX_PROMPT_CHARS

USER_INPUT_PROMPT_CHARS = 1200


class ContextBuilder:
    """Assemble prompt sections while preserving the current user message."""

    def build(
        self,
        identity_block,
        recent_turns,
        similar_turns,
        user_input,
        emotion="",
        severity="none",
        safety_text="",
        greeting_context="",
    ):
        """Build the final model input, prioritizing current input and safety text."""
        if severity == "high":
            body = (
                f"{identity_block}\n"
                f"Safety guidance: {safety_text}\n"
                "Respond with care, acknowledge distress, encourage contacting a "
                "trusted person or local emergency/crisis service now if in immediate "
                "danger. Do not rely on memory or minimize risk.\n\n"
            )
        else:
            sections = [identity_block]
            if recent_turns:
                history = "\n".join(
                    self._format_turn(turn)
                    for turn in reversed(recent_turns)
                )
                sections.append("Recent conversation:\n" + history)
            if similar_turns:
                snippets = "\n".join(
                    self._format_turn(turn) for turn in similar_turns
                )
                sections.append(
                    "Relevant past context (use only when helpful):\n" + snippets
                )
            if emotion:
                sections.append(f"Current emotion estimate: {emotion}")
            if greeting_context:
                sections.append(greeting_context)
            body = "\n\n".join(sections) + "\n\n"

        prompt_user_input = user_input
        if len(prompt_user_input) > USER_INPUT_PROMPT_CHARS:
            prompt_user_input = (
                prompt_user_input[:USER_INPUT_PROMPT_CHARS] + "... (message truncated)"
            )

        current = (
            f"User says:\n{prompt_user_input}\n\n"
            "Respond empathetically and conversationally."
        )
        if severity != "high" and greeting_context:
            current += (
                "\nFollow the greeting guidance and examples above; "
                "produce a concise greeting response."
            )

        identity_reserve = min(len(identity_block), 300)
        reserved_chars = identity_reserve + len(current)
        if reserved_chars >= MAX_PROMPT_CHARS:
            # Even oversized inputs retain their ending, where the user's message is.
            return (
                identity_block[:identity_reserve]
                + current[-(MAX_PROMPT_CHARS - identity_reserve):]
            )

        context_budget = MAX_PROMPT_CHARS - reserved_chars
        # Context is ordered oldest to newest, so this keeps the most relevant tail.
        context = body[len(identity_block):]
        return identity_block[:identity_reserve] + context[-context_budget:] + current

    @staticmethod
    def _format_turn(turn):
        """Format a prior user/bot pair, supporting legacy response field names."""
        response = turn.get("chatbot_output", turn.get("model_response", ""))
        return f"User: {turn.get('user_input', '')}\nLamira: {response}"
