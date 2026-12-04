"""Read-only introspection endpoints that document the system's business rules."""

from fastapi import APIRouter

from app.core.state_machine import STATE_MACHINES

router = APIRouter(prefix="/meta", tags=["Meta"])


@router.get(
    "/state-machines",
    summary="Allowed status transitions for every workflow entity",
    response_model=dict[str, dict[str, list[str]]],
)
async def state_machines() -> dict[str, dict[str, list[str]]]:
    return {
        entity: {state: sorted(targets) for state, targets in machine.items()}
        for entity, machine in STATE_MACHINES.items()
    }
