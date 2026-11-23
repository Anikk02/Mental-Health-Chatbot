"""Load and run the fine-tuned sequence-to-sequence chat model."""
import asyncio
import os

from ..config import settings
from ..core.exceptions import ModelNotReadyError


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
        """Load the configured Hugging Face model and select a supported device."""
        os.environ.setdefault("HF_HOME", settings.hf_home)
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        use_cuda = str(settings.use_cuda).lower()
        wants_cuda = use_cuda == "true" or (
            use_cuda == "auto" and torch.cuda.is_available()
        )
        has_cuda = torch.cuda.is_available()
        self.device = torch.device("cuda" if wants_cuda and has_cuda else "cpu")
        self.tokenizer = AutoTokenizer.from_pretrained(
            settings.model_repo,
            token=settings.hf_token,
            use_fast=False,
        )
        self.tokenizer.truncation_side = "left"
        self.model = (
            AutoModelForSeq2SeqLM.from_pretrained(
                settings.model_repo,
                token=settings.hf_token,
            )
            .to(self.device)
            .eval()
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

        encoded = self.tokenizer(
            prompt,
            return_tensors="pt",
            truncation=True,
            max_length=512,
        ).to(self.device)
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
        return self.tokenizer.decode(
            output[0], skip_special_tokens=True
        ).strip()
