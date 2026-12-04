from datetime import datetime, timedelta, timezone
import io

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
    testing_sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = testing_sessions()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        registered = test_client.post("/api/v1/auth/register", json={
            "factory_name": "Anomaly Test Factory",
            "full_name": "Anomaly Test Admin",
            "email": "anomaly-admin@test.example",
            "password": "Strong-Anomaly-Password-123!",
        })
        assert registered.status_code == 201
        test_client.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()



def test_anomaly_analysis_is_idempotent_and_alerts_can_be_acknowledged(client):
    equipment_response = client.post(
        "/api/v1/equipment",
        json={
            "equipment_code": "ANOMALY-MTR-01",
            "name": "Anomaly test motor",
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
    start = datetime.now(timezone.utc) - timedelta(minutes=30)
    rows = ["event_id,sensor_code,timestamp,value,unit"]
    for index in range(25):
        timestamp = (start + timedelta(minutes=index)).isoformat()
        value = 50.0 if index < 24 else 90.0
        rows.append(f"anomaly-{index},TEST-MTR-TEMP,{timestamp},{value},degC")
    csv_content = "\n".join(rows) + "\n"
    upload = client.post(
        "/api/v1/telemetry/upload-csv",
        files={"file": ("baseline.csv", io.BytesIO(csv_content.encode()), "text/csv")},
    )
    assert upload.status_code == 200
    assert upload.json()["accepted"] == 25

    path = f"/api/v1/equipment/{equipment_id}/anomalies/analyze"
    first = client.post(path, params={"minimum_baseline_points": 20, "baseline_window": 50})
    assert first.status_code == 200
    assert first.json()["new_anomalies"] == 1

    second = client.post(path, params={"minimum_baseline_points": 20, "baseline_window": 50})
    assert second.status_code == 200
    assert second.json()["new_anomalies"] == 0

    alerts = client.get(f"/api/v1/equipment/{equipment_id}/anomalies")
    assert alerts.status_code == 200
    assert len(alerts.json()) == 1
    assert alerts.json()[0]["severity"] == "critical"
    assert alerts.json()[0]["status"] == "open"

    alert_id = alerts.json()[0]["id"]
    acknowledged = client.post(f"/api/v1/anomalies/{alert_id}/acknowledge")
    assert acknowledged.status_code == 200
    assert acknowledged.json()["status"] == "acknowledged"
    open_alerts = client.get(
        f"/api/v1/equipment/{equipment_id}/anomalies", params={"status": "open"}
    )
    assert open_alerts.json() == []



def test_anomaly_records_are_not_visible_across_factories(client):
    equipment_response = client.post("/api/v1/equipment", json={
        "equipment_code": "ANOMALY-ISOLATION-MTR",
        "name": "Isolation motor",
        "equipment_type": "electric_motor",
    })
    assert equipment_response.status_code == 201
    equipment_id = equipment_response.json()["id"]

    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Other Anomaly Factory",
        "full_name": "Other Admin",
        "email": "other-anomaly@test.example",
        "password": "Strong-Other-Anomaly-Password-123!",
    })
    assert registered.status_code == 201
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    assert other.post(f"/api/v1/equipment/{equipment_id}/anomalies/analyze").status_code == 404
    assert other.get(f"/api/v1/equipment/{equipment_id}/anomalies").status_code == 404
    other.close()


def test_anomaly_triage_requires_review_and_creates_only_one_work_order(client):
    equipment = client.post("/api/v1/equipment", json={
        "equipment_code": "TRIAGE-MTR-01", "name": "Triage motor",
        "equipment_type": "electric_motor",
    })
    assert equipment.status_code == 201
    equipment_id = equipment.json()["id"]
    sensor = client.post(f"/api/v1/equipment/{equipment_id}/sensors", json={
        "sensor_code": "TRIAGE-TEMP", "measurement_type": "temperature", "unit": "degC",
    })
    assert sensor.status_code == 201
    start = datetime.now(timezone.utc) - timedelta(minutes=30)
    rows = ["event_id,sensor_code,timestamp,value,unit"]
    for index in range(25):
        timestamp = (start + timedelta(minutes=index)).isoformat()
        value = 50.0 if index < 24 else 95.0
        rows.append(f"triage-{index},TRIAGE-TEMP,{timestamp},{value},degC")
    upload = client.post("/api/v1/telemetry/upload-csv",
        files={"file": ("triage.csv", io.BytesIO(("\\n".join(rows)+"\\n").encode()), "text/csv")})
    assert upload.status_code == 200
    analysis = client.post(
        f"/api/v1/equipment/{equipment_id}/anomalies/analyze",
        params={"minimum_baseline_points": 20, "baseline_window": 50},
    )
    assert analysis.status_code == 200 and analysis.json()["new_anomalies"] == 1
    alerts = client.get(f"/api/v1/equipment/{equipment_id}/anomalies")
    anomaly_id = alerts.json()[0]["id"]

    premature = client.post(f"/api/v1/anomalies/{anomaly_id}/create-work-order", json={})
    assert premature.status_code == 409

    draft = client.post(f"/api/v1/anomalies/{anomaly_id}/triage")
    assert draft.status_code == 200
    assert draft.json()["triage_status"] == "pending_review"
    assert "statistical deviation" in draft.json()["recommendation"]
    assert draft.json()["priority"] == "critical"

    approved = client.post(f"/api/v1/anomalies/{anomaly_id}/create-work-order", json={})
    assert approved.status_code == 201
    assert approved.json()["created"] is True
    work_order_id = approved.json()["work_order_id"]
    order = client.get(f"/api/v1/work-orders/{work_order_id}")
    assert order.status_code == 200
    assert order.json()["priority"] == "critical"
    assert order.json()["status"] == "open"

    repeated = client.post(f"/api/v1/anomalies/{anomaly_id}/create-work-order", json={})
    assert repeated.status_code == 201
    assert repeated.json()["created"] is False
    assert repeated.json()["work_order_id"] == work_order_id
    assert client.get(f"/api/v1/equipment/{equipment_id}/anomalies").json()[0]["triage_status"] == "work_order_created"


def test_anomaly_triage_is_factory_scoped_and_dismissal_blocks_approval(client):
    equipment = client.post("/api/v1/equipment", json={
        "equipment_code": "TRIAGE-ISO-MTR", "name": "Isolation motor",
        "equipment_type": "electric_motor",
    })
    equipment_id = equipment.json()["id"]
    sensor = client.post(f"/api/v1/equipment/{equipment_id}/sensors", json={
        "sensor_code": "TRIAGE-ISO-TEMP", "measurement_type": "temperature", "unit": "degC",
    })
    assert sensor.status_code == 201
    start = datetime.now(timezone.utc) - timedelta(minutes=30)
    rows = ["event_id,sensor_code,timestamp,value,unit"]
    for index in range(25):
        timestamp = (start + timedelta(minutes=index)).isoformat()
        value = 50.0 if index < 24 else 95.0
        rows.append(f"triage-iso-{index},TRIAGE-ISO-TEMP,{timestamp},{value},degC")
    upload = client.post("/api/v1/telemetry/upload-csv",
        files={"file": ("triage-iso.csv", io.BytesIO(("\\n".join(rows)+"\\n").encode()), "text/csv")})
    assert upload.status_code == 200
    client.post(f"/api/v1/equipment/{equipment_id}/anomalies/analyze",
        params={"minimum_baseline_points": 20, "baseline_window": 50})
    anomaly_id = client.get(f"/api/v1/equipment/{equipment_id}/anomalies").json()[0]["id"]

    dismissed = client.post(f"/api/v1/anomalies/{anomaly_id}/dismiss-triage")
    assert dismissed.status_code == 200
    assert dismissed.json()["triage_status"] == "dismissed"
    assert client.post(f"/api/v1/anomalies/{anomaly_id}/create-work-order", json={}).status_code == 409

    other = TestClient(app)
    registered = other.post("/api/v1/auth/register", json={
        "factory_name": "Other Triage Factory", "full_name": "Other Admin",
        "email": "other-triage@test.example", "password": "Strong-Other-Triage-Password-123!",
    })
    assert registered.status_code == 201
    other.headers["Authorization"] = "Bearer " + registered.json()["access_token"]
    assert other.post(f"/api/v1/anomalies/{anomaly_id}/triage").status_code == 404
    assert other.post(f"/api/v1/anomalies/{anomaly_id}/create-work-order", json={}).status_code == 404
    other.close()
