"""Non-blocking SMTP delivery with errors surfaced to background-task logging."""
import asyncio
import logging
import smtplib
import socket
import time
from email.message import EmailMessage

from ..config import settings

logger = logging.getLogger(__name__)


class MailService:
    """Send mail through SMTP without blocking the async application loop."""

    async def send_email(self, to: str, subject: str, body: str):
        """Dispatch one email using a worker thread for synchronous SMTP I/O."""
        return await asyncio.to_thread(self._send_sync, to, subject, body)

    async def check_connection(self):
        """Check SMTP TCP reachability at startup without authenticating or sending."""
        return await asyncio.to_thread(self._check_connection_sync)

    @staticmethod
    def _check_connection_sync():
        """Report whether the configured SMTP host accepts a TCP connection."""
        if not settings.smtp_host:
            logger.warning(
                "SMTP startup check skipped: SMTP_HOST is not configured "
                "(user_configured=%s password_configured=%s)",
                bool(settings.smtp_user),
                bool(settings.smtp_pass),
            )
            return False

        started = time.monotonic()
        logger.info(
            "Checking SMTP TCP connection: host=%s port=%s user_configured=%s",
            settings.smtp_host,
            settings.smtp_port,
            bool(settings.smtp_user),
        )
        try:
            with socket.create_connection(
                (settings.smtp_host, settings.smtp_port), timeout=5
            ):
                pass
        except OSError:
            logger.exception(
                "SMTP TCP connection failed: host=%s port=%s",
                settings.smtp_host,
                settings.smtp_port,
            )
            return False

        logger.info(
            "SMTP TCP connection reachable: host=%s port=%s elapsed_ms=%d",
            settings.smtp_host,
            settings.smtp_port,
            int((time.monotonic() - started) * 1000),
        )
        return True

    @staticmethod
    def _send_sync(to, subject, body):
        """Deliver one message, returning false when SMTP is not configured."""
        if not settings.smtp_host or not settings.smtp_user or not settings.smtp_pass:
            logger.warning(
                "Email skipped: SMTP configuration incomplete "
                "(host_configured=%s user_configured=%s password_configured=%s)",
                bool(settings.smtp_host),
                bool(settings.smtp_user),
                bool(settings.smtp_pass),
            )
            return False
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = settings.from_email or settings.smtp_user
        message["To"] = to
        message.set_content(body)
        logger.info(
            "Sending email over SMTP: host=%s port=%s",
            settings.smtp_host,
            settings.smtp_port,
        )
        try:
            with smtplib.SMTP(
                settings.smtp_host,
                settings.smtp_port,
                timeout=10,
            ) as smtp:
                smtp.starttls()
                logger.info("SMTP TLS established: host=%s", settings.smtp_host)
                smtp.login(settings.smtp_user, settings.smtp_pass)
                logger.info("SMTP authentication succeeded: host=%s", settings.smtp_host)
                smtp.send_message(message)
            logger.info("SMTP message sent successfully: host=%s", settings.smtp_host)
            return True
        except Exception as exc:
            logger.exception("SMTP email delivery failed: host=%s", settings.smtp_host)
            raise RuntimeError("Email delivery failed") from exc
