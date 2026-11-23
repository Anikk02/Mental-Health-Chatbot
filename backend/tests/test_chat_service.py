import pytest

from app.core.exceptions import ModelNotReadyError
from app.services.chat_service import ChatService


class FakeModelManager:
    """Return a canned reply instantly and record the prompt it was given."""

    def __init__(self, reply="This is a supportive reply."):
        self.reply = reply
        self.last_prompt = None

    async def generate(self, prompt, max_tokens=512, **kwargs):
        self.last_prompt = prompt
        return self.reply


class FakeClassifier:
    """Count how many times extract_features is called for a chat turn."""

    def __init__(self):
        self.calls = 0

    async def extract_features(self, text):
        self.calls += 1
        return {"emotion_labels": "neutral(0.50)", "user_sentiment": 0.0}


class FakeEmbedder:
    """Return a fixed vector without loading any real embedding model."""

    async def embed(self, texts):
        return [[0.1, 0.2, 0.3] for _ in texts]


class InMemoryChatRepo:
    """Serve a canned set of recent turns without touching a real database."""

    def __init__(self, recent_turns=None):
        self._recent_turns = recent_turns or []

    async def get_recent_session_turns(self, user_id, session_id, limit=10):
        return self._recent_turns

    async def search_by_embedding(self, user_id, embedding, top_k=5):
        return []

    async def save_message(self, doc):
        return None


def make_service(recent_turns=None, classifier_ready=True):
    """Build a ChatService wired entirely to fakes for isolated unit testing."""
    classifier = FakeClassifier()
    model = FakeModelManager()
    service = ChatService(
        model=model,
        classifier=classifier,
        chat_repo=InMemoryChatRepo(recent_turns=recent_turns),
        embedder=FakeEmbedder(),
    )
    service.classifier_ready = classifier_ready
    return service, classifier, model


async def test_single_classifier_call_for_conversation_turn():
    service, classifier, _ = make_service()
    await service.process(None, "session-1", "I had a decent day today.")
    assert classifier.calls == 1


async def test_zero_classifier_calls_for_crisis_turn():
    service, classifier, _ = make_service()
    await service.process(None, "session-1", "i want to end my life")
    assert classifier.calls == 0


async def test_model_not_ready_error_when_classifier_not_ready():
    service, _, _ = make_service(classifier_ready=False)
    with pytest.raises(ModelNotReadyError):
        await service.process(None, "session-1", "I had a decent day today.")


async def test_medium_severity_retrieves_recent_turns_high_does_not():
    recent_turns = [
        {"user_input": "earlier message", "chatbot_output": "earlier reply"}
    ]

    medium_service, _, medium_model = make_service(recent_turns=recent_turns)
    await medium_service.process(None, "session-1", "i feel hopeless")
    assert "earlier message" in medium_model.last_prompt

    high_service, _, high_model = make_service(recent_turns=recent_turns)
    await high_service.process(None, "session-1", "i want to end my life")
    assert "earlier message" not in high_model.last_prompt
