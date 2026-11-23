# Design Review — Lamira Classifier/RAG/UI Upgrade

Reviewed: `design.md` against `requirements.md` and
`implementation_plan_for_lamira.md`, with claims checked against the actual
reference-implementation source at `c:/AMD/Lamira/backend/app` and
`c:/AMD/Lamira/frontend/src` (the uncommitted draft the design treats as its
primary source of truth) and the target worktree at
`c:/AMD/Lamira/.worktrees/rag-classifier-ui-upgrade`.

This is a third-round review. The document already shows two prior rounds
of findings (1–11, then 12–16) addressed. All claims below were
independently re-verified against the live files, not against the design's
own narrative, per the earlier rounds' own stated method.

---

## Findings

All five findings from this round were fixed directly in `design.md`
(see its "Third revision — responses to the latest design review round"
section, items 17–21) during this review pass. Each is listed below with
its resolution.

### 1. [HIGH, RESOLVED] The medium-severity retrieval fix never updated the gate that actually controls retrieval

**Where:** "Crisis regex design" / "Invariant ownership"; `rag/engine.py` `augment_prompt`.

**Problem:** The design kept `is_crisis = severity != "none"` as a local for
the identity-question short-circuit, but the reference code's retrieval gate
(`if user_id and not is_crisis`) and greeting gate (`if is_greeting and not
is_crisis`) used that same boolean — which is still `True` for `"medium"` —
so both blocks kept being skipped for medium-severity turns, defeating the
fix and failing the design's own verification-plan item 3.

**Resolution:** "Crisis regex design" now gives a literal diff against
`rag/engine.py` changing both gates to `severity != "high"`, with an
explicit note that leaving either as `not is_crisis` reproduces the bug.

### 2. [HIGH, RESOLVED] The medium-severity caution prefix broke the previously-fixed truncation-budget invariant

**Where:** "Crisis regex design" (caution-line prefix) vs. "Prompt layout and truncation budget" (`identity_reserve` fix).

**Problem:** The truncation fix depends on `body` starting with exactly
`identity_block` (`context = body[len(identity_block):]`). Prepending a
caution line "ahead of the identity block," as previously specified, breaks
that assumption and reintroduces the negative/incorrect-budget bug class
the prior two rounds already fixed.

**Resolution:** The caution text is now folded into `identity_block` itself
(`identity_block = identity_block + "\nNote: ..."`) before any budget math
runs, so the existing slicing invariant holds unmodified. "Prompt layout and
truncation budget" now cross-references this explicitly, and
verification-plan item 2a gained a `severity="medium"` case.

### 3. [MEDIUM, RESOLVED] Medium-severity caution text: contradictory claim about hardcoded vs. JSON-sourced wording

**Where:** "Crisis regex design" fix description.

**Problem:** The design quoted a literal caution sentence while claiming it
was "sourced from `safety_guidelines.json`'s existing `crisis_acknowledgment`
tone." The real `crisis_acknowledgment` field ("Lamira is an emotional
support companion, not a crisis service...") contains none of that wording.

**Resolution:** The design now states plainly that the caution sentence is a
deliberately hardcoded string, not derived from any JSON field, and explains
why (`crisis_acknowledgment`'s actual content has nothing to source from).

### 4. [MEDIUM, RESOLVED] Classifier/embedder warmup fix didn't extend 503/readiness gating to the `/api/chat` request path

**Where:** "Async/event-loop handling" (`classifier_ready`/`embedder_ready` fix).

**Problem:** The fix added readiness flags consumed only by `/health`.
Neither `api/routes/chat.py` nor `ChatService.process` checked
`app.state.classifier_ready`/`embedder_ready`; only `ModelManager.generate()`
raised `ModelNotReadyError`, gated on the T5 model alone. A request arriving
during classifier/embedder warmup would lazy-load inline with no lock
(unlike `ModelManager`'s `self._lock`), risking a duplicate concurrent load
and never returning the `503` Area 1 AC5 requires.

**Resolution:** "Async/event-loop handling" now requires (a) an
`asyncio.Lock`-guarded load-once pattern for `classifier_core`/`Embedder`,
matching `ModelManager`, and (b) a check in `ChatService.process` that
raises `ModelNotReadyError` (→ `503`) when a turn needs the classifier/
embedder and the corresponding readiness flag is still `False`.
Verification-plan item 5 gained a case covering this.

### 5. [MEDIUM, RESOLVED] `model_manager._generate_sync` silently drops `temperature`/`do_sample`, unacknowledged anywhere in the design

**Where:** Reference-implementation audit table (ML/Main rows marked "Matches plan"/"Port as-is") and "Technology stack."

**Problem:** The current flat `main.py` generates with `temperature=0.8,
do_sample=True`; the reference `_generate_sync` (audited as "Port as-is")
drops both, switching to pure deterministic beam search — an unflagged
behavior change nowhere mentioned in the design, despite Area 4 of
`requirements.md` framing response-quality work as not a
generation-parameter-tuning question.

**Resolution:** Added a second documented-deviation note in "Technology
stack" (parallel to the `aiosmtplib`/`smtplib` one) identifying this as a
regression (not a sanctioned decision) and specifying that
`temperature=0.8, do_sample=True` must be restored to keep the port
behavior-neutral. The ML audit-table row and its "Action" column were
updated to name this as one of three real gaps, not two.

---

## Verified Assumptions

The following design claims were checked directly against the referenced source files and confirmed accurate:

- The reference-implementation draft exists exactly as described: `git status` in the main checkout shows the layered `config/`, `db/`, `ml/`, `rag/` (new files), `services/`, `api/`, `core/`, `models/` packages as untracked, and the old flat files (`utils.py`, `helpers.py`, `worker.py`, `db.py`, `config.py`, `models.py`, `mailer.py`, old `rag/` subpackages) as deleted — none of it is present in the target worktree.
- `pydantic==1.10.12` with `class Settings(BaseSettings)` / inner `class Config`, no `pydantic-settings` — confirmed in `requirements.txt` and `config/settings.py`.
- `ChatService.process` (pre-fix) passes a plain bool (`crisis_result.detected`) into `RAGEngine.augment_prompt(..., is_crisis: bool)`, and `ContextBuilder.build` branches only on that bool — confirmed in `services/chat_service.py` and `rag/context_builder.py`.
- The session-cookie-vs-login-state precedence bug is exactly as described: `api/routes/chat.py` has `session_id = request.cookies.get("lamira_session") or (str(user["_id"]) if user else str(uuid4()))` — confirmed.
- `main.py`'s `warmup()` only calls `chat_service.model.load()`; `classifier_core.load_classifier()` and `Embedder`'s model both lazy-load on first use; `/health`'s `_build_health_response` only reads `model_ready`/`database_ready` — confirmed in `main.py`, `ml/classifier_core.py`, `ml/embedder.py`, `api/routes/health.py`.
- `ml/text_signals.py` has no bare `"slit"`/`"bleed"` keywords, uses `(?<!\w)...(?!\w)` word-boundary phrase matching checked longest-first, strips only explicit first-person denials, and derives severity/category/matched_terms/escalation from one coupled `suicide_high`/`suicide_medium`/`harm_high`/`harm_medium` sequence — confirmed. The compound-phrase gap (`"i can't stop bleeding and i did it on purpose"` matching no listed phrase) is real — confirmed by reading every phrase in all four tuples.
- `/api/history` has no `response_model` and `ChatRepository.get_history` has no projection, so `embedding`/`assessment_raw`/`safety_flag`/`analysis_metrics` all ship to the client; `models/schemas/analytics.HistoryItem` already defines the intended clean shape — confirmed.
- `api/routes/auth.py` has no `2fa/disable` route; `frontend/src/pages/AccountSettings.jsx`'s `disable2FAHandler` calls `disable2FA(user.username)` → `POST /api/auth/2fa/disable`; `TwoFAToggleRequest` exists in `models/schemas/auth.py` unused; `UserRepository` has `set_two_factor_secret` but no `clear_two_factor_secret` — all confirmed.
- All 4 named frontend bugs and their described fixes are present in the reference `frontend/src/api/apiClient.js` and `frontend/src/hooks/useAuth.js`, and confirmed **not yet** ported into the worktree's copies.
- The worktree's current `ChatWindow.jsx` confirms every claim used to justify the "bot-message rendering" fix (HTML-string `formatMessage`, `dangerouslySetInnerHTML`, `m.text`-keyed list key, history-load effect pushing `{from:"bot", text: d.model_response}` with no `lines`/`crisis` fields).
- `MoodTracker.jsx` computes but never renders `trigger_counts`/`escalation_counts`; `ResponseAnalysis.jsx` renders only `short_responses?.length`, never the list — confirmed, and the backend already returns the data needed.
- `config/constants.py` had `MAX_PROMPT_CHARS = 3500`, `RECENT_TURN_LIMIT = 10`, `SIMILAR_TURN_LIMIT = 5` — confirmed matches the design's narrative of current (pre-fix) values.
- `rag/data/knowledge/safety_guidelines.json` and `rag/data/knowledge/greeting_examples.json` both exist, are well-formed, and are read by `RAGEngine`/`GreetingManager` at construction — confirmed.
- `AuthService._complete_2fa_login` returns `{"ok": True, "mode": "login", "token": ..., **pair}` where `pair` has `access_token`/`refresh_token`/`token_type` — confirmed compatible with `useAuth().verify2FA`'s destructure.
- `core/security.py`'s Fernet key derivation falls back to `JWT_SECRET_KEY` when `DATA_ENCRYPTION_KEY` is unset, `hash_token` is SHA-256, and `AuthService._hash_password` explicitly rejects passwords over 72 UTF-8 bytes before calling bcrypt — confirmed.
- `services/mail_service.py` uses blocking `smtplib` inside `asyncio.to_thread` rather than `aiosmtplib` — confirmed, documented-deviation framing accurate.
- The old flat `main.py`'s `model.generate(...)` call includes `temperature=0.8, do_sample=True`, which the ported `ml/model_manager.py._generate_sync` omits — confirmed via `git show HEAD:backend/app/main.py`.

## Unverified / Wrong Assumptions (as of the prior revision; now fixed)

- "The first real chat request after this fix pays zero unexpected
  first-request latency from a cold classifier/embedder load" — was not
  true in general before Finding 4's fix; now addressed by the
  lock + request-path-gating requirement.
- "Sourced from `safety_guidelines.json`'s existing `crisis_acknowledgment`
  tone rather than a new hardcoded string" — was false; now corrected to
  state the sentence is deliberately hardcoded (Finding 3).
- The audit table's claim that `ml/model_manager.py`/`main.py` "matches
  plan"/"port as-is" — was incomplete (silently dropped generation
  parameters); now flagged as a documented deviation requiring restoration
  (Finding 5).
- The claim that `ContextBuilder.build`'s severity branch and the
  `identity_reserve` truncation fix were both independently "addressed" —
  was incomplete; the two interact and weren't reconciled until this round
  (Findings 1–2).

---

## Verdict

All findings from this round were fixed in `design.md` during this review
pass. 0 HIGH and 0 MEDIUM findings remain open → **APPROVED**.
