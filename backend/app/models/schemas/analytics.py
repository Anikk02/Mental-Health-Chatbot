from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class HistoryItem(BaseModel):
    """Serialized chat-history row returned by the history API."""

    id: str
    user_id: Optional[str]
    user_input: str
    chatbot_output: Optional[str] = None
    model_response: Optional[str] = None
    emotion_labels: Optional[str] = None
    user_sentiment: Optional[float] = None
    response_empathy_score: Optional[float] = None
    risky_term_count: Optional[int] = None
    risk_intensity_score: Optional[float] = None
    safety_flag: Optional[int] = None
    analysis_metrics: Optional[Dict[str, Any]] = None
    crisis_flag: bool
    created_at: datetime


class MoodStats(BaseModel):
    """Aggregated mood, risk, trigger, and escalation metrics."""

    count: int
    avg_sentiment: float
    avg_empathy: float
    emotion_counts: Dict[str, int]
    risk_count: int
    avg_risk_intensity: float = 0.0
    trigger_counts: Dict[str, int] = Field(default_factory=dict)
    escalation_counts: Dict[str, int] = Field(default_factory=dict)
    avg_input_length: float = 0.0


class ResponseAnalysis(BaseModel):
    """Response-quality aggregates and any replies below the length threshold."""

    count: int
    avg_word_overlap: float
    avg_length_ratio: float
    short_responses: List[Dict[str, Any]]
