"""
Compliance rules: the settings the operational checks actually read.

Each rule type controls one check. The checks never read ``compliance_rules`` directly; they ask
``RuleService.effective`` and get back the settings in force for the organization:

* an **enabled** rule of the type -> its configuration (merged over the defaults) and severity;
* **no rule of the type at all** -> the built-in defaults (a new organization is protected from
  day one);
* rules of the type exist but **all are disabled** -> what "off" means for that type:

  ======================== ==============================================================
  TEMPERATURE_THRESHOLD    built-in limits apply (15 min, 5 °C); cold-chain cannot be off
  ADJUSTMENT_LIMIT         built-in limit applies (10 units)
  SUPPLIER_VERIFICATION    always enforced (GMP); the rule cannot be disabled
  EXPIRY_WINDOW            no early warnings (expired stock is still blocked)
  LOW_STOCK                no low-stock alerts
  QUARANTINE_TRANSFER_BLOCK held stock may be moved between locations (never issued)
  ======================== ==============================================================

Only one rule per type may be enabled at a time, so there is never doubt about which applies.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import DomainError
from app.models.compliance import ComplianceRule

TRANSFER_BLOCKABLE = ("QUARANTINED", "RECALLED", "REJECTED", "EXPIRED", "PENDING")

DEFAULTS: dict[str, dict[str, Any]] = {
    "TEMPERATURE_THRESHOLD": {"tolerance_minutes": 15, "critical_delta_c": 5},
    "EXPIRY_WINDOW": {"warning_days": settings.expiry_warning_days},  # EXPIRY_WARNING_DAYS
    "ADJUSTMENT_LIMIT": {"max_units_without_approval": 10},
    "SUPPLIER_VERIFICATION": {"require_status": "APPROVED"},
    "LOW_STOCK": {"use_product_reorder_level": True},
    "QUARANTINE_TRANSFER_BLOCK": {"statuses": list(TRANSFER_BLOCKABLE)},
}

# Types whose check simply stops when every rule of the type is disabled.
SWITCHABLE = frozenset({"EXPIRY_WINDOW", "LOW_STOCK", "QUARANTINE_TRANSFER_BLOCK"})
# Required by GMP: the rule documents the control but cannot switch it off.
ALWAYS_ON = frozenset({"SUPPLIER_VERIFICATION"})


@dataclass(frozen=True)
class Effective:
    """Settings in force for one rule type. ``rule_id`` is None when the defaults apply."""

    config: dict[str, Any]
    severity: str | None = None
    rule_id: uuid.UUID | None = None


def _invalid(message: str) -> DomainError:
    return DomainError(message, code="INVALID_RULE_CONFIG", status_code=422)


def _number(config: dict[str, Any], key: str, lo: Decimal, hi: Decimal, label: str) -> Decimal:
    raw = config.get(key)
    if isinstance(raw, bool) or raw is None:
        raise _invalid(f"{label} is required.")
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        raise _invalid(f"{label} must be a number.") from None
    if not lo <= value <= hi:
        raise _invalid(f"{label} must be between {lo} and {hi}.")
    return value


def validate_config(rule_type: str, config: dict[str, Any]) -> dict[str, Any]:
    """Check a rule's configuration and return it in canonical form. Unknown keys are refused."""
    allowed = set(DEFAULTS[rule_type])
    unknown = sorted(set(config) - allowed)
    if unknown:
        raise _invalid(
            f"Unknown setting(s) for {rule_type}: {', '.join(unknown)}. "
            f"Allowed: {', '.join(sorted(allowed))}."
        )
    merged = {**DEFAULTS[rule_type], **config}

    if rule_type == "TEMPERATURE_THRESHOLD":
        minutes = _number(
            merged, "tolerance_minutes", Decimal(1), Decimal(1440), "Minutes out of range"
        )
        if minutes != minutes.to_integral_value():
            raise _invalid("Minutes out of range must be a whole number.")
        delta = _number(
            merged, "critical_delta_c", Decimal("0.5"), Decimal(50), "Critical margin (°C)"
        )
        return {"tolerance_minutes": int(minutes), "critical_delta_c": float(delta)}

    if rule_type == "EXPIRY_WINDOW":
        days = merged.get("warning_days")
        if not isinstance(days, list) or not days:
            raise _invalid("Warning days must be a list with at least one number of days.")
        try:
            clean = sorted({int(d) for d in days if not isinstance(d, bool)}, reverse=True)
        except (TypeError, ValueError):
            raise _invalid("Warning days must be whole numbers.") from None
        if len(clean) != len(days) or any(not 1 <= d <= 730 for d in clean):
            raise _invalid("Warning days must be distinct whole numbers between 1 and 730.")
        return {"warning_days": clean}

    if rule_type == "ADJUSTMENT_LIMIT":
        limit = _number(
            merged,
            "max_units_without_approval",
            Decimal(0),
            Decimal(1_000_000),
            "Units without approval",
        )
        return {"max_units_without_approval": float(limit) if limit % 1 else int(limit)}

    if rule_type == "SUPPLIER_VERIFICATION":
        if merged.get("require_status") != "APPROVED":
            raise _invalid("Suppliers must be APPROVED; no other status can be allowed.")
        return {"require_status": "APPROVED"}

    if rule_type == "LOW_STOCK":
        if merged.get("use_product_reorder_level") is not True:
            raise _invalid("Low-stock alerts use each product's reorder level.")
        return {"use_product_reorder_level": True}

    # QUARANTINE_TRANSFER_BLOCK
    statuses = merged.get("statuses")
    if not isinstance(statuses, list) or not statuses:
        raise _invalid("Choose at least one batch status to block.")
    bad = sorted({s for s in statuses if s not in TRANSFER_BLOCKABLE}, key=str)
    if bad:
        raise _invalid(
            f"Unknown status(es): {', '.join(map(str, bad))}. "
            f"Allowed: {', '.join(TRANSFER_BLOCKABLE)}."
        )
    return {"statuses": [s for s in TRANSFER_BLOCKABLE if s in statuses]}


class RuleService:
    @staticmethod
    async def effective(
        db: AsyncSession, organization_id: uuid.UUID, rule_type: str
    ) -> Effective | None:
        """Settings in force, or None when the check is switched off (see module docstring)."""
        rows = (
            await db.execute(
                select(
                    ComplianceRule.id,
                    ComplianceRule.enabled,
                    ComplianceRule.configuration,
                    ComplianceRule.severity,
                )
                .where(
                    ComplianceRule.organization_id == organization_id,
                    ComplianceRule.rule_type == rule_type,
                )
                .order_by(ComplianceRule.enabled.desc(), ComplianceRule.updated_at.desc())
            )
        ).all()
        if rows and rows[0].enabled:
            row = rows[0]
            return Effective(
                config={**DEFAULTS[rule_type], **(row.configuration or {})},
                severity=row.severity,
                rule_id=row.id,
            )
        if rows and rule_type in SWITCHABLE:
            return None
        return Effective(config=dict(DEFAULTS[rule_type]))

    @staticmethod
    async def assert_single_enabled(
        db: AsyncSession,
        organization_id: uuid.UUID,
        rule_type: str,
        *,
        exclude: uuid.UUID | None = None,
    ) -> None:
        """Only one rule per type may be on, so it is always clear which settings apply."""
        stmt = select(ComplianceRule.name).where(
            ComplianceRule.organization_id == organization_id,
            ComplianceRule.rule_type == rule_type,
            ComplianceRule.enabled.is_(True),
        )
        if exclude is not None:
            stmt = stmt.where(ComplianceRule.id != exclude)
        other = (await db.execute(stmt.limit(1))).scalar_one_or_none()
        if other is not None:
            raise DomainError(
                f"'{other}' already controls this check. Turn it off first, or edit it instead.",
                code="RULE_TYPE_ACTIVE",
                status_code=409,
            )
