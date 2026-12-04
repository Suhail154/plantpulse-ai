from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import (
    Equipment, EquipmentType, Factory, Notification, User, WorkOrder,
)
from app.sla_worker import process_sla_breaches


def test_sla_breaches_create_notifications_once_for_creator_and_assignee(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr("app.sla_worker.settings.email_delivery_enabled", False)
    now = datetime.now(timezone.utc)
    with Session() as db:
        factory = Factory(name="SLA Factory", slug=f"sla-{uuid.uuid4().hex[:10]}")
        db.add(factory)
        db.flush()
        creator = User(factory_id=factory.id, email=f"creator-{uuid.uuid4()}@test.example",
                       full_name="Creator", password_hash="not-used", role="factory_admin")
        technician = User(factory_id=factory.id, email=f"tech-{uuid.uuid4()}@test.example",
                          full_name="Technician", password_hash="not-used", role="technician")
        equipment = Equipment(factory_id=factory.id, equipment_code=f"SLA-{uuid.uuid4().hex[:8]}",
                              name="SLA Motor", equipment_type=EquipmentType.electric_motor)
        db.add_all([creator, technician, equipment])
        db.flush()
        order = WorkOrder(
            factory_id=factory.id, equipment_id=equipment.id,
            created_by_user_id=creator.id, assigned_to_user_id=technician.id,
            title="Urgent bearing inspection", priority="critical", status="assigned",
            sla_response_due_at=now - timedelta(minutes=10),
            sla_resolution_due_at=now - timedelta(minutes=5),
            sla_escalation_at=now - timedelta(minutes=2),
        )
        db.add(order)
        db.commit()

        first = process_sla_breaches(db)
        second = process_sla_breaches(db)
        count = db.scalar(select(func.count()).select_from(Notification))
        events = db.scalars(select(Notification.event_type)).all()
        assert first == 5
        assert second == 0
        assert count == 5
        assert events.count("work_order.sla_response_breached") == 2
        assert events.count("work_order.sla_resolution_breached") == 2
        assert events.count("work_order.sla_escalated") == 1

    Base.metadata.drop_all(bind=engine)
    engine.dispose()
