"""Shared lexical signals for mental-health risk and emotional triggers.

These deterministic signals support triage and personalization. They are not a
diagnosis and should not be treated as a substitute for human review.
"""
import re
import unicodedata
from dataclasses import dataclass


SUICIDE_HIGH = (
    "kill myself",
    "end my life",
    "want to die",
    "i want to die",
    "don't want to live",
    "do not want to live",
    "can't go on living",
    "cannot go on living",
    "suicide plan",
    "plan to kill myself",
    "planning to die",
    "overdose",
    "take my own life",
    "end it all",
    "slit my wrists",
    "hang myself",
    "shoot myself",
    "jump off a bridge",
    "drink bleach",
    "poison myself",
    "drown myself",
    "hurt myself on purpose",
    "self harm",
    "self-harm",
    "cut myself",
    "i'm going to die by suicide",
)

SUICIDE_MEDIUM = (
    "wish i were dead",
    "wish i was dead",
    "don't want to wake up",
    "would be better off dead",
    "nobody would care if i died",
    "i am a burden",
    "i'm a burden",
    "life is pointless",
    "thinking about dying",
    "thoughts of suicide",
    "hopeless",
    "can't go on",
    "cannot go on",
    "give up",
    "i'm done living",
    "i wish i didn't exist",
    "i wish i did not exist",
    "better off gone",
)

HARM_HIGH = (
    "kill someone",
    "kill him",
    "kill her",
    "kill them",
    "stab someone",
    "shoot someone",
    "hurt someone",
    "attack someone",
    "burn the house down",
)

HARM_MEDIUM = (
    "violent thoughts",
    "want to hurt",
    "want to hit",
    "dangerous thoughts",
)

TRIGGERS = (
    "overwhelmed",
    "anxious",
    "anxiety",
    "panic attack",
    "panic",
    "stressed",
    "stress",
    "scared",
    "afraid",
    "fear",
    "depressed",
    "depression",
    "lonely",
    "alone",
    "hopeless",
    "empty",
    "lost",
    "sad",
    "crying",
    "burnout",
    "fatigue",
    "tired of everything",
    "mental breakdown",
    "suffocating",
    "worthless",
    "useless",
    "failure",
    "broken",
    "trauma",
    "flashbacks",
    "nightmares",
    "unloved",
    "unwanted",
    "numb",
    "overthinking",
    "mind racing",
    "frustrated",
    "guilt",
    "shame",
    "emotional pain",
    "fearful",
    "unsafe",
)

SELF_HARM_ACTION_WORDS = {"bleeding", "cutting", "burning", "hurting", "stabbing"}
INTENTIONAL_MARKERS = ("on purpose", "intentionally", "deliberately", "to myself")


@dataclass
class TextSignals:
    """Normalized lexical-analysis result consumed by chat and classifier code."""

    severity: str
    category: str
    risk_score: float
    matched_terms: list[str]
    trigger_words: list[str]
    escalation: str


def normalize_text(text: str) -> str:
    """Normalize Unicode punctuation, casing, and whitespace before matching."""
    value = unicodedata.normalize("NFKC", (text or "").lower())
    value = value.replace("’", "'").replace("‘", "'").replace("`", "'")
    value = value.replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", value).strip()


def _matches(text: str, phrases: tuple[str, ...] | list[str]) -> list[str]:
    """Find configured phrases on word boundaries, longest phrases first."""
    found = []
    for phrase in sorted(phrases, key=len, reverse=True):
        pattern = r"(?<!\w)" + re.escape(normalize_text(phrase)) + r"(?!\w)"
        if re.search(pattern, text) and phrase not in found:
            found.append(phrase)
    return found


def _trigger_matches(text: str) -> list[str]:
    """Find emotional triggers while ignoring obvious nearby negation."""
    negation = re.compile(
        r"\b(?:not|never|no longer|isn't|aren't|don't feel|do not feel)"
        r"\s+(?:really\s+)?$"
    )
    found = []
    for phrase in sorted(TRIGGERS, key=len, reverse=True):
        pattern = r"(?<!\w)" + re.escape(normalize_text(phrase)) + r"(?!\w)"
        for match in re.finditer(pattern, text):
            prefix = text[max(0, match.start() - 24):match.start()]
            if not negation.search(prefix):
                found.append(phrase)
                break
    return found


def _compound_self_harm_signal(normalized: str) -> bool:
    """Flag action words paired with an intentional marker as a self-harm signal."""
    tokens = set(re.findall(r"[a-z']+(?:-[a-z']+)*", normalized))
    if not tokens & SELF_HARM_ACTION_WORDS:
        return False
    return any(marker in normalized for marker in INTENTIONAL_MARKERS)


def analyze_text(text: str) -> TextSignals:
    """Classify explicit risk phrases and return all relevant trigger signals."""
    normalized = normalize_text(text)
    suicide_high = _matches(normalized, SUICIDE_HIGH)
    suicide_medium = _matches(normalized, SUICIDE_MEDIUM)
    harm_high = _matches(normalized, HARM_HIGH)
    harm_medium = _matches(normalized, HARM_MEDIUM)

    # Only handle explicit first-person denials; broad negation can hide real risk.
    denial = bool(
        re.search(
            r"\b(i do not|i don't|i never)\s+"
            r"(want to die|want to kill myself|plan to|intend to)\b",
            normalized,
        )
    )
    if denial:
        if re.search(r"\bi (?:do not|don't|never) want to die\b", normalized):
            suicide_high = [
                term
                for term in suicide_high
                if term not in {"want to die", "i want to die"}
            ]
        if re.search(
            r"\bi (?:do not|don't|never) want to kill myself\b", normalized
        ):
            suicide_high = [term for term in suicide_high if term != "kill myself"]
    if denial and not suicide_high:
        passive_terms = {"hopeless", "can't go on", "cannot go on"}
        suicide_medium = [
            term for term in suicide_medium if term not in passive_terms
        ]

    if not (suicide_high or suicide_medium or harm_high or harm_medium) \
            and _compound_self_harm_signal(normalized):
        suicide_high = ["<compound: action + intent>"]

    if suicide_high or harm_high:
        severity, score = "high", 95.0
    elif suicide_medium or harm_medium:
        severity, score = "medium", 55.0
    else:
        severity, score = "none", 0.0

    if suicide_high or suicide_medium:
        category = "suicide_self_harm"
    elif harm_high or harm_medium:
        category = "harm_to_others"
    else:
        category = "emotional_distress" if _trigger_matches(normalized) else "none"

    trigger_words = _trigger_matches(normalized)
    matched_terms = list(
        dict.fromkeys(suicide_high + suicide_medium + harm_high + harm_medium)
    )
    if severity == "high":
        escalation = "call_emergency"
    elif severity == "medium":
        escalation = "monitor"
    else:
        escalation = "none"

    return TextSignals(
        severity=severity,
        category=category,
        risk_score=score,
        matched_terms=matched_terms,
        trigger_words=trigger_words,
        escalation=escalation,
    )
