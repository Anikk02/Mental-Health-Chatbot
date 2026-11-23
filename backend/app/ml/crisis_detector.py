from dataclasses import dataclass, field

from .text_signals import analyze_text


@dataclass
class CrisisResult:
    """Safety analysis fields shared by the chat service and persistence layer."""

    detected: bool
    severity: str
    matched_terms: list[str]
    category: str = "none"
    risk_score: float = 0.0
    trigger_words: list[str] = field(default_factory=list)
    escalation: str = "none"


class CrisisDetector:
    """Compatibility wrapper around the shared deterministic safety analyzer."""

    def detect(self, text: str) -> CrisisResult:
        """Analyze one user message and return its safety classification."""
        result = analyze_text(text)
        return CrisisResult(
            detected=result.severity != "none",
            severity=result.severity,
            matched_terms=result.matched_terms,
            category=result.category,
            risk_score=result.risk_score,
            trigger_words=result.trigger_words,
            escalation=result.escalation,
        )
