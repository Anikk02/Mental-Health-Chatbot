import asyncio
import time

from app.services.chat_service import ChatService


class SleepyModelManager:
    """Simulate a ~1 second blocking generation call offloaded to a thread."""

    async def generate(self, prompt, max_tokens=512, **kwargs):
        await asyncio.to_thread(time.sleep, 1)
        return "reply"


class FastClassifier:
    async def extract_features(self, text):
        return {
            "emotion_labels": "unknown",
            "user_sentiment": 0.0,
            "trigger_word": "none",
            "trigger_words": [],
            "risk_intensity_score": 0.0,
            "safety_flag": 0,
            "assessment_raw": {},
        }


def make_service():
    """Build a ChatService wired entirely to fakes for concurrency testing."""
    return ChatService(model=SleepyModelManager(), classifier=FastClassifier())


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
