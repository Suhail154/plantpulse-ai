from datetime import datetime, timezone
import uuid

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.email_worker import process_email_outbox
from app.models import EmailOutbox, Factory


def test_email_outbox_delivery_and_retry(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr("app.email_worker.settings.email_delivery_enabled", True)
    monkeypatch.setattr("app.email_worker.settings.email_max_attempts", 3)
    with Session() as db:
        factory = Factory(name="Email Factory", slug=f"email-{uuid.uuid4().hex[:10]}")
        db.add(factory)
        db.flush()
        sent_row = EmailOutbox(
            factory_id=factory.id, recipient_email="person@example.test",
            subject="SLA alert", body="A work order breached its SLA.",
            status="pending", attempts=0,
        )
        retry_row = EmailOutbox(
            factory_id=factory.id, recipient_email="retry@example.test",
            subject="Retry alert", body="Retry delivery.",
            status="pending", attempts=0,
        )
        db.add_all([sent_row, retry_row])
        db.commit()
        calls = []
        def fake_send(row):
            calls.append(row.recipient_email)
            if row.recipient_email.startswith("retry"):
                raise RuntimeError("temporary SMTP failure")
        monkeypatch.setattr("app.email_worker._send_email", fake_send)

        result = process_email_outbox(db)
        db.refresh(sent_row)
        db.refresh(retry_row)
        assert result == {"sent": 1, "failed": 1, "disabled": False}
        assert sent_row.status == "sent"
        assert sent_row.sent_at is not None
        assert retry_row.status == "pending"
        assert retry_row.attempts == 1
        assert retry_row.next_attempt_at.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)
        assert set(calls) == {"person@example.test", "retry@example.test"}

    Base.metadata.drop_all(bind=engine)
    engine.dispose()
