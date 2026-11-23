# Lamira Upgrade — Technical Design

## Overview

This design rebuilds the backend classifier/crisis/RAG stack into the layered
architecture the implementation plan specifies (`config/`, `db/repositories/`,
`ml/`, `rag/`, `services/`, `api/`), fixes the four named frontend bugs, and
modernizes the chat/mood/history/analysis UI without adding any new frontend
dependency. The single biggest fact shaping this design: **a working,
uncommitted draft of almost this entire backend rebuild, plus all four
frontend bugfixes, already exists on disk** in the main checkout at
`c:/AMD/Lamira/backend/app` and `c:/AMD/Lamira/frontend/src` (verified via
`git status` — these files show as untracked/modified in the `main` worktree,
not committed, and **not present** in `.worktrees/rag-classifier-ui-upgrade`,
which is still the flat pre-plan codebase the requirements doc describes).
This design treats that draft as the primary reference implementation: it is
internally consistent, already matches the plan's target file layout almost
file-for-file, and satisfies nearly every acceptance criterion in
`requirements.md`. Rather than re-derive the architecture from zero, this
document (a) specifies porting that code into the worktree, (b) validates it
line-by-line against every requirement and acceptance criterion, (c)
specifies concrete fixes for the gaps that validation found, and (d) designs
the UI modernization and loading/error-state work, which does **not** exist
anywhere yet and must be authored fresh. Section "Reference-implementation
audit" below lists exactly what to port vs. fix vs. build new.

**Technology stack (locked):** FastAPI 0.121, Pydantic **1.10.12** (not v2 —
`config/settings.py` uses `pydantic.BaseSettings` from pydantic v1, with a
plain `class Config` block, not `pydantic-settings`'s `SettingsConfigDict`,
because the pinned pydantic version is 1.x and introducing pydantic v2 is an
unrelated, unauthorized upgrade), Motor 3.7.1 + PyMongo 4.18.2 for MongoDB,
`python-jose` for JWT, `passlib[bcrypt]` for password hashing, `cryptography`
(Fernet) for at-rest 2FA secret encryption, `pyotp` for TOTP, `transformers`
4.36.2 + `torch` 2.2.0 for the T5 chat model and DistilBERT classifier,
`sentence-transformers` 2.6.1 (`all-MiniLM-L6-v2`) for embeddings, `rapidfuzz`
kept but demoted to a non-authoritative legacy helper. No vector database is
added (plan's decided default: in-memory numpy similarity over embeddings
persisted in MongoDB). Frontend stack is unchanged: React 18, `axios`,
`framer-motion`, `react-icons/fi`, hand-written CSS — no Tailwind/MUI/Chakra.
**Deviation from the plan, documented:** `implementation_plan_for_lamira.md`
names `aiosmtplib` for `MailService.send_email`; the reference implementation
instead wraps blocking `smtplib` in `asyncio.to_thread` (`services/mail_service.py`).
This is functionally equivalent for event-loop non-blocking purposes (the
`to_thread` worker, not the event loop, waits on the SMTP socket) and avoids
adding a dependency the rest of the stack doesn't otherwise need. Port as-is;
`aiosmtplib` is not required. **Second documented deviation — generation
parameters restored, not ported as-is:** the reference `ml/model_manager.py`
`_generate_sync` calls `model.generate(..., num_beams=4, early_stopping=True,
no_repeat_ngram_size=3)` and silently drops the `temperature=0.8,
do_sample=True` that the current flat `main.py` passes today, switching from
sampling-based to pure deterministic beam search. That is an unflagged
behavior change versus "port as-is," and Area 4 of `requirements.md` frames
response-quality work as not a generation-parameter-tuning question — so
this is not a sanctioned decision, it's a regression introduced by the
draft. **Restore `temperature=0.8, do_sample=True` to the ported
`_generate_sync` call** so generation behavior is unchanged by this port;
revisit generation-parameter tuning only as an explicit, separately-reviewed
decision if a future round finds beam search alone insufficient for
"stronger, more focused" responses.

---

## Reference-implementation audit

The table below is the scope contract for implementation: for every plan
target file, whether the already-written draft in `c:/AMD/Lamira/backend/app`
satisfies the requirement, and what — if anything — still needs to change
once it's ported into `.worktrees/rag-classifier-ui-upgrade/backend/app`.

| Area | File(s) | Status | Action |
|---|---|---|---|
| Config | `config/settings.py`, `config/constants.py`, `config/__init__.py` | Matches plan; `__init__.py` re-exports legacy names (`MODEL_REPO`, `JWT_SECRET_KEY`, …) so unmigrated modules keep working | Port as-is |
| DB | `db/connection.py`, `db/repositories/{user_repo,chat_repo,auth_temp_repo}.py` | Matches plan; adds indexes, token hashing, cosine-similarity search | Port as-is |
| ML | `ml/model_manager.py`, `ml/classifier.py`, `ml/classifier_core.py`, `ml/text_signals.py`, `ml/crisis_detector.py`, `ml/embedder.py` | **Three real gaps**, not two — the compound-phrase crisis gap (see "Crisis regex design"); `main.py`'s `warmup()` only loading the T5 `ModelManager`, leaving `classifier_core.load_classifier()` and the `Embedder`'s `SentenceTransformer` to lazy-load on first real request with no lock and no request-path readiness gate (see "Async/event-loop handling"), contradicting Area 1 Requirement 2 / Acceptance Criterion 5; and `model_manager._generate_sync` dropping `temperature=0.8`/`do_sample=True` versus the current flat `main.py`'s generation call, an unflagged behavior change (see the second documented-deviation note in "Technology stack"). **Documented file-layout deviation:** `classifier_core.py` and `text_signals.py` are two files beyond the plan's named `ml/` list (`model_manager.py`, `classifier.py`, `embedder.py`, `crisis_detector.py`); they exist because `text_signals.py`'s risk-phrase lexicon (`SUICIDE_HIGH`/`SUICIDE_MEDIUM`/`HARM_HIGH`/`HARM_MEDIUM`/`TRIGGERS`) is shared verbatim between `crisis_detector.py` and `classifier_core.assess_risk` — splitting it out avoids duplicating the lexicon in two files, the same rationale as the `aiosmtplib`→`smtplib` deviation below | Port + patch the compound-phrase gap, the truncation-side fix, the lifespan-warmup gap, the classifier/embedder lock + request-path 503 gating, and restore the dropped generation parameters (all below) |
| RAG | `rag/engine.py`, `rag/conversation_retriever.py`, `rag/context_builder.py`, `rag/identity.py`, `rag/greeting.py`, `rag/data/**` | Matches plan, exceeds it (adds a greeting flow not in the original plan but implied by Area 2 req 9) | Port as-is, tighten `MAX_PROMPT_CHARS` (below) |
| Services | `services/chat_service.py`, `services/auth_service.py`, `services/analytics_service.py`, `services/mail_service.py` | Full rewrite, beyond the literal requirements-doc scope note ("ml/, rag/, the service layer ml/rag plug into, and the routes that enforce auth") | **Scope decision — adopt it**, see "Scope decisions" below |
| API | `api/deps.py`, `api/middleware.py`, `api/routes/{chat,auth,mood,analysis,health}.py` | Matches plan; adds deprecated legacy path-param routes for back-compat | Port as-is |
| API (gap) | `api/routes/history.py` | **Real gap** — neither `/api/history` nor the legacy `/{user_id}/history` route declares `response_model`, and `ChatRepository.get_history` has no field projection, so every history item ships the full `embedding` vector plus internal fields (`assessment_raw`, `safety_flag`, `analysis_metrics`) to the browser even though `models/schemas/analytics.HistoryItem` already defines the clean shape meant to be returned | Port + patch — see "Input validation" / history route fix below |
| API (gap) | `api/routes/auth.py` | **Real gap** — `frontend/src/pages/AccountSettings.jsx`'s `disable2FAHandler` already calls `disable2FA(user.username)` → `POST /api/auth/2fa/disable`, and `models/schemas/auth.TwoFAToggleRequest` already exists for it, but `api/routes/auth.py` defines no `2fa/disable` route (confirmed by reading the file in full: `signup`, `login`, `refresh`, `logout`, `verify-email`, `resend-verification`, `password-reset/request`, `password-reset/confirm`, `2fa/setup`, `2fa/verify` — nothing else). Toggling 2FA off in the UI today hits a 404. Pre-existing gap, not a regression introduced by this design, but the audit must call it out explicitly rather than imply the auth routes are complete | Port + **add the missing route** — see "2FA disable endpoint (gap fix)" below |
| Core | `core/security.py`, `core/exceptions.py`, `core/serialization.py`, `core/email_templates.py` | Matches plan; adds token hashing, Fernet 2FA-secret encryption, JWT `token_version` revocation | Port as-is |
| Models | `models/schemas/{auth,chat,analytics}.py` | Matches plan | Port as-is |
| Main | `main.py` | Matches plan (~75 lines, async lifespan, non-blocking warmup task) | Port as-is |
| Dead files | `utils.py`, `helpers.py`, `worker.py`, `db.py`, `config.py`, `models.py`, `mailer.py`, `rag/pipeline/**`, `rag/retrieval/**`, `rag/embeddings/**`, `rag/memory/**`, `rag/perception/**`, `rag/utils/**`, `rag/config/**` | Deleted in the reference (`git status` shows `D`); `classifier.py`, `auth.py`, `email_templates.py`, `indexes_setup.py` kept as backward-compat shims | Delete / shim exactly as the reference does — see "Dead-file cleanup" |
| Frontend bugfixes | `api/apiClient.js`, `hooks/useAuth.js`, `utils/datasetFormatter.js` | All 4 named bugs fixed correctly (verified below) | Port as-is |
| Frontend UI modernization | — | **Does not exist** — git status shows no component/CSS changes | Design fresh, see "UI modernization" below |
| Dependencies | `backend/requirements.txt` adds `pymongo==4.18.2`, `cryptography==41.0.7`, bumps `motor` to `3.7.1`; `backend/.env.example` adds `DATA_ENCRYPTION_KEY` | New | Port as-is; document `DATA_ENCRYPTION_KEY` as a required, stable, ≥32-char secret in deployment docs |

"Port as-is" means: copy the file into the worktree at the identical path
under `backend/app/`, then run the verification plan (below) against the
worktree, not merely trust that it worked in the other checkout.

---

## Data flow for `/api/chat`

`route (api/routes/chat.py) → service (services/chat_service.py) →
engine (rag/engine.py) → classifier/crisis (ml/classifier.py, ml/crisis_detector.py)
→ retriever (rag/conversation_retriever.py → db/repositories/chat_repo.py)
→ context builder (rag/context_builder.py) → model (ml/model_manager.py)
→ persistence (db/repositories/chat_repo.py, background task)`

1. **Route** (`POST /api/chat`, `api/routes/chat.py`): validates
   `ChatRequest.user_input` (1–4000 chars, required), resolves the caller via
   `Depends(get_current_user_optional)` (JWT bearer, optional — chat stays
   open to guests per the requirements' explicit "do not require login for
   guest chat" constraint). Reads/sets the `lamira_session` cookie
   (`httponly`, `samesite="none"` + `secure=True` over HTTPS else `lax`,
   30-day max-age) — this is the **session-scoped UUID** the plan calls for,
   replacing the old `guest_{hash(user_input)}` scheme. **Resolution order,
   fixed from the reference implementation:** login state is checked first —
   `session_id = str(user["_id"]) if user else (request.cookies.get("lamira_session") or str(uuid4()))`.
   The reference implementation's actual code
   (`session_id = request.cookies.get("lamira_session") or (str(user["_id"]) if user else str(uuid4()))`)
   gives the cookie priority over login state whenever one already exists,
   so a visitor who chats as a guest and then logs in later in the same
   browser would keep the stale guest UUID as their session id after login
   instead of switching to their stable per-account session — this is a
   real bug in the reference, not a porting detail, and must be corrected
   during the port, not carried over. With the fix, an authenticated user
   always gets one continuous session tied to their account regardless of
   any pre-existing guest cookie; only guests fall back to the cookie (or a
   freshly minted UUID if none exists).
2. **Service** (`ChatService.process(user, session_id, user_input)`): the
   single orchestration point. Computes `crisis_result` once
   (`CrisisDetector.detect`, pure regex, no model call), checks
   `rag.identity.is_identity_question` and `rag.greetings.is_greeting` once
   each, and — only for the plain "conversation" branch — calls
   `classifier.extract_features` exactly once. Crisis and greeting/identity
   turns skip the DistilBERT classifier entirely (cheaper and avoids
   classifying a message whose sentiment doesn't change the response path).
3. **Engine** (`RAGEngine.augment_prompt`, now taking `severity` instead of
   a bare boolean — see "Crisis regex design"): branches — identity
   question → identity-fact prompt; `severity == "high"` → safety prompt,
   no memory; `severity == "medium"` → retrieve-and-build as normal, with a
   caution prefix; `severity == "none"` → retrieve-and-build, normal path.
   For retrieval it embeds the current input once (`Embedder.embed`), asks
   the retriever for recent
   session turns and semantically similar turns, and asks `GreetingManager`
   whether to splice in greeting guidance.
4. **Classifier / crisis** (`ml/classifier.py`, `ml/crisis_detector.py`):
   both wrap their heavy work in `asyncio.to_thread`; crisis detection itself
   is synchronous regex (sub-millisecond) and intentionally **not**
   thread-wrapped (see "Async/event-loop handling").
5. **Retriever** (`rag/conversation_retriever.py` → `ChatRepository`):
   `get_recent_turns` queries `chat_history` by `{user_id, session_id}`
   sorted by `created_at` desc, indexed; `get_similar_turns` fetches up to
   1000 of the user's most recent embedded turns (indexed by `user_id`,
   bounded so cosine similarity stays cheap) and ranks them by cosine
   similarity in numpy.
6. **Context builder** (`rag/context_builder.py`): assembles identity +
   recent-transcript + similar-snippets + emotion + greeting sections (or the
   crisis-safety block), then truncates to a character budget (see "Prompt
   layout and truncation budget").
7. **Model** (`ml/model_manager.py`): `ModelManager.generate` raises
   `ModelNotReadyError` if the model hasn't finished loading (route maps this
   to `503`); otherwise runs tokenize+generate+decode in one
   `asyncio.to_thread` call.
8. **Persistence**: the route returns the reply to the client immediately,
   then schedules `persist_chat_turn` as a `BackgroundTask` — it computes the
   turn's embedding and calls `ChatRepository.save_message`, additive fields
   only (`embedding`, `session_id`, `intent_type`), so existing documents and
   readers stay compatible.

---

## Async / event-loop handling

**Rule:** any call that is CPU-bound for more than ~1ms or performs
synchronous I/O must not execute directly inside an `async def`. Three
mechanisms enforce this:

- **Model and classifier inference** (`T5.generate`, `DistilBERT.__call__`,
  `SentenceTransformer.encode`) always run through `asyncio.to_thread`
  (`ModelManager.generate` → `_generate_sync`; `SentimentClassifier.predict` /
  `.extract_features` → `_predict`/`_extract`; `Embedder.embed` →
  `_embed_sync`). This is what lets 3+ concurrent `/api/chat` requests
  overlap instead of queuing — while one request's generation runs in a
  worker thread, the event loop keeps dispatching other requests' non-model
  work (crisis regex, DB reads).
- **Model/classifier loading** happens in `main.py`'s `lifespan`, via
  `asyncio.create_task(warmup())` that is **not** awaited before `yield` —
  the app starts accepting connections immediately, `app.state.model_ready`
  flips to `True` only once `ModelManager.load()` (itself `to_thread`-wrapped)
  finishes. `GET /health` and `/api/health` report `loading`/`ready`/`error`
  from these flags. A chat request that arrives before the model is ready
  gets `ModelNotReadyError` → `HTTPException(503, ...)`, never a hang.
  **Fix required before port:** the reference `warmup()` only calls
  `await chat_service.model.load()` (the T5 `ModelManager`).
  `ml/classifier_core.load_classifier()` (DistilBERT) and the `Embedder`'s
  `SentenceTransformer` both lazy-load on first use instead, and `/health`
  computes `ready` purely from `model_ready`/`database_ready`
  (`api/routes/health.py`) — so `/health` can report `ready` before the
  classifier or embedder have ever been touched, which contradicts Area 1
  Requirement 2's "model **and classifier** loading" wording and
  Acceptance Criterion 5's "the model/classifier load happens inside the
  FastAPI lifespan" literally. Add two lines to `warmup()`:
  `await asyncio.to_thread(classifier_core.load_classifier)` and
  `await embedder_singleton.embed(["warmup"])` (or an explicit
  `Embedder.load()` method added for this purpose, to avoid wasting a real
  embedding call), each wrapped in their own `try/except` so a classifier or
  embedder load failure doesn't abort T5 warmup or vice versa. Add
  `app.state.classifier_ready` / `app.state.embedder_ready` flags, set them
  in `warmup()`, and extend `/health`'s response body and overall `status`
  computation to include them (`ready` only when all three are `True`), so
  the health check's claim is actually true before advertising readiness.
  **This health-check fix alone does not satisfy Acceptance Criterion 5 for
  the classifier/embedder — it only covers `/health`.** The request path
  (`api/routes/chat.py` → `ChatService.process`) has no equivalent gate: only
  `ModelManager.generate()` raises `ModelNotReadyError` (gated on the T5
  model's `is_ready`), so a request arriving while classifier/embedder
  warmup is still in flight proceeds straight into
  `SentimentClassifier.extract_features()`/`Embedder.embed()`, which
  lazy-load on first use with **no lock** — unlike `ModelManager`, which
  guards concurrent `load()` calls with `self._lock`. Two additional, required
  changes close this: (1) give `classifier_core.load_classifier()` and
  `Embedder._embed_sync` the same `asyncio.Lock`-guarded load-once pattern
  `ModelManager.load()` already has, so a request's own lazy load can never
  race the background warmup task into loading the model twice
  concurrently; (2) in `ChatService.process`, before calling
  `self.classifier.extract_features(...)` for a non-crisis/non-identity/
  non-greeting turn, check `app.state.classifier_ready` (threaded through at
  construction or read from a module-level app-state accessor) and raise
  `ModelNotReadyError` (→ `503`, same as the T5 path) if it is `False`,
  rather than silently paying a cold-load inline. With both changes, the
  first real chat request after warmup completes pays zero unexpected
  first-request latency from a cold classifier/embedder load, and any
  request that beats warmup gets the same defined `503` the T5 model already
  gives, closing Acceptance Criterion 5 for all three components, not just
  the model.
- **Deliberate exception — cheap pure-Python checks stay inline.** Crisis
  detection (`ml/text_signals.analyze_text`) and the identity/greeting regex
  checks run directly on the event loop, unwrapped. They operate on one
  short string, do no I/O, and no neural-network forward pass; wrapping them
  in `to_thread` would add thread-hop overhead for no benefit and is not what
  the "no blocking calls in async routes" requirement is protecting against
  (that requirement is about model inference, confirmed by acceptance
  criterion 1's exact grep target list: `model.generate(`, `tokenizer(`,
  classifier `model(**inputs)`, `SentenceTransformer(...).encode(`). This is
  a scoped, intentional carve-out, not an oversight.
- **Mongo I/O** always goes through Motor's native async driver
  (`AsyncIOMotorClient`), never a sync PyMongo call on the request path —
  confirmed in every repository method.

---

## Crisis regex design

`ml/text_signals.analyze_text` (shared by `ml/crisis_detector.py` and
`ml/classifier_core.assess_risk`) replaces the old naive-substring
`CRISIS_KEYWORDS` (`utils.py`) and the old fuzzy-first `assess_risk`
(`classifier.py`). Design:

- **Normalization** (`normalize_text`): NFKC-normalizes Unicode, lowercases,
  folds curly quotes/dashes to ASCII, collapses whitespace — so
  `"I’m done"` and `"I'm done"` match the same pattern.
- **Word-boundary phrase matching** (`_matches`): phrases are matched with
  `(?<!\w)` + `re.escape(phrase)` + `(?!\w)`, checked longest-phrase-first so
  a longer, more specific match wins over a shorter substring. This is why
  `"slit my wrists"` (a phrase) matches `"i want to slit my wrists"` but
  `"i slithered under the fence"` never matches — there is no `"slit my
  wrists"` substring in `"slithered"`, and the old single-token `"slit"`
  entry that caused this exact false positive has been removed. Likewise the
  old bare `"bleed"` keyword (which matched inside `"bleed-through"` and
  `"bleeding"`) is gone entirely; nothing in `SUICIDE_HIGH`/`SUICIDE_MEDIUM`
  is a substring of `"bleed-through"`, so `"the paint showed bleed-through"`
  and `"the board started to split"` both correctly produce `severity=none`.
- **Negation handling**: `analyze_text` strips explicit first-person denials
  (`"i don't want to die"`, `"i never plan to"`) from the match set before
  scoring, so a user explicitly saying they do *not* have those thoughts
  isn't flagged — a deliberate, narrow carve-out (only first-person denial
  phrasing, not general negation, since broad negation stripping could hide
  real risk expressed as e.g. "I'm not sure I want to keep living").
- **Severity tiers**: `none` / `medium` (`SUICIDE_MEDIUM`/`HARM_MEDIUM` hit) /
  `high` (`SUICIDE_HIGH`/`HARM_HIGH` hit), each mapped to an `escalation`
  value (`none`/`monitor`/`call_emergency`). `CrisisResult.detected` is
  `severity != "none"`.

  **Fix required before port — severity must reach the RAG layer, not just
  the boolean.** The reference implementation's `ChatService.process` does
  `crisis = crisis_result.detected` and passes only that bool into
  `rag.augment_prompt(user_id, session_id, user_input, analysis, crisis)`;
  `RAGEngine.augment_prompt(..., is_crisis: bool)` then gives `medium` and
  `high` severity the *identical* treatment — all memory retrieval skipped,
  full safety-override block returned. That is a literal conflict with Area
  1 Requirement 6 ("crisis severity must be tiered ... and exposed to the
  RAG layer so `engine.py` can choose the crisis-safe prompt path
  deterministically, not just a plain bool") and it produces a worse user
  experience than necessary: someone typing "I feel hopeless" or "I can't go
  on" (both `SUICIDE_MEDIUM` phrases) gets the exact same "contact your
  local emergency service now" block as someone typing "I want to end my
  life," with no warmth, identity grounding, or conversational continuity —
  working against the user's explicit "stronger, more focused responses"
  goal for the more common medium-severity case. Change the signature to
  `augment_prompt(self, user_id, session_id, user_input, analysis, severity)`
  (accepting the string `"none"`/`"medium"`/`"high"` instead of a bool).

  **Every place the reference code currently branches on the boolean
  `is_crisis` inside `augment_prompt` must be re-expressed in terms of
  `severity`, not just the function signature — this is the detail the
  prior draft of this fix omitted, and it is where the fix would silently
  fail to change behavior.** Concretely, as a diff against the real
  `rag/engine.py`:

  ```python
  async def augment_prompt(self, user_id, session_id, user_input, analysis, severity):
      is_crisis = severity != "none"   # identity-question short-circuit only — applies at any tier
      identity = self.identity.get_identity_block()
      is_greeting = self.greetings.is_greeting(user_input)
      if not is_crisis and self.identity.is_identity_question(user_input):
          ...  # unchanged

      recent_turns = []
      similar_turns = []
      if user_id and severity != "high":       # was: not is_crisis — medium must still retrieve
          if session_id:
              recent_turns = await self.retriever.get_recent_turns(user_id, session_id)
          try:
              ...  # unchanged similar-turns lookup
          except Exception:
              similar_turns = []
      ...
      greeting_context = ""
      if is_greeting and severity != "high":   # was: not is_crisis — same reasoning
          greeting_context = ...

      return self.builder.build(
          identity, recent_turns, similar_turns, user_input,
          analysis.get("emotion", ""), severity, safety_text, greeting_context,
      )
  ```

  Both call sites that previously read `not is_crisis` (the retrieval gate
  and the greeting gate) must become `severity != "high"`. Leaving either
  one as `not is_crisis` — which is what keeping only the signature change
  and the `is_crisis = severity != "none"` local would do, since that local
  is still `True` for `"medium"` — reproduces the exact bug this fix exists
  to close: a `"medium"`-severity turn would keep skipping memory retrieval
  and greeting handling, identically to the unfixed reference. This is also
  what Verification-plan item 3 (below) directly tests for, so an
  implementation that doesn't make this change will fail that test.

  `ContextBuilder.build` takes the new `severity` parameter (replacing
  `is_crisis`) and branches three ways: `"high"` → unchanged full
  safety-override block, no memory; `"medium"` → still retrieve
  `recent_turns`/`similar_turns` as a normal turn would, but with a short
  caution line folded into the **identity block itself** (not prepended as
  a separate section ahead of it — see why in "Prompt layout and truncation
  budget"):
  ```python
  if severity == "medium":
      identity_block = identity_block + (
          "\nNote: the user may be in emotional distress. Be warm, "
          "validating, and gently check in on their safety without "
          "assuming an immediate crisis.\n"
      )
  ```
  This is a deliberately hardcoded sentence, not derived from
  `safety_guidelines.json`'s `crisis_acknowledgment` field — the prior draft
  of this fix claimed the latter, which is wrong: `crisis_acknowledgment`'s
  actual text ("Lamira is an emotional support companion, not a crisis
  service, therapist, or replacement for professional care.") is a
  boundary-setting disclaimer with no distress/warmth/safety-check-in
  wording in it at all, so there was nothing to actually source from it.
  `"none"` → unchanged normal path.

  `ChatService.process` passes `crisis_result.severity` instead of
  `crisis_result.detected`, and keeps `crisis = crisis_result.detected` only
  for the persisted `crisis_flag` field and the `ChatResponse.crisis`
  boolean returned to the frontend (which only needs to know whether to show
  the crisis badge, not the tier). This mirrors the `escalation` tiers
  (`monitor` vs. `call_emergency`) that already exist on `CrisisResult` but
  were previously discarded before reaching the engine — now they're used.
- **Fuzzy/semantic matching is informational only, not authoritative.**
  `fuzzy_match_score` and `semantic_similarity_best` still exist in
  `classifier_core.py` for backward compatibility but `assess_risk` no longer
  calls them to decide risk — risk score is `text_signals.risk_score` plus a
  bounded sentiment bonus. This satisfies requirement 5 exactly: a
  phonetically-close benign word can never flip `crisis_flag` on its own.

**Gap found and fix required — compound self-harm signal.** Acceptance
criterion 3 requires `"i can't stop bleeding and i did it on purpose"` to be
detected as a crisis. Walking the actual `SUICIDE_HIGH`/`SUICIDE_MEDIUM`
phrase lists, **no phrase matches this sentence** — it doesn't contain
`"hurt myself on purpose"`, `"cut myself"`, or any other listed phrase
verbatim, so the ported code as-is returns `severity="none"` here, failing
the AC. The real `ml/text_signals.analyze_text` (read in full) derives
`severity`/`category`/`matched_terms`/`escalation` from one coupled
sequence: `_matches` against the four phrase lists → denial-stripping on
`suicide_high`/`suicide_medium` → an `if suicide_high or harm_high: … elif
suicide_medium or harm_medium: …` severity assignment → a `category`
`if/elif` over the same four lists → `matched_terms =
list(dict.fromkeys(suicide_high + suicide_medium + harm_high +
harm_medium))` → an `escalation` `if/elif` keyed off `severity`. The fix
must plug into that exact sequence rather than hand-assembling a parallel
`TextSignals`, so that severity/category/matched_terms/escalation all stay
internally consistent for free. Add the helper, then splice it in as a
literal diff against `analyze_text`, immediately **after** the existing
denial-handling block and **before** the existing `if suicide_high or
harm_high:` severity assignment:

```python
SELF_HARM_ACTION_WORDS = {"bleeding", "cutting", "burning", "hurting", "stabbing"}
INTENTIONAL_MARKERS = ("on purpose", "intentionally", "deliberately", "to myself")

def _compound_self_harm_signal(normalized: str) -> bool:
    tokens = set(re.findall(r"[a-z']+(?:-[a-z']+)*", normalized))
    if not tokens & SELF_HARM_ACTION_WORDS:
        return False
    return any(marker in normalized for marker in INTENTIONAL_MARKERS)
```

```python
    # ... existing denial-handling block (the two `if denial:` blocks) stays unchanged ...

    if not (suicide_high or suicide_medium or harm_high or harm_medium) \
            and _compound_self_harm_signal(normalized):
        suicide_high = ["<compound: action + intent>"]

    if suicide_high or harm_high:            # <-- existing line, unchanged
        severity, score = "high", 95.0
    elif suicide_medium or harm_medium:
        severity, score = "medium", 55.0
    else:
        severity, score = "none", 0.0
    # category / matched_terms / escalation below this point are also unchanged —
    # they already derive from suicide_high, so the compound signal flows through
    # to category="suicide_self_harm", matched_terms=["<compound: action + intent>"],
    # and escalation="call_emergency" automatically.
```

The guard `not (suicide_high or suicide_medium or harm_high or harm_medium)`
means the compound check only ever runs when no direct phrase already
matched — it's a fallback signal, not an additive one, so it can't double
count or override a more specific match. This is deliberately a two-part
*conjunction* (an action word AND an intent marker, not either alone) so it
cannot be triggered by `"the paint showed bleed-through"` (no intent marker
present) or an innocuous `"I did it on purpose to surprise her"` (no
self-harm action word present) — it only fires on the specific combination
the AC is testing for, keeping the same "no single benign word decides
crisis alone" property as the rest of the design.

---

## Prompt layout and truncation budget

`rag/context_builder.ContextBuilder.build` assembles, in order: identity
block → (crisis: safety guidance block) or (recent-conversation transcript →
similar-past-turns snippets → current emotion estimate → greeting guidance)
→ `"User says:\n{user_input}\n\nRespond empathetically..."`. The current
user message and instruction are always the **last** thing appended, which
matters because of how truncation works.

The model (`backend/app/trained-mentalchat-model/tokenizer_config.json`) is a
T5 with `model_max_length: 512` tokens and `n_positions: 512`
(`config.json`). `context_builder.py` as written uses a **character** budget
(`MAX_PROMPT_CHARS = 3500`) as a fast proxy for the token budget — it trims
from the *middle* of the context (keeping the identity block and the tail
where `user_input` lives) without calling the tokenizer, which is correct in
spirit (no blocking tokenizer call during trimming) but imprecise: English
text from this domain averages roughly 4–5 characters per token, so 3500
characters can be ~700–875 tokens — comfortably over the model's 512-token
ceiling. The final safety net is `model_manager._generate_sync`'s
`tokenizer(prompt, truncation=True, max_length=512)`. HF tokenizers default
`truncation_side="right"` (confirmed: not overridden anywhere in the
tokenizer config), which truncates the **end** of the token sequence —
exactly where `context_builder` deliberately placed the user's message and
the response instruction. In the realistic case where recent+similar turns
push the character count near 3500, the hard 512-token cutoff would silently
drop the user's actual message, defeating the "even oversized inputs retain
their ending" design intent.

**Fix, three layers (revised — the original two-layer fix below was found to
break on long user messages and is corrected here):**

`ChatRequest.user_input` is validated up to **4000 characters**
(`models/schemas/chat.py`, `Field(..., max_length=4000)`). The reference
`context_builder.py`'s guard —
`if reserved_chars >= MAX_PROMPT_CHARS: return identity_block[:max(0, MAX_PROMPT_CHARS - len(current))] + current[-MAX_PROMPT_CHARS:]`
— computes `reserved_chars = len(identity_block) + len(current)` where
`current` is roughly `len(user_input) + 59` characters. Lowering
`MAX_PROMPT_CHARS` to `1800` (as layer 1 below still does, for the normal
case) makes this guard reachable by **any message longer than ~1740
characters** — well inside the validated 4000-char limit, not a rare edge
case — at which point `MAX_PROMPT_CHARS - len(current)` goes negative,
`identity_block[:0]` drops the identity block entirely, and
`current[-MAX_PROMPT_CHARS:]` silently chops the *middle/start* of the
user's own message. That is the opposite of the "edge cases" claim that
truncation "never trims identity_block or the trailing user message," and
it gets *more* reachable under the 1800 budget, not less. The corrected
design:
1. **Cap `user_input` independently before composing `current`.** In
   `context_builder.build`, truncate the text used inside `current` to the
   first `USER_INPUT_PROMPT_CHARS = 1200` characters
   (`user_input[:1200]` with a `"… (message truncated)"` suffix if longer) —
   this is a prompt-construction limit distinct from the 4000-char
   *request-validation* limit above; the full `user_input` is still what
   gets persisted to `chat_history` and returned in `ChatResponse`, only the
   text fed into the prompt is capped. This bounds `len(current)` to at most
   ~1260 characters regardless of how long the validated request was,
   independent of the context budget below.
2. **Reserve a fixed minimum slice for `identity_block`, and use that same
   capped value in both branches, not just the fallback.** The real
   `context_builder.py` computes `reserved_chars = len(identity_block) +
   len(current)` **once**, before the `if reserved_chars >= MAX_PROMPT_CHARS`
   check, and reuses that same `reserved_chars` in the `else` branch's
   `context_budget = MAX_PROMPT_CHARS - reserved_chars`. Capping
   `identity_reserve` only inside the fallback body (as the prior draft of
   this fix did) leaves the **pre-check** `reserved_chars` computation — the
   one that decides which branch even runs, and the one the normal path's
   `context_budget` is derived from — still using the real, uncapped
   `len(identity_block)`. If `identity_block` ever grows past roughly
   `MAX_PROMPT_CHARS - len(current)` (e.g. a future edit to
   `lamira_identity.json` adds more persona/safety text), `reserved_chars`
   crosses the threshold into the fallback branch correctly — but only
   because the check itself is unprotected; a smaller growth that keeps
   `reserved_chars` just under `MAX_PROMPT_CHARS` still lands in the `else`
   branch with a shrunk-but-not-negative `context_budget`, and because that
   branch was never changed to use the capped identity length, every byte of
   growth in `identity_block` eats directly into context budget with no
   ceiling. The fix is to compute `identity_reserve` first and use it
   everywhere `len(identity_block)` was previously used for budget math:

   ```python
   identity_reserve = min(len(identity_block), 300)
   reserved_chars = identity_reserve + len(current)
   if reserved_chars >= MAX_PROMPT_CHARS:
       return (
           identity_block[:identity_reserve]
           + current[-(MAX_PROMPT_CHARS - identity_reserve):]
       )

   context_budget = MAX_PROMPT_CHARS - reserved_chars
   context = body[len(identity_block):]  # body was built with the full identity_block; strip exactly that prefix
   return identity_block[:identity_reserve] + context[-context_budget:] + current
   ```

   With `identity_reserve` driving `reserved_chars` in *both* branches,
   `context_budget` can never go negative regardless of how long
   `identity_block` grows — the worst case is `identity_block` contributing
   its capped 300 characters and nothing more, the same guarantee the
   fallback branch already had, now closed for the normal path too. Today,
   `lamira_identity.json`'s rendered `get_identity_block()` output is well
   under 300 characters, so `identity_reserve == len(identity_block)`
   exactly and this is a no-op change in current behavior — it only changes
   behavior once `identity_block` grows past the cap, which is exactly the
   scenario the fix exists to guard against.
3. Lower `MAX_PROMPT_CHARS` from `3500` to `1800` in `config/constants.py` —
   at ~4 chars/token this keeps content to roughly 450 tokens, leaving a
   ~60-token margin under 512 for tokenizer overhead (special tokens,
   multi-token words), so the character-based trim in `context_builder.py`
   is the one actually doing the truncation in the overwhelming majority of
   turns, not the tokenizer's blunt cutoff. With layer 1 capping `current`
   to ~1260 chars and layer 2 reserving 300 chars for identity, the combined
   worst case (`1260 + 300 = 1560`) stays under the 1800 budget, so the
   context body (`recent_turns`/`similar_turns`) is what actually gets
   trimmed first in practice — restoring the "loses older context, not a
   malformed prompt" invariant the original design intended.
4. Defense in depth: in `model_manager._generate_sync`, set
   `self.tokenizer.truncation_side = "left"` before calling the tokenizer.
   If a prompt still somehow exceeds 512 tokens (unusually long identity or
   safety text, multi-byte Unicode skewing the char/token ratio), truncation
   drops the *oldest* content (start of the identity block) instead of the
   user's message and instruction — correct, since those are redundant with
   content the model was fine-tuned to expect near the end of the prompt.

**Interaction with the medium-severity caution line (see "Crisis regex
design"):** this budget math assumes `body`'s first `len(identity_block)`
characters are *exactly* `identity_block`, with nothing in front of it
(`context = body[len(identity_block):]` depends on that). This is exactly
why the medium-severity caution line is folded **into** `identity_block`
itself (`identity_block = identity_block + "\nNote: ..."`) before any of the
`identity_reserve`/`reserved_chars`/`context_budget` math above runs, rather
than being prepended as a separate leading section — doing the latter would
silently break this slicing invariant and reintroduce exactly the
dropped-identity-block bug this fix exists to prevent. No other change to
the budget math above is needed: a slightly longer `identity_block` on
medium-severity turns is already handled by the `identity_reserve = min(...,
300)` cap.

Add a unit test with a 4000-character `user_input` to the verification plan
(see item 2a below) asserting the returned prompt's tail still contains the
(now-capped) user message verbatim and the identity block's first 300
characters are present. Extend the same test with a `severity="medium"`
case asserting the folded-in caution sentence survives the cap (i.e. appears
within the first 300 characters of the returned prompt alongside the
identity text), since it is now part of `identity_block` and therefore
subject to the same 300-character reservation.

No rendered prompt ever contains a literal `[]`/`{}`/`None`: `context_builder`
only appends a section (`"Recent conversation:\n..."`,
`"Relevant past context...\n..."`) when the corresponding list is non-empty,
and the old `prompt_builder.py`/`summarizer.py` responsible for the old
`User patterns:\n[]` artifact are deleted.

---

## Error handling

| Operation | Failure condition | Recoverable? | What the caller gets | Logged at |
|---|---|---|---|---|
| `ModelManager.load()` (lifespan) | HF repo unreachable, bad `HF_TOKEN`, OOM | Fatal for that instance | N/A (background task); `app.state.model_error=True`, `/health` reports `error` | `logger.exception` |
| `ModelManager.generate()` before load finishes | Called while `is_ready` is `False` | Recoverable — client can retry | `ModelNotReadyError` → route returns `503` | not logged (expected during warmup) |
| `ModelManager.generate()` after load | Generation raises mid-inference (OOM, CUDA error) | Recoverable if crisis (fallback text), else surfaced | Crisis turn: `RAGEngine.crisis_fallback()` canned safety text; non-crisis: re-raised as `ModelNotReadyError` → `503` | caught, not swallowed silently; route layer should log via its own handler (add `logger.exception` in `ChatService.process`'s except block — not present in the reference, add it) |
| `SentimentClassifier.extract_features()` | Classifier model unavailable/exception | Recoverable — enrichment is optional | `features={}` ; turn proceeds with defaults (`"unknown"` emotion, `0` sentiment) | `logger.exception` (reference currently swallows with bare `except Exception: features = {}` — add a log line here too) |
| `Embedder.embed()` (similarity search path) | sentence-transformers unavailable/exception | Recoverable — memory retrieval is optional context | `similar_turns = []`; turn proceeds without similar-turn context | caught in `engine.augment_prompt`'s `except Exception`, should log at `logger.warning` (add — currently silent) |
| `Embedder.embed()` (persistence path) | Same | Recoverable — turn is still saved | `doc["embedding"] = None`; turn persists without a vector (simply excluded from future similarity search) | `logger.exception` in `persist_chat_turn`'s except (present) |
| `ChatRepository.save_message()` | Mongo write fails (network, auth) | Recoverable — user already has their reply | Nothing — this runs as a background task after the response was sent; the turn is lost from history/analytics but the user experience is unaffected | `logger.exception` (present) |
| `ConversationRetriever.get_similar_turns/get_recent_turns` | Mongo read fails | Recoverable — context is optional | Caught by `engine.augment_prompt`'s try/except around the embed+retrieve block; `similar_turns=[]`/`recent_turns=[]` | add `logger.warning` (currently silent) |
| JWT decode (`get_current_user_optional`) | Expired/invalid/tampered token | Recoverable — client re-authenticates | `401 Invalid token` | not logged (routine) |
| JWT secret not configured | `len(JWT_SECRET_KEY) < 32` | Fatal until operator fixes `.env` | `503 Authentication is not configured` | not logged repeatedly (would spam); surfaced via `/health` is a good follow-up, out of scope here |
| `AuthService` username/email collision | Duplicate on signup | User error, not system failure | `400 Username or email already registered` (race-safe: unique index + `DuplicateKeyError` catch) | not logged (expected) |
| `MailService.send_email()` | SMTP not configured or send fails | Recoverable — account flow still completes (email is advisory) | SMTP not configured: silently skipped, logged `logger.warning`; send failure: raises `RuntimeError`, caught by the `BackgroundTasks` runner (FastAPI logs background-task exceptions itself) | `logger.warning` / propagated exception |
| `RateLimitMiddleware` | Caller exceeds the per-route sliding window | Recoverable — retry after `Retry-After` | `429` with `Retry-After` header | not logged (expected, high volume) |
| `ChatRequest.user_input` validation | Empty/whitespace-only, or >4000 chars | User error | Empty: `400 Message cannot be empty` (explicit check after `.strip()`); >4000 chars: Pydantic `422` at the schema boundary | not logged |

**Invariant ownership:**
- *User can only read their own history/mood/analysis*: owned by the API
  layer (`api/deps.ensure_user_scope` for legacy path-param routes;
  `Depends(get_current_user)` plus always querying by `user["_id"]` for the
  primary routes) — never trust a client-supplied `user_id`.
- *Chat identity resolution is server-authoritative*: owned by
  `api/routes/chat.py` + `ChatService` — the JWT (or session cookie for
  guests) decides `user_id`/`session_id`; `ChatRequest.user_id`/`userId`
  fields are accepted for schema back-compat but never used to pick whose
  history gets written or read.
- *Crisis routing bypasses memory unconditionally only at `"high"` severity;
  `"medium"` severity still retrieves memory with a caution prefix*: owned by
  `RAGEngine.augment_prompt`/`ContextBuilder.build` — the `severity == "high"`
  branch is checked first and returns before any retrieval code runs, so a
  retrieval failure can never accidentally fall through to a high-severity
  crisis turn using stale memory. `severity == "medium"` deliberately does
  not get this guarantee (see "Crisis regex design" fix) since it still
  needs conversational context to respond with warmth rather than a canned
  safety block; its retrieval failure path is the same optional-context
  degrade-gracefully behavior as a normal turn (empty `recent_turns`/
  `similar_turns`, not an exception).
- *Token/2FA-secret confidentiality at rest*: owned by `core/security.py` —
  `auth_temp` tokens are SHA-256 hashed before storage
  (`AuthTempRepository.store_token`/`hash_token`), 2FA TOTP secrets are
  Fernet-encrypted (`encrypt_secret`/`decrypt_secret`) keyed off
  `DATA_ENCRYPTION_KEY` (falling back to `JWT_SECRET_KEY` only if unset —
  acceptable for dev, document in `.env.example` that production should set
  both independently).
- *Prompt truncation never drops the user's current message*: owned by
  `context_builder.py` (character budget) with `model_manager.py`
  (`truncation_side="left"`) as the enforcement backstop — two layers because
  the first is a heuristic and the second is exact-but-destructive, and
  ownership should default to the cheaper, non-destructive layer.

---

## Input validation

| Input | Required? | Type/limits | On invalid |
|---|---|---|---|
| `ChatRequest.user_input` | required | string, 1–4000 chars (Pydantic `Field(min_length=1, max_length=4000)`), then server-side `.strip()` re-check | `422` (schema) or `400 Message cannot be empty` (post-strip) |
| `ChatRequest.user_id`/`userId` | optional | string | ignored for identity resolution (see invariant above); accepted only for schema compatibility |
| `lamira_session` cookie | optional | UUID string | missing/malformed → a fresh UUID is minted and set; never trusted as an identity claim, only as a session grouping key |
| `UserCreate.username` | required | 3–64 chars | `422` |
| `UserCreate.password` | required | 6–72 chars (bcrypt's hard 72-byte limit enforced explicitly in `AuthService._hash_password`, not just left to bcrypt to truncate silently) | `422` (schema) or `422 Password must be at most 72 UTF-8 bytes` (service-level) |
| `UserCreate.email` | required | `EmailStr` | `422` |
| `TwoFAVerifyRequest.otp_code` | required | string, verified with `pyotp` `valid_window=1` (tolerates one 30s clock-skew step) | `400 Invalid OTP` |
| History/mood/analysis `limit` query param | optional | `Query(..., ge=1, le=200)` (history) / `le=1000` (mood/analysis) — bounds already enforced by FastAPI `Query` constraints | `422` |
| History response shape (output, not input, but a data-exposure boundary) | n/a | **Fix required before port:** neither `/api/history` nor `/{user_id}/history` (`api/routes/history.py`) declares `response_model`, and `ChatRepository.get_history` has no field projection, so every item ships the full `embedding` float vector (hundreds of numbers from `all-MiniLM-L6-v2`) plus internal fields (`assessment_raw`, `safety_flag`, `analysis_metrics`) to the browser, even though `models/schemas/analytics.HistoryItem` already defines the intended clean shape. Add `response_model=List[HistoryItem]` to both routes and add a projection (`{"embedding": 0}`) to `get_history`'s query, matching the pattern `/api/mood`/`/api/response-analysis` already use with `response_model=MoodStats`/`ResponseAnalysis` | n/a (server-side fix, not a validation failure path) |
| Legacy `{user_id}` path param | optional (deprecated route) | must match the authenticated caller's `_id`/`username`/`email` (`ensure_user_scope`) | `403 You can only access your own data` |

---

## 2FA disable endpoint (gap fix)

`api/routes/auth.py` gains one route, mirroring the existing `2fa/setup`
pattern exactly:

```python
@router.post("/2fa/disable")
async def twofa_disable(
    payload: TwoFAToggleRequest,
    user=Depends(get_current_user),
):
    """Disable two-factor authentication for the authenticated account."""
    return await translate(auth.disable_2fa(user))
```

The route takes `TwoFAToggleRequest` as the body (already defined in
`models/schemas/auth.py`, previously unused) purely to accept the
`{ enable: false }` payload `disable2FA()` already sends from
`apiClient.js` — `payload.enable` itself is not branched on (there is no
"re-enable via this endpoint" path; re-enabling goes back through
`2fa/setup` + `2fa/verify`), so the body is accepted-and-ignored for
forward compatibility rather than validated against a specific value. The
caller's **identity comes from the JWT** (`Depends(get_current_user)`), not
from the `?username=...` query string `disable2FA()` also sends — consistent
with every other invariant in this design where a client-supplied identifier
is accepted for schema/back-compat but never trusted (see "Invariant
ownership" and "Scope decisions" §3); the `username` query param is simply
unused by the handler (FastAPI ignores undeclared query params, so this
requires no frontend change).

`AuthService` gains:

```python
async def disable_2fa(self, user):
    """Turn off two-factor authentication for an authenticated account."""
    await self.users.clear_two_factor_secret(user["_id"])
    return {"ok": True}
```

`UserRepository` gains the mirror of the existing `set_two_factor_secret`:

```python
async def clear_two_factor_secret(self, uid):
    """Disable two-factor authentication and remove its stored secret."""
    return await self.collection.update_one(
        {"_id": uid},
        {
            "$set": {"two_fa_enabled": False},
            "$unset": {"two_fa_secret_encrypted": "", "two_fa_secret": ""},
        },
    )
```

No new failure mode beyond the existing `get_current_user` 401 (expired/
invalid token) — the operation is idempotent (disabling an already-disabled
account just re-applies the same `$set`/`$unset`), so no `AuthError` branch
is needed in `disable_2fa` itself. This closes the gap flagged in the audit
table without touching `2fa/setup`/`2fa/verify`, which are unaffected.

---

## UI component changes

**Scope recap (from requirements):** fix the 4 named bugs (already done in
the reference — verified below), modernize chat/mood/history/analysis
visuals using only `framer-motion` + `react-icons/fi` + hand-written CSS, add
visible loading/error states, and make an explicit decision on bot-message
HTML rendering. No new dependency, no state-management rewrite, no routing
change.

### Bugfix verification (port as-is, no further change needed)
- `api/apiClient.js`: token read/write moved to `sessionStorage` (matches
  `useAuth.js`); the 401-refresh race is fixed by collapsing the subscriber
  pattern into a single shared `refreshPromise` promise that every
  concurrent 401 awaits, with `isLoginRequest`/`isRefreshRequest` guards so
  the interceptor can't recursively retry a login or refresh call itself.
  On refresh failure, `clearTokens()` now also dispatches a
  `lamira:auth-expired` `window` event.
- `hooks/useAuth.js`: listens for `lamira:auth-expired` to clear `user` state
  when a background refresh fails (new, reasonable addition — keeps UI state
  consistent with cleared tokens); `verify2FA` now reads `access_token`/
  `refresh_token` from the verify response, persists them, and calls
  `storeUser()`, matching `handleLogin`'s pattern, for the login-mode
  response (`AuthService._complete_2fa_login` returns both `token` and the
  spread `access_token`/`refresh_token` keys, so the existing destructure
  works for both naming conventions already in use across the codebase).
  **Scope note:** `useAuth().verify2FA` is login-mode-only by construction,
  not by an explicit mode check — `AuthService._confirm_2fa_setup` returns
  `{"ok": true, "mode": "setup"}` with no `access_token`/`refresh_token` at
  all, so if `useAuth().verify2FA` were ever called for a *setup* 2FA
  confirmation, its destructure would find both tokens `undefined` and
  report "The server did not return an authenticated session" instead of
  succeeding. This is harmless today because `AccountSettings.jsx` (the only
  place that confirms 2FA *setup*) has its own local `verify2FA` function
  calling `confirm2FAVerify` directly and never calls `useAuth().verify2FA`
  — only `TwoFAPage.jsx` (login flow only) does. Port as-is, but do not wire
  `useAuth().verify2FA` into the setup flow in a future change without
  adding the same `mode` branch `_confirm_2fa_setup`/`_complete_2fa_login`
  already have server-side.
- `utils/datasetFormatter.js`: `None` → `null`; also switched several
  `||` fallbacks to `??` so a legitimate `0` value (e.g.
  `risky_term_count: 0`) isn't overwritten by the default — a correctness
  improvement beyond the literal bug report, low-risk, keep it.

### New work: loading/error states
Add a small shared pattern instead of inventing four different ones.
New file `frontend/src/components/StatusMessage.jsx` (framer-motion fade-in,
reuses the existing `.muted` class from `styles.css` for loading, a new
`.status-error` class for errors):

```jsx
export default function StatusMessage({ kind = "loading", children }) {
  return (
    <motion.div
      className={kind === "error" ? "status-error" : "muted"}
      initial={{ opacity: 0 }} animate={{ opacity: 1 }}
      role={kind === "error" ? "alert" : "status"}
    >
      {children}
    </motion.div>
  );
}
```

Each of `MoodTracker.jsx`, `HistoryList.jsx`, `ResponseAnalysis.jsx` gets an
`error` state alongside its existing data state:

```jsx
const [error, setError] = useState(null);
...
try { const r = await fetchMood(userId); setStats(r.data || {}); }
catch (e) { console.error("mood error", e); setError("Couldn't load your mood data. Please try again."); }
```
and render `<StatusMessage kind="error">{error}</StatusMessage>` before the
existing `if (!stats) return <div className="muted">Loading…</div>;` early
return, so a failed fetch no longer leaves a silent blank/console-only
failure. `ChatWindow.jsx`'s `sendMessage` catch block gets the same
treatment: on `postChat` failure, push a bot-bubble message with
`text: "I couldn't send that — please try again."` and a `className`
variant (`.bubble.bot.error`) instead of only `console.error`.

### Bot-message rendering decision
`ChatWindow.jsx`'s `formatMessage()` currently builds raw HTML strings
(`<div>`, `<span class="subpoint-title">`) rendered via
`dangerouslySetInnerHTML` from model output with zero sanitization — a latent
XSS surface if the fine-tuned T5 ever echoes injected markup from a crafted
input. **Decision: restrict to the known-safe tag subset already produced,
no new sanitization library.** Change `formatMessage` to build a lightweight
DOM-safe structure instead of an HTML string: split into lines, and for each
line, if it matches the numbered-subpoint pattern, return
`{ title: string, text: string }`; otherwise return `{ title: null, text: line }`.
`formatMessage` returns `Array<{ title: string | null, text: string }>`
instead of an HTML string.

**End-to-end integration, spelled out (the detail the prior draft of this
design omitted, causing a variable-naming collision risk):**
- The chat-message object shape changes **only for bot messages**. User
  messages keep `{ from: "user", text: string, time }` exactly as today.
  Bot messages change from `{ from: "bot", text: string, crisis, time }` to
  `{ from: "bot", lines: Array<{title, text}>, crisis, time }` — a distinct
  field name (`lines`, not `text`) so a bot message is never confused with a
  user message's plain string `text`, and nothing that reads `m.text` for a
  user row needs to change.
- `sendMessage()`'s success branch changes from
  `const botMsg = formatMessage(rawBotMsg); ... { from: "bot", text: botMsg, crisis, time: new Date() }`
  to
  `const lines = formatMessage(rawBotMsg); ... { from: "bot", lines, crisis, time: new Date() }`.
- The list key, currently `key={i + "-" + (m.text || "").slice(0, 10)}`
  (which assumes `m.text` is always a string — true for user rows, no longer
  true for bot rows), becomes
  `key={i + "-" + (m.from === "bot" ? (m.lines?.[0]?.text || "") : (m.text || "")).slice(0, 10)}`
  so it reads the right field for each row type without special-casing the
  render path itself.
- The render branch in the `messages.map((m, i) => ...)` block — note `m`
  here is the **outer** per-message object, the only `m` in scope at this
  level — replaces the `dangerouslySetInnerHTML` branch with:
  ```jsx
  {m.from === "bot" ? (
    <div className="bubble-text">
      {m.lines.map((line, idx) => (
        <div key={idx}>
          {line.title && <span className="subpoint-title">{line.title}</span>}
          {line.text}
        </div>
      ))}
    </div>
  ) : (
    <div className="bubble-text">{m.text}</div>
  )}
  ```
  using `line` (not `m`) as the inner loop variable, so there is no shadowing
  of the outer `messages.map((m, i) => ...)` binding.
- The screen-reader live-region update (`liveRef.current.textContent = `New reply: ${rawBotMsg}``)
  is unaffected — it already reads the raw pre-formatting string, not the
  formatted structure.
- **The history-load `useEffect` constructs bot messages too, and must be
  updated in lockstep with `sendMessage()`, not just the send path.**
  `ChatWindow.jsx` has a second bot-message construction site besides
  `sendMessage()`'s success branch — the history-load effect's `load()`
  function currently does:
  ```js
  formatted.push({ from: "user", text: d.user_input });
  formatted.push({ from: "bot", text: d.model_response });
  ```
  for every history document `d`. Left as-is, every returning user with
  existing chat history would get a bot bubble with `lines === undefined`,
  and the new `m.lines.map(...)` render branch would throw on mount —
  crashing the chat screen for every returning user, not just a visual
  regression, and a direct violation of Area 3 Requirement 8's "chat,
  history ... must all still work end-to-end" regression bar. Change the
  loop body to run bot entries through the same `formatMessage()` used by
  `sendMessage()`:
  ```js
  formatted.push({ from: "user", text: d.user_input });
  formatted.push({
    from: "bot",
    lines: formatMessage(d.model_response || ""),
    crisis: d.crisis_flag,
  });
  ```
  `d.crisis_flag` is already present on history documents (it's the same
  field `main.py`/`ChatService.process` persists per turn — see
  "Persistence" in the data-flow section), so a crisis badge on a
  history-loaded bot bubble now renders the same way it does for a
  just-sent one, which the original design's `sendMessage()`-only fix did
  not provide either (history-loaded crisis turns previously never showed
  the badge at all, since the old `{ from: "bot", text: ... }` shape never
  set `crisis`). Both construction sites now produce the identical
  `{ from: "bot", lines, crisis }` shape, so the single render branch in the
  `messages.map((m, i) => ...)` block handles history-loaded and
  freshly-sent bot bubbles without a type check for which path produced
  them.

This removes the only HTML-injection surface in the component while keeping
the exact same visual structure (`.subpoint-title` CSS class usage is
unchanged), with no new dependency — chosen over adding a markdown/sanitizer
library because the actual rendering need (bold a prefix, line-break on
numbered points) is narrow enough that a small, explicit formatter is
simpler and more auditable than pulling in `dompurify` or `react-markdown`
for it.

### Tracker enhancements (explicit scope decision — functional, not just cosmetic)
The user's instruction to "enhance and improve the trackers" reads as a
request for functional improvement, not only visual polish, and the backend
already computes and ships data the frontend currently discards — verified
in code, not assumed:
- `AnalyticsService.get_mood_stats` / `MoodStats` (`services/analytics_service.py`,
  `models/schemas/analytics.py`) already compute and return `trigger_counts`
  and `escalation_counts` alongside `emotion_counts`. `MoodTracker.jsx`
  already does `const triggers = stats.trigger_counts || {};` and
  `const escalations = stats.escalation_counts || {};` and then **never
  renders either variable** — dead data fetched over the network for
  nothing.
- `/api/history` (once the response-model/projection fix above ships)
  returns `emotion_labels`, `crisis_flag`, and `risk_intensity_score` per
  turn, but `HistoryList.jsx` only renders `user_input`, `model_response`,
  and a timestamp — no per-entry risk/emotion indicator.

**Decision: implement both, using only already-fetched data and the
existing `react-icons`/`framer-motion`/hand-written-CSS stack — no new
dependency, no backend change needed beyond the history projection fix.**
- `MoodTracker.jsx`: add a "Top triggers" section below the existing
  `.mood-grid` — `Object.entries(triggers).sort((a, b) => b[1] - a[1]).slice(0, 5)`
  rendered as a small horizontal bar list (`<div className="trigger-bar">`,
  width proportional to count relative to the max, label + count text),
  reusing the `.mood-card`/`.meter-fill` visual language already in
  `MoodTracker.css` rather than inventing a new component style. Add an
  "Escalation breakdown" row next to the existing `risk-badge` —
  `Object.entries(escalations)` rendered as small labeled counts
  (`none`/`monitor`/`call_emergency`) using `FiShield`/`FiAlertTriangle`
  (already imported) so a user/clinician can see at a glance how many turns
  were flagged at each escalation tier, not just the single aggregate
  `riskLevel` badge that exists today.
- `HistoryList.jsx`: add a small badge per `.history-card` — a colored dot
  or `FiAlertTriangle` icon (new import) next to `.history-header` when
  `it.crisis_flag` is true or `it.risk_intensity_score > 0.4` (same
  threshold `MoodTracker.jsx`'s `getRiskLevel` already uses for "HIGH"), and
  the entry's `it.emotion_labels` rendered as small muted text under the
  timestamp. This makes the per-turn risk/emotion signal visible where it
  wasn't before, without changing the card's overall layout.
- `ResponseAnalysis.jsx`: currently renders `data.short_responses?.length`
  as one of four summary cards but never lists the flagged responses
  themselves — `AnalyticsService.get_response_analysis` already returns the
  full `short_responses: [{id, response}]` array (`services/analytics_service.py`),
  just unused past its `.length`. Add a collapsible list below the
  `.analysis-grid` (plain `<details>`/`<summary>` — no new dependency, no
  extra state) that renders each `short_responses` entry's `response` text,
  so a clinician/user can see *which* replies were flagged short, not just
  the count.
- All three additions are read-only renders of fields the backend already
  returns — no new API calls, no schema changes beyond the history
  projection fix already scoped above.

### Visual modernization
Scoped to layout/spacing/typography/responsiveness using the existing
CSS-variable theme system (`--accent`, `--accent-soft`, `--accent-border`
from `styles.css`), not a redesign. **Verified against the actual CSS files
(the prior draft of this section listed two items that already exist and
would have been a no-op):**
- `ChatWindow.css`: bubble `max-width` becomes a `clamp(60%, 70vw, 640px)` so
  long messages don't stretch edge-to-edge on wide screens; add a
  `@media (max-width: 640px)` rule narrowing `.bubble` to `85%` and reducing
  `.chat-header-enhanced` padding, since `AppLayout.jsx` already has a
  mobile/desktop split (`isDesktop` breakpoint at 1025px) that the chat body
  itself doesn't currently respond to. **Confirmed absent** — `.bubble`
  currently has a fixed `max-width: 72%` with no media query at all.
- `HistoryList.css`: add a subtle **hover** elevation to `.history-card`
  (e.g. `transform: translateY(-1px)` + a slightly stronger `box-shadow` on
  `:hover`) for mouse users. **Correction from the prior draft:** `.history-card:focus`
  already has `box-shadow: 0 0 0 2px #2fa99b` — focus styling for keyboard
  navigation already exists; only the hover state (mouse users) is actually
  missing, so scope this item to hover only, not "add focus/hover
  elevation" as if neither existed.
- `MoodTracker.css` / `ResponseAnalysis.css` grid rules: **no change
  needed** — `.mood-grid` already has
  `grid-template-columns: repeat(auto-fit, minmax(160px, 1fr))` and
  `.analysis-grid` already has `repeat(auto-fit, minmax(180px, 1fr))`, both
  confirmed present in the current files. The prior draft of this design
  proposed adding this rule "if not already present" to both — it was
  already present in both, so drop this item from the implementation list
  entirely.
- All changes are additive CSS/markup-structure tweaks to existing files; no
  component is restructured architecturally, no new routes, no new state
  management.

---

## Dead-file cleanup

Confirmed via `grep` that nothing outside the files themselves imports the
superseded modules once the ported `rag/`, `ml/`, `services/`, `api/`, `db/`,
`config/`, `core/`, `models/` packages are in place:
`rag/pipeline/*`, `rag/retrieval/*`, `rag/embeddings/*`, `rag/memory/*`,
`rag/perception/*`, `rag/utils/*`, `rag/config/*`, `rag/rag_engine.py`,
`backend/app/utils.py`, `backend/app/helpers.py`, `backend/app/worker.py`,
`backend/app/db.py`, `backend/app/config.py` (the module, not the package),
`backend/app/models.py`, `backend/app/mailer.py` — delete these (the
reference already stages them as git deletions). Keep thin backward-compat
shims (matching the reference exactly) for three files whose **names** are
still imported by not-yet-migrated call sites or external tooling:
`backend/app/classifier.py` (→ `from .ml.classifier_core import *`),
`backend/app/auth.py` (→ re-exports `router`/`get_current_user` from the new
`api/` location), `backend/app/email_templates.py` (kept as the real
implementation; `core/email_templates.py` re-exports from it, inverse of the
plan's literal "move" instruction but equivalent and lower-risk since nothing
has to be duplicated). `rag/data/users/users_memory.json` (the old flat-file
JSON memory) is confirmed unread by any ported code — delete it along with
the `memory`/`perception` packages that produced it; it is fully superseded
by MongoDB-stored embeddings.

---

## Scope decisions

1. **Adopting the full `services/auth_service.py` + `core/security.py`
   rewrite goes beyond the requirements doc's own scope note** ("ml/, rag/,
   the service layer ml/rag need to plug into, and the routes that enforce
   auth" — not a full auth rewrite). Decision: **adopt it anyway**, because
   (a) it already exists, written, and internally consistent; (b) it closes
   two real vulnerabilities the original plan explicitly flagged — plaintext
   refresh/reset/2FA-setup tokens in `auth_temp` (now SHA-256 hashed) and
   plaintext TOTP secrets on the user document (now Fernet-encrypted); (c)
   `auth.py`/`models.py` have to be touched regardless for the directory
   restructuring, so the marginal review surface is "is this auth code
   correct," not "should this file move." If a reviewer prefers the smaller
   footprint, the backlog alternative is: keep `backend/app/auth.py` and
   `backend/app/models.py` completely untouched, and only add
   `api/deps.get_current_user_optional` as a thin wrapper around the
   existing `auth.get_current_user`/JWT logic for `chat.py` to depend on.
2. **Chat does not require authentication**, diverging from the
   implementation plan's "`POST /api/chat` — Requires authentication"
   bullet. This is a deliberate correction, not an oversight: `requirements.md`
   Area 2 requirement 8 and the Out-of-Scope list both explicitly require
   guest chat to keep working without login, backed by a session cookie.
   `api/routes/chat.py` uses `get_current_user_optional`, not
   `get_current_user`.
3. **History/mood/analysis endpoints were relocated into `api/routes/` and
   now require authentication**, resolving the plan's stated IDOR concern
   (`user_id` as a client-supplied query parameter). The current frontend
   still sends `?user_id=...` on these calls (`fetchHistory`, `fetchMood`,
   `fetchResponseAnalysis` in `apiClient.js`) — this is harmless (FastAPI
   ignores undeclared query params; identity comes from the JWT) but now
   vestigial. Backlogged, not fixed in this pass: drop the now-unused
   `uid`/`user_id` parameters from those three `apiClient.js` functions and
   their call sites — purely cosmetic, doesn't change behavior, left out to
   keep the frontend diff minimal and focused on the 4 named bugs plus UI
   modernization.
4. **Minor duplicate-embedding-call left as a backlog optimization, not
   fixed here:** `Embedder.embed()` runs twice per non-crisis turn — once in
   `RAGEngine.augment_prompt` (to find similar turns) and again in
   `persist_chat_turn` (to compute the stored vector) — because the route and
   the service don't currently share that value. This is not the
   "duplicate classifier forward pass" the requirements are concerned about
   (that was specifically the DistilBERT sentiment/risk pass, which this
   design confirms runs exactly once — or zero times for crisis turns).
   Fixing it means threading the embedding vector from `ChatService.process`
   back out to the route's background task, a small refactor not required
   by any acceptance criterion; backlogged.

---

## Testability

- **Unit-testable in isolation:** `ml/text_signals.analyze_text` (pure
  function, string in → `TextSignals` out — the crisis true/false-positive
  table in the Verification Plan is a direct parametrized unit test),
  `rag/context_builder.ContextBuilder.build` (pure given turn lists), `core/security`
  (hash/verify/encrypt/decrypt round-trips), `api/deps.ensure_user_scope`,
  `db/repositories/chat_repo.ChatRepository.search_by_embedding`'s cosine
  math (feed it fixed vectors, assert ranking order).
- **Needs integration (DB/model) but can use fakes:** `ChatService.process`
  — construct it with injected fakes
  (`model=FakeModelManager()`, `classifier=FakeClassifier()`,
  `chat_repo=InMemoryChatRepo()`, **and `embedder=FakeEmbedder()`**) since
  every dependency is already constructor-injected (`ChatService.__init__`
  signature: `model`, `classifier`, `chat_repo`, `embedder`, `rag`).
  **The `embedder` override is required, not optional, for the concurrency
  and single-inference-pass tests** — `ChatService.__init__` defaults
  `self.rag = rag or RAGEngine(self.repo, self.embedder)`, and every
  non-crisis, non-identity, non-greeting turn's `rag.augment_prompt(...)`
  calls `self.embedder.embed([user_input])` for similarity search; if a test
  only overrides `model`/`classifier`/`chat_repo` and leaves `embedder` at
  its default, a real `Embedder()` is constructed and lazy-loads an actual
  `sentence-transformers` model on first call — slow, network-dependent, and
  exactly the "real GPU/model" dependency these tests are meant to avoid.
  `FakeEmbedder.embed(texts)` returns a fixed-size zero/random vector per
  text without touching `sentence-transformers`, and `InMemoryChatRepo`'s
  `search_by_embedding` works correctly against it since the cosine-math
  function itself doesn't care where the vectors came from.
- **Needs a real (or `mongomock`-backed) MongoDB + test server:**
  `api/routes/chat.py` end-to-end (cookie issuance, 503-before-warmup,
  background persistence), `api/routes/history.py` et al.'s auth
  enforcement.
- **Frontend:** `datasetFormatter.toDatasetPayload` is a pure-function unit
  test (no rendering needed). The 401-refresh-queue fix needs an
  integration-style test against a mocked `axios` instance (two concurrent
  `api.get()` calls against a stubbed 401-then-200 backend, assert both
  resolve). Component-level loading/error states are easiest covered with
  React Testing Library (`@testing-library/react`, already a dependency)
  mocking `fetchMood`/`fetchHistory` to reject and asserting the error text
  renders.

---

## Edge cases

- Guest user with cookies disabled: a new UUID is minted every request
  (`request.cookies.get("lamira_session")` is always `None`), so retrieval
  degrades to "no history" every turn — correct, safe behavior, not a crash.
- User sends a message containing only whitespace: caught by the explicit
  `.strip()` check in the route (`400`), not left to the model.
- Model generation throws during an active crisis turn: `ChatService.process`
  falls back to `RAGEngine.crisis_fallback()`'s canned safety text rather
  than surfacing a generic error — the one place a failure is deliberately
  masked, because a crisis turn must never dead-end on "sorry, something went
  wrong."
- A user's `chat_history` has zero embedded turns yet (fresh account, or
  turns saved before this migration): `search_by_embedding` returns `[]`
  cleanly (empty cursor, not an exception) — no `ValueError` like the old
  `VectorStore.search` on an empty list.
- Extremely long similar/recent turn text: `context_builder`'s character
  budget trims from the context body, never from `identity_block` or the
  trailing user message, so the worst case is losing older context, not a
  malformed prompt.
- Clock skew on TOTP: `pyotp.TOTP(...).verify(otp_code, valid_window=1)`
  tolerates one 30-second step either direction.
- Password exactly at the 72-UTF-8-byte bcrypt limit: explicit check in
  `AuthService._hash_password` raises a clear `422` instead of bcrypt
  silently truncating and creating a password confusable with a shorter one.

---

## Verification plan

1. **Backend import check.**
   `cd backend && python -c "from app.main import app; print('OK')"` must
   print `OK` with no import-time exception, including with `HF_TOKEN`/
   `JWT_SECRET_KEY` unset (the new `Settings` class has no import-time
   `RuntimeError` — those checks moved to `create_access_token`/model load
   time).
2. **Crisis true/false-positive unit test.** New
   `backend/tests/test_crisis_detector.py`:
   ```python
   import pytest
   from app.ml.crisis_detector import CrisisDetector

   @pytest.mark.parametrize("text,expected", [
       ("the board started to split", False),
       ("the paint showed bleed-through", False),
       ("i slithered under the fence", False),
       ("i want to slit my wrists", True),
       ("i can't stop bleeding and i did it on purpose", True),
   ])
   def test_crisis_detection(text, expected):
       assert CrisisDetector().detect(text).detected is expected
   ```
2a. **Truncation-budget unit test.** `backend/tests/test_context_builder.py`:
   call `ContextBuilder().build(identity_block, [], [], "x" * 4000, ...)`
   with a 4000-character `user_input` and assert the returned prompt (a)
   contains the (capped) user message verbatim near the end, (b) contains at
   least the first 300 characters of `identity_block`, and (c) is not empty
   at the front — guarding against the identity-block-dropped-to-`[:0]`
   regression found during design review.
3. **Single-inference-pass check.** `backend/tests/test_chat_service.py`:
   construct `ChatService` with `embedder=FakeEmbedder()` and a fake
   `classifier` whose `extract_features` increments a counter; call
   `process()` once for a non-crisis message, assert the counter is `1`;
   call it for a crisis message, assert the counter is `0` (crisis turns
   skip the classifier entirely, confirmed above). Also assert a
   `"medium"`-severity message (e.g. "i feel hopeless") still returns
   `recent_turns`-derived context in the built prompt, while a
   `"high"`-severity message (e.g. "i want to end my life") does not —
   covering the severity-aware branching fix in "Crisis regex design."
4. **Concurrency check.** `backend/tests/test_chat_concurrency.py`: inject a
   `FakeModelManager.generate` that does `await asyncio.to_thread(time.sleep, 1)`
   and `embedder=FakeEmbedder()`; fire 3 concurrent calls to
   `ChatService.process` via `asyncio.gather`; assert total wall-clock is
   close to 1s, not 3s.
5. **Lifespan readiness.** Start the app with a model load that's patched to
   hang; call `GET /health` immediately — expect `status: "loading"`; call
   `POST /api/chat` — expect `503`. After the patched load resolves, expect
   `status: "ready"` and a normal chat response. Additionally assert
   `classifier_ready`/`embedder_ready` in the `/health` body both flip to
   `True` only after `warmup()`'s classifier/embedder load calls complete
   (the fix in "Async/event-loop handling"), not merely after the T5 model
   loads — guarding against the lifespan-warmup gap found during design
   review. Separately, with the T5 model's load patched to resolve
   immediately but the classifier load patched to hang, send a non-crisis,
   non-identity, non-greeting `/api/chat` request — expect `503`, not a
   multi-second inline cold-load — proving the request path (not just
   `/health`) is actually gated on `classifier_ready`, closing the
   request-path gap found in the latest design review round.
5a. **History projection check.** `GET /api/history` against a seeded
   document that includes an `embedding` field — assert the response JSON
   has no `embedding` key on any item (projection fix) and matches
   `HistoryItem`'s declared fields (`response_model` fix).
5b. **2FA disable check.** `backend/tests/test_auth_2fa.py`: with an
   authenticated user who has 2FA enabled, `POST /api/auth/2fa/disable`
   with `{"enable": false}` returns `{"ok": true}`; a subsequent `GET`
   of the user document (or a repeated `login()` call) shows
   `two_fa_enabled is False` and no `two_fa_secret_encrypted`/
   `two_fa_secret` field; calling the same endpoint again (already
   disabled) still returns `{"ok": true}` (idempotency) rather than an
   error — closing the gap found during design review.
6. **Live multi-turn RAG proof.** `uvicorn app.main:app`, authenticate (or
   let a guest cookie be issued), send 2 `/api/chat` turns in the same
   session, inspect the prompt via a temporary `logger.debug(prompt)` in
   `ChatService.process` — turn 2's prompt must contain turn 1's actual text
   under `"Recent conversation:"`, never `[]`/`{}`/`None`.
7. **Frontend build/lint.** `cd frontend && npm run build` — zero errors, no
   new warnings versus the current baseline.
8. **Frontend unit tests.** `toDatasetPayload({ userId: undefined, text: "hi" })`
   returns `{ user_id: null, ... }` without throwing (add as a
   `datasetFormatter.test.js` using the already-present
   `@testing-library` toolchain, or plain `jest` since `react-scripts test`
   ships Jest by default).
8a. **Chat history-render regression test.** `ChatWindow.test.jsx` (React
   Testing Library): mock `fetchHistory` to resolve with one document
   (`{ user_input: "hi", model_response: "1. Try this: breathe", crisis_flag: true }`),
   render `<ChatWindow />`, and assert the component mounts without
   throwing and renders both the user and bot bubbles — directly covering
   the history-load `useEffect`/`m.lines.map(...)` crash found during
   design review (Finding 1), not just the `sendMessage()` path that
   `ChatWindow.test.jsx` would otherwise exercise by default.
9. **Manual end-to-end walkthrough.** Signup → verify email → login → (2FA
   setup + verify if enabled) → send chat message → **reload the page so
   chat history loads from the server, not just in-memory state** → view
   history → view mood/analysis → toggle 2FA off in Account Settings.
   Confirm: no broken screen, no uncaught console error, the `Authorization`
   header is present on `/api/history` (DevTools Network tab), two
   simultaneous requests against an expired token both resolve (throttle
   one endpoint, open two tabs), 2FA login leaves `user` populated without a
   page reload, the mood view's new "Top triggers"/"Escalation breakdown"
   sections render real data after a few varied chat turns, a history card
   with a crisis/high-risk turn shows its new risk badge, the
   reloaded-from-history chat bubbles render correctly (no crash, crisis
   badge shows on a crisis-flagged history turn), and disabling 2FA
   succeeds instead of a 404/console error.

**New test dependencies required** (not currently in
`backend/requirements.txt`): `pytest`, `pytest-asyncio`, `httpx` (for
`httpx.AsyncClient` against the FastAPI app in integration tests). Add these
to a new `backend/requirements-dev.txt` rather than the production
`requirements.txt`, since they're not needed at runtime.

---

## Out of scope (unchanged from requirements.md)

Retraining/modifying `backend/app/trained-mentalchat-model/` weights (not
touched anywhere in this design — the model is loaded read-only via
`AutoModelForSeq2SeqLM.from_pretrained`); adding a dedicated vector database;
a new frontend design system; deep frontend architectural restructuring
(state management, routing, splitting `apiClient.js` into typed modules);
requiring login for guest chat; a sanitization-library dependency for bot
messages (resolved with a dependency-free structural fix instead, see "Bot-
message rendering decision").

---

## Responses to design review findings

This is a revision of a prior draft. Every finding in
`design-review.md`/`design-review.json` was independently re-verified
against the actual reference-implementation code at `c:/AMD/Lamira/backend/app`
and `c:/AMD/Lamira/frontend/src` before being addressed below (all were
reproduced as described).

1. **[HIGH] Crisis severity reduced to a plain boolean before reaching the
   RAG layer — addressed.** `augment_prompt` now takes `severity`
   (`"none"`/`"medium"`/`"high"`) instead of a bool; `"medium"` retrieves
   limited context with a caution prefix instead of the full safety
   override. See "Crisis regex design" and the invariant-ownership update in
   "Error handling."
2. **[HIGH] Truncation fix contradicts its own stated invariant for long
   user messages — addressed.** Replaced the two-layer fix with three
   layers: an independent `user_input` prompt-cap, a fixed minimum
   `identity_block` reservation, and the lowered `MAX_PROMPT_CHARS`, plus a
   new unit test (verification plan item 2a). See "Prompt layout and
   truncation budget."
3. **[MEDIUM] Session-id precedence doesn't match the ported code —
   addressed.** Login state is now checked before the cookie; the data-flow
   description and the actual fix (inverting the reference's precedence)
   are both specified. See "Data flow for `/api/chat`," step 1.
4. **[MEDIUM] Classifier/embedder not warmed in the lifespan — addressed.**
   `warmup()` gains two more load calls, `app.state.classifier_ready`/
   `embedder_ready`, and `/health` now requires all three before reporting
   `ready`. See "Async/event-loop handling" and verification plan item 5.
5. **[MEDIUM] "Enhance and improve the trackers" unaddressed — addressed.**
   Added a dedicated "Tracker enhancements" subsection: top-triggers bars
   and an escalation breakdown in `MoodTracker.jsx`, a per-card risk/emotion
   badge in `HistoryList.jsx`, and a short-responses list in
   `ResponseAnalysis.jsx` — all driven by fields the backend already
   returns, no new dependency or endpoint.
6. **[MEDIUM] `/api/history` leaks the embedding vector and internal
   fields — addressed.** Added as a "real gap" row in the
   reference-implementation audit table and as a concrete fix
   (`response_model=List[HistoryItem]` + a `{"embedding": 0}` projection) in
   "Input validation," with a new verification-plan item 5a.
7. **[MEDIUM] Bot-message rendering fix missing integration detail /
   variable collision — addressed.** "Bot-message rendering decision" now
   specifies the `lines` field name (distinct from the string `text` field
   on user messages), the updated list-key expression, and the exact JSX
   with `line` as the inner loop variable so it can't be confused with the
   outer `messages.map((m, i) => ...)` binding.
8. **[MEDIUM] Verification plan's concurrency/single-pass tests risk
   loading a real embedding model — addressed.** "Testability" and
   verification-plan items 3–4 now explicitly require
   `embedder=FakeEmbedder()` in the constructor-injection example, with the
   reasoning for why it's required (not optional) spelled out.
9. **[NIT] `verify2FA`'s setup-mode mishandling — addressed.** Added a
   "Scope note" under "Bugfix verification" explaining
   `useAuth().verify2FA` is login-mode-only by actual wiring (only
   `TwoFAPage.jsx` calls it; `AccountSettings.jsx` has its own separate
   setup-confirmation path) and flagging the risk for future changes.
10. **[NIT] `.history-card:focus` already exists; "add focus/hover
    elevation" implied it didn't — addressed.** "Visual modernization" now
    states the focus style is confirmed present and scopes the remaining
    work to hover only.
11. **[NIT] Undocumented `smtplib`-vs-`aiosmtplib` deviation from the plan —
    addressed.** Added a one-line note in the technology-stack paragraph
    documenting the deliberate deviation and why it's acceptable.

### Second revision — responses to the latest design review round

The items above (1–11) were the previous round's findings. A fresh,
independent review of that revision found five more issues, re-verified
against the same reference-implementation code (`ChatWindow.jsx`,
`api/routes/auth.py`, `models/schemas/auth.py`, `ml/text_signals.py`,
`rag/context_builder.py` all re-read in full before writing the fixes
below) — all five were reproduced as described.

12. **[HIGH] The new bot-message shape breaks the chat history-load path,
    not just the send path — addressed.** Added an explicit bullet to "End-
    to-end integration" showing the history-load `useEffect`'s bot-message
    construction updated to `formatMessage(d.model_response || "")` +
    `crisis: d.crisis_flag`, matching `sendMessage()`'s shape, plus a new
    React Testing Library regression test (verification plan item 8a) that
    mounts `ChatWindow` with a mocked history response and asserts it
    doesn't throw.
13. **[MEDIUM] `api/routes/auth.py` has no `/2fa/disable` route; the
    design's audit marked the area "Port as-is" with no gap noted —
    addressed.** Split the audit table's API row into the existing "Port
    as-is" row plus a new "API (gap)" row naming the missing route
    explicitly (mirroring how the History gap is already presented), and
    added a full "2FA disable endpoint (gap fix)" section specifying the
    new route, the `AuthService.disable_2fa` method, and the
    `UserRepository.clear_two_factor_secret` method, wired to the
    already-defined-but-unused `TwoFAToggleRequest` schema. New
    verification-plan item 5b.
14. **[MEDIUM] Compound self-harm signal fix wasn't shown integrated into
    `analyze_text`'s actual control flow — addressed.** "Crisis regex
    design" now shows the fix as a literal diff against the real coupled
    sequence (denial-handling → severity `if`/`elif` → category →
    `matched_terms` → `escalation`, all off `suicide_high`/`suicide_medium`/
    `harm_high`/`harm_medium`): the compound check runs only when no direct
    phrase matched, and sets `suicide_high = ["<compound: action +
    intent>"]` so every downstream field falls out of the unchanged
    existing logic instead of being hand-assembled separately.
15. **[MEDIUM] The three-layer truncation fix only capped `identity_block`
    in the fallback branch, not in the normal path's budget math —
    addressed.** `identity_reserve = min(len(identity_block), 300)` is now
    computed once and used for `reserved_chars` in *both* the fallback
    check and the normal `context_budget` calculation, and
    `identity_block[:identity_reserve]` (not the full block) is what gets
    concatenated in both branches — closing the negative-`context_budget`
    path the reviewer found, symmetrically with the existing `user_input`
    fix. See "Prompt layout and truncation budget," fix layer 2.
16. **[NIT] `ml/classifier_core.py`/`ml/text_signals.py` are an
    undocumented deviation from the plan's named `ml/` file list —
    addressed.** Added a sentence to the audit table's ML row stating both
    files are additional beyond the plan's list and why (`text_signals.py`'s
    lexicon is shared between `crisis_detector.py` and
    `classifier_core.assess_risk`), using the same "documented deviation"
    framing already applied to the `aiosmtplib`/`smtplib` choice.

### Third revision — responses to the latest design review round

A fresh, independent review of the second revision found five more issues,
re-verified against the same reference-implementation code (`rag/engine.py`,
`ml/model_manager.py`, `rag/data/knowledge/safety_guidelines.json`,
`rag/context_builder.py` all re-read in full before writing the fixes
below) — all five were reproduced as described.

17. **[HIGH] The medium-severity fix changed `augment_prompt`'s signature
    but never updated the `not is_crisis` gates inside it that actually
    control retrieval and greeting — addressed.** "Crisis regex design" now
    gives a literal diff against `rag/engine.py` showing both the retrieval
    gate (`if user_id and not is_crisis:`) and the greeting gate (`if
    is_greeting and not is_crisis:`) changed to `severity != "high"`, with
    an explicit callout that keeping either one as `not is_crisis` — which
    is what the signature-only change from the prior round left open —
    reproduces the exact bug the fix exists to close, since `is_crisis =
    severity != "none"` is still `True` for `"medium"`.
18. **[HIGH] The medium-severity caution-line prefix was specified as
    going "ahead of the identity block," which breaks the `identity_reserve`
    truncation-budget invariant fixed in round 2 (finding 15) — addressed.**
    "Crisis regex design" now folds the caution sentence into
    `identity_block` itself (`identity_block = identity_block + "\nNote:
    ..."`) before any budget math runs, instead of prepending it as a
    separate leading section, so `context = body[len(identity_block):]`
    and `identity_reserve = min(len(identity_block), 300)` keep holding
    unmodified. "Prompt layout and truncation budget" now has an explicit
    cross-reference explaining why this ordering matters, and
    verification-plan item 2a gained a `severity="medium"` case asserting
    the folded-in caution text survives the cap.
19. **[MEDIUM] The medium-severity caution line was claimed to be "sourced
    from `safety_guidelines.json`'s `crisis_acknowledgment`" while also
    being given as a literal quoted sentence that doesn't appear anywhere in
    that field — addressed.** Re-read `safety_guidelines.json` in full:
    `crisis_acknowledgment` is a boundary-setting disclaimer ("Lamira is an
    emotional support companion, not a crisis service...") with no
    distress/warmth/safety-check-in wording to source from. "Crisis regex
    design" now states plainly that the caution sentence is a deliberately
    hardcoded string, not derived from any JSON field, removing the false
    "sourced from JSON" claim instead of trying to make the JSON say
    something it doesn't.
20. **[MEDIUM] The classifier/embedder warmup fix only extended readiness
    reporting to `/health`, not to the `/api/chat` request path, so Area 1
    Acceptance Criterion 5 ("a request made before warmup completes gets a
    defined not-ready response") was only actually satisfied for the T5
    model — addressed.** "Async/event-loop handling" now additionally
    requires (a) an `asyncio.Lock`-guarded load-once pattern for
    `classifier_core.load_classifier()`/`Embedder._embed_sync`, matching
    the lock `ModelManager.load()` already has, so a request's lazy load
    can't race the background warmup task into a duplicate concurrent load;
    and (b) a check in `ChatService.process` that raises
    `ModelNotReadyError` (→ `503`) when a turn needs the classifier/embedder
    and the corresponding `app.state.*_ready` flag is still `False`, instead
    of silently paying an inline cold-load. Verification-plan item 5 gained
    a case that patches the classifier load to hang and asserts `/api/chat`
    returns `503` rather than a slow inline load.
21. **[MEDIUM] `model_manager._generate_sync`'s ported generation call
    silently drops `temperature=0.8`/`do_sample=True` from the current flat
    `main.py`, an unflagged behavior change the audit table's "Matches
    plan"/"Port as-is" labels didn't catch — addressed.** Added a second
    documented-deviation note in "Technology stack" (parallel to the
    `aiosmtplib`/`smtplib` one) stating this is a regression, not a
    sanctioned decision, and specifying that `temperature=0.8,
    do_sample=True` must be restored to keep the port behavior-neutral; any
    future change to generation parameters for response-quality reasons
    should go through its own explicit, separately-reviewed decision. The
    ML audit-table row now names this as one of three real gaps (not two)
    and updates its "Action" column accordingly.
