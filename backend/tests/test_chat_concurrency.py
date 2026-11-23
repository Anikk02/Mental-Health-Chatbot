import asyncio
import time

from app.services.chat_service import ChatService


class SleepyModelManager:
    """Simulate a ~1 second blocking generation call offloaded to a thread."""

    async def generate(self, prompt, max_tokens=512, **kwargs):
        await asyncio.to_thread(time.sleep, 1)
        return "reply"


class FastClassifier:
    """Return features instantly without loading any real classifier model."""

    async def extract_features(self, text):
        return {"emotion_labels": "neutral(0.50)", "user_sentiment": 0.0}


class FakeEmbedder:
    """Return a fixed vector without loading any real embedding model."""

    async def embed(self, texts):
        return [[0.1, 0.2, 0.3] for _ in texts]


class EmptyChatRepo:
    """Serve no conversation history, without touching a real database."""

    async def get_recent_session_turns(self, user_id, session_id, limit=10):
        return []

    async def search_by_embedding(self, user_id, embedding, top_k=5):
        return []

    async def save_message(self, doc):
        return None


def make_service():
    """Build a ChatService wired entirely to fakes for concurrency testing."""
    service = ChatService(
        model=SleepyModelManager(),
        classifier=FastClassifier(),
        chat_repo=EmptyChatRepo(),
        embedder=FakeEmbedder(),
    )
    service.classifier_ready = True
    return service


async def test_concurrent_chat_turns_overlap_instead_of_serializing():
    service = make_service()
    start = time.monotonic()
    await asyncio.gather(
        service.process(None, "session-1", "I had a great day at work today"),
        service.process(None, "session-2", "My weekend was pretty relaxing"),
        service.process(None, "session-3", "I am working through my thoughts"),
    )
    elapsed = time.monotonic() - start
    # Three ~1s turns running concurrently should finish near 1s, not ~3s.
    assert elapsed < 2.0
