"""Scheduled, idempotent in-app overdue work-order notifications."""
import logging
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.config import settings
from app.database import SessionLocal
from app.models import Notification, User, WorkOrder

logger = logging.getLogger("plantpulse.overdue_worker")


def process_overdue_work_orders(db) -> int:
    """Create one overdue notification per work order and active recipient."""
    now = datetime.now(timezone.utc)
    orders = db.scalars(
        select(WorkOrder).where(
            WorkOrder.due_at.is_not(None),
            WorkOrder.due_at <= now,
            ~WorkOrder.status.in_(["completed", "cancelled"]),
        ).order_by(WorkOrder.due_at, WorkOrder.id)
    ).all()

    created = 0
    for order in orders:
        recipient_ids = {
            user_id
            for user_id in (order.created_by_user_id, order.assigned_to_user_id)
            if user_id is not None
        }
        if not recipient_ids:
            continue

        active_recipients = set(
            db.scalars(
                select(User.id).where(
                    User.id.in_(recipient_ids),
                    User.factory_id == order.factory_id,
                    User.is_active.is_(True),
                )
            ).all()
        )
        for recipient_id in active_recipients:
            values = {
                "id": uuid.uuid4(),
                "factory_id": order.factory_id,
                "recipient_user_id": recipient_id,
                "event_type": "work_order.overdue",
                "title": "Work order overdue",
                "message": (
                    f"{order.title} passed its due date and is still "
                    f"{order.status.replace('_', ' ')}."
                ),
                "resource_type": "work_order",
                "resource_id": str(order.id),
                "is_read": False,
            }
            dialect = db.bind.dialect.name
            if dialect == "postgresql":
                statement = pg_insert(Notification).values(**values).on_conflict_do_nothing(
                    index_elements=[
                        "factory_id", "recipient_user_id", "resource_type", "resource_id"
                    ],
                    index_where=Notification.event_type == "work_order.overdue",
                )
                result = db.execute(statement)
                created += result.rowcount or 0
            elif dialect == "sqlite":
                statement = sqlite_insert(Notification).values(**values).on_conflict_do_nothing(
                    index_elements=[
                        "factory_id", "recipient_user_id", "resource_type", "resource_id"
                    ],
                    index_where=Notification.event_type == "work_order.overdue",
                )
                result = db.execute(statement)
                created += result.rowcount or 0
            else:
                existing = db.scalar(
                    select(Notification.id).where(
                        Notification.factory_id == order.factory_id,
                        Notification.recipient_user_id == recipient_id,
                        Notification.event_type == "work_order.overdue",
                        Notification.resource_type == "work_order",
                        Notification.resource_id == str(order.id),
                    )
                )
                if existing is None:
                    db.add(Notification(**values))
                    created += 1

    db.commit()
    return created


def run_forever():
    logging.basicConfig(level=logging.INFO)
    logger.info("PlantPulse overdue-work-order worker started")
    while True:
        try:
            with SessionLocal() as db:
                count = process_overdue_work_orders(db)
            if count:
                logger.info("Created %s overdue notifications", count)
        except Exception:
            logger.exception("Overdue worker iteration failed")
        time.sleep(max(5.0, settings.overdue_worker_poll_seconds))


if __name__ == "__main__":
    run_forever()
