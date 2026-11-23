"""Coordinate safety analysis, RAG context, generation, and chat persistence."""
import asyncio
import re
from datetime import datetime

from ..core.exceptions import ModelNotReadyError
from ..db.repositories import ChatRepository
from ..ml.classifier import SentimentClassifier
from ..ml.crisis_detector import CrisisDetector
from ..ml.embedder import Embedder
from ..ml.model_manager import ModelManager
from ..rag.engine import RAGEngine


def analyze_response_metrics(bot_response: str, user_input: str) -> dict:
    """Compute simple overlap and length signals for response analytics."""
    def tokenize(text):
        """Normalize punctuation away for simple word-level metrics."""
        return re.findall(r"\w+", (text or "").lower())

    bot_words = tokenize(bot_response)
    user_words = tokenize(user_input)
    if not user_words:
        return {
            "word_overlap": 0.0,
            "length_ratio": 0.0,
            "phrase_match": 0.0,
            "short_response_flag": int(len(bot_words) < 3),
        }

    bot_set = set(bot_words)
    user_set = set(user_words)
    return {
        "word_overlap": round(len(bot_set & user_set) / max(1, len(user_set)), 4),
        "length_ratio": round(len(bot_words) / max(1, len(user_words)), 4),
        "phrase_match": round(
            sum(1 for word in user_words if word in bot_set) / max(1, len(user_words)),
            4,
        ),
        "short_response_flag": int(len(bot_words) < 3),
    }


class ChatService:
    """Run a chat turn and return the generated response plus its DB record."""

    def __init__(
        self,
        model=None,
        classifier=None,
        chat_repo=None,
        embedder=None,
        rag=None,
    ):
        """Accept replaceable services to keep orchestration dependencies clear."""
        self.model = model or ModelManager()
        self.classifier = classifier or SentimentClassifier()
        self.repo = chat_repo or ChatRepository()
        self.embedder = embedder or Embedder()
        self.rag = rag or RAGEngine(self.repo, self.embedder)
        self.crisis = CrisisDetector()
        self.classifier_ready = False
        self.embedder_ready = False

    async def process(self, user, session_id: str, user_input: str):
        """Analyze an input, generate a reply, and prepare a persisted chat row."""
        crisis_result = self.crisis.detect(user_input)
        crisis = crisis_result.detected
        identity_question = self.rag.identity.is_identity_question(user_input)
        greeting = self.rag.greetings.is_greeting(user_input)

        if crisis:
            features = self._crisis_features(crisis_result)
        elif identity_question or greeting:
            # Identity and greetings use RAG instructions instead of emotion scoring.
            features = {}
        else:
            if not self.classifier_ready:
                raise ModelNotReadyError("Classifier is still loading")
            try:
                features = await self.classifier.extract_features(user_input)
            except Exception:
                # Classification enriches a turn but should not block supportive chat.
                features = {}

        sentiment = {
            "emotion_labels": features.get("emotion_labels", "unknown"),
            "user_sentiment": features.get("user_sentiment", 0),
        }
        analysis = {
            "emotion": sentiment["emotion_labels"],
            "risk_intensity": features.get("risk_intensity_score", 0),
        }
        user_id = user.get("_id") if user else f"guest:{session_id}"
        prompt = await self.rag.augment_prompt(
            user_id,
            session_id,
            user_input,
            analysis,
            crisis_result.severity,
        )

        try:
            reply = await self.model.generate(prompt)
        except Exception as exc:
            if crisis:
                reply = self.rag.crisis_fallback()
            else:
                raise ModelNotReadyError(
                    "Chat model could not generate a response"
                ) from exc

        metrics = await asyncio.to_thread(
            analyze_response_metrics,
            reply,
            user_input,
        )
        assessment = features.get("assessment_raw", {})
        if crisis:
            intent_type = "crisis"
        elif greeting:
            intent_type = "greeting"
        elif identity_question:
            intent_type = "identity"
        else:
            intent_type = "conversation"
        row = {
            "user_id": user_id,
            "session_id": session_id,
            "user_input": user_input,
            "embedding": None,
            "emotion_labels": sentiment["emotion_labels"],
            "user_sentiment": float(sentiment["user_sentiment"]),
            "trigger_word": features.get("trigger_word", "none"),
            "trigger_words": features.get(
                "trigger_words", assessment.get("trigger_words", [])
            ),
            "response_empathy_score": 0.0,
            "risky_term_count": int(features.get("risky_term_count", 0)),
            "risk_intensity_score": float(features.get("risk_intensity_score", 0)),
            "input_length": len(user_input.split()),
            "output_length": len(reply.split()),
            "safety_flag": int(bool(features.get("safety_flag", crisis))),
            "assessment_raw": assessment,
            "chatbot_output": reply,
            "model_response": reply,
            "crisis_flag": crisis,
            "intent_type": intent_type,
            "analysis_metrics": metrics,
            "created_at": datetime.utcnow(),
        }
        return reply, crisis, row

    @staticmethod
    def _crisis_features(crisis_result):
        """Map detector output to the legacy-compatible persisted feature fields."""
        assessment = {
            "matched_terms": crisis_result.matched_terms,
            "trigger_words": crisis_result.trigger_words,
            "severity": crisis_result.severity,
            "category": crisis_result.category,
            "risk_score": crisis_result.risk_score,
            "escalation": crisis_result.escalation,
        }
        return {
            "emotion_labels": "unknown",
            "user_sentiment": -0.6 if crisis_result.severity == "medium" else -1.0,
            "trigger_word": (
                crisis_result.trigger_words[0]
                if crisis_result.trigger_words
                else "none"
            ),
            "trigger_words": crisis_result.trigger_words,
            "risky_term_count": len(crisis_result.matched_terms),
            "risk_intensity_score": crisis_result.risk_score / 100.0,
            "safety_flag": 1,
            "escalation_action": crisis_result.escalation,
            "assessment_raw": assessment,
        }
