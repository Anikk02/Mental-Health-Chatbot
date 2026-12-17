import pytest

from app.core.exceptions import ModelNotReadyError
from app.services.chat_service import ChatService


class FakeModelManager:
    """Return a canned reply and record the exact text passed for generation."""

    def __init__(self, reply="This is a model reply.", error=None):
        self.reply = reply
        self.error = error
        self.last_prompt = None

    async def generate(self, prompt, max_tokens=512, **kwargs):
        self.last_prompt = prompt
        if self.error:
            raise self.error
        return self.reply


class FakeClassifier:
    """Return stable analytics without loading the production classifier."""

    def __init__(self, features=None, error=None):
        self.features = features or {
            "emotion_labels": "sadness(0.8)",
            "user_sentiment": -0.8,
            "trigger_word": "sad",
            "trigger_words": ["sad"],
            "risky_term_count": 0,
            "risk_intensity_score": 0.0,
            "safety_flag": 0,
            "escalation_action": "none",
            "assessment_raw": {},
        }
        self.error = error

    async def extract_features(self, text):
        if self.error:
            raise self.error
        return self.features


def make_service(model=None, classifier=None):
    """Build a ChatService with replaceable model and classifier adapters."""
    return ChatService(
        model=model or FakeModelManager(),
        classifier=classifier or FakeClassifier(),
    )


@pytest.mark.parametrize(
    "user_input",
    ["Hello", "I am feeling depressed", "I am feeling depressed since last one year"],
)
async def test_model_receives_only_raw_user_input(user_input):
    model = FakeModelManager()
    service = make_service(model)

    await service.process(None, "session-1", user_input)

    assert model.last_prompt == user_input


async def test_model_output_is_returned_without_echo_guard():
    generated = "You are a kind and understanding companion who listens patiently."
    model = FakeModelManager(reply=generated)
    service = make_service(model)

    reply, _, _ = await service.process(
        None, "session-1", "I am feeling depressed"
    )

    assert reply == generated


async def test_non_crisis_turn_keeps_classifier_analytics_without_embedding():
    service = make_service()

    _, crisis, row = await service.process(None, "session-1", "I feel sad today")

    assert crisis is False
    assert row["emotion_labels"] == "sadness(0.8)"
    assert row["user_sentiment"] == -0.8
    assert "embedding" not in row


async def test_classifier_failure_does_not_block_chat_generation():
    model = FakeModelManager()
    service = make_service(model, FakeClassifier(error=RuntimeError("classifier down")))

    reply, crisis, row = await service.process(None, "session-1", "A regular message")

    assert reply == model.reply
    assert crisis is False
    assert row["emotion_labels"] == "unknown"


async def test_crisis_turn_is_also_sent_to_model_as_raw_text():
    user_input = "i want to end my life"
    model = FakeModelManager(reply="I hear how difficult this feels.")
    service = make_service(model)

    reply, crisis, row = await service.process(None, "session-1", user_input)

    assert model.last_prompt == user_input
    assert crisis is True
    assert row["intent_type"] == "crisis"
    assert reply == model.reply


async def test_crisis_turn_uses_safety_fallback_if_model_fails():
    model = FakeModelManager(error=RuntimeError("generation failed"))
    service = make_service(model)

    reply, crisis, _ = await service.process(
        None, "session-1", "i want to end my life"
    )

    assert crisis is True
    assert "immediate danger" in reply


async def test_non_crisis_model_failure_becomes_model_not_ready_error():
    service = make_service(FakeModelManager(error=RuntimeError("generation failed")))

    with pytest.raises(ModelNotReadyError):
        await service.process(None, "session-1", "I had a decent day today.")
