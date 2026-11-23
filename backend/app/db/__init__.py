from .connection import get_database, check_database
from .connection import database as _db
users_col = _db.users
chat_history_col = _db.chat_history
mood_stats_col = _db.mood_stats
response_analysis_col = _db.response_analysis
auth_temp_col = _db.auth_temp
rate_limit_col = _db.rate_limits
get_db = get_database
