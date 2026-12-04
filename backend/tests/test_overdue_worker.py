from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import Equipment, EquipmentType, Factory, Notification, User, WorkOrder
from app.overdue_worker import process_overdue_work_orders


def test_overdue_notifications_are_created_once_and_skip_closed_or_future_orders():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with Session() as db:
        factory = Factory(name="Overdue Test Factory", slug="overdue-test-factory")
        db.add(factory)
        db.flush()

        admin = User(
            factory_id=factory.id,
            email="overdue-admin@example.test",
            full_name="Factory Admin",
            password_hash="not-used-in-this-test",
            role="factory_admin",
        )
        technician = User(
            factory_id=factory.id,
            email="overdue-tech@example.test",
            full_name="Assigned Technician",
            password_hash="not-used-in-this-test",
            role="technician",
        )
        db.add_all([admin, technician])
        db.flush()

        equipment = Equipment(
            factory_id=factory.id,
            equipment_code="OVERDUE-MTR-01",
            name="Overdue test motor",
            equipment_type=EquipmentType.electric_motor,
        )
        db.add(equipment)
        db.flush()

        past_due = datetime.now(timezone.utc) - timedelta(hours=2)
        future_due = datetime.now(timezone.utc) + timedelta(hours=2)
        db.add_all([
            WorkOrder(
                factory_id=factory.id,
                equipment_id=equipment.id,
                created_by_user_id=admin.id,
                assigned_to_user_id=technician.id,
                title="Inspect motor bearing",
                status="assigned",
                due_at=past_due,
            ),
            WorkOrder(
                factory_id=factory.id,
                equipment_id=equipment.id,
                created_by_user_id=admin.id,
                title="Future inspection",
                status="open",
                due_at=future_due,
            ),
            WorkOrder(
                factory_id=factory.id,
                equipment_id=equipment.id,
                created_by_user_id=admin.id,
                title="Completed inspection",
                status="completed",
                due_at=past_due,
            ),
            WorkOrder(
                factory_id=factory.id,
                equipment_id=equipment.id,
                created_by_user_id=admin.id,
                title="Cancelled inspection",
                status="cancelled",
                due_at=past_due,
            ),
        ])
        db.commit()

        first_pass = process_overdue_work_orders(db)
        second_pass = process_overdue_work_orders(db)
        notifications = db.scalars(
            select(Notification).where(
                Notification.factory_id == factory.id,
                Notification.event_type == "work_order.overdue",
            )
        ).all()

        assert first_pass == 2
        assert second_pass == 0
        assert len(notifications) == 2
        assert {item.recipient_user_id for item in notifications} == {admin.id, technician.id}
        assert all(item.resource_type == "work_order" for item in notifications)

    Base.metadata.drop_all(bind=engine)
    engine.dispose()
