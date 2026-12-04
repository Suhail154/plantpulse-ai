from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import (
    Equipment, EquipmentStatus, EquipmentType, Factory, PreventiveMaintenancePlan,
    PreventiveMaintenanceRun, Sensor, SensorReading, WorkOrder,
)
from app.preventive_worker import process_due_maintenance_plans


def _session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False)


def test_calendar_plan_generates_one_work_order_and_advances_due_date():
    engine, Session = _session()
    now = datetime.now(timezone.utc)
    with Session() as db:
        factory = Factory(name="PM Factory", slug=f"pm-{uuid.uuid4().hex[:10]}")
        db.add(factory)
        db.flush()
        equipment = Equipment(factory_id=factory.id, equipment_code=f"PM-MTR-{uuid.uuid4().hex[:6]}",
            name="Motor", equipment_type=EquipmentType.electric_motor, status=EquipmentStatus.active)
        db.add(equipment)
        db.flush()
        plan = PreventiveMaintenancePlan(
            factory_id=factory.id, equipment_id=equipment.id, name="Monthly motor inspection",
            priority="medium", interval_days=30, next_due_at=now - timedelta(days=2),
            checklist=["Inspect coupling", "Check bearing temperature"],
        )
        db.add(plan)
        db.commit()

        assert process_due_maintenance_plans(db, now=now) == 1
        assert process_due_maintenance_plans(db, now=now) == 0
        orders = db.scalars(select(WorkOrder).where(WorkOrder.preventive_plan_id == plan.id)).all()
        runs = db.scalars(select(PreventiveMaintenanceRun).where(PreventiveMaintenanceRun.plan_id == plan.id)).all()
        assert len(orders) == 1
        assert orders[0].maintenance_checklist == ["Inspect coupling", "Check bearing temperature"]
        assert orders[0].due_at is not None
        assert len(runs) == 1
        assert plan.next_due_at.replace(tzinfo=timezone.utc) > now

    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_runtime_plan_generates_only_after_sensor_threshold():
    engine, Session = _session()
    now = datetime.now(timezone.utc)
    with Session() as db:
        factory = Factory(name="Runtime Factory", slug=f"rt-{uuid.uuid4().hex[:10]}")
        db.add(factory)
        db.flush()
        equipment = Equipment(factory_id=factory.id, equipment_code=f"RT-MTR-{uuid.uuid4().hex[:6]}",
            name="Pump motor", equipment_type=EquipmentType.electric_motor, status=EquipmentStatus.active)
        db.add(equipment)
        db.flush()
        sensor = Sensor(sensor_code=f"RUNTIME-{uuid.uuid4().hex[:6]}", equipment_id=equipment.id,
            measurement_type="runtime_hours", unit="h")
        db.add(sensor)
        db.flush()
        plan = PreventiveMaintenancePlan(
            factory_id=factory.id, equipment_id=equipment.id, name="500-hour service",
            priority="high", interval_runtime_hours=500, runtime_sensor_id=sensor.id,
            next_due_runtime_hours=1000,
        )
        db.add(SensorReading(factory_id=factory.id, event_id=f"runtime-{uuid.uuid4().hex}",
            sensor_id=sensor.id, recorded_at=now, value=999, unit="h", source="csv"))
        db.add(plan)
        db.commit()

        assert process_due_maintenance_plans(db, now=now) == 0
        db.add(SensorReading(factory_id=factory.id, event_id=f"runtime-{uuid.uuid4().hex}",
            sensor_id=sensor.id, recorded_at=now + timedelta(minutes=1), value=1005, unit="h", source="csv"))
        db.commit()
        assert process_due_maintenance_plans(db, now=now + timedelta(minutes=2)) == 1
        assert process_due_maintenance_plans(db, now=now + timedelta(minutes=3)) == 0
        order = db.scalar(select(WorkOrder).where(WorkOrder.preventive_plan_id == plan.id))
        assert order is not None
        assert plan.next_due_runtime_hours == 1505
        run = db.scalar(select(PreventiveMaintenanceRun).where(PreventiveMaintenanceRun.plan_id == plan.id))
        assert run.trigger_type == "runtime"
        assert run.measured_runtime_hours == 1005

    Base.metadata.drop_all(bind=engine)
    engine.dispose()
