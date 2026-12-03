"""Outbound delivery of advisor-approved messages.

Safety design (nothing here can be reached without an advisor approval - see routers/advisor.py):
* Default provider is `mock`: nothing leaves the machine; the attempt is recorded as status "simulated".
* `smtp` is an explicit opt-in (MESSAGING_PROVIDER=smtp + SMTP_* settings) and supports email only.
  SMS / WhatsApp need a vendor integration that does not exist yet, so they are refused rather than faked.
* Hard gates re-checked at send time (consent can change between approval and sending):
  marketing consent, do-not-contact flag, preferred channel, an approved (not rejected/already-sent) draft.
* The message body is never copied into the delivery log (it stays only in the encrypted recommendation row).
"""
import smtplib
import ssl
from email.message import EmailMessage

from .config import get_settings

SENDABLE_KINDS = {"follow_up_draft"}
SMTP_CHANNELS = {"email"}
MOCK_CHANNELS = {"email", "sms", "whatsapp"}


class SendBlocked(Exception):
    """A policy gate refused the send. Message is safe to show to the advisor."""


class DeliveryFailed(Exception):
    pass


def check_gates(customer, rec, channel: str | None = None) -> str:
    """Return the channel to use, or raise SendBlocked."""
    if rec.kind not in SENDABLE_KINDS:
        raise SendBlocked(f"'{rec.kind}' items are internal and cannot be sent to a customer")
    if rec.approval_status == "sent":
        raise SendBlocked("This message was already sent")
    if rec.approval_status != "approved":
        raise SendBlocked("Only an approved draft can be sent")
    if customer.do_not_contact:
        raise SendBlocked("Customer is marked do-not-contact")
    if not customer.consent_marketing:
        raise SendBlocked("Customer has not given marketing consent")
    pref = customer.pref_channel
    if pref not in MOCK_CHANNELS:
        raise SendBlocked(f"Customer's preferred channel is '{pref}', which is not a written channel - contact them by that route")
    if channel and channel != pref:
        raise SendBlocked(f"Customer prefers '{pref}'; sending via '{channel}' would ignore their preference")
    return pref


def _provider_name() -> str:
    return (get_settings().messaging_provider or "mock").lower()


def provider_info() -> dict:
    s = get_settings()
    name = _provider_name()
    return {"provider": name, "live": name == "smtp",
            "channels": sorted(SMTP_CHANNELS if name == "smtp" else MOCK_CHANNELS)}


def deliver(customer, channel: str, subject: str, body: str) -> tuple[str, str, str | None]:
    """Returns (provider, status, provider_message_id). Raises DeliveryFailed / SendBlocked."""
    name = _provider_name()
    if name == "mock":
        return "mock", "simulated", None
    if name != "smtp":
        raise DeliveryFailed(f"Unknown MESSAGING_PROVIDER '{name}'")
    if channel not in SMTP_CHANNELS:
        raise SendBlocked(f"The SMTP provider only supports email, not '{channel}'")
    s = get_settings()
    if not (s.smtp_host and s.smtp_from):
        raise DeliveryFailed("SMTP is selected but SMTP_HOST / SMTP_FROM are not configured")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, customer.email, subject
    msg.set_content(body)
    try:
        ctx = ssl.create_default_context()
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
            if s.smtp_starttls:
                smtp.starttls(context=ctx)
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        raise DeliveryFailed(f"SMTP delivery failed: {type(e).__name__}") from e
    return "smtp", "sent", msg.get("Message-ID")
