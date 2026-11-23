"""
Email templates used by Lamira account workflows.
"""

def verify_email_message(username: str, link: str) -> str:
    """Render the account verification email sent after registration."""
    return f"""
Hello {username},

Welcome to Lamira 🤖✨

Thank you for creating your account. To activate your account and start using Lamira,
please verify your email address by clicking the link below:

{link}

If you did not create this account, you can safely ignore this email.

Warm regards,  
Lamira Team
support@lumoai.com
"""


def password_reset_message(username: str, link: str) -> str:
    """Render the time-limited password reset email."""
    return f"""
Hello {username},

We received a request to reset your Lamira account password.

You can reset your password using the link below:

{link}

⏰ This link will expire in 2 hours for security reasons.

If you did not request a password reset, please ignore this email.

Stay safe,  
Lamira Security Team
"""
