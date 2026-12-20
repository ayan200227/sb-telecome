"""Outbound email for account flows (password reset).

Uses SMTP settings from the environment. Outside production, when SMTP is not configured the message
is logged instead of sent, which lets developers copy the link. Production refuses to run without SMTP.
"""

import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.config import settings

log = logging.getLogger(__name__)


def send_email(to: str, subject: str, body: str) -> None:
    if not settings.smtp_host:
        if settings.app_env.lower() == "production":
            raise RuntimeError("SMTP is not configured")
        log.warning("SMTP not configured; not sent. To=%s Subject=%s\n%s", to, subject, body)
        return
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from or ""
    message["To"] = to
    message.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        if settings.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password or "")
        smtp.send_message(message)


def send_password_reset_email(to: str, link: str, minutes: int) -> None:
    body = (
        "A password reset was requested for your SB TELECOME account.\n\n"
        f"Open this link within {minutes} minutes to choose a new password:\n{link}\n\n"
        "If you did not ask for this, ignore this message. Your password does not change unless you use the link.\n"
    )
    try:
        send_email(to, "Reset your SB TELECOME password", body)
    except Exception:  # never surface delivery errors to the requester: they would reveal whether the account exists
        log.exception("password reset email could not be sent")
