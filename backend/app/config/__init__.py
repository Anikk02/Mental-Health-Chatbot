"""Configuration exports retained for existing imports."""

from .settings import settings

# Keep legacy constant names available while new code uses the settings object.
MODEL_REPO = settings.model_repo
HF_TOKEN = settings.hf_token
HF_HOME = settings.hf_home
CLASSIFIER_MODEL = settings.classifier_model
FRONTEND_URL = settings.frontend_url
FRONTEND_BASE = settings.frontend_base
MONGO_URI = settings.mongo_uri
MONGO_DB = settings.mongo_db
USERS_COLLECTION = "users"
CHAT_HISTORY_COLLECTION = "chat_history"
MOOD_STATS_COLLECTION = "mood_stats"
RESPONSE_ANALYSIS_COLLECTION = "response_analysis"
AUTH_TEMP_COLLECTION = "auth_temp"
RATE_LIMIT_COLLECTION = "rate_limits"
JWT_SECRET_KEY = settings.jwt_secret_key
DATA_ENCRYPTION_KEY = settings.data_encryption_key
JWT_ALGORITHM = settings.jwt_algorithm
ACCESS_TOKEN_EXPIRE_MINUTES = settings.access_token_expire_minutes
REFRESH_TOKEN_EXPIRE_DAYS = settings.refresh_token_expire_days
SMTP_HOST = settings.smtp_host
SMTP_PORT = settings.smtp_port
SMTP_USER = settings.smtp_user
SMTP_PASS = settings.smtp_pass
FROM_EMAIL = settings.from_email
USE_CUDA = settings.use_cuda
