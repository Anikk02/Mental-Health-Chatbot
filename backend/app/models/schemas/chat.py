from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """Chat input payload; authoritative safety signals are computed server-side."""

    user_id: Optional[str] = None
    userId: Optional[str] = None
    user_input: str = Field(..., min_length=1, max_length=4000)
    emotion_labels: Optional[str] = None
    user_sentiment: Optional[float] = None
    trigger_word: Optional[str] = None
    response_empathy_score: Optional[float] = None
    risky_term_count: Optional[int] = None
    risk_intensity_score: Optional[float] = None
    input_length: Optional[int] = None
    output_length: Optional[int] = None
    safety_flag: Optional[int] = None
    metadata: Optional[Dict[str, Any]] = None


class ChatResponse(BaseModel):
    """Public chat response returned to the client."""

    bot_response: str
    crisis: bool = False
    saved_id: Optional[str] = None
