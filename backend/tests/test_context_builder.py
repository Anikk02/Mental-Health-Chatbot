from app.rag.context_builder import ContextBuilder, USER_INPUT_PROMPT_CHARS

IDENTITY_BLOCK = "You are Lamira, an empathetic companion. " * 5
CAUTION_SENTENCE = (
    "\nNote: the user may be in emotional distress. Be warm, "
    "validating, and gently check in on their safety without "
    "assuming an immediate crisis.\n"
)


def test_truncation_budget_preserves_identity_and_user_message():
    """A 4000-char user_input must not drop the identity block or the tail."""
    user_input = "x" * 4000
    builder = ContextBuilder()
    prompt = builder.build(IDENTITY_BLOCK, [], [], user_input)

    capped_user_input = user_input[:USER_INPUT_PROMPT_CHARS] + "... (message truncated)"
    assert capped_user_input in prompt
    assert prompt.endswith("Respond empathetically and conversationally.")
    assert IDENTITY_BLOCK[:300] in prompt
    assert prompt[:1] != ""


def test_medium_severity_caution_survives_truncation():
    """The medium-severity caution line, folded into identity_block, survives the cap."""
    identity_with_caution = IDENTITY_BLOCK + CAUTION_SENTENCE
    user_input = "x" * 4000
    builder = ContextBuilder()
    prompt = builder.build(
        identity_with_caution, [], [], user_input, severity="medium"
    )

    assert "Note: the user may be in emotional distress" in prompt[:300]
