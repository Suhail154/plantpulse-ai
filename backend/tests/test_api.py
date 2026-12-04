import io
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        registered = test_client.post("/api/v1/auth/register", json={
            "factory_name": "API Test Factory",
            "full_name": "API Test Admin",
            "email": "api-admin@test.example",
            "password": "Strong-API-Test-Password-123!",
        })
        assert registered.status_code == 201
        test_client.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def create_motor_and_sensor(client):
    equipment_response = client.post(
        "/api/v1/equipment",
        json={
            "equipment_code": "TEST-MTR-01",
            "name": "Test motor",
            "equipment_type": "electric_motor",
        },
    )
    assert equipment_response.status_code == 201
    equipment_id = equipment_response.json()["id"]
    sensor_response = client.post(
        f"/api/v1/equipment/{equipment_id}/sensors",
        json={
            "sensor_code": "TEST-MTR-TEMP",
            "measurement_type": "temperature",
            "unit": "degC",
        },
    )
    assert sensor_response.status_code == 201
    return equipment_id


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_csv_upload_is_idempotent_and_readings_are_queryable(client):
    equipment_id = create_motor_and_sensor(client)
    csv_content = (
        "event_id,sensor_code,timestamp,value,unit\n"
        "event-001,TEST-MTR-TEMP,2026-12-04T09:00:00Z,61.5,degC\n"
        "event-002,TEST-MTR-TEMP,2026-12-04T09:01:00Z,62.0,degC\n"
        "event-001,TEST-MTR-TEMP,2026-12-04T09:00:00Z,61.5,degC\n"
    )
    response = client.post(
        "/api/v1/telemetry/upload-csv",
        files={"file": ("readings.csv", io.BytesIO(csv_content.encode()), "text/csv")},
    )
    assert response.status_code == 200
    assert response.json()["accepted"] == 2
    assert response.json()["duplicates"] == 1
    assert response.json()["rejected"] == 0

    second_upload = client.post(
        "/api/v1/telemetry/upload-csv",
        files={"file": ("readings.csv", io.BytesIO(csv_content.encode()), "text/csv")},
    )
    assert second_upload.status_code == 200
    assert second_upload.json()["accepted"] == 0
    assert second_upload.json()["duplicates"] == 3

    readings = client.get(f"/api/v1/equipment/{equipment_id}/readings")
    assert readings.status_code == 200
    assert len(readings.json()) == 2
    assert readings.json()[0]["event_id"] == "event-002"


def test_csv_rejects_bad_unit_and_timezone(client):
    create_motor_and_sensor(client)
    csv_content = (
        "event_id,sensor_code,timestamp,value,unit\n"
        "bad-unit,TEST-MTR-TEMP,2026-12-04T09:00:00Z,61.5,F\n"
        "bad-time,TEST-MTR-TEMP,2026-12-04T09:01:00,62.0,degC\n"
        "good,TEST-MTR-TEMP,2026-12-04T09:02:00Z,63.0,degC\n"
    )
    response = client.post(
        "/api/v1/telemetry/upload-csv",
        files={"file": ("readings.csv", io.BytesIO(csv_content.encode()), "text/csv")},
    )
    assert response.status_code == 200
    assert response.json()["accepted"] == 1
    assert response.json()["rejected"] == 2
    assert len(response.json()["row_errors"]) == 2


def test_readings_endpoint_validates_equipment_and_time_range(client):
    equipment_id = create_motor_and_sensor(client)
    missing_id = str(uuid.uuid4())
    assert client.get(f"/api/v1/equipment/{missing_id}/readings").status_code == 404
    invalid_range = client.get(
        f"/api/v1/equipment/{equipment_id}/readings",
        params={"start": "2026-12-05T00:00:00Z", "end": "2026-12-04T00:00:00Z"},
    )
    assert invalid_range.status_code == 400


def test_equipment_and_telemetry_are_factory_isolated(client):
    equipment_id = create_motor_and_sensor(client)
    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Second API Factory",
        "full_name": "Second Admin",
        "email": "second-api-admin@test.example",
        "password": "Strong-Second-Password-123!",
    })
    assert registered.status_code == 201
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    assert other.get("/api/v1/equipment").json() == []
    assert other.get(f"/api/v1/equipment/{equipment_id}").status_code == 404
    assert other.get(f"/api/v1/equipment/{equipment_id}/sensors").status_code == 404
    other.close()


def test_equipment_endpoints_require_authentication(client):
    client.headers.pop("Authorization", None)
    assert client.get("/api/v1/equipment").status_code == 401
    assert client.post("/api/v1/equipment", json={
        "equipment_code": "UNAUTH-MTR", "name": "Unauth", "equipment_type": "electric_motor"
    }).status_code == 401


def test_telemetry_event_ids_are_scoped_to_factory(client):
    equipment_id = create_motor_and_sensor(client)
    shared_event = "same-event-id-in-two-factories"
    first_csv = "event_id,sensor_code,timestamp,value,unit\n" + f"{shared_event},TEST-MTR-TEMP,2026-12-04T09:00:00Z,61.5,degC\n"
    first = client.post("/api/v1/telemetry/upload-csv", files={"file": ("first.csv", io.BytesIO(first_csv.encode()), "text/csv")})
    assert first.status_code == 200
    assert first.json()["accepted"] == 1
    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Telemetry Other Factory",
        "full_name": "Telemetry Other Admin",
        "email": "telemetry-other@test.example",
        "password": "Strong-Telemetry-Password-123!",
    })
    assert registered.status_code == 201
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    other_equipment = other.post("/api/v1/equipment", json={
        "equipment_code": "OTHER-MTR-01", "name": "Other motor", "equipment_type": "electric_motor"
    })
    assert other_equipment.status_code == 201
    other_sensor = other.post(
        "/api/v1/equipment/" + other_equipment.json()["id"] + "/sensors",
        json={"sensor_code": "OTHER-MTR-TEMP", "measurement_type": "temperature", "unit": "degC"},
    )
    assert other_sensor.status_code == 201
    second_csv = "event_id,sensor_code,timestamp,value,unit\n" + f"{shared_event},OTHER-MTR-TEMP,2026-12-04T09:00:00Z,62.5,degC\n"
    second = other.post("/api/v1/telemetry/upload-csv", files={"file": ("second.csv", io.BytesIO(second_csv.encode()), "text/csv")})
    assert second.status_code == 200
    assert second.json()["accepted"] == 1
    assert other.get("/api/v1/equipment/" + equipment_id + "/readings").status_code == 404
    other.close()


def test_audit_logs_are_factory_scoped_and_admin_only(client):
    create_motor_and_sensor(client)
    logs = client.get("/api/v1/audit-logs")
    assert logs.status_code == 200
    export = client.get("/api/v1/audit-logs/export")
    assert export.status_code == 200
    assert "text/csv" in export.headers["content-type"]
    assert "equipment.created" in export.text
    assert "factory_id" in export.text.splitlines()[0]
    actions = {item["action"] for item in logs.json()}
    assert "equipment.created" in actions
    assert "sensor.created" in actions
    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Audit Other Factory",
        "full_name": "Audit Other Admin",
        "email": "audit-other@test.example",
        "password": "Strong-Audit-Password-123!",
    })
    assert registered.status_code == 201
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    other_logs = other.get("/api/v1/audit-logs").json()
    assert {item["action"] for item in other_logs} == {"factory.registered"}
    created = other.post("/api/v1/auth/users", json={
        "full_name": "Audit Technician",
        "email": "audit-tech@test.example",
        "password": "Strong-Audit-Tech-Password-123!",
        "role": "technician",
    })
    assert created.status_code == 201
    technician = TestClient(app)
    login = technician.post("/api/v1/auth/token", data={
        "username": "audit-tech@test.example",
        "password": "Strong-Audit-Tech-Password-123!",
    })
    technician.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    assert technician.get("/api/v1/audit-logs").status_code == 403
    assert technician.get("/api/v1/audit-logs/export").status_code == 403
    technician.close()
    other.close()



def test_device_provisioning_rotation_revocation_and_factory_scope(client):
    equipment_id = create_motor_and_sensor(client)
    sensors = client.get(f"/api/v1/equipment/{equipment_id}/sensors")
    assert sensors.status_code == 200
    sensor_id = sensors.json()[0]["id"]

    provisioned = client.post("/api/v1/devices", json={"sensor_id": sensor_id})
    assert provisioned.status_code == 201
    first = provisioned.json()
    assert first["broker_username"] == "TEST-MTR-TEMP"
    assert len(first["one_time_password"]) >= 40
    assert first["signature_algorithm"] == "Ed25519"
    assert "BEGIN PRIVATE KEY" in first["device_private_key_pem"]
    assert first["expires_at"] is not None
    listed_device = client.get("/api/v1/devices").json()[0]
    assert listed_device["has_signing_key"] is True
    assert "device_private_key_pem" not in listed_device
    assert "one_time_password" not in listed_device

    duplicate = client.post("/api/v1/devices", json={"sensor_id": sensor_id})
    assert duplicate.status_code == 409

    rotated = client.post(f"/api/v1/devices/{first['device_id']}/rotate")
    assert rotated.status_code == 200
    assert rotated.json()["one_time_password"] != first["one_time_password"]
    assert rotated.json()["device_private_key_pem"] != first["device_private_key_pem"]

    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Device Other Factory",
        "full_name": "Device Other Admin",
        "email": "device-other@test.example",
        "password": "Strong-Device-Password-123!",
    })
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    assert other.get("/api/v1/devices").json() == []
    assert other.delete(f"/api/v1/devices/{first['device_id']}").status_code == 404
    other.close()

    revoked = client.delete(f"/api/v1/devices/{first['device_id']}")
    assert revoked.status_code == 204
    listed = client.get("/api/v1/devices").json()
    assert listed[0]["is_active"] is False
    assert listed[0]["revoked_at"] is not None


def test_only_factory_admin_can_provision_devices(client):
    equipment_id = create_motor_and_sensor(client)
    sensor_id = client.get(f"/api/v1/equipment/{equipment_id}/sensors").json()[0]["id"]
    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Device Role Factory",
        "full_name": "Device Role Admin",
        "email": "device-role-admin@test.example",
        "password": "Strong-Device-Role-Password-123!",
    })
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    other.post("/api/v1/auth/users", json={
        "full_name": "Technician", "email": "device-tech@test.example",
        "password": "Strong-Device-Tech-Password-123!", "role": "technician"
    })
    technician = TestClient(app)
    login = technician.post("/api/v1/auth/token", data={
        "username": "device-tech@test.example", "password": "Strong-Device-Tech-Password-123!"
    })
    technician.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    assert technician.post("/api/v1/devices", json={"sensor_id": sensor_id}).status_code == 403
    technician.close()
    other.close()



def test_audit_export_rejects_naive_dates_and_oversized_limit(client):
    create_motor_and_sensor(client)
    response = client.get("/api/v1/audit-logs/export", params={"since": "2026-12-01T00:00:00"})
    assert response.status_code == 400
    assert "timezone" in response.json()["detail"]
    invalid_range = client.get("/api/v1/audit-logs/export", params={"since": "2026-12-05T00:00:00Z", "until": "2026-12-04T00:00:00Z"})
    assert invalid_range.status_code == 400
    assert client.get("/api/v1/audit-logs/export", params={"limit": 10001}).status_code == 422



def test_work_order_lifecycle_assignment_and_factory_isolation(client):
    equipment_id = create_motor_and_sensor(client)
    technician_user = client.post("/api/v1/auth/users", json={
        "full_name": "Assigned Technician",
        "email": "assigned-tech@test.example",
        "password": "Strong-Assigned-Tech-Password-123!",
        "role": "technician",
    })
    assert technician_user.status_code == 201
    technician_id = technician_user.json()["user_id"]

    created = client.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id,
        "title": "Inspect motor bearing temperature",
        "description": "Check bearing condition and lubrication history.",
        "priority": "high",
        "assigned_to_user_id": technician_id,
        "due_at": "2026-12-10T12:00:00Z",
    })
    assert created.status_code == 201
    order = created.json()
    assert order["status"] == "assigned"
    assert order["priority"] == "high"
    assert order["assigned_to_user_id"] == technician_id

    filtered = client.get("/api/v1/work-orders", params={"status": "assigned", "priority": "high"})
    assert filtered.status_code == 200
    assert [item["id"] for item in filtered.json()] == [order["id"]]

    technician = TestClient(app)
    login = technician.post("/api/v1/auth/token", data={
        "username": "assigned-tech@test.example",
        "password": "Strong-Assigned-Tech-Password-123!",
    })
    technician.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    started = technician.patch(f"/api/v1/work-orders/{order['id']}", json={"status": "in_progress"})
    assert started.status_code == 200
    assert started.json()["started_at"] is not None
    completed = technician.patch(f"/api/v1/work-orders/{order['id']}", json={"status": "completed"})
    assert completed.status_code == 200
    assert completed.json()["completed_at"] is not None
    forbidden_edit = technician.patch(f"/api/v1/work-orders/{order['id']}", json={"title": "Changed by technician"})
    assert forbidden_edit.status_code == 403
    technician.close()

    invalid_reopen = client.patch(f"/api/v1/work-orders/{order['id']}", json={"status": "open"})
    assert invalid_reopen.status_code == 409
    logs = client.get("/api/v1/audit-logs").json()
    assert any(row["action"] == "work_order.created" for row in logs)
    assert any(row["action"] == "work_order.updated" for row in logs)

    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Work Order Other Factory",
        "full_name": "Other Admin",
        "email": "workorder-other@test.example",
        "password": "Strong-Work-Order-Other-Password!",
    })
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    assert other.get(f"/api/v1/work-orders/{order['id']}").status_code == 404
    assert other.patch(f"/api/v1/work-orders/{order['id']}", json={"status": "cancelled"}).status_code == 404
    other.close()


def test_work_order_validates_factory_owned_equipment_and_assignee(client):
    equipment_id = create_motor_and_sensor(client)
    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Work Order Isolation Factory",
        "full_name": "Isolation Admin",
        "email": "workorder-isolation@test.example",
        "password": "Strong-Work-Order-Isolation-Password!",
    })
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    assert other.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id,
        "title": "Cross-factory equipment attempt",
    }).status_code == 404
    other.close()

    invalid_assignee = client.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id,
        "title": "Invalid assignee attempt",
        "assigned_to_user_id": str(uuid.uuid4()),
    })
    assert invalid_assignee.status_code == 422


def test_work_order_requires_maintenance_role_and_valid_status(client):
    equipment_id = create_motor_and_sensor(client)
    client.post("/api/v1/auth/users", json={
        "full_name": "Work Order Technician",
        "email": "workorder-tech@test.example",
        "password": "Strong-Work-Order-Tech-Password!",
        "role": "technician",
    })
    technician = TestClient(app)
    login = technician.post("/api/v1/auth/token", data={
        "username": "workorder-tech@test.example",
        "password": "Strong-Work-Order-Tech-Password!",
    })
    technician.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    assert technician.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id, "title": "Technician cannot create"
    }).status_code == 403
    technician.close()
    invalid = client.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id, "title": "Invalid priority", "priority": "urgent"
    })
    assert invalid.status_code == 422


from datetime import datetime, timedelta, timezone
import uuid


def test_downtime_lifecycle_and_analytics(client):
    equipment_id = create_motor_and_sensor(client)
    start = (datetime.now(timezone.utc) - timedelta(hours=5)).replace(microsecond=0)
    restored = start + timedelta(hours=2)
    created = client.post(f"/api/v1/equipment/{equipment_id}/downtime", json={
        "started_at": start.isoformat(), "category": "mechanical", "description": "Bearing inspection"
    })
    assert created.status_code == 201, created.text
    event_id = created.json()["id"]
    duplicate = client.post(f"/api/v1/equipment/{equipment_id}/downtime", json={"started_at": start.isoformat()})
    assert duplicate.status_code == 409
    bad_restore = client.post(f"/api/v1/downtime/{event_id}/restore", json={"restored_at": (start - timedelta(minutes=1)).isoformat()})
    assert bad_restore.status_code == 422
    closed = client.post(f"/api/v1/downtime/{event_id}/restore", json={"restored_at": restored.isoformat()})
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    listing = client.get(f"/api/v1/equipment/{equipment_id}/downtime")
    assert len(listing.json()) == 1
    overview = client.get("/api/v1/analytics/overview", params={
        "start": (start - timedelta(hours=1)).isoformat(), "end": (restored + timedelta(hours=1)).isoformat()
    })
    assert overview.status_code == 200
    assert overview.json()["downtime_hours"] == 2.0
    assert overview.json()["mttr_hours"] == 2.0
    assert overview.json()["mtbf_hours"] is None
    assert client.get("/api/v1/analytics/equipment").status_code == 200
    assert client.get("/api/v1/analytics/failures").status_code == 200
    actions = {row["action"] for row in client.get("/api/v1/audit-logs").json()}
    assert {"downtime.started", "downtime.restored"} <= actions


def test_downtime_rejects_timezone_missing_and_is_factory_scoped(client):
    equipment_id = create_motor_and_sensor(client)
    naive = client.post(f"/api/v1/equipment/{equipment_id}/downtime", json={
        "started_at": "2026-12-04T10:00:00", "category": "test"
    })
    assert naive.status_code == 422
    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Downtime Isolation Factory", "full_name": "Other Admin",
        "email": "downtime-other@test.example", "password": "Strong-Downtime-Other-Password!"
    })
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    assert other.get(f"/api/v1/equipment/{equipment_id}/downtime").status_code == 404
    assert other.get("/api/v1/analytics/overview").status_code == 200
    assert other.get("/api/v1/analytics/overview", params={"start": "2026-12-04T00:00:00", "end": "2026-12-05T00:00:00Z"}).status_code == 400
    other.close()


def test_work_order_assignment_creates_private_notification_and_read_state(client):
    equipment_id = create_motor_and_sensor(client)
    me = client.get("/api/v1/auth/me").json()
    created = client.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id,
        "title": "Inspect pump coupling",
        "priority": "high",
        "assigned_to_user_id": me["user_id"],
    })
    assert created.status_code == 201, created.text

    inbox = client.get("/api/v1/notifications")
    assert inbox.status_code == 200
    payload = inbox.json()
    assert payload["unread_count"] == 1
    notification = payload["items"][0]
    assert notification["event_type"] == "work_order.assigned"
    assert notification["resource_id"] == created.json()["id"]

    marked = client.post(f"/api/v1/notifications/{notification['id']}/read")
    assert marked.status_code == 200
    assert marked.json()["is_read"] is True
    assert client.get("/api/v1/notifications").json()["unread_count"] == 0


def test_notifications_can_be_marked_read_in_bulk(client):
    equipment_id = create_motor_and_sensor(client)
    me = client.get("/api/v1/auth/me").json()
    for title in ("Inspect motor fan", "Check pump seal"):
        response = client.post("/api/v1/work-orders", json={
            "equipment_id": equipment_id,
            "title": title,
            "assigned_to_user_id": me["user_id"],
        })
        assert response.status_code == 201
    result = client.post("/api/v1/notifications/read-all")
    assert result.status_code == 200
    assert result.json()["updated"] == 2
    assert client.get("/api/v1/notifications").json()["unread_count"] == 0


def test_parts_inventory_usage_labor_and_work_order_cost_summary(client):
    equipment_id = create_motor_and_sensor(client)
    order = client.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id,
        "title": "Replace motor bearing",
        "priority": "high",
    })
    assert order.status_code == 201, order.text
    work_order_id = order.json()["id"]

    created_part = client.post("/api/v1/parts", json={
        "part_number": "brg-6205",
        "name": "6205 Motor Bearing",
        "unit": "each",
        "quantity_on_hand": "10.000",
        "unit_cost": "12.50",
    })
    assert created_part.status_code == 201, created_part.text
    part_id = created_part.json()["id"]
    assert created_part.json()["part_number"] == "BRG-6205"

    duplicate = client.post("/api/v1/parts", json={
        "part_number": "BRG-6205", "name": "Duplicate bearing"
    })
    assert duplicate.status_code == 409

    usage = client.post(f"/api/v1/work-orders/{work_order_id}/parts", json={
        "part_id": part_id, "quantity": "2.500", "notes": "Bearing replacement"
    })
    assert usage.status_code == 201, usage.text
    assert usage.json()["line_cost"] == 31.25
    stock = client.get("/api/v1/parts").json()
    assert stock[0]["quantity_on_hand"] == 7.5

    insufficient = client.post(f"/api/v1/work-orders/{work_order_id}/parts", json={
        "part_id": part_id, "quantity": "8.000"
    })
    assert insufficient.status_code == 409

    labor_user = client.post("/api/v1/auth/users", json={
        "full_name": "Cost Test Technician",
        "email": "cost-tech@test.example",
        "password": "Strong-Cost-Tech-Password-123!",
        "role": "technician",
    })
    assert labor_user.status_code == 201, labor_user.text
    labor = client.post(f"/api/v1/work-orders/{work_order_id}/labor", json={
        "technician_user_id": labor_user.json()["user_id"],
        "hours": "1.50",
        "hourly_rate": "40.00",
        "notes": "Bearing replacement work",
        "performed_at": "2026-12-04T10:00:00Z",
    })
    assert labor.status_code == 201, labor.text
    assert labor.json()["line_cost"] == 60.0

    costs = client.get(f"/api/v1/work-orders/{work_order_id}/costs")
    assert costs.status_code == 200
    assert costs.json()["parts_cost"] == 31.25
    assert costs.json()["labor_cost"] == 60.0
    assert costs.json()["total_cost"] == 91.25
    assert costs.json()["parts_lines"] == 1
    assert costs.json()["labor_entries"] == 1

    assert len(client.get(f"/api/v1/work-orders/{work_order_id}/parts").json()) == 1
    assert len(client.get(f"/api/v1/work-orders/{work_order_id}/labor").json()) == 1
    actions = {row["action"] for row in client.get("/api/v1/audit-logs").json()}
    assert {"part.created", "work_order.part_used", "work_order.labor_recorded"} <= actions


def test_parts_inventory_adjustment_and_factory_isolation(client):
    created = client.post("/api/v1/parts", json={
        "part_number": "FILTER-001", "name": "Oil Filter",
        "quantity_on_hand": "3", "unit_cost": "8.00",
    })
    assert created.status_code == 201, created.text
    part_id = created.json()["id"]

    adjusted = client.post(f"/api/v1/parts/{part_id}/adjustments", json={
        "quantity_delta": "2.000", "reason": "Received supplier delivery"
    })
    assert adjusted.status_code == 200
    assert adjusted.json()["quantity_on_hand"] == 5.0

    rejected = client.post(f"/api/v1/parts/{part_id}/adjustments", json={
        "quantity_delta": "-6", "reason": "Invalid stock correction"
    })
    assert rejected.status_code == 409

    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Parts Isolation Factory",
        "full_name": "Other Admin",
        "email": "parts-isolation@test.example",
        "password": "Strong-Parts-Isolation-Password-123!",
    })
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    assert other.get("/api/v1/parts").json() == []
    assert other.post(f"/api/v1/parts/{part_id}/adjustments", json={
        "quantity_delta": "1", "reason": "Cross factory attempt"
    }).status_code == 404
    other.close()


def test_parts_and_labor_reject_invalid_values(client):
    invalid_part = client.post("/api/v1/parts", json={
        "part_number": "BAD", "name": "Bad part", "quantity_on_hand": "-1"
    })
    assert invalid_part.status_code == 422
    equipment_id = create_motor_and_sensor(client)
    order = client.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id, "title": "Inspect pump seal"
    }).json()
    invalid_labor = client.post(f"/api/v1/work-orders/{order['id']}/labor", json={
        "hours": "0", "hourly_rate": "10"
    })
    assert invalid_labor.status_code == 422


def test_supplier_purchase_order_partial_receipt_and_weighted_inventory_cost(client):
    part = client.post("/api/v1/parts", json={
        "part_number": "PUMP-SEAL-01", "name": "Pump Mechanical Seal",
        "quantity_on_hand": "10", "unit_cost": "10.00",
    })
    assert part.status_code == 201, part.text
    supplier = client.post("/api/v1/suppliers", json={
        "name": "Acme Industrial Supply",
        "contact_name": "Stores Desk",
        "email": "orders@acme.example",
        "phone": "+91-0000000000",
    })
    assert supplier.status_code == 201, supplier.text
    duplicate_supplier = client.post("/api/v1/suppliers", json={"name": "Acme Industrial Supply"})
    assert duplicate_supplier.status_code == 409

    created = client.post("/api/v1/purchase-orders", json={
        "supplier_id": supplier.json()["id"],
        "expected_at": "2026-12-15T10:00:00Z",
        "notes": "Restock pump seals",
        "lines": [{
            "part_id": part.json()["id"],
            "quantity_ordered": "5.000",
            "unit_cost": "12.00",
        }],
    })
    assert created.status_code == 201, created.text
    order = created.json()
    line_id = order["lines"][0]["id"]
    assert order["status"] == "draft"
    assert order["lines"][0]["line_total"] == 60.0

    before_place = client.post(f"/api/v1/purchase-orders/{order['id']}/receive", json={
        "lines": [{"line_id": line_id, "quantity_received": "1"}]
    })
    assert before_place.status_code == 409

    placed = client.post(f"/api/v1/purchase-orders/{order['id']}/place")
    assert placed.status_code == 200
    assert placed.json()["status"] == "ordered"

    first_receipt = client.post(f"/api/v1/purchase-orders/{order['id']}/receive", json={
        "lines": [{"line_id": line_id, "quantity_received": "2.500"}]
    })
    assert first_receipt.status_code == 200, first_receipt.text
    assert first_receipt.json()["status"] == "partially_received"
    assert first_receipt.json()["lines"][0]["quantity_remaining"] == 2.5
    inventory = client.get("/api/v1/parts").json()[0]
    assert inventory["quantity_on_hand"] == 12.5
    assert inventory["unit_cost"] == 10.4

    second_receipt = client.post(f"/api/v1/purchase-orders/{order['id']}/receive", json={
        "lines": [{"line_id": line_id, "quantity_received": "2.500"}]
    })
    assert second_receipt.status_code == 200
    assert second_receipt.json()["status"] == "received"
    inventory = client.get("/api/v1/parts").json()[0]
    assert inventory["quantity_on_hand"] == 15.0
    assert inventory["unit_cost"] == 10.67

    over_receipt = client.post(f"/api/v1/purchase-orders/{order['id']}/receive", json={
        "lines": [{"line_id": line_id, "quantity_received": "0.001"}]
    })
    assert over_receipt.status_code == 409
    assert client.get(f"/api/v1/purchase-orders/{order['id']}").status_code == 200
    actions = {row["action"] for row in client.get("/api/v1/audit-logs").json()}
    assert {"supplier.created", "purchase_order.created", "purchase_order.placed", "purchase_order.received"} <= actions


def test_purchase_orders_are_factory_scoped_and_validate_lines(client):
    part = client.post("/api/v1/parts", json={
        "part_number": "FILTER-A", "name": "Air Filter",
        "quantity_on_hand": "1", "unit_cost": "5",
    }).json()
    supplier = client.post("/api/v1/suppliers", json={"name": "Factory A Supplier"}).json()
    invalid = client.post("/api/v1/purchase-orders", json={
        "supplier_id": supplier["id"],
        "lines": [
            {"part_id": part["id"], "quantity_ordered": "1", "unit_cost": "5"},
            {"part_id": part["id"], "quantity_ordered": "2", "unit_cost": "5"},
        ],
    })
    assert invalid.status_code == 422

    created = client.post("/api/v1/purchase-orders", json={
        "supplier_id": supplier["id"],
        "lines": [{"part_id": part["id"], "quantity_ordered": "2", "unit_cost": "5"}],
    })
    assert created.status_code == 201, created.text

    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Purchasing Isolation Factory",
        "full_name": "Other Admin",
        "email": "purchasing-isolation@test.example",
        "password": "Strong-Purchasing-Isolation-Password-123!",
    })
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    assert other.get("/api/v1/suppliers").json() == []
    assert other.get("/api/v1/purchase-orders").json() == []
    assert other.get(f"/api/v1/purchase-orders/{created.json()['id']}").status_code == 404
    other.close()


def test_part_reservations_prevent_double_allocation_and_auto_release_on_close(client):
    equipment_id = create_motor_and_sensor(client)
    order = client.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id, "title": "Replace pump coupling", "priority": "high"
    })
    assert order.status_code == 201, order.text
    work_order_id = order.json()["id"]

    part = client.post("/api/v1/parts", json={
        "part_number": "COUPLING-01", "name": "Pump Coupling",
        "quantity_on_hand": "8", "unit_cost": "20", "reorder_level": "5",
    })
    assert part.status_code == 201, part.text
    part_id = part.json()["id"]

    reservation = client.post(f"/api/v1/work-orders/{work_order_id}/reservations", json={
        "part_id": part_id, "quantity": "4.000"
    })
    assert reservation.status_code == 201, reservation.text
    reservation_id = reservation.json()["id"]

    inventory = client.get("/api/v1/parts").json()[0]
    assert inventory["quantity_on_hand"] == 8.0
    assert inventory["reserved_quantity"] == 4.0
    assert inventory["available_quantity"] == 4.0
    assert inventory["below_reorder_point"] is True
    alerts = client.get("/api/v1/parts/reorder-alerts").json()
    assert alerts["count"] == 1
    assert alerts["items"][0]["shortfall"] == 1.0

    inbox = client.get("/api/v1/notifications").json()
    assert any(item["event_type"] == "inventory.reorder_required" for item in inbox["items"])

    unreserved_use = client.post(f"/api/v1/work-orders/{work_order_id}/parts", json={
        "part_id": part_id, "quantity": "5"
    })
    assert unreserved_use.status_code == 409

    reserved_use = client.post(f"/api/v1/work-orders/{work_order_id}/parts", json={
        "part_id": part_id, "quantity": "2.500", "reservation_id": reservation_id
    })
    assert reserved_use.status_code == 201, reserved_use.text
    assert reserved_use.json()["line_cost"] == 50.0
    reservation_list = client.get(f"/api/v1/work-orders/{work_order_id}/reservations").json()
    assert reservation_list[0]["quantity_remaining"] == 1.5

    released_order = client.patch(f"/api/v1/work-orders/{work_order_id}", json={"status": "cancelled"})
    assert released_order.status_code == 200, released_order.text
    reservation_list = client.get(f"/api/v1/work-orders/{work_order_id}/reservations").json()
    assert reservation_list[0]["status"] == "released"
    inventory = client.get("/api/v1/parts").json()[0]
    assert inventory["available_quantity"] == inventory["quantity_on_hand"]


def test_factory_currency_setting_is_admin_only_and_costs_report_currency(client):
    initial = client.get("/api/v1/factory/settings/currency")
    assert initial.status_code == 200
    assert initial.json()["currency_code"] == "INR"

    changed = client.put("/api/v1/factory/settings/currency", json={"currency_code": "usd"})
    assert changed.status_code == 200
    assert changed.json()["currency_code"] == "USD"

    invalid = client.put("/api/v1/factory/settings/currency", json={"currency_code": "US"})
    assert invalid.status_code == 422

    equipment_id = create_motor_and_sensor(client)
    order = client.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id, "title": "Check gearbox vibration"
    }).json()
    costs = client.get(f"/api/v1/work-orders/{order['id']}/costs")
    assert costs.status_code == 200
    assert costs.json()["currency"] == "USD"

    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Currency Isolation Factory",
        "full_name": "Currency Other Admin",
        "email": "currency-other@test.example",
        "password": "Strong-Currency-Other-Password-123!",
    })
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    assert other.get("/api/v1/factory/settings/currency").json()["currency_code"] == "INR"
    assert other.put("/api/v1/factory/settings/currency", json={"currency_code": "EUR"}).status_code == 200
    assert client.get("/api/v1/factory/settings/currency").json()["currency_code"] == "USD"
    other.close()


def test_sla_policy_configures_work_order_targets_and_first_response(client):
    defaults = client.get("/api/v1/work-orders/sla-policies")
    assert defaults.status_code == 200
    critical = next(row for row in defaults.json() if row["priority"] == "critical")
    assert critical["response_minutes"] == 15
    assert critical["resolution_minutes"] == 240
    assert critical["is_custom"] is False

    updated = client.put("/api/v1/work-orders/sla-policies/critical", json={
        "response_minutes": 5, "resolution_minutes": 90,
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["is_custom"] is True

    equipment_id = create_motor_and_sensor(client)
    technician = client.post("/api/v1/auth/users", json={
        "full_name": "SLA Technician", "email": "sla-tech@test.example",
        "password": "Strong-SLA-Tech-Password-123!", "role": "technician",
    })
    assert technician.status_code == 201, technician.text
    order_response = client.post("/api/v1/work-orders", json={
        "equipment_id": equipment_id, "title": "Inspect critical motor",
        "priority": "critical", "assigned_to_user_id": technician.json()["user_id"],
    })
    assert order_response.status_code == 201, order_response.text
    order = order_response.json()
    assert order["sla_response_due_at"] is not None
    assert order["sla_resolution_due_at"] is not None
    assert order["first_response_at"] is None
    assert order["response_sla_status"] == "pending"

    started = client.patch(f"/api/v1/work-orders/{order['id']}", json={"status": "in_progress"})
    assert started.status_code == 200, started.text
    assert started.json()["first_response_at"] is not None
    assert started.json()["response_sla_status"] in {"met", "breached"}

    forbidden = client.put("/api/v1/work-orders/sla-policies/high", json={
        "response_minutes": 10, "resolution_minutes": 20,
    })
    assert forbidden.status_code == 200


def test_sla_policy_is_factory_scoped(client):
    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Separate SLA Factory",
        "full_name": "Separate SLA Admin",
        "email": "separate-sla@test.example",
        "password": "Strong-Separate-SLA-Password-123!",
    })
    assert registered.status_code == 201
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    changed = other.put("/api/v1/work-orders/sla-policies/critical", json={
        "response_minutes": 2, "resolution_minutes": 30,
    })
    assert changed.status_code == 200
    first_factory = client.get("/api/v1/work-orders/sla-policies").json()
    second_factory = other.get("/api/v1/work-orders/sla-policies").json()
    assert next(x for x in first_factory if x["priority"] == "critical")["response_minutes"] == 15
    assert next(x for x in second_factory if x["priority"] == "critical")["response_minutes"] == 2
    other.close()


def test_notification_preferences_quiet_hours_and_delivery_status_api(client):
    current = client.get("/api/v1/notifications/preferences")
    assert current.status_code == 200
    assert current.json()["email_enabled"] is True
    saved = client.put("/api/v1/notifications/preferences", json={
        "email_enabled": True,
        "email_event_types": ["work_order.sla_escalated"],
        "quiet_hours_start": "22:00",
        "quiet_hours_end": "07:00",
        "timezone_name": "Asia/Kolkata",
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["timezone_name"] == "Asia/Kolkata"
    assert saved.json()["email_event_types"] == ["work_order.sla_escalated"]

    invalid = client.put("/api/v1/notifications/preferences", json={
        "email_enabled": True, "quiet_hours_start": "25:00",
        "quiet_hours_end": "07:00", "timezone_name": "Asia/Kolkata",
    })
    assert invalid.status_code == 422
    invalid_zone = client.put("/api/v1/notifications/preferences", json={
        "email_enabled": True, "timezone_name": "Mars/Olympus",
    })
    assert invalid_zone.status_code == 422

    deliveries = client.get("/api/v1/notifications/email-deliveries")
    assert deliveries.status_code == 200
    assert deliveries.json()["items"] == []


def test_preventive_maintenance_plan_api_creates_and_lists_factory_plan(client):
    equipment_id = create_motor_and_sensor(client)
    due = "2027-01-15T09:00:00Z"
    created = client.post("/api/v1/maintenance-plans", json={
        "equipment_id": equipment_id,
        "name": "Monthly motor inspection",
        "priority": "medium",
        "interval_days": 30,
        "next_due_at": due,
        "checklist": ["Inspect coupling", "Check vibration trend"],
    })
    assert created.status_code == 201, created.text
    plan = created.json()
    assert plan["interval_days"] == 30
    assert plan["checklist"] == ["Inspect coupling", "Check vibration trend"]
    listed = client.get("/api/v1/maintenance-plans", params={"active_only": "true"})
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["id"] == plan["id"]


def test_preventive_plan_requires_valid_interval_and_runtime_sensor(client):
    equipment_id = create_motor_and_sensor(client)
    missing_interval = client.post("/api/v1/maintenance-plans", json={
        "equipment_id": equipment_id, "name": "Invalid plan",
    })
    assert missing_interval.status_code == 422
    missing_runtime_sensor = client.post("/api/v1/maintenance-plans", json={
        "equipment_id": equipment_id, "name": "Runtime plan",
        "interval_runtime_hours": 250, "next_due_runtime_hours": 1000,
    })
    assert missing_runtime_sensor.status_code == 422


def test_factory_admin_can_list_only_safe_team_fields(client):
    created = client.post("/api/v1/auth/users", json={
        "full_name": "Maintenance Engineer",
        "email": "engineer-directory@test.example",
        "password": "Strong-Engineer-Password-123!",
        "role": "maintenance_engineer",
    })
    assert created.status_code == 201
    response = client.get("/api/v1/auth/users")
    assert response.status_code == 200
    engineer = next(row for row in response.json() if row["email"] == "engineer-directory@test.example")
    assert engineer["role"] == "maintenance_engineer"
    assert engineer["is_active"] is True
    assert "password" not in engineer
    assert "password_hash" not in engineer


def test_non_admin_cannot_list_factory_team(client):
    created = client.post("/api/v1/auth/users", json={
        "full_name": "Factory Technician",
        "email": "technician-directory@test.example",
        "password": "Strong-Technician-Password-123!",
        "role": "technician",
    })
    assert created.status_code == 201
    login = client.post("/api/v1/auth/token", data={
        "username": "technician-directory@test.example",
        "password": "Strong-Technician-Password-123!",
    })
    assert login.status_code == 200
    client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    response = client.get("/api/v1/auth/users")
    assert response.status_code == 403


def test_equipment_health_summary_reports_latest_telemetry_and_no_telemetry(client):
    equipment_id = create_motor_and_sensor(client)
    empty = client.get("/api/v1/analytics/equipment-health")
    assert empty.status_code == 200
    assert empty.json()["summary"]["no_telemetry"] == 1
    assert empty.json()["items"][0]["condition_status"] == "no_telemetry"

    from datetime import datetime, timezone
    timestamp = datetime.now(timezone.utc).isoformat()
    csv_content = (
        "event_id,sensor_code,timestamp,value,unit\n"
        f"health-event-1,TEST-MTR-TEMP,{timestamp},63.5,degC\n"
    )
    uploaded = client.post("/api/v1/telemetry/upload-csv",
        files={"file": ("health.csv", io.BytesIO(csv_content.encode()), "text/csv")})
    assert uploaded.status_code == 200 and uploaded.json()["accepted"] == 1

    response = client.get("/api/v1/analytics/equipment-health")
    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["total"] == 1
    item = body["items"][0]
    assert item["equipment_id"] == equipment_id
    assert item["condition_status"] == "normal"
    assert item["sensors_with_readings"] == 1
    assert item["latest_sensors"][0]["value"] == 63.5
    assert item["latest_sensors"][0]["unit"] == "degC"
    assert "not an ML health score" in body["interpretation"]


def test_equipment_health_is_factory_scoped(client):
    equipment_id = create_motor_and_sensor(client)
    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Separate Health Factory", "full_name": "Health Admin",
        "email": "health-other@test.example", "password": "Strong-Health-Password-123!",
    })
    assert registered.status_code == 201
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    result = other.get("/api/v1/analytics/equipment-health")
    assert result.status_code == 200
    assert result.json()["items"] == []
    assert result.json()["summary"]["total"] == 0
    other.close()


def test_equipment_health_exposes_stale_sensor_threshold_and_gateway_list(client):
    create_motor_and_sensor(client)
    response = client.get("/api/v1/analytics/equipment-health?stale_after_seconds=60")
    assert response.status_code == 200
    body = response.json()
    assert body["stale_after_seconds"] == 60
    assert body["summary"]["stale_sensors"] == 1
    assert body["items"][0]["stale_sensor_count"] == 1
    assert body["items"][0]["latest_sensors"] == []
    assert body["gateways"] == []
    invalid = client.get("/api/v1/analytics/equipment-health?stale_after_seconds=5")
    assert invalid.status_code == 422
