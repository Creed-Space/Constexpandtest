import asyncio
import html
import logging
import os
import re
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

from backend_models import ReviewStatus


def _reject_header_injection(label: str, value: str) -> str:
    if any(ch in value for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"Header injection character rejected in {label}")
    return value


class EmailService:
    """Service for sending email notifications safely without hardcoded credentials."""

    def __init__(
        self,
        smtp_server: Optional[str] = None,
        smtp_port: Optional[int] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        from_email: Optional[str] = None,
        use_tls: bool = True,
    ):
        self.smtp_server = (
            smtp_server if smtp_server is not None else os.getenv("SMTP_HOST", "")
        ).strip()
        self.smtp_port = int(
            smtp_port if smtp_port is not None else os.getenv("SMTP_PORT", "587")
        )
        self.username = (
            username if username is not None else os.getenv("SMTP_USERNAME", "")
        ).strip()
        self.password = (
            password if password is not None else os.getenv("SMTP_PASSWORD", "")
        )
        self.from_email = (
            from_email
            if from_email is not None
            else os.getenv("SMTP_FROM_EMAIL", "notifications@creeds.world")
        ).strip()
        self.use_tls = use_tls

    @property
    def is_configured(self) -> bool:
        return bool(self.smtp_server and self.smtp_server != "smtp.example.com")

    async def send_email_async(
        self,
        to_email: str,
        subject: str,
        body_html: str,
        body_text: Optional[str] = None,
    ) -> bool:
        if not self.is_configured:
            logging.info("SMTP not configured; skipping email to %s", to_email)
            return False
        return await asyncio.to_thread(
            self._send_email_sync, to_email, subject, body_html, body_text
        )

    def _send_email_sync(
        self,
        to_email: str,
        subject: str,
        body_html: str,
        body_text: Optional[str] = None,
    ) -> bool:
        if not self.is_configured:
            return False
        try:
            safe_to = _reject_header_injection("to_email", to_email)
            safe_from = _reject_header_injection("from_email", self.from_email)
            safe_subject = _reject_header_injection("subject", subject)

            if not body_text:
                plain = body_html.replace("<br>", "\n").replace("</p>", "\n\n")
                body_text = html.unescape(re.sub(r"<[^>]+>", "", plain))

            message = MIMEMultipart("alternative")
            message["Subject"] = safe_subject
            message["From"] = safe_from
            message["To"] = safe_to

            message.attach(MIMEText(body_text, "plain", "utf-8"))
            message.attach(MIMEText(body_html, "html", "utf-8"))

            with smtplib.SMTP(self.smtp_server, self.smtp_port, timeout=10) as server:
                if self.use_tls:
                    server.starttls()
                if self.username and self.password:
                    server.login(self.username, self.password)
                server.sendmail(safe_from, [safe_to], message.as_string())

            logging.info("Email sent to %s: %s", safe_to, safe_subject)
            return True
        except Exception as exc:
            logging.error("Failed to send email to %s: %s", to_email, exc)
            return False

    def get_status_template(
        self, status: ReviewStatus, submission_id: str, message: str
    ) -> dict[str, str]:
        safe_id = html.escape(str(submission_id), quote=True)
        safe_msg = html.escape(str(message), quote=True)

        templates = {
            ReviewStatus.PENDING: {
                "subject": "Constitution Submission Received",
                "body_html": (
                    "<p>Thank you for submitting your constitution to Creeds.World!</p>"
                    f"<p>Your submission (ID: {safe_id}) has been received and is pending review.</p>"
                    f"<p>{safe_msg}</p>"
                    "<p>Thank you,<br>The Creeds.World Team</p>"
                ),
            },
            ReviewStatus.UNDER_REVIEW: {
                "subject": "Your Constitution is Under Review",
                "body_html": (
                    f"<p>Your constitution submission (ID: {safe_id}) is now being reviewed by our team.</p>"
                    f"<p>{safe_msg}</p>"
                    "<p>Thank you,<br>The Creeds.World Team</p>"
                ),
            },
            ReviewStatus.APPROVED: {
                "subject": "Constitution Approved!",
                "body_html": (
                    f"<p>Good news! Your constitution submission (ID: {safe_id}) has been approved.</p>"
                    f"<p>{safe_msg}</p>"
                    "<p>Thank you,<br>The Creeds.World Team</p>"
                ),
            },
            ReviewStatus.REJECTED: {
                "subject": "Constitution Submission Update",
                "body_html": (
                    f"<p>We completed the review of your constitution submission (ID: {safe_id}).</p>"
                    "<p>Unfortunately, we could not approve it at this time.</p>"
                    f"<p>{safe_msg}</p>"
                    "<p>Thank you,<br>The Creeds.World Team</p>"
                ),
            },
            ReviewStatus.REQUIRES_CHANGES: {
                "subject": "Constitution Submission Needs Changes",
                "body_html": (
                    f"<p>We reviewed your constitution submission (ID: {safe_id}) and suggest changes.</p>"
                    f"<p>{safe_msg}</p>"
                    "<p>Thank you,<br>The Creeds.World Team</p>"
                ),
            },
        }
        return templates.get(status, templates[ReviewStatus.PENDING])
