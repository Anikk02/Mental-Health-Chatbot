"""Non-blocking SMTP delivery with errors surfaced to background-task logging."""
import asyncio
import logging
import smtplib
from email.message import EmailMessage
from ..config import settings
logger = logging.getLogger(__name__)

class MailService:
    """Send mail through SMTP without blocking the async application loop."""

    async def send_email(self, to: str, subject: str, body: str):
        """Dispatch one email using a worker thread for synchronous SMTP I/O."""
        return await asyncio.to_thread(self._send_sync,to,subject,body)

    @staticmethod
    def _send_sync(to, subject, body):
        """Deliver one message, returning false when SMTP is not configured."""
        if not settings.smtp_host or not settings.smtp_user or not settings.smtp_pass:
            logger.warning("Email skipped because SMTP is not configured")
            return False
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = settings.from_email or settings.smtp_user
        message["To"] = to
        message.set_content(body)
        try:
            with smtplib.SMTP(
                settings.smtp_host,
                settings.smtp_port,
                timeout=10,
            ) as smtp:
                smtp.starttls()
                smtp.login(settings.smtp_user, settings.smtp_pass)
                smtp.send_message(message)
            return True
        except Exception as exc:
            raise RuntimeError("Email delivery failed") from exc
