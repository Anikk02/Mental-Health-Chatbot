# LAMIRA Full Architecture Redesign & RAG Pipeline Rebuild

## Problem Summary

The LAMIRA mental health chatbot backend suffers from three systemic issues:

1. **No separation of concerns** — A single 512-line `main.py` is simultaneously an HTTP controller, database client, AI runtime engine, prompt engineer, and analytics processor. `auth.py` similarly mixes routing, business logic, and raw DB queries.
2. **Synchronous blocking in async context** — PyTorch T5 inference (`model.generate`), DistilBERT classification, and SentenceTransformer embedding all execute synchronously on the asyncio event loop, freezing the entire server for every request.
3. **RAG pipeline is completely non-functional** — The vector store is always empty (nothing calls `.add()`), causing a `ValueError` crash on every invocation. No conversation text is ever stored in RAG memory. The system silently falls back to a basic prompt on every single chat request.

---

## User Review Required

> [!IMPORTANT]
> **Scope clarification**: This plan restructures the **entire backend** and **redesigns the RAG pipeline from scratch**. The frontend has critical bugs (auth token storage mismatch, 2FA flow broken, XSS vulnerability) but full frontend restructuring is deferred to a follow-up. **This plan includes targeted frontend fixes** for the token storage mismatch and the `None` crash only, since they directly break the auth flow that the backend depends on.

> [!WARNING]
> **Data migration**: The MongoDB document schema for `chat_history` will gain new fields (`embedding` vector, `session_id`). Existing documents remain readable — new fields are additive. No destructive migration is needed.

> [!IMPORTANT]
> **Model loading**: The current code loads the T5 model at module import time (line 62-83 of `main.py`). The new design defers this to FastAPI's async lifespan handler. This means the model loads **after** the server starts accepting connections (with a health check returning "loading" during warmup). This is the correct pattern for production deployments.

---

## Open Questions

> [!IMPORTANT]
> **Vector store backend**: The current plan uses an in-memory numpy vector store with MongoDB persistence (embeddings stored alongside chat documents). This is the simplest approach that actually works. Should we instead integrate a dedicated vector DB (ChromaDB, FAISS) for better scalability? The MongoDB approach is recommended for now since you're already using MongoDB and it avoids adding another dependency.

> [!IMPORTANT]
> **RAG context window size**: How many past conversation turns should be retrieved for context? The plan defaults to the **last 10 turns from the current session** + **top 5 semantically similar turns from all history**. Is this appropriate for your use case?

> [!IMPORTANT]
> **Guest user handling**: Currently, guest users get a hash-of-input as their ID, making multi-turn conversation impossible. The plan proposes using a session-based UUID cookie for guests. Is guest chat support still needed, or should we require login?

---

## Proposed Changes

The new backend follows a **layered architecture**:

```
API Layer (routes/)          ← HTTP concerns only: validation, auth, response formatting
    ↓
Service Layer (services/)    ← Business logic orchestration, async wrappers for ML
    ↓
Repository Layer (db/repos/) ← Database access, MongoDB queries & aggregations
    ↓
ML Layer (ml/)               ← Model loading, inference, embeddings (isolated)
    ↓
RAG Layer (rag/)             ← Conversation context retrieval & prompt assembly
```

```mermaid
graph TB
    subgraph "API Layer"
        A1[routes/chat.py]
        A2[routes/auth.py]
        A3[routes/history.py]
        A4[routes/mood.py]
        A5[routes/analysis.py]
    end

    subgraph "Service Layer"
        S1[ChatService]
        S2[AuthService]
        S3[AnalyticsService]
        S4[MailService]
    end

    subgraph "ML Layer"
        M1["ModelManager (async T5 inference)"]
        M2["Classifier (sentiment and emotion)"]
        M3["Embedder (sentence-transformers)"]
        M4["CrisisDetector (regex word-boundary)"]
    end

    subgraph "RAG Layer"
        R1["RAGEngine (orchestrator)"]
        R2["ConversationRetriever (MongoDB + vector search)"]
        R3["ContextBuilder (prompt assembly)"]
        R4["IdentityManager (persona injection)"]
    end

    subgraph "Repository Layer"
        D1[UserRepository]
        D2[ChatRepository]
        D3[AuthTempRepository]
    end

    A1 --> S1
    A2 --> S2
    A3 & A4 & A5 --> S3
    S1 --> M1 & M2 & M4 & R1
    S2 --> S4
    R1 --> R2 & R3 & R4 & M3
    S1 & S2 & S3 --> D1 & D2 & D3
    R2 --> D2
```

---

### 1. Configuration & Core Infrastructure

#### [MODIFY] [config.py](file:///c:/AMD/Lamira/backend/app/config.py) → Split into `config/`

Current `config.py` raises `RuntimeError` at import time and prints credentials to stdout.

#### [NEW] `config/__init__.py`
- Re-exports `settings` for backward compatibility.

#### [NEW] `config/settings.py`
- Pydantic `BaseSettings` class with `model_config = SettingsConfigDict(env_file=".env")`.
- All env vars as typed fields with defaults and validators.
- No import-time crashes — validation happens when `Settings()` is instantiated.
- No credential printing.

#### [NEW] `config/constants.py`
- Static constants: collection names, default limits, model parameters.

---

### 2. Database Layer (Repository Pattern)

#### [MODIFY] [db.py](file:///c:/AMD/Lamira/backend/app/db.py) → Split into `db/`

Current `db.py` exposes raw global collection handles. No file uses `Depends(get_db)`.

#### [NEW] `db/__init__.py`
- Exports `get_database` async dependency.

#### [NEW] `db/connection.py`
- `AsyncIOMotorClient` with connection pooling.
- FastAPI dependency `get_database()` for proper DI.
- Connection health check function.

#### [NEW] `db/repositories/__init__.py`

#### [NEW] `db/repositories/user_repo.py`
- `UserRepository` class:
  - `find_by_id(uid)`, `find_by_username(username)`, `find_by_email(email)`
  - `resolve_user(identifier)` — consolidated user resolution (currently duplicated 4 times across `main.py` and `auth.py`)
  - `create(doc)`, `update(uid, fields)`

#### [NEW] `db/repositories/chat_repo.py`
- `ChatRepository` class:
  - `save_message(doc)` — async insert with embedding vector
  - `get_history(user_id, limit, sort)` — paginated history
  - `get_recent_session_turns(user_id, session_id, limit)` — for RAG context
  - `search_by_embedding(user_id, embedding, top_k)` — vector similarity search using in-memory cosine similarity over stored embeddings
  - `get_mood_aggregation(user_id, limit)` — MongoDB `$group/$avg` pipeline (replaces 50 lines of Python Counter loops in current `main.py`)
  - `get_response_analysis(user_id, limit)` — MongoDB aggregation pipeline

#### [NEW] `db/repositories/auth_temp_repo.py`
- `AuthTempRepository` class:
  - `store_token(user_id, purpose, token_hash, ttl_hours)`
  - `find_token(purpose, token_hash)`
  - `delete_token(doc_id)`
  - `delete_by_token(token_hash)`
  - Tokens are **hashed (SHA-256) before storage** — fixes plaintext secret storage vulnerability.

---

### 3. ML Layer (Isolated Model Management)

#### [MODIFY] [classifier.py](file:///c:/AMD/Lamira/backend/app/classifier.py) → Split into `ml/`

Current `classifier.py` (518 lines) mixes model loading, caching, sentiment analysis, risk assessment, fuzzy matching, and feature extraction.

#### [NEW] `ml/__init__.py`

#### [NEW] `ml/model_manager.py`
- `ModelManager` class:
  - `async load()` — loads T5 model in lifespan, not at import time
  - `async generate(prompt, max_tokens, **kwargs)` — wraps `model.generate()` in `asyncio.to_thread()` to prevent event loop blocking
  - `is_ready` property for health checks
- Singleton pattern via FastAPI dependency injection.

#### [NEW] `ml/classifier.py`
- Refactored from current `classifier.py`:
  - `SentimentClassifier` class with lazy model loading
  - `async predict(text)` — wrapped in `asyncio.to_thread()`
  - `async extract_features(text)` — single call, no duplicate inference passes (current `main.py` runs `extract_features` then `predict_sentiment_and_emotion` separately, duplicating the neural network forward pass)

#### [NEW] `ml/embedder.py`
- `Embedder` class (refactored from `rag/embeddings/embedder.py`):
  - `async embed(texts: list[str]) -> np.ndarray` — wrapped in `asyncio.to_thread()`
  - Lazy model loading with `sentence-transformers/all-MiniLM-L6-v2`

#### [NEW] `ml/crisis_detector.py`
- `CrisisDetector` class:
  - Uses **regex word-boundary matching** (`\b` patterns) instead of naive substring `in`
  - Fixes false positives: `"split"` no longer triggers `"slit"`, `"bleed-through"` no longer triggers `"bleed"`
  - `detect(text) -> CrisisResult` with severity level and matched terms

---

### 4. RAG Pipeline (Complete Redesign)

#### [DELETE] Entire current `rag/` directory

The current RAG is a non-functional skeleton: empty vector store crashes with `ValueError` on every invocation, no conversation text is ever stored, perception modules are 0-byte empty files, ranking uses string length instead of relevance. It must be rebuilt from scratch.

#### [NEW] `rag/__init__.py`
- Exports `RAGEngine`.

#### [NEW] `rag/engine.py` — **Core RAG Orchestrator**
```python
class RAGEngine:
    """Retrieval-Augmented Generation for conversation context."""

    async def augment_prompt(
        self,
        user_id: str,
        session_id: str,
        user_input: str,
        analysis: dict,
        is_crisis: bool
    ) -> str:
        """
        Build an augmented prompt by:
        1. Retrieving recent session turns (last N from current conversation)
        2. Retrieving semantically similar past turns (from all history)
        3. Loading identity/persona
        4. Assembling final prompt with context
        """
```
- If crisis detected: returns safety-focused prompt with crisis resources (from `safety_guidelines.json`), no memory retrieval.
- If identity question: returns identity-focused prompt.
- Otherwise: retrieves conversation context and builds augmented prompt.

#### [NEW] `rag/conversation_retriever.py` — **MongoDB-Backed Retrieval**
```python
class ConversationRetriever:
    """Retrieves relevant past conversation context from MongoDB."""

    async def get_recent_turns(self, user_id, session_id, limit=10) -> list[Turn]:
        """Get the last N turns from the current session (recency-based)."""

    async def get_similar_turns(self, user_id, query_embedding, top_k=5) -> list[Turn]:
        """Get semantically similar past turns via cosine similarity."""
```
- Queries `chat_history` collection directly (not a separate JSON file).
- Uses embeddings stored in chat documents for similarity search.
- Filters by `user_id` — user A never sees user B's context.
- Returns structured `Turn` objects with user input + bot response + metadata.

#### [NEW] `rag/context_builder.py` — **Prompt Assembly**
```python
class ContextBuilder:
    """Assembles the final augmented prompt from retrieved context."""

    def build(
        self,
        identity_block: str,
        recent_turns: list[Turn],
        similar_turns: list[Turn],
        user_input: str,
        emotion: str,
        is_crisis: bool
    ) -> str:
```
- Formats recent turns as a conversation transcript.
- Formats similar turns as relevant context snippets.
- Handles empty context gracefully (no `User patterns:\n[]` in prompt).
- Respects token limits (truncates context if too long for T5's input window).

#### [NEW] `rag/identity.py` — **Consolidated Identity Management**
- Merges current `identity_prompt.py`, `rag_stage2_identity.py`, and `lamira_identity.json` logic.
- Single `IdentityManager` class:
  - `load()` — reads `lamira_identity.json` once at startup
  - `get_identity_block()` → formatted identity system prompt
  - `get_identity_response(question)` → for identity questions
  - `is_identity_question(text)` → single location for this check (currently duplicated in `main.py` lines 118-129 and `rag/utils/intent.py`)

#### [KEEP] `rag/data/lamira_identity.json`
#### [KEEP] `rag/data/safety_guidelines.json` — **now actually loaded and used** in crisis prompts

---

### 5. Service Layer (Business Logic)

#### [NEW] `services/__init__.py`

#### [NEW] `services/chat_service.py`
- `ChatService` class — orchestrates the entire chat flow:
  1. Resolve user identity (via `UserRepository`)
  2. Run classification & crisis detection (via `ml/` — all async)
  3. Run RAG augmentation (via `rag/engine.py`)
  4. Generate response (via `ModelManager` — async)
  5. Compute metrics
  6. Save to DB with embedding (via `ChatRepository`, background task)
- **No direct DB access, no raw Motor queries, no model loading.**

#### [NEW] `services/auth_service.py`
- `AuthService` class:
  - `signup()`, `login()`, `refresh()`, `logout()`
  - `verify_email()`, `request_password_reset()`, `confirm_password_reset()`
  - `setup_2fa()`, `verify_2fa()`
  - All token hashing happens here.
  - Rate limiting extracted to middleware.

#### [NEW] `services/analytics_service.py`
- `AnalyticsService` class:
  - `get_mood_stats(user_id)` — delegates to MongoDB aggregation pipeline in `ChatRepository`
  - `get_response_analysis(user_id)` — delegates to MongoDB aggregation pipeline
- **No Python Counter loops** — all aggregation done in MongoDB.

#### [NEW] `services/mail_service.py`
- `MailService` class:
  - `async send_email(to, subject, body)` — uses `aiosmtplib` instead of blocking `smtplib`
  - Proper error propagation (no silent swallow).

---

### 6. API Layer (Thin Route Handlers)

#### [MODIFY] [main.py](file:///c:/AMD/Lamira/backend/app/main.py) → Slim app factory

New `main.py` (target: ~50 lines):
- Creates `FastAPI` app with async lifespan handler
- Registers CORS middleware
- Includes route routers
- Lifespan loads ML models and warms up services

#### [NEW] `api/__init__.py`

#### [NEW] `api/deps.py` — **Shared Dependencies**
- `get_current_user()` — JWT auth dependency (moved from `auth.py` line 437)
- `get_current_user_optional()` — for endpoints that work with or without auth
- `get_db()` — database dependency
- `get_chat_service()`, `get_auth_service()`, etc. — service dependencies

#### [NEW] `api/middleware.py`
- Rate limiting as proper FastAPI middleware (not per-route DB inserts)
- Uses in-memory sliding window counter

#### [NEW] `api/routes/__init__.py`

#### [NEW] `api/routes/chat.py`
- `POST /api/chat` — ~20 lines: validate, call `ChatService.process()`, return response
- **Requires authentication** via `Depends(get_current_user)`

#### [NEW] `api/routes/auth.py`
- All auth endpoints, delegates to `AuthService`
- Removes credential logging (`print("RESET TOKEN:")`)

#### [NEW] `api/routes/history.py`
- `GET /api/history` — authenticated, uses `user["_id"]` from JWT (no IDOR)

#### [NEW] `api/routes/mood.py`
- `GET /api/mood` — authenticated, delegates to `AnalyticsService`

#### [NEW] `api/routes/analysis.py`
- `GET /api/response-analysis` — authenticated, delegates to `AnalyticsService`

---

### 7. Core Utilities

#### [NEW] `core/__init__.py`

#### [NEW] `core/security.py`
- JWT creation/validation, password hashing, token hashing (SHA-256)
- Consolidated from scattered functions in `auth.py`

#### [NEW] `core/exceptions.py`
- Custom exception classes: `CrisisDetectedError`, `ModelNotReadyError`, `UserNotFoundError`
- FastAPI exception handlers

#### [MODIFY] [email_templates.py](file:///c:/AMD/Lamira/backend/app/email_templates.py) → `core/email_templates.py`
- Moved, content unchanged.

#### [DELETE] [helpers.py](file:///c:/AMD/Lamira/backend/app/helpers.py)
- `oid()` and `to_str_id()` absorbed into repository layer.

#### [DELETE] [utils.py](file:///c:/AMD/Lamira/backend/app/utils.py)
- `detect_crisis()` → `ml/crisis_detector.py` (with proper regex)
- `format_input_from_features()` → `rag/context_builder.py`
- `analyze_response_metrics()` → `services/chat_service.py`

#### [DELETE] [worker.py](file:///c:/AMD/Lamira/backend/app/worker.py)
- Dead code (empty `pass` function). Removed.

#### [MODIFY] [models.py](file:///c:/AMD/Lamira/backend/app/models.py) → Split into `models/schemas/`

#### [NEW] `models/schemas/auth.py` — Auth request/response schemas
#### [NEW] `models/schemas/chat.py` — Chat request/response schemas (single definition, no duplication)
#### [NEW] `models/schemas/analytics.py` — Mood and analysis response schemas

---

### 8. Critical Frontend Fixes (Targeted)

These are the minimum fixes to make the frontend work with the restructured backend.

#### [MODIFY] [apiClient.js](file:///c:/AMD/Lamira/frontend/src/api/apiClient.js)
- Fix storage mismatch: change all `localStorage` token access → `sessionStorage` (matching `useAuth.js`)
- Fix refresh queue deadlock: restructure the 401 interceptor to properly queue the triggering request before calling `onAccessTokenFetched`

#### [MODIFY] [datasetFormatter.js](file:///c:/AMD/Lamira/frontend/src/utils/datasetFormatter.js)
- Fix `None` → `null` (Python syntax → JavaScript syntax)

#### [MODIFY] [useAuth.js](file:///c:/AMD/Lamira/frontend/src/hooks/useAuth.js)
- Fix `verify2FA` to save the returned auth token and call `storeUser()` to update user state

---

## New Directory Structure

```
backend/app/
├── __init__.py
├── main.py                          # App factory + lifespan (~50 lines)
│
├── config/
│   ├── __init__.py
│   ├── settings.py                  # Pydantic BaseSettings
│   └── constants.py                 # Static constants
│
├── api/
│   ├── __init__.py
│   ├── deps.py                      # Shared FastAPI dependencies
│   ├── middleware.py                 # Rate limiting, etc.
│   └── routes/
│       ├── __init__.py
│       ├── auth.py                  # Auth endpoints (~thin)
│       ├── chat.py                  # Chat endpoint (~thin)
│       ├── history.py               # History endpoint
│       ├── mood.py                  # Mood analytics
│       └── analysis.py              # Response analysis
│
├── models/
│   ├── __init__.py
│   └── schemas/
│       ├── __init__.py
│       ├── auth.py                  # UserCreate, UserOut, Token, 2FA schemas
│       ├── chat.py                  # ChatRequest, ChatResponse
│       └── analytics.py             # MoodStats, ResponseAnalysis
│
├── services/
│   ├── __init__.py
│   ├── auth_service.py              # Auth business logic
│   ├── chat_service.py              # Chat orchestration
│   ├── analytics_service.py         # Mood & analysis aggregation
│   └── mail_service.py              # Async email sending
│
├── ml/
│   ├── __init__.py
│   ├── model_manager.py             # T5 model loading & async inference
│   ├── classifier.py                # Sentiment & emotion classification
│   ├── embedder.py                  # Sentence-transformer embeddings
│   └── crisis_detector.py           # Regex-based crisis detection
│
├── rag/
│   ├── __init__.py
│   ├── engine.py                    # RAG orchestrator
│   ├── conversation_retriever.py    # MongoDB-backed context retrieval
│   ├── context_builder.py           # Prompt assembly
│   ├── identity.py                  # Persona management
│   └── data/
│       ├── lamira_identity.json     # Lamira persona definition
│       └── safety_guidelines.json   # Crisis resources (NOW USED)
│
├── db/
│   ├── __init__.py
│   ├── connection.py                # Motor client + FastAPI dependency
│   └── repositories/
│       ├── __init__.py
│       ├── user_repo.py             # User CRUD
│       ├── chat_repo.py             # Chat history + vector search
│       └── auth_temp_repo.py        # Temporary auth tokens
│
└── core/
    ├── __init__.py
    ├── security.py                  # JWT, password hashing, token hashing
    ├── email_templates.py           # Email body templates
    └── exceptions.py                # Custom exceptions + handlers
```

---

## Verification Plan

### Automated Tests

```bash
# 1. Verify the app starts without import-time crashes
cd backend && python -c "from app.main import app; print('OK')"

# 2. Run the development server and verify health
cd backend && uvicorn app.main:app --port 8000

# 3. Test auth flow end-to-end
curl -X POST http://localhost:8000/api/auth/signup \
  -H "Content-Type: application/json" \
  -d '{"username":"test","email":"test@test.com","password":"Test123!"}'

curl -X POST http://localhost:8000/api/auth/login \
  -d "username=test&password=Test123!"

# 4. Test chat endpoint (authenticated)
curl -X POST http://localhost:8000/api/chat \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"user_input":"I am feeling stressed today"}'

# 5. Verify RAG augments prompts (check server logs for prompt content)
# Should see "Recent conversation:" with actual conversation turns, not empty

# 6. Verify no event loop blocking
# Send 3 concurrent chat requests and verify none times out
```

### Manual Verification
- Confirm the frontend can log in, send chat messages, and view history
- Confirm RAG retrieves previous conversation context after 2+ chat turns
- Confirm crisis detection triggers on risky input without false positives on words like "split"
- Verify `/api/mood` and `/api/response-analysis` require authentication and return user-scoped data
- Verify no credentials appear in server stdout logs
