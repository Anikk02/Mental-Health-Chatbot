"""Domain exceptions used to keep service failures explicit at API boundaries."""


class ModelNotReadyError(RuntimeError):
    """Raised when a chat request arrives before the generation model is ready."""


class UserNotFoundError(LookupError):
    """Raised when a requested user record does not exist."""


class CrisisDetectedError(RuntimeError):
    """Raised when a workflow must stop and route an input to safety handling."""
