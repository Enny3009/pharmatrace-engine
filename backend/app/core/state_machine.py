"""
Declarative state machines for every workflow entity.

All status changes go through ``transition(entity, obj, target)``, which rejects any move
not listed here with ``409 INVALID_STATE_TRANSITION`` (including the allowed targets, so
clients can render the right buttons). The tables double as living documentation: they are
exposed read-only at ``GET /api/v1/meta/state-machines``.
"""

from typing import Any

from app.core.exceptions import InvalidStateTransition

STATE_MACHINES: dict[str, dict[str, frozenset[str]]] = {
    "PURCHASE_ORDER": {
        "DRAFT": frozenset({"PENDING_APPROVAL", "CANCELLED"}),
        "PENDING_APPROVAL": frozenset({"APPROVED", "REJECTED", "CANCELLED"}),
        "APPROVED": frozenset({"PARTIALLY_RECEIVED", "RECEIVED", "CANCELLED"}),
        "PARTIALLY_RECEIVED": frozenset({"PARTIALLY_RECEIVED", "RECEIVED"}),
        "REJECTED": frozenset({"DRAFT"}),  # rework and resubmit
        "RECEIVED": frozenset(),
        "CANCELLED": frozenset(),
    },
    "GOODS_RECEIPT": {
        "PENDING": frozenset({"INSPECTED", "ACCEPTED", "PARTIALLY_ACCEPTED", "REJECTED"}),
        "INSPECTED": frozenset({"ACCEPTED", "PARTIALLY_ACCEPTED", "REJECTED"}),
        "ACCEPTED": frozenset(),
        "PARTIALLY_ACCEPTED": frozenset(),
        "REJECTED": frozenset(),
    },
    # Batch quality lifecycle (release_status is driven alongside it).
    "BATCH": {
        "PENDING": frozenset({"APPROVED", "QUARANTINED", "REJECTED", "EXPIRED"}),
        "APPROVED": frozenset({"QUARANTINED", "RECALLED", "EXPIRED"}),
        "QUARANTINED": frozenset({"APPROVED", "PENDING", "REJECTED", "RECALLED", "EXPIRED"}),
        "REJECTED": frozenset(),
        "RECALLED": frozenset(),
        "EXPIRED": frozenset(),
    },
    "STOCK_TRANSFER": {
        "PENDING": frozenset({"APPROVED", "CANCELLED"}),
        "APPROVED": frozenset({"IN_TRANSIT", "COMPLETED", "CANCELLED"}),
        "IN_TRANSIT": frozenset({"COMPLETED"}),
        "COMPLETED": frozenset(),
        "CANCELLED": frozenset(),
    },
    "INVENTORY_ADJUSTMENT": {
        "PENDING": frozenset({"APPROVED", "REJECTED"}),
        "APPROVED": frozenset({"COMPLETED"}),
        "REJECTED": frozenset(),
        "COMPLETED": frozenset(),
    },
    "TEMPERATURE_EXCURSION": {
        "OPEN": frozenset({"INVESTIGATING", "RESOLVED"}),
        "INVESTIGATING": frozenset({"RESOLVED"}),
        "RESOLVED": frozenset({"CLOSED", "INVESTIGATING"}),
        "CLOSED": frozenset(),
    },
    "COMPLIANCE_INCIDENT": {
        "OPEN": frozenset({"ASSIGNED", "RESOLVED"}),
        "ASSIGNED": frozenset({"ASSIGNED", "RESOLVED"}),
        "RESOLVED": frozenset({"CLOSED", "ASSIGNED"}),
        "CLOSED": frozenset(),
    },
    "APPROVAL_REQUEST": {
        "PENDING": frozenset({"APPROVED", "REJECTED"}),
        "APPROVED": frozenset(),
        "REJECTED": frozenset(),
    },
    "SUPPLIER_COMPLIANCE": {
        # Qualification is a review: a new supplier is reviewed before it can be approved.
        "PENDING": frozenset({"REJECTED", "UNDER_REVIEW"}),
        "UNDER_REVIEW": frozenset({"APPROVED", "REJECTED"}),
        "APPROVED": frozenset({"UNDER_REVIEW", "REJECTED"}),
        "REJECTED": frozenset({"UNDER_REVIEW"}),
    },
}


def allowed_transitions(entity: str, current: str) -> frozenset[str]:
    return STATE_MACHINES[entity].get(current, frozenset())


def assert_transition(entity: str, current: str, target: str) -> None:
    machine = STATE_MACHINES[entity]
    if current not in machine:
        raise InvalidStateTransition(
            f"{entity} is in unknown state '{current}'.",
            details={"entity": entity, "current_status": current},
        )
    if target not in machine[current]:
        raise InvalidStateTransition(
            f"{entity} cannot move from {current} to {target}.",
            details={
                "entity": entity,
                "current_status": current,
                "target_status": target,
                "allowed_targets": sorted(machine[current]),
            },
        )


def transition(entity: str, obj: Any, target: str, *, field: str = "status") -> str:
    """Validates and applies a transition on ``obj.<field>``; returns the previous state."""
    current = getattr(obj, field)
    assert_transition(entity, current, target)
    setattr(obj, field, target)
    return current
