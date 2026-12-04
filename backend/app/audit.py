from app.models import AuditLog


def record_audit(
    db,
    *,
    factory_id,
    actor_user_id,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    details: dict | None = None,
) -> None:
    """Stage a factory-scoped audit record in the caller's transaction."""
    db.add(
        AuditLog(
            factory_id=factory_id,
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details or {},
        )
    )
