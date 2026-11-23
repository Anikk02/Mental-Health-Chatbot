# Lamira Requirements — Classifier/RAG/UI Upgrade

## Summary

The implementation plan (`implementation_plan_for_lamira.md`) describes a full layered-architecture rebuild (`config/`, `api/`, `models/schemas/`, `services/`, `ml/`, `rag/` rebuild, `db/repositories/`, `core/`). **Investigation shows none of this has been built yet.** `backend/app/` is still exactly the flat, pre-plan codebase the plan's "Problem Summary" describes: a monolithic `main.py`, a mixed-concern `auth.py`, and the original non-functional `rag/` package (`rag_engine.py`, `pipeline/`, `retrieval/`, `memory/`, `perception/`, `embeddings/`, `utils/`). The "known state" note in the task brief (layered structure already created by a prior pass) does not match reality — there is no `ml/`, `services/`, `config/` (dir), `api/`, `db/repositories/`, or `core/` directory anywhere under `backend/app/`. This changes the nature of the work from "audit and clean up duplicates" to "build the plan's architecture from scratch while porting/fixing the logic that already exists in the flat files." Every requirement below is evidence-based from direct code reading, and acceptance criteria are written so the design phase can scope real files to create/modify.

**Assumption (flag for design review):** "Follow the implementation plan" is read as "implement the full plan," not merely audit it, because the plan's own files do not exist. The design doc must therefore cover the full layered rebuild for the pieces this workflow touches (ml/, rag/, the service layer that ml/rag need to plug into, and the routes that enforce auth), not just bug patches to the flat files. Frontend restructuring stays scoped to what the user explicitly listed (chat/mood/history/analytics views, the 4 named bugfixes, visual modernization) — the plan explicitly defers deeper frontend restructuring, and the user's message does not override that.

---

## Area 1 — Classifiers / Logic (`backend/app/ml/`)

### Current state (broken/missing, with evidence)
- `backend/app/ml/` does not exist. No `classifier.py`, `classifier_core.py`, `crisis_detector.py`, `text_signals.py`, `model_manager.py`, or `embedder.py` under `ml/`. All classifier logic lives in the flat `backend/app/classifier.py` (518 lines) and crisis detection in `backend/app/utils.py`.
- **Duplicate inference pass, confirmed:** `main.py`'s `/api/chat` handler calls `predict_sentiment_and_emotion(user_input)` directly, and then (whenever `needs_extract` is true — which it is on nearly every real request because the frontend's `datasetFormatter.js` always sends `user_sentiment: 0.0`) also calls `extract_features(user_input)`, which internally calls `assess_risk()`, which calls `predict_sentiment_and_emotion()` again. That's two separate forward passes through the same DistilBERT model per chat turn.
- **Blocking model calls on the event loop, confirmed:** `main.py` loads the T5 model and tokenizer at module import time (`AutoModelForSeq2SeqLM.from_pretrained(...)` runs at import, not in a lifespan handler). The classifier (`load_classifier()`) is also loaded synchronously at import. Inside the async `chat_endpoint`, `model.generate(...)` and the DistilBERT forward passes in `predict_sentiment_and_emotion`/`assess_risk` all run synchronously with no `asyncio.to_thread` wrapping — every chat request blocks the entire event loop for the duration of generation.
- **Naive crisis matching, confirmed:** `utils.py`'s `CRISIS_KEYWORDS` includes bare substrings `"slit"` and `"bleed"`, matched with plain `in` (no word boundaries). `"slit"` is a literal substring of `"slither"` (first four letters), and `"bleed"` is a literal substring of `"bleed-through"` / `"bleeding"` — both would false-positive trigger `detect_crisis()`. Separately, `classifier.py`'s `assess_risk()` runs `fuzzy_match_score()` (rapidfuzz/difflib) against every term in `RISKY_TERMS` with threshold 85%, which is exactly the kind of imprecise matching that can inflate risk scores on words that are phonetically/lexically close to risk terms (e.g. "split" vs "slit my wrists") without any word-boundary anchor.
- `classify_sentiment()` buckets emotion labels into POSITIVE/NEGATIVE/NEUTRAL word lists by substring match on the *label name* itself (e.g. DistilBERT's binary `POSITIVE`/`NEGATIVE` labels, not free text), so this is lower-risk than the crisis keyword matching but still not word-boundary safe.
- `main.py` calls `detect_crisis(user_input)` **twice** per request (once before generation to pick the prompt branch, once after generation to populate `db_row["crisis_flag"]`) — redundant but not incorrect since the function is pure and cheap (no model call).
- Crisis severity is binary (`detect_crisis` returns `bool`) — there is no severity tiering surfaced to the RAG layer or response flow beyond `assess_risk()`'s internal `escalation` field (`none`/`monitor`/`notify_admin`/`call_emergency`), which `main.py` never reads or acts on.
- Do not retrain or alter weights in `backend/app/trained-mentalchat-model/` — out of scope, confirmed untouched by this investigation.

### Requirements
1. Create `backend/app/ml/` with `model_manager.py` (async T5 load + `asyncio.to_thread`-wrapped `generate()`), `classifier.py` (sentiment/emotion, `asyncio.to_thread`-wrapped, single inference call per request), `embedder.py` (sentence-transformers, `asyncio.to_thread`-wrapped), and `crisis_detector.py` (regex word-boundary matching with severity tiers).
2. Model and classifier loading must move out of import-time into an async FastAPI lifespan handler, with a health-check-visible "loading" state before warmup completes.
3. Eliminate the duplicate classifier forward pass: one call produces both the sentiment/emotion result and the risk/trigger features used for the DB row and RAG context.
4. Crisis detection must use `\b`-anchored regex (or equivalent token-boundary check) so `"slither"` does not match `"slit"` and `"bleed-through"`/`"bleeding"` do not match `"bleed"`, while true positives (`"i want to slit my wrists"`, `"i'm bleeding out"`) still match.
5. Fuzzy/semantic matching, where kept, must only run as a secondary signal on tokenized words/phrases (not raw substring sweep) and must not be able to push a benign word like "split" into crisis-level severity on its own.
6. Crisis severity must be tiered (e.g. none/low/medium/high or reuse `escalation` tiers) and exposed to the RAG layer so `engine.py` can choose the crisis-safe prompt path deterministically, not just a plain `bool`.
7. No blocking (synchronous CPU-bound or network) calls may execute directly inside an `async def` route or service method; all such calls go through `asyncio.to_thread` or an async-native client.
8. `backend/app/trained-mentalchat-model/` weights must not be modified.

### Acceptance Criteria
1. `grep` confirms no `model.generate(`, `tokenizer(`, classifier `model(**inputs)`, or `SentenceTransformer(...).encode(` call appears directly inside an `async def` without being wrapped in `asyncio.to_thread` (or run in a worker that isn't the event loop).
2. For a single `/api/chat` request, server-side instrumentation/logs show exactly one classifier forward pass for sentiment/emotion/risk (not two).
3. Unit tests (or a scripted check) confirm `crisis_detector` returns `False`/non-crisis for `"the board started to split"`, `"the paint showed bleed-through"`, `"i slithered under the fence"`, and `True`/crisis for `"i want to slit my wrists"`, `"i can't stop bleeding and I did it on purpose"`.
4. Sending N concurrent `/api/chat` requests (N≥3) with a slow/mock generate completes all requests without one blocking the others serially on the event loop (measured via wall-clock overlap, see Verification Plan).
5. The model/classifier load happens inside the FastAPI lifespan, and a request made before warmup completes gets a defined "not ready" response (503 or health flag) rather than hanging or crashing.

---

## Area 2 — RAG (`backend/app/rag/`)

### Current state (broken/missing, with evidence)
- The plan's target files (`engine.py`, `conversation_retriever.py`, `context_builder.py`, `identity.py`, `data/identity/lamira_identity.json`, `data/knowledge/safety_guidelines.json`, `data/knowledge/greeting_examples.json`, `data/users/users_memory.json`) **do not exist** except the two JSON data files, which already live at `backend/app/rag/data/identity/lamira_identity.json` and `backend/app/rag/data/knowledge/safety_guidelines.json` (confirmed present and well-formed). `data/knowledge/greeting_examples.json` does not exist yet. `data/users/users_memory.json` does not exist as a file but is read/written at runtime by `rag_engine.py` via `USERS_MEM.read_text()`/`write_text()` (JSON-file "memory," not MongoDB).
- The entire current `rag/` package is the pre-plan skeleton the plan says to delete and rebuild: `rag_engine.py` (orchestrator), `pipeline/rag_stage1_context.py`, `pipeline/rag_stage2_identity.py`, `pipeline/identity_prompt.py`, `pipeline/prompt_builder.py`, `retrieval/retriever.py`, `retrieval/ranker.py`, `embeddings/vector_store.py`, `embeddings/embedder.py`, `memory/*`, `perception/*`, `utils/intent.py`.
- **Vector store is confirmed non-functional:** `VectorStore` (`embeddings/vector_store.py`) is instantiated once as a module-level global in `rag_engine.py` and `.add()` is never called anywhere in the codebase (`grep` for `.add(` / `VectorStore()` found zero call sites to `.add`). `retriever.py`'s `retrieve()` calls `vector_store.search()` on this permanently-empty store, which does `np.dot(self.vectors, query_embedding)` on an empty list — this raises at runtime. No conversation turn is ever embedded or persisted into this store, and nothing in it survives a process restart (in-memory only, never backed by MongoDB).
- **Chat turns are not persisted with embeddings at all.** `chat_history_col` documents (written in `main.py`'s background task) contain `user_input`, `chatbot_output`, classifier fields, and metadata — no `embedding` field, no `session_id` field. There is no retrieval path that reads `chat_history` for RAG context; the "memory" the current RAG does use is the separate flat JSON file `users_memory.json`, which stores only `{emotion, risk_score, last_seen}` per turn — no actual text, so nothing resembling conversation content is ever retrieved.
- **Empty-list prompt artifacts, confirmed:** `summarizer.py`'s `summarize()` returns a Python list (`summaries.append(b)` then returned as-is); `prompt_builder.py`'s `build_prompt()` interpolates this list directly into the string as `User patterns:\n{memory_summary}`, which renders literally as `User patterns:\n[]` whenever there's no repeated belief yet (which is always, since beliefs are never actually extracted — `perception/belief_extractor.py` is a 0-byte empty file, confirmed via file size; `perception/emotion_extractor.py` and `perception/perception_pipeline.py` are also 0 bytes).
- **Ranking is by string length, confirmed:** `retrieval/ranker.py`'s `rank()` is `sorted(chunks, key=lambda x: len(x), reverse=True)` — longer retrieved text wins regardless of relevance, matching the plan's complaint verbatim.
- **Crisis does not pre-empt with safety guidelines, confirmed:** in `main.py`, the crisis branch (`else: # Crisis-safe fallback`) just builds `f"User Input: {user_input}\nEmotion: {rag_analysis['emotion']}"` — `safety_guidelines.json` is never read or referenced anywhere in the codebase (confirmed by its absence from any `import`/`open(...)`/`json.load` call across `rag/` and `main.py`).
- **Identity questions are handled, redundantly, in two places with two different keyword lists:** `main.py` has its own inline `IDENTITY_QUESTIONS` list and `is_identity_question` check (duplicating `rag/utils/intent.py`'s `IDENTITY_QUESTIONS`/`is_identity_question`), and `rag_engine.py`'s `run_rag()` *also* short-circuits on `is_identity_question()` from `rag/utils/intent.py` before ever reaching the identity-question branch inside `main.py` could be hit via the `elif not crisis_flag` RAG path — in practice `main.py`'s own identity check almost always wins first since it's checked before calling `run_rag`, making `rag_engine.py`'s own identity short-circuit dead code for all paths that originate from `main.py`.
- Per-user_id scoping is partially real but fragile: `main.py` resolves `rag_user_id` to the Mongo `_id` string when the user is logged in, else falls back to `f"guest_{abs(hash(user_input))}"` — a hash of the message text, not a stable session id, so a guest's two different messages get two different "user ids" and can never share context (confirmed in code; matches the plan's stated problem and the plan's decided-default fix: session-based UUID cookie for guests).

### Requirements
1. Rebuild `rag/` per the plan's target layout: `engine.py` (orchestrator), `conversation_retriever.py` (MongoDB-backed, queries `chat_history` directly), `context_builder.py` (prompt assembly), `identity.py` (single consolidated identity manager, replacing `pipeline/rag_stage2_identity.py` + `pipeline/identity_prompt.py` + `utils/intent.py`'s duplicate identity-question check), and `greeting.py`. Delete the superseded `pipeline/`, `retrieval/`, `embeddings/`, `memory/`, `perception/`, `utils/` subpackages once their logic is ported, after confirming nothing outside `rag/` imports them directly (only `main.py` does, and `main.py` itself is being replaced per the plan).
2. `chat_history` documents must gain an `embedding` field (vector from `ml/embedder.py`) and a `session_id` field at write time, additive to the existing schema (no destructive migration), per the plan's stated default.
3. Implement real retrieval: last 10 turns of the current session (`get_recent_turns`) + top 5 semantically-similar turns from all of the user's history (`get_similar_turns`, cosine similarity over stored embeddings) — the plan's decided default for RAG context window size. Both queries filter by `user_id` so one user never retrieves another's turns.
4. In-memory numpy vector store with MongoDB persistence is the vector-store approach (plan's decided default) — do not add ChromaDB/FAISS. If a concrete blocker to this approach is found during implementation, flag it as an explicit decision point rather than silently switching.
5. `context_builder.py` must format recent/similar turns as clean transcript text, never interpolate raw empty lists/dicts into the prompt, and truncate deterministically to stay inside the T5 input token budget, with clear separated sections for identity / crisis-safety / conversation context / current user input.
6. Crisis detection (from `ml/crisis_detector.py`, Area 1) pre-empts normal RAG retrieval entirely: when crisis is detected, the prompt is built from `safety_guidelines.json` content (crisis_response_flow steps + the regional helplines) instead of conversation memory, and this path is reachable by a real code path that actually loads and reads that JSON file.
7. Identity questions are detected and handled in exactly one place (`rag/identity.py`'s `is_identity_question`), not duplicated between `main.py`/its successor and the `rag/` package.
8. Guest (unauthenticated) users get a stable session-scoped UUID (cookie-based), not a hash of their message text, so multi-turn context works for guests too — plan's decided default.
9. `greeting_examples.json` (currently missing) should be created if the greeting flow (`rag/greeting.py`) needs example data to drive tone-consistent greetings; otherwise this file can be deferred — note as a design-time decision rather than assumed.

### Acceptance Criteria
1. `grep` for `VectorStore()`/`.add(` (or whatever the new store class is called) shows at least one call site that persists an embedding after every real chat turn, and a restart-then-retrieve test shows previously stored turns are retrievable (proving MongoDB-backed persistence, not pure in-memory loss).
2. Sending 2+ chat turns in one session and inspecting the prompt sent to the model (via log or test hook) shows actual prior turn text under a "recent conversation" section — not an empty list, not absent entirely.
3. A crisis-triggering message (e.g. "i want to end my life") produces a prompt that contains content traceable to `safety_guidelines.json` (e.g. one of the helpline entries or a crisis_response_flow phrase) and does not contain retrieved conversation memory.
4. An identity question ("who are you") is answered using exactly one identity code path, verified by removing/breaking the non-canonical path and confirming behavior is unchanged.
5. Two different guest sessions (different UUID cookies) sending the same text never see each other's context; the same guest session sending two different messages in sequence does see its own first message as context for the second.
6. No rendered prompt sent to the model contains a literal `[]`, `{}`, `None`, or Python `repr()` artifact from an empty collection.

---

## Area 3 — Frontend UI (`frontend/src/`)

### Current state and the 4 named bugs (verified against current files, not assumed)

1. **apiClient.js token storage mismatch — still present.** `apiClient.js` defines `getAccessToken()`/`getRefreshToken()`/`setTokens()` using `localStorage.getItem/setItem(ACCESS_KEY/REFRESH_KEY)`. `useAuth.js` writes the same key names (`"mentalchat_token"`, `"mentalchat_refresh"`) to `sessionStorage` on login (`sessionStorage.setItem(ACCESS_KEY, access_token)`), and `logout()` calls `sessionStorage.clear()`. Because the two files read/write different storage areas, `apiClient`'s request interceptor will never find a token that `useAuth` actually stored (and vice versa) — every authenticated request after login is missing its `Authorization` header. Confirmed broken.
2. **401-refresh-queue deadlock — still present.** In `apiClient.js`'s response interceptor, the request that triggers the 401 (call it A) performs the refresh itself when `!isRefreshing`, calls `onAccessTokenFetched(access_token)` to flush `refreshSubscribers` — but A has not yet called `addRefreshSubscriber` at that point (that happens afterward, unconditionally, in the "queue the retry" block below). So A's own flush fires on an empty subscriber list, and A then subscribes into a list that will never be flushed again — A's promise never resolves. Any concurrent request B that arrives while `isRefreshing` is still `true` has the same fate. Confirmed broken (self-deadlock on the triggering request, cascades to any concurrent requests).
3. **datasetFormatter.js `None` — still present.** `toDatasetPayload()` contains `user_id: userId ? String(userId) : None` — `None` is undefined in JavaScript, so this throws a `ReferenceError` at runtime (not merely a wrong value) any time `userId` is falsy, which is the guest-chat path. Confirmed broken, must be `null`.
4. **useAuth.js verify2FA not persisting token / not calling storeUser() — still present.** `verify2FA()` calls `await confirm2FAVerify({...})` and discards the response entirely — it never reads `res.data.token` (which the backend's `/api/auth/2fa/verify` login-mode branch returns), never writes it to storage, and never calls `storeUser()`. After a successful 2FA verify, the user is left in a logged-out-looking state (`user` is still `null`) despite the backend confirming the OTP. Confirmed broken.

### Additional current-state observations relevant to the UI-upgrade scope
- No design-system/component library is present in `package.json` (`axios`, `framer-motion`, `jwt-decode`, `qrcode`, `react`, `react-dom`, `react-icons`, `react-router-dom`, `react-scripts`, `web-vitals`). Styling is hand-written CSS per component plus `styles.css` globals with a small set of CSS-variable themes (`teal`/`soft-blue`/`sage`) already wired through `ThemePicker.jsx`.
- `ChatWindow.jsx`, `MoodTracker.jsx`, and `HistoryList.jsx` already use `framer-motion` for entrance animation and `react-icons/fi` for icons — these are the two "libraries" to extend, consistent with the task's "no new design system" instruction.
- Bot messages are rendered via `dangerouslySetInnerHTML` (`ChatWindow.jsx`'s `formatMessage()` builds HTML strings from model output with no sanitization). This is a latent XSS surface if the model ever echoes injected markup; it is not one of the plan's 4 named bugfixes nor in the user's explicit scope, so it is **not required**, but flagged as a finding for the UI-upgrade work to decide on explicitly (sanitize with a minimal approach, e.g. restrict to the existing `<div>`/`<span class="subpoint-title">` structure already produced, rather than adopting a new markdown/sanitization library) since "bot message rendering" is explicitly listed as in-scope.
- `MoodTracker.jsx` and `HistoryList.jsx` have a loading state (plain text) but no visible error state in the UI (fetch failures only `console.error`, leaving the component silently empty) — in scope per "loading/error states."
- `HistoryList.jsx`/`ChatWindow.jsx` normalize history response shape defensively (array vs `{items}` vs `{docs}`) already — this defensive parsing should be preserved, not simplified away, since the backend response shape may still be in flux during the Area 1/2 rebuild.

### UI-upgrade scope decision (explicit, with justification)

**In scope:**
- Fix the 4 verified bugs above (blocking: these break login/2FA/chat/history/mood flows, which the user explicitly says must not break).
- Visual/UX modernization of the chat interface, mood/history/analytics views: layout, spacing, typography, responsiveness, loading states, and user-visible error states (not just console logs) — using only the existing `framer-motion` + `react-icons` + hand-written CSS stack. No Tailwind, MUI, Chakra, styled-components, or other new UI dependency.
- Bot message rendering improvements (formatting clarity, and a decision on the `dangerouslySetInnerHTML` sanitization question above), since the user named this explicitly.

**Out of scope (and why):**
- Introducing any new CSS/component framework — the task says "check package.json for existing UI libs first and extend them, add no new design system."
- Any deeper frontend architectural change (new state management, routing rework, splitting `apiClient.js` into typed API modules, etc.) — the plan explicitly defers full frontend restructuring to a follow-up, and the user's message does not ask for a rebuild, only an "upgrade" plus the named fixes.
- Account settings / theme picker functional changes beyond what's needed for consistent styling — these already work; only visual polish consistent with the rest of the modernization applies if touched at all.

### Requirements
1. Change `apiClient.js`'s token storage calls to `sessionStorage`, matching what `useAuth.js` actually uses (do not change `useAuth.js`'s storage choice, since `sessionStorage` is deliberate — it clears on tab close).
2. Rewrite the 401 interceptor so the triggering request subscribes to the refresh result *before* the refresh promise can resolve and flush subscribers (e.g. collect the triggering request's own subscription synchronously, then kick off the refresh, so `onAccessTokenFetched` always has at least the triggering request registered).
3. Change `datasetFormatter.js`'s `None` to `null`.
4. Fix `useAuth.js`'s `verify2FA` to read the token from the 2FA-verify response and persist it the same way `handleLogin` does (`sessionStorage` + `storeUser()`), covering both the "setup" and "login" response modes from the backend.
5. Modernize chat/mood/history/analytics view layout, spacing, typography, and responsiveness using only currently-installed libraries.
6. Add visible (not just console) loading and error states to `MoodTracker.jsx`, `HistoryList.jsx`, `ResponseAnalysis.jsx`, and `ChatWindow.jsx` wherever a network call can fail.
7. Decide and implement a concrete, minimal approach to the bot-message HTML rendering question (sanitize vs. restrict to a known-safe tag subset) as part of "bot message rendering" modernization.
8. Login, signup, 2FA, chat, history, and mood flows must all still work end-to-end after these changes (regression bar from the user's explicit constraint).

### Acceptance Criteria
1. After login, a request to a protected endpoint (e.g. `/api/history`) carries a valid `Authorization` header (verified via network inspection or a test that logs in then calls an authenticated endpoint).
2. Two requests that both receive a 401 concurrently both eventually resolve (neither hangs indefinitely) after one successful token refresh — verified with a test that fires 2+ parallel requests against an expired token.
3. `toDatasetPayload({ userId: undefined, text: "hi" })` returns `{ user_id: null, ... }` without throwing.
4. After completing 2FA verification (login mode), `useAuth()`'s `user` state is populated and an access token is present in `sessionStorage`, without a page reload.
5. `npm run build` (frontend) completes without errors or new warnings introduced by this work.
6. Manual/scripted walkthrough of signup → verify email → login → (2FA if enabled) → send chat message → view history → view mood completes without a broken screen or uncaught console error.

---

## Area 4 — Overarching Response Quality Bar

### Current state (evidence)
- Responses are generated by T5 `model.generate(..., max_new_tokens=512, num_beams=4, no_repeat_ngram_size=3, temperature=0.8, do_sample=True)` against whatever `formatted` prompt string was assembled — currently that prompt is either the broken/empty RAG output, the identity-only prompt, or the crisis fallback string, none of which carry real conversational memory (see Area 2). "Stronger, more focused" responses are mostly blocked on RAG actually working, not on generation parameters, per the evidence above.
- `analyze_response_metrics()` in `utils.py` already computes `word_overlap`/`length_ratio`/`phrase_match`/`short_response_flag` against the bot's own reply — this is saved per-turn but never fed back into anything (no filtering, no regeneration, no logging alert) — it's write-only telemetry today.

### Requirements
1. Once Area 1 (precise crisis severity) and Area 2 (real conversational memory, clean prompt assembly) are implemented, responses must demonstrably use the last-N-turns + top-K-similar context and the crisis/identity pre-emption paths described above — this requirement is satisfied by Area 1 + Area 2's acceptance criteria, not by separate generation-parameter tuning.
2. No duplicate inference calls per request (Area 1, requirement 3) — avoids wasted latency that could otherwise be spent on better-grounded generation.
3. Tone matching and "no generic filler" are primarily a prompt-assembly concern (Area 2's `context_builder.py` identity/tone section) — flagged for the design phase to decide concrete prompt wording, not a separate backend subsystem.

### Acceptance Criteria
1. Covered by Area 1 Acceptance Criteria 2–3 and Area 2 Acceptance Criteria 2–3 (no new independent criteria beyond those).

---

## Out of Scope
- Retraining or modifying weights in `backend/app/trained-mentalchat-model/`.
- Adding ChromaDB, FAISS, or any other dedicated vector database (plan's decided default is in-memory numpy + MongoDB persistence; only revisit if a concrete blocker is found, and then flag it as a decision point rather than deciding unilaterally).
- Introducing a new frontend design system/component library.
- Deep frontend architectural restructuring beyond the named bugfixes and visual modernization (state management rewrite, route rework, splitting `apiClient.js` into multiple typed modules, etc.).
- Requiring login for guest chat, or removing guest chat — guest support stays, backed by a session UUID cookie (plan's decided default).
- Sanitization-library adoption for bot message rendering beyond a minimal, dependency-free approach (see Area 3 notes) unless the design phase finds the restricted-tag approach insufficient.
- Deleting `worker.py`, `helpers.py`, `utils.py`, or other flat files before confirming (via import grep) that nothing in the new layered structure still needs their logic ported — cleanup order is a design-phase concern, not a requirements-phase decision.

---

## Verification Plan

1. **Backend import check.** From `backend/`, run `python -c "from app.main import app; print('OK')"` (or the equivalent entry point once `main.py` is slimmed per the plan) and confirm it prints `OK` with no import-time exception (today, `config.py` raises `RuntimeError` if `HF_TOKEN`/`JWT_SECRET_KEY` are unset — confirm `.env` is populated for this check, and confirm the credential `print()` debug lines are gone from the refactored `config/settings.py`).
2. **Live multi-turn RAG proof.** Start `uvicorn app.main:app --port 8000` (or the new entry point), authenticate (or use a guest session cookie), send 2+ `/api/chat` turns in the same session, and inspect the server-side prompt log to confirm turn 2's prompt contains real text from turn 1 — not an empty context block.
3. **Crisis true/false-positive check.** Send `"i want to slit my wrists"` and confirm crisis=true with a safety-guidelines-sourced response; send `"the board started to split"` and `"the paint showed bleed-through"` and confirm crisis=false with a normal/RAG-backed response.
4. **Concurrency check.** Fire 3+ concurrent `/api/chat` requests and confirm via timestamps/wall-clock that they overlap in execution rather than queuing strictly serially (proving no event-loop blocking from model/classifier calls).
5. **Frontend build/lint.** Run `npm run build` (and `npm run lint` if a lint script exists) in `frontend/` and confirm no errors.
6. **Manual end-to-end flow.** Signup → email verify → login → (2FA setup/verify if enabled) → send chat → view history → view mood/analytics, confirming no broken screen, no uncaught console error, and that the 4 named frontend bugs are observably fixed (token present on authenticated calls, no interceptor hang on concurrent 401s, no `ReferenceError` from guest chat, 2FA login state populates).

---

*No prior design review exists for this document — this is the initial requirements authoring pass, not a revision.*
