"""Read-only OPC UA telemetry gateway.

This process only connects, reads configured nodes, and stores numeric values.
It deliberately contains no OPC UA write or method-call operations.
"""
import asyncio
import json
import logging
import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from asyncua import Client

from app.config import settings
from app.database import SessionLocal
from app.models import GatewayStatus
from app.mqtt_worker import persist_message

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("plantpulse.opcua")


@dataclass(frozen=True)
class NodeMapping:
    node_id: str
    sensor_code: str
    unit: str


def load_node_mappings(raw: str) -> list[NodeMapping]:
    try:
        items = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("OPCUA_NODES_JSON must be valid JSON") from exc
    if not isinstance(items, list) or not items:
        raise ValueError("OPCUA_NODES_JSON must be a non-empty JSON array")

    mappings = []
    seen_nodes = set()
    seen_sensors = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("each OPC UA node mapping must be a JSON object")
        node_id = item.get("node_id")
        sensor_code = item.get("sensor_code")
        unit = item.get("unit")
        if not all(isinstance(value, str) and value.strip() for value in (node_id, sensor_code, unit)):
            raise ValueError("each node mapping requires non-empty node_id, sensor_code, and unit")
        if node_id in seen_nodes:
            raise ValueError(f"duplicate OPC UA node_id: {node_id}")
        if sensor_code in seen_sensors:
            raise ValueError(f"duplicate sensor_code mapping: {sensor_code}")
        seen_nodes.add(node_id)
        seen_sensors.add(sensor_code)
        mappings.append(NodeMapping(node_id=node_id, sensor_code=sensor_code, unit=unit))
    return mappings


def extract_numeric_value(data_value) -> float:
    status_code = getattr(data_value, "StatusCode", None)
    if status_code is not None and hasattr(status_code, "is_good") and not status_code.is_good():
        raise ValueError(f"OPC UA node returned bad status: {status_code}")
    variant = getattr(data_value, "Value", None)
    raw_value = getattr(variant, "Value", None)
    if isinstance(raw_value, bool):
        raise ValueError("boolean OPC UA values are not supported as numeric telemetry")
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        raise ValueError("OPC UA node value is not numeric")
    if not math.isfinite(value):
        raise ValueError("OPC UA node value must be finite")
    return value


def extract_timestamp(data_value) -> datetime:
    timestamp = (
        getattr(data_value, "SourceTimestamp", None)
        or getattr(data_value, "ServerTimestamp", None)
        or datetime.now(timezone.utc)
    )
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("OPC UA timestamp must be timezone-aware")
    return timestamp.astimezone(timezone.utc)


def record_gateway_status(status: str, last_error: str | None = None, connected: bool = False, read: bool = False):
    if not settings.opcua_factory_id:
        raise RuntimeError("OPCUA_FACTORY_ID must identify the owning factory")
    try:
        factory_id = uuid.UUID(settings.opcua_factory_id)
    except ValueError as exc:
        raise RuntimeError("OPCUA_FACTORY_ID must be a valid UUID") from exc
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        row = db.get(GatewayStatus, settings.opcua_gateway_id)
        if row is None:
            row = GatewayStatus(
                gateway_id=settings.opcua_gateway_id,
                factory_id=factory_id,
                protocol="opcua",
                endpoint_url=settings.opcua_endpoint_url or "not-configured",
                status=status,
            )
            db.add(row)
        if row.factory_id != factory_id:
            raise RuntimeError("Configured OPC UA factory does not match the registered gateway owner")
        row.endpoint_url = settings.opcua_endpoint_url or "not-configured"
        row.status = status
        row.last_error = last_error[:500] if last_error else None
        if connected:
            row.last_connected_at = now
        if read:
            row.last_read_at = now
        db.commit()


async def poll_once(client: Client, mappings: list[NodeMapping]) -> int:
    successful_reads = 0
    for mapping in mappings:
        try:
            node = client.get_node(mapping.node_id)
            data_value = await node.read_data_value()
            value = extract_numeric_value(data_value)
            timestamp = extract_timestamp(data_value)
            event_id = str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"plantpulse-opcua:{settings.opcua_gateway_id}:{mapping.node_id}:{timestamp.isoformat()}:{value}",
                )
            )
            persist_message(
                f"plantpulse/v1/{mapping.sensor_code}/telemetry",
                {
                    "event_id": event_id,
                    "timestamp": timestamp.isoformat(),
                    "value": value,
                    "unit": mapping.unit,
                },
                source="opcua",
            )
            successful_reads += 1
            logger.info(
                "Read OPC UA node=%s sensor=%s value=%s unit=%s",
                mapping.node_id,
                mapping.sensor_code,
                value,
                mapping.unit,
            )
        except ValueError as exc:
            logger.warning("Rejected OPC UA node=%s reason=%s", mapping.node_id, exc)
        except Exception:
            logger.exception("Failed reading OPC UA node=%s", mapping.node_id)
    return successful_reads


async def run_gateway():
    if not settings.opcua_enabled:
        raise RuntimeError("OPCUA_ENABLED must be true to start the OPC UA gateway")
    if not settings.opcua_endpoint_url:
        raise RuntimeError("OPCUA_ENDPOINT_URL is required")
    if not settings.opcua_factory_id:
        raise RuntimeError("OPCUA_FACTORY_ID is required to enforce factory ownership")
    if settings.app_env.lower() == "production" and not settings.opcua_security_string:
        raise RuntimeError("OPCUA_SECURITY_STRING with SignAndEncrypt is required in production")
    if settings.opcua_poll_interval_seconds <= 0:
        raise RuntimeError("OPCUA_POLL_INTERVAL_SECONDS must be greater than zero")

    mappings = load_node_mappings(settings.opcua_nodes_json)
    logger.info(
        "Starting read-only OPC UA gateway id=%s endpoint=%s mapped_nodes=%s",
        settings.opcua_gateway_id,
        settings.opcua_endpoint_url,
        len(mappings),
    )

    while True:
        client = Client(
            url=settings.opcua_endpoint_url,
            timeout=settings.opcua_timeout_seconds,
        )
        try:
            if settings.opcua_username:
                client.set_user(settings.opcua_username)
                client.set_password(settings.opcua_password or "")
            if settings.opcua_security_string:
                await client.set_security_string(settings.opcua_security_string)

            await client.connect()
            record_gateway_status("connected", connected=True)
            logger.info("Connected to OPC UA endpoint")
            while True:
                successful_reads = await poll_once(client, mappings)
                if successful_reads:
                    record_gateway_status("connected", read=True)
                else:
                    record_gateway_status("degraded", "No mapped nodes returned a valid reading")
                await asyncio.sleep(settings.opcua_poll_interval_seconds)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("OPC UA gateway connection/polling failure")
            try:
                record_gateway_status("disconnected", str(exc))
            except Exception:
                logger.exception("Could not update OPC UA gateway status in database")
            await asyncio.sleep(5)
        finally:
            try:
                await client.disconnect()
            except Exception:
                pass


def main():
    asyncio.run(run_gateway())


if __name__ == "__main__":
    main()
