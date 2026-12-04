from decimal import Decimal

from sqlalchemy import select, func

from app.models import User, WorkOrderPartReservation
from app.routers.notifications import create_notification


def reserved_quantity(db, factory_id, part_id) -> Decimal:
    value = db.scalar(
        select(func.coalesce(func.sum(
            WorkOrderPartReservation.quantity_reserved - WorkOrderPartReservation.quantity_consumed
        ), 0)).where(
            WorkOrderPartReservation.factory_id == factory_id,
            WorkOrderPartReservation.part_id == part_id,
            WorkOrderPartReservation.status == "active",
        )
    )
    return Decimal(value or 0)


def notify_if_reorder_crossed(db, *, part, previous_available: Decimal, current_available: Decimal):
    threshold = Decimal(part.reorder_level or 0)
    if threshold <= 0 or previous_available <= threshold or current_available > threshold:
        return
    recipients = db.scalars(select(User).where(
        User.factory_id == part.factory_id,
        User.is_active.is_(True),
        User.role.in_(["factory_admin", "maintenance_engineer"]),
    )).all()
    for recipient in recipients:
        create_notification(
            db,
            factory_id=part.factory_id,
            recipient_user_id=recipient.id,
            event_type="inventory.reorder_required",
            title=f"Reorder required: {part.part_number}",
            message=f"{part.name} has {current_available} {part.unit} available; reorder threshold is {threshold} {part.unit}.",
            resource_type="part",
            resource_id=part.id,
        )
