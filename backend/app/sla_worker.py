"""Scheduled SLA breach detection with transactional in-app and email outbox records."""
import logging
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.config import settings
from app.database import SessionLocal
from app.models import EmailOutbox, Notification, User, WorkOrder

logger = logging.getLogger("plantpulse.sla_worker")


def _utc(value):
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def process_sla_breaches(db) -> int:
    now = datetime.now(timezone.utc)
    orders = db.scalars(select(WorkOrder).where(
        ~WorkOrder.status.in_(["completed", "cancelled"]),
        (WorkOrder.sla_response_due_at <= now) | (WorkOrder.sla_resolution_due_at <= now) | (WorkOrder.sla_escalation_at <= now),
    ).order_by(WorkOrder.id)).all()
    created = 0
    for order in orders:
        recipient_ids = {uid for uid in (order.created_by_user_id, order.assigned_to_user_id) if uid}
        recipients = db.scalars(select(User).where(
            User.id.in_(recipient_ids), User.factory_id == order.factory_id, User.is_active.is_(True)
        )).all() if recipient_ids else []
        breaches = []
        if order.first_response_at is None and order.sla_response_due_at and _utc(order.sla_response_due_at) <= now:
            breaches.append(("work_order.sla_response_breached", "Response SLA breached",
                             f"{order.title} has not received a first response within its SLA."))
        if order.sla_resolution_due_at and _utc(order.sla_resolution_due_at) <= now:
            breaches.append(("work_order.sla_resolution_breached", "Resolution SLA breached",
                             f"{order.title} has passed its resolution target and remains {order.status.replace('_', ' ')}."))
        for recipient in recipients:
            for event_type, title, message in breaches:
                values = {
                    "id": uuid.uuid4(), "factory_id": order.factory_id,
                    "recipient_user_id": recipient.id, "event_type": event_type,
                    "title": title, "message": message, "resource_type": "work_order",
                    "resource_id": str(order.id), "is_read": False,
                }
                dialect = db.bind.dialect.name
                if dialect == "postgresql":
                    statement = pg_insert(Notification).values(**values).on_conflict_do_nothing(
                        index_elements=["factory_id", "recipient_user_id", "resource_type", "resource_id", "event_type"],
                        index_where=Notification.event_type.in_([
                            "work_order.sla_response_breached", "work_order.sla_resolution_breached",
                            "work_order.sla_escalated",
                        ]),
                    ).returning(Notification.id)
                    notification_id = db.scalar(statement)
                elif dialect == "sqlite":
                    statement = sqlite_insert(Notification).values(**values).on_conflict_do_nothing(
                        index_elements=["factory_id", "recipient_user_id", "resource_type", "resource_id", "event_type"],
                        index_where=Notification.event_type.in_([
                            "work_order.sla_response_breached", "work_order.sla_resolution_breached",
                            "work_order.sla_escalated",
                        ]),
                    ).returning(Notification.id)
                    notification_id = db.scalar(statement)
                else:
                    existing = db.scalar(select(Notification.id).where(
                        Notification.factory_id == order.factory_id,
                        Notification.recipient_user_id == recipient.id,
                        Notification.resource_type == "work_order",
                        Notification.resource_id == str(order.id),
                        Notification.event_type == event_type,
                    ))
                    notification_id = None
                    if existing is None:
                        item = Notification(**values)
                        db.add(item)
                        db.flush()
                        notification_id = item.id
                if notification_id:
                    created += 1
                    if settings.email_delivery_enabled:
                        db.add(EmailOutbox(
                            factory_id=order.factory_id, notification_id=notification_id,
                            recipient_user_id=recipient.id, recipient_email=recipient.email,
                            subject=f"PlantPulse AI: {title}",
                            body=f"{message} Work order ID: {order.id}",
                            status="pending", attempts=0,
                        ))
        if order.sla_escalation_at and _utc(order.sla_escalation_at) <= now:
            escalated_users = db.scalars(select(User).where(
                User.factory_id == order.factory_id, User.is_active.is_(True),
                User.role.in_(["factory_admin", "maintenance_engineer"]),
            )).all()
            for recipient in escalated_users:
                event_type = "work_order.sla_escalated"
                title = "Work order SLA escalated"
                message = f"{order.title} requires management attention. Its configured escalation threshold has passed."
                values = {
                    "id": uuid.uuid4(), "factory_id": order.factory_id,
                    "recipient_user_id": recipient.id, "event_type": event_type,
                    "title": title, "message": message, "resource_type": "work_order",
                    "resource_id": str(order.id), "is_read": False,
                }
                dialect = db.bind.dialect.name
                if dialect == "postgresql":
                    statement = pg_insert(Notification).values(**values).on_conflict_do_nothing(
                        index_elements=["factory_id", "recipient_user_id", "resource_type", "resource_id", "event_type"],
                        index_where=Notification.event_type.in_([
                            "work_order.sla_response_breached", "work_order.sla_resolution_breached",
                            "work_order.sla_escalated",
                        ]),
                    ).returning(Notification.id)
                    notification_id = db.scalar(statement)
                elif dialect == "sqlite":
                    statement = sqlite_insert(Notification).values(**values).on_conflict_do_nothing(
                        index_elements=["factory_id", "recipient_user_id", "resource_type", "resource_id", "event_type"],
                        index_where=Notification.event_type.in_([
                            "work_order.sla_response_breached", "work_order.sla_resolution_breached",
                            "work_order.sla_escalated",
                        ]),
                    ).returning(Notification.id)
                    notification_id = db.scalar(statement)
                else:
                    existing = db.scalar(select(Notification.id).where(
                        Notification.factory_id == order.factory_id,
                        Notification.recipient_user_id == recipient.id,
                        Notification.resource_type == "work_order",
                        Notification.resource_id == str(order.id),
                        Notification.event_type == event_type,
                    ))
                    notification_id = None
                    if existing is None:
                        item = Notification(**values)
                        db.add(item)
                        db.flush()
                        notification_id = item.id
                if notification_id:
                    created += 1
                    if settings.email_delivery_enabled:
                        db.add(EmailOutbox(
                            factory_id=order.factory_id, notification_id=notification_id,
                            recipient_user_id=recipient.id, recipient_email=recipient.email,
                            subject=f"PlantPulse AI: {title}", body=f"{message} Work order ID: {order.id}",
                            status="pending", attempts=0,
                        ))
    db.commit()
    return created


def run_forever():
    logging.basicConfig(level=logging.INFO)
    logger.info("PlantPulse SLA worker started")
    while True:
        try:
            with SessionLocal() as db:
                count = process_sla_breaches(db)
            if count:
                logger.info("Created %s SLA breach notifications", count)
        except Exception:
            logger.exception("SLA worker iteration failed")
        time.sleep(max(10.0, settings.overdue_worker_poll_seconds))


if __name__ == "__main__":
    run_forever()
