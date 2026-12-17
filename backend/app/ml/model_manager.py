"""Load and run the fine-tuned sequence-to-sequence chat model."""
import asyncio
import logging
import os
import time

from ..config import settings
from ..core.exceptions import ModelNotReadyError

logger = logging.getLogger(__name__)


class ModelManager:
    """Own the T5-compatible model lifecycle and offload inference from asyncio."""

    def __init__(self):
        """Initialize empty model state and a lock for concurrent startup calls."""
        self.model = None
        self.tokenizer = None
        self.device = "cpu"
        self._lock = asyncio.Lock()

    @property
    def is_ready(self):
        """Return whether both tokenizer and model have finished loading."""
        return self.model is not None and self.tokenizer is not None

    async def load(self):
        """Load model artifacts once, without blocking the event loop."""
        if self.is_ready:
            return
        async with self._lock:
            if self.is_ready:
                return
            await asyncio.to_thread(self._load_sync)

    def _load_sync(self):
        """Probe Hugging Face, then load the configured model and device."""
        os.environ.setdefault("HF_HOME", settings.hf_home)
        import torch
        from huggingface_hub import HfApi
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        offline = any(
            os.getenv(name, "").lower() in {"1", "true", "yes"}
            for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")
        )
        logger.info(
            "Starting chat model load: repo=%s hf_home=%s offline=%s token_configured=%s",
            settings.model_repo,
            settings.hf_home,
            offline,
            bool(settings.hf_token or os.getenv("HF_TOKEN")),
        )
        if offline:
            logger.warning(
                "Hugging Face reachability probe skipped because offline mode is enabled"
            )
        else:
            probe_started = time.monotonic()
            try:
                info = HfApi().model_info(
                    settings.model_repo,
                    token=settings.hf_token,
                    timeout=8,
                )
                logger.info(
                    "Hugging Face repository reachable: repo=%s revision=%s elapsed_ms=%d",
                    settings.model_repo,
                    info.sha,
                    int((time.monotonic() - probe_started) * 1000),
                )
            except Exception as exc:
                # Keep trying from local cache; the probe is diagnostic only.
                logger.warning(
                    "Hugging Face repository probe failed: repo=%s error_type=%s detail=%s. "
                    "Continuing with from_pretrained (which may use a local cache).",
                    settings.model_repo,
                    type(exc).__name__,
                    exc,
                )

        use_cuda = str(settings.use_cuda).lower()
        wants_cuda = use_cuda == "true" or (
            use_cuda == "auto" and torch.cuda.is_available()
        )
        has_cuda = torch.cuda.is_available()
        self.device = torch.device("cuda" if wants_cuda and has_cuda else "cpu")
        tokenizer_started = time.monotonic()
        logger.info("Loading chat tokenizer: repo=%s", settings.model_repo)
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(
                settings.model_repo,
                token=settings.hf_token,
                use_fast=False,
            )
        except Exception:
            logger.exception("Chat tokenizer load failed: repo=%s", settings.model_repo)
            raise
        self.tokenizer.truncation_side = "left"
        logger.info(
            "Chat tokenizer loaded: class=%s elapsed_ms=%d",
            type(self.tokenizer).__name__,
            int((time.monotonic() - tokenizer_started) * 1000),
        )

        model_started = time.monotonic()
        logger.info("Loading chat model weights: repo=%s", settings.model_repo)
        try:
            self.model = AutoModelForSeq2SeqLM.from_pretrained(
                settings.model_repo,
                token=settings.hf_token,
            )
            self.model.to(self.device).eval()
        except Exception:
            logger.exception("Chat model weight load failed: repo=%s", settings.model_repo)
            raise
        tokenizer_vocab_size = len(self.tokenizer)
        embedding_vocab_size = self.model.get_input_embeddings().weight.shape[0]
        if tokenizer_vocab_size > embedding_vocab_size:
            logger.error(
                "Tokenizer vocabulary exceeds model embeddings: tokenizer_rows=%d "
                "embedding_rows=%d; generation may fail for added tokens",
                tokenizer_vocab_size,
                embedding_vocab_size,
            )
        else:
            logger.info(
                "Tokenizer/model vocabulary sizes: tokenizer_rows=%d embedding_rows=%d",
                tokenizer_vocab_size,
                embedding_vocab_size,
            )
        logger.info(
            "Chat model loaded: class=%s model_type=%s device=%s revision=%s elapsed_ms=%d",
            type(self.model).__name__,
            getattr(self.model.config, "model_type", "unknown"),
            self.device,
            getattr(self.model.config, "_commit_hash", None),
            int((time.monotonic() - model_started) * 1000),
        )

    async def generate(self, prompt, max_tokens=512, **kwargs):
        """Generate a reply asynchronously, raising if startup has not completed."""
        if not self.is_ready:
            raise ModelNotReadyError("Chat model is still loading")
        return await asyncio.to_thread(
            self._generate_sync,
            prompt,
            max_tokens,
            kwargs,
        )

    def _generate_sync(self, prompt, max_tokens, kwargs):
        """Tokenize a prompt, run deterministic beam search, and decode the reply."""
        import torch

        started = time.monotonic()
        encoded = self.tokenizer(
            prompt,
            return_tensors="pt",
            truncation=True,
            max_length=512,
        ).to(self.device)
        try:
            with torch.no_grad():
                output = self.model.generate(
                    encoded.input_ids,
                    attention_mask=encoded.attention_mask,
                    max_new_tokens=max_tokens,
                    num_beams=4,
                    early_stopping=True,
                    no_repeat_ngram_size=3,
                    temperature=0.8,
                    do_sample=True,
                    **kwargs,
                )
        except Exception:
            logger.exception("Chat model generation failed")
            raise
        reply = self.tokenizer.decode(
            output[0], skip_special_tokens=True
        ).strip()
        logger.info(
            "Chat model generation completed: input_tokens=%d output_tokens=%d elapsed_ms=%d",
            int(encoded.input_ids.shape[-1]),
            int(output.shape[-1]),
            int((time.monotonic() - started) * 1000),
        )
        return reply
