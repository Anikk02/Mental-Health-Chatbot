"""Asynchronous adapter for the semantic embedding model used by RAG."""
import asyncio


class Embedder:
    """Reuse classifier embeddings where possible and lazily load a fallback."""

    def __init__(self):
        """Start without loading the optional embedding model into memory."""
        self._model = None
        self._lock = asyncio.Lock()

    def _ensure_loaded(self):
        """Select and load the embedding model/method, if not already loaded."""
        if self._model is not None:
            return
        from . import classifier_core as legacy

        legacy.init_embeddings()
        if legacy._embedding_method == "sentence-transformers":
            self._model = legacy._embedding_model
        elif legacy._embedding_method == "tfidf":
            return
        else:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(
                "sentence-transformers/all-MiniLM-L6-v2"
            )

    def _encode_sync(self, texts):
        """Encode texts synchronously once a model/method has been selected."""
        if self._model is None:
            from . import classifier_core as legacy

            if legacy._embedding_method == "tfidf":
                return legacy._tfidf_vectorizer.transform(texts).toarray().tolist()
        return self._model.encode(texts, normalize_embeddings=True).tolist()

    async def embed(self, texts):
        """Generate vectors in a worker thread, loading the model once under a lock."""
        if self._model is None:
            async with self._lock:
                if self._model is None:
                    await asyncio.to_thread(self._ensure_loaded)
        return await asyncio.to_thread(self._encode_sync, texts)
