"""
Notification provider adapters.

Business code depends only on ``EmailProvider`` / ``SmsProvider``; concrete transports are chosen by
configuration (``EMAIL_BACKEND`` / ``SMS_BACKEND``), so swapping SMTP for SES/SendGrid or the console
SMS stub for Twilio requires no change outside this module.
"""

import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Protocol

import httpx
import structlog

from app.core.config import settings

log = structlog.get_logger("notifications")


class DeliveryError(Exception):
    """Raised by a provider when a message could not be handed to the transport."""

    def __init__(self, message: str, *, permanent: bool = False) -> None:
        super().__init__(message)
        self.permanent = permanent  # e.g. invalid recipient: do not retry


@dataclass
class SentMessage:
    provider_message_id: str


class EmailProvider(Protocol):
    def send(self, *, to: str, subject: str, text: str, html: str | None = None) -> SentMessage: ...


class SmsProvider(Protocol):
    def send(self, *, to: str, text: str) -> SentMessage: ...


class SmtpEmailProvider:
    def send(self, *, to: str, subject: str, text: str, html: str | None = None) -> SentMessage:
        msg = EmailMessage()
        msg["From"] = settings.EMAIL_FROM
        msg["To"] = to
        msg["Subject"] = subject
        msg_id = make_msgid(domain="pharmatrace.local")
        msg["Message-ID"] = msg_id
        msg.set_content(text)
        if html:
            msg.add_alternative(html, subtype="html")
        try:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
                if settings.SMTP_USE_TLS:
                    smtp.starttls()
                if settings.SMTP_USERNAME:
                    smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
                smtp.send_message(msg)
        except smtplib.SMTPRecipientsRefused as exc:
            raise DeliveryError(f"Recipient refused: {exc}", permanent=True) from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise DeliveryError(f"SMTP failure: {exc}") from exc
        return SentMessage(provider_message_id=msg_id)


class ConsoleEmailProvider:
    """Development fallback: logs the message instead of sending it."""

    def send(self, *, to: str, subject: str, text: str, html: str | None = None) -> SentMessage:  # noqa: ARG002 - same interface as the SMTP provider
        log.info("email.console", to=to, subject=subject, text=text[:500])
        return SentMessage(provider_message_id=f"console-{make_msgid()}")


class TwilioSmsProvider:
    def send(self, *, to: str, text: str) -> SentMessage:
        if not (
            settings.TWILIO_ACCOUNT_SID
            and settings.TWILIO_AUTH_TOKEN
            and settings.TWILIO_FROM_NUMBER
        ):
            raise DeliveryError("Twilio is not configured.", permanent=True)
        url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.TWILIO_ACCOUNT_SID}/Messages.json"
        try:
            resp = httpx.post(
                url,
                data={"From": settings.TWILIO_FROM_NUMBER, "To": to, "Body": text[:1500]},
                auth=(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN),
                timeout=10,
            )
        except httpx.HTTPError as exc:
            raise DeliveryError(f"SMS transport failure: {exc}") from exc
        if resp.status_code >= 500 or resp.status_code == 429:
            raise DeliveryError(f"SMS provider unavailable ({resp.status_code})")
        if resp.status_code >= 400:
            raise DeliveryError(
                f"SMS rejected ({resp.status_code}): {resp.text[:200]}", permanent=True
            )
        return SentMessage(provider_message_id=resp.json().get("sid", "unknown"))


class ConsoleSmsProvider:
    def send(self, *, to: str, text: str) -> SentMessage:
        log.info("sms.console", to=to, text=text[:300])
        return SentMessage(provider_message_id=f"console-sms-{make_msgid()}")


def email_provider() -> EmailProvider:
    return SmtpEmailProvider() if settings.EMAIL_BACKEND == "smtp" else ConsoleEmailProvider()


def sms_provider() -> SmsProvider:
    return TwilioSmsProvider() if settings.SMS_BACKEND == "twilio" else ConsoleSmsProvider()
