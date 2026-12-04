"""SMTP delivery worker for the transactional email outbox."""
import logging
import smtplib
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models import EmailOutbox

logger = logging.getLogger("plantpulse.email_worker")


def _send_email(row: EmailOutbox) -> None:
    if not settings.smtp_host or not settings.smtp_from_email:
        raise RuntimeError("Email delivery is enabled but SMTP_HOST or SMTP_FROM_EMAIL is missing.")
    message = EmailMessage()
    message["From"] = settings.smtp_from_email
    message["To"] = row.recipient_email
    message["Subject"] = row.subject
    message.set_content(row.body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as client:
        client.ehlo()
        if settings.smtp_starttls:
            client.starttls()
            client.ehlo()
        if settings.smtp_username:
            client.login(settings.smtp_username, settings.smtp_password or "")
        client.send_message(message)


def process_email_outbox(db, limit: int = 20) -> dict:
    if not settings.email_delivery_enabled:
        return {"sent": 0, "failed": 0, "disabled": True}
    now = datetime.now(timezone.utc)
    rows = db.scalars(select(EmailOutbox).where(
        EmailOutbox.status == "pending",
        EmailOutbox.next_attempt_at <= now,
    ).order_by(EmailOutbox.created_at).limit(limit).with_for_update(skip_locked=True)).all()
    sent = failed = 0
    for row in rows:
        try:
            _send_email(row)
            row.status = "sent"
            row.sent_at = datetime.now(timezone.utc)
            row.last_error = None
            sent += 1
        except Exception as exc:
            row.attempts += 1
            row.last_error = str(exc)[:1000]
            if row.attempts >= max(1, settings.email_max_attempts):
                row.status = "failed"
            else:
                delay = min(3600, 30 * (2 ** (row.attempts - 1)))
                row.next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
            failed += 1
            logger.warning("Email outbox item %s delivery failed (attempt %s)", row.id, row.attempts)
    db.commit()
    return {"sent": sent, "failed": failed, "disabled": False}


def run_forever():
    logging.basicConfig(level=logging.INFO)
    logger.info("PlantPulse email delivery worker started")
    while True:
        try:
            with SessionLocal() as db:
                result = process_email_outbox(db)
            if result["sent"] or result["failed"]:
                logger.info("Email outbox: sent=%s retry_or_failed=%s", result["sent"], result["failed"])
        except Exception:
            logger.exception("Email worker iteration failed")
        time.sleep(max(5.0, settings.email_worker_poll_seconds))


if __name__ == "__main__":
    run_forever()
