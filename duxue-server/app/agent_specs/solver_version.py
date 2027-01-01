"""Shared cache namespace for a pinned problem-solving configuration."""

import json
from hashlib import sha256

from app.agent_specs.definitions import active_definitions


def current_solver_version():
    definitions = active_definitions()
    if definitions is None:
        return "dossier.v1"
    from app.agent_specs.blueprint_steps import BACKUP, EXTRACT, PLANNER_ID, REREAD

    units = [
        definitions.units[k].model_dump(mode="json")
        for k in (PLANNER_ID, BACKUP, EXTRACT, REREAD)
        if k in definitions.units
    ]
    policy = getattr(definitions, "solve_policy", None)
    if not units:
        return "dossier.v1"
    data = json.dumps([units, policy.model_dump() if policy else None], sort_keys=True)
    return "rigor.v1." + sha256(data.encode()).hexdigest()[:32]
