import asyncio


class SentimentClassifier:
    """Run classifier-core work outside the event loop."""

    async def predict(self, text):
        """Predict sentiment and emotion for one input message."""
        return await asyncio.to_thread(self._predict, text)

    async def extract_features(self, text):
        """Extract sentiment, triggers, and risk fields for a chat turn."""
        return await asyncio.to_thread(self._extract, text)

    def _predict(self, text):
        """Import the heavyweight core lazily and classify one input."""
        from .classifier_core import predict_sentiment_and_emotion

        return predict_sentiment_and_emotion(text)

    def _extract(self, text):
        """Import feature extraction lazily and analyze one input."""
        from .classifier_core import extract_features

        return extract_features(text)
