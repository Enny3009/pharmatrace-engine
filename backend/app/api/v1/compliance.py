# app/api/v1/compliance.py
"""Compliance incidents (OPEN -> ASSIGNED -> RESOLVED -> CLOSED) and configurable rules."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, get_owned, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import DomainError, DuplicateRequest, SeparationOfDutiesViolation
from app.core.state_machine import transition
from app.models.compliance import ComplianceIncident, ComplianceRule
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.compliance import (
    ComplianceIncidentCreate,
    ComplianceIncidentRead,
    ComplianceIncidentUpdate,
    ComplianceRuleCreate,
    ComplianceRuleRead,
    ComplianceRuleUpdate,
    IncidentAssign,
    IncidentResolutionRequest,
)
from app.services.ledger_service import LedgerService
from app.services.rule_service import ALWAYS_ON, RuleService, validate_config

router = APIRouter(prefix="/compliance", tags=["Regulatory Compliance Incidents & Rules"])


async def _record(
    db: AsyncSession,
    user: User,
    entity_type: str,
    entity_id: uuid.UUID,
    action: str,
    old,
    new,
    event=None,
) -> None:  # noqa: ANN001
    await LedgerService.record(
        db,
        organization_id=user.organization_id,
        user_id=user.id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        old_values=old,
        new_values=new,
        event_type=event,
    )


# ------------------------------------------------------------------ incidents
@router.get(
    "/incidents", response_model=PaginatedResponse[ComplianceIncidentRead], summary="List incidents"
)
async def list_incidents(
    status_filter: str | None = Query(None, alias="status"),
    severity: str | None = None,
    incident_type: str | None = None,
    assigned_to: uuid.UUID | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.read"),
) -> PaginatedResponse[ComplianceIncidentRead]:
    stmt = select(ComplianceIncident).where(
        ComplianceIncident.organization_id == current_user.organization_id
    )
    if status_filter:
        # Comma-separated, so the dashboard can link to everything still open (OPEN,ASSIGNED).
        stmt = stmt.where(
            ComplianceIncident.status.in_([s.strip().upper() for s in status_filter.split(",")])
        )
    if severity:
        stmt = stmt.where(ComplianceIncident.severity == severity.upper())
    if incident_type:
        stmt = stmt.where(ComplianceIncident.incident_type == incident_type.upper())
    if assigned_to:
        stmt = stmt.where(ComplianceIncident.assigned_to == assigned_to)
    return await paginate(
        db,
        stmt,
        params,
        ComplianceIncidentRead,
        sortable={"created_at": ComplianceIncident.created_at},
        default_sort=ComplianceIncident.created_at,
    )


@router.post(
    "/incidents",
    response_model=ComplianceIncidentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Report incident",
)
async def create_incident(
    payload: ComplianceIncidentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.manage"),
) -> ComplianceIncident:
    if payload.assigned_to:
        await get_owned(
            db, User, payload.assigned_to, current_user.organization_id, label="Assignee"
        )
    incident = ComplianceIncident(
        organization_id=current_user.organization_id,
        incident_type=payload.incident_type,
        severity=payload.severity,
        reference_type=payload.reference_type.upper(),
        reference_id=payload.reference_id,
        description=payload.description,
        status="ASSIGNED" if payload.assigned_to else "OPEN",
        assigned_to=payload.assigned_to,
        reported_by=current_user.id,
    )
    db.add(incident)
    await db.flush()
    await _record(
        db,
        current_user,
        "COMPLIANCE_INCIDENT",
        incident.id,
        "COMPLIANCE_INCIDENT_REPORTED",
        None,
        payload.model_dump(mode="json"),
        "compliance.incident_created",
    )
    await db.commit()
    await db.refresh(incident)
    return incident


@router.get(
    "/incidents/{incident_id}", response_model=ComplianceIncidentRead, summary="Get incident"
)
async def get_incident(
    incident_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.read"),
) -> ComplianceIncident:
    return await get_owned(
        db, ComplianceIncident, incident_id, current_user.organization_id, label="Incident"
    )


@router.patch(
    "/incidents/{incident_id}", response_model=ComplianceIncidentRead, summary="Update incident"
)
async def update_incident(
    incident_id: uuid.UUID,
    payload: ComplianceIncidentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.manage"),
) -> ComplianceIncident:
    incident = await get_owned(
        db,
        ComplianceIncident,
        incident_id,
        current_user.organization_id,
        label="Incident",
        lock=True,
    )
    if incident.status == "CLOSED":
        raise DomainError(
            "Closed incidents are immutable.", code="INCIDENT_CLOSED", status_code=409
        )
    changes = payload.model_dump(exclude_unset=True)
    old = {k: getattr(incident, k) for k in changes}
    for key, value in changes.items():
        setattr(incident, key, value)
    await _record(
        db,
        current_user,
        "COMPLIANCE_INCIDENT",
        incident.id,
        "COMPLIANCE_INCIDENT_UPDATED",
        old,
        changes,
    )
    await db.commit()
    await db.refresh(incident)
    return incident


@router.post(
    "/incidents/{incident_id}/assign",
    response_model=ComplianceIncidentRead,
    summary="Assign investigator",
)
async def assign_incident(
    incident_id: uuid.UUID,
    payload: IncidentAssign,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.manage"),
) -> ComplianceIncident:
    incident = await get_owned(
        db,
        ComplianceIncident,
        incident_id,
        current_user.organization_id,
        label="Incident",
        lock=True,
    )
    assignee = await get_owned(
        db, User, payload.assigned_to, current_user.organization_id, label="Assignee"
    )
    if not assignee.is_active:
        raise DomainError(
            "Cannot assign an inactive user.", code="ASSIGNEE_INACTIVE", status_code=409
        )
    previous = transition("COMPLIANCE_INCIDENT", incident, "ASSIGNED")
    old_assignee = incident.assigned_to
    incident.assigned_to = assignee.id
    await _record(
        db,
        current_user,
        "COMPLIANCE_INCIDENT",
        incident.id,
        "COMPLIANCE_INCIDENT_ASSIGNED",
        {"status": previous, "assigned_to": old_assignee},
        {"status": "ASSIGNED", "assigned_to": assignee.id, "comments": payload.comments},
        "compliance.incident_assigned",
    )
    await db.commit()
    await db.refresh(incident)
    return incident


@router.post(
    "/incidents/{incident_id}/resolve",
    response_model=ComplianceIncidentRead,
    summary="Resolve incident",
)
async def resolve_incident(
    incident_id: uuid.UUID,
    payload: IncidentResolutionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.resolve"),
) -> ComplianceIncident:
    incident = await get_owned(
        db,
        ComplianceIncident,
        incident_id,
        current_user.organization_id,
        label="Incident",
        lock=True,
    )
    previous = transition("COMPLIANCE_INCIDENT", incident, "RESOLVED")
    incident.resolved_by = current_user.id
    incident.resolved_at = datetime.now(UTC)
    incident.resolution = payload.resolution_notes
    await _record(
        db,
        current_user,
        "COMPLIANCE_INCIDENT",
        incident.id,
        "COMPLIANCE_INCIDENT_RESOLVED",
        {"status": previous},
        {"status": "RESOLVED", "resolution": payload.resolution_notes},
        "compliance.incident_resolved",
    )
    await db.commit()
    await db.refresh(incident)
    return incident


@router.post(
    "/incidents/{incident_id}/close",
    response_model=ComplianceIncidentRead,
    summary="Close (verify) resolved incident",
)
async def close_incident(
    incident_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.resolve"),
) -> ComplianceIncident:
    incident = await get_owned(
        db,
        ComplianceIncident,
        incident_id,
        current_user.organization_id,
        label="Incident",
        lock=True,
    )
    if incident.resolved_by == current_user.id:
        raise SeparationOfDutiesViolation(
            "The person who resolved an incident cannot also verify and close it."
        )
    previous = transition("COMPLIANCE_INCIDENT", incident, "CLOSED")
    await _record(
        db,
        current_user,
        "COMPLIANCE_INCIDENT",
        incident.id,
        "COMPLIANCE_INCIDENT_CLOSED",
        {"status": previous},
        {"status": "CLOSED"},
        "compliance.incident_closed",
    )
    await db.commit()
    await db.refresh(incident)
    return incident


# Guideline-1 path variant: POST /compliance/{id}/resolve
router.add_api_route(
    "/{incident_id}/resolve",
    resolve_incident,
    methods=["POST"],
    response_model=ComplianceIncidentRead,
    include_in_schema=False,
)


# ------------------------------------------------------------------ rules
@router.get("/rules", response_model=list[ComplianceRuleRead], summary="List rules")
async def list_rules(
    enabled: bool | None = None,
    rule_type: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.read"),
) -> list[ComplianceRule]:
    stmt = select(ComplianceRule).where(
        ComplianceRule.organization_id == current_user.organization_id
    )
    if enabled is not None:
        stmt = stmt.where(ComplianceRule.enabled.is_(enabled))
    if rule_type:
        stmt = stmt.where(ComplianceRule.rule_type == rule_type.upper())
    return list((await db.execute(stmt.order_by(ComplianceRule.name))).scalars())


@router.post(
    "/rules",
    response_model=ComplianceRuleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create rule",
)
async def create_rule(
    payload: ComplianceRuleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.rules.manage"),
) -> ComplianceRule:
    clash = (
        await db.execute(
            select(ComplianceRule.id).where(
                ComplianceRule.organization_id == current_user.organization_id,
                ComplianceRule.name == payload.name,
            )
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise DuplicateRequest(f"Rule '{payload.name}' already exists.", code="RULE_EXISTS")
    payload.configuration = validate_config(payload.rule_type, payload.configuration)
    if payload.enabled:
        await RuleService.assert_single_enabled(db, current_user.organization_id, payload.rule_type)
    rule = ComplianceRule(organization_id=current_user.organization_id, **payload.model_dump())
    db.add(rule)
    await db.flush()
    await _record(
        db,
        current_user,
        "COMPLIANCE_RULE",
        rule.id,
        "COMPLIANCE_RULE_CREATED",
        None,
        payload.model_dump(mode="json"),
    )
    await db.commit()
    await db.refresh(rule)
    return rule


@router.get("/rules/{rule_id}", response_model=ComplianceRuleRead, summary="Get rule")
async def get_rule(
    rule_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.read"),
) -> ComplianceRule:
    return await get_owned(db, ComplianceRule, rule_id, current_user.organization_id, label="Rule")


@router.patch("/rules/{rule_id}", response_model=ComplianceRuleRead, summary="Update rule")
async def update_rule(
    rule_id: uuid.UUID,
    payload: ComplianceRuleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.rules.manage"),
) -> ComplianceRule:
    rule = await get_owned(
        db, ComplianceRule, rule_id, current_user.organization_id, label="Rule", lock=True
    )
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("configuration") is not None:
        changes["configuration"] = validate_config(rule.rule_type, changes["configuration"])
    old = {k: getattr(rule, k) for k in changes}
    for key, value in changes.items():
        setattr(rule, key, value)
    await _record(
        db, current_user, "COMPLIANCE_RULE", rule.id, "COMPLIANCE_RULE_UPDATED", old, changes
    )
    await db.commit()
    await db.refresh(rule)
    return rule


async def _toggle(
    db: AsyncSession, user: User, rule_id: uuid.UUID, enabled: bool
) -> ComplianceRule:
    rule = await get_owned(
        db, ComplianceRule, rule_id, user.organization_id, label="Rule", lock=True
    )
    if rule.enabled == enabled:
        raise DomainError(
            f"Rule is already {'enabled' if enabled else 'disabled'}.",
            code="NO_CHANGE",
            status_code=409,
        )
    if enabled:
        await RuleService.assert_single_enabled(
            db, user.organization_id, rule.rule_type, exclude=rule.id
        )
    elif rule.rule_type in ALWAYS_ON:
        raise DomainError(
            "Supplier verification is required by GMP and cannot be turned off. "
            "Purchase orders are only ever placed with approved, active suppliers.",
            code="RULE_REQUIRED",
            status_code=409,
        )
    rule.enabled = enabled
    await _record(
        db,
        user,
        "COMPLIANCE_RULE",
        rule.id,
        "COMPLIANCE_RULE_ENABLED" if enabled else "COMPLIANCE_RULE_DISABLED",
        {"enabled": not enabled},
        {"enabled": enabled},
    )
    await db.commit()
    await db.refresh(rule)
    return rule


@router.post("/rules/{rule_id}/enable", response_model=ComplianceRuleRead, summary="Enable rule")
async def enable_rule(
    rule_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.rules.manage"),
) -> ComplianceRule:
    return await _toggle(db, current_user, rule_id, True)


@router.post("/rules/{rule_id}/disable", response_model=ComplianceRuleRead, summary="Disable rule")
async def disable_rule(
    rule_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.rules.manage"),
) -> ComplianceRule:
    return await _toggle(db, current_user, rule_id, False)


@router.delete(
    "/rules/{rule_id}",
    response_model=ComplianceRuleRead,
    summary="Disable rule (rules are never hard-deleted)",
)
async def delete_rule(
    rule_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("compliance.rules.manage"),
) -> ComplianceRule:
    return await _toggle(db, current_user, rule_id, False)
