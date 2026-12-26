"""Internal control API. Never grants direct access to children or business writes."""

from __future__ import annotations

import hmac
import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict

from app.agent_specs.admin_bundle import compile_bundle
from app.agent_specs.configuration import snapshot_bundle
from app.agent_specs.debug_contracts import (
    DebugInput,
    debug_capabilities,
    resolve_target,
)


def internal_admin(authorization: str | None = Header(default=None)):
    secret = os.getenv("AGENT_ADMIN_INTERNAL_TOKEN", "")
    if not secret or not hmac.compare_digest(authorization or "", "Bearer " + secret):
        raise HTTPException(401, "internal admin authentication required")
    if os.getenv("APP_ENV", "test") in {"production", "prod"} and os.getenv("AGENT_ADMIN_CONTROL_PROCESS") != "1":
        raise HTTPException(403, "production configuration control is disabled on this service")


router = APIRouter(
    prefix="/internal/agent-admin", dependencies=[Depends(internal_admin)]
)


class BundleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bundle: dict


class ValidateInput(BundleInput):
    probe_judges: bool = False


class DebugRequest(BundleInput):
    input: DebugInput


def _catalog(bundle):
    from app.agent_specs import release_runtime
    from app.agent_specs.definitions import use_definitions
    from app.agent_specs.inventory import management_inventory
    from app.application.tools.inventory import tool_inventory
    compiled = compile_bundle(bundle)
    with use_definitions(compiled.catalog):
        data = {"bundle": bundle, **management_inventory(bundle)}
        data["runtime_tools"] = tool_inventory()
    current = release_runtime.runtime.current if release_runtime.runtime else None
    data["debug_capabilities"] = debug_capabilities(compiled.catalog)
    data["runtime"] = {
        "release_id": current[0]["id"] if current and current[0].get("kind") != "draft" else None,
        "draft_id": current[0]["id"] if current and current[0].get("kind") == "draft" else None,
        "revision": current[0].get("generation", current[0].get("revision")) if current else None,
        "digest": current[1].digest if current else None,
        "source": "admin" if release_runtime.runtime else "snapshot",
    }
    return data


@router.post("/catalog")
def catalog_from_bundle(body: BundleInput):
    try:
        return _catalog(body.bundle)
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(422, str(error)[:1500]) from error


@router.get("/workflow-descriptions")
def workflow_descriptions() -> dict[str, str]:
    from app.agent_specs.inventory import WORKFLOW_DESCRIPTIONS

    return WORKFLOW_DESCRIPTIONS


@router.get("/providers")
def list_providers() -> list[dict[str, object]]:
    from app.bootstrap.settings import settings
    from app.infrastructure.ai.providers import PROVIDERS

    return [
        {"name": adapter.name, "configured": bool(adapter.is_configured(settings))}
        for adapter in PROVIDERS.list_adapters()
    ]


@router.get("/catalog")
def catalog():
    try:
        from app.agent_specs import release_runtime
        runtime = release_runtime.runtime
        if runtime is not None:
            current = runtime.current
            if current is None:
                raise HTTPException(503, "Admin配置尚未加载")
            return _catalog(current[1].bundle)
        if os.getenv("AGENT_CONFIG_SOURCE") != "snapshot":
            raise HTTPException(503, "独立执行器须传入 Admin 选中的配置")
        return _catalog(snapshot_bundle())
    except ValueError as error:
        raise HTTPException(503, str(error)) from error


@router.post("/reload")
def reload_runtime():
    if os.getenv("APP_ENV", "test") in {"production", "prod"}:
        raise HTTPException(403, "manual configuration reload is disabled in production")
    from app.agent_specs import release_runtime

    runtime = release_runtime.runtime
    if runtime is None:
        raise HTTPException(503, "Admin配置运行时未启动")
    result = runtime.reload_now()
    if not result.get("loaded"):
        raise HTTPException(503, result.get("error") or "Admin配置刷新失败")
    return {"reloaded": True, **result}


@router.post("/validate")
def validate(body: ValidateInput):
    try:
        snapshot = compile_bundle(body.bundle)
        from app.application.services.tutoring.image_review import (
            require_configuration,
        )
        try:
            require_configuration(body.bundle)
            runtime_errors = []
        except ValueError as error:
            runtime_errors = [str(error)]
        if body.probe_judges:
            from app.agent_specs.judge_preflight import probe_judge_contracts

            runtime_errors.extend(probe_judge_contracts(snapshot))
        from app.agent_specs.mathstage import detect_contract_drift

        contract_drift = detect_contract_drift(body.bundle.get("files") or {})
        return {
            "valid": True,
            "runtime_ready": not runtime_errors,
            "runtime_errors": runtime_errors,
            "contract_drift": contract_drift,
            "digest": snapshot.digest,
            "compatibility": body.bundle["compatibility"],
        }
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(422, str(error)[:1500]) from error


@router.post("/debug")
def debug(body: DebugRequest):
    try:
        snapshot = compile_bundle(body.bundle)
        resolve_target(body.input, snapshot.catalog)
    except (ValueError, KeyError) as error:
        raise HTTPException(422, str(error)) from error
    env = {
        **os.environ,
        "OTEL_SDK_DISABLED": "true",
        "LANGFUSE_ENABLED": "false",
        "AGENT_DEBUG_AUDIT_ENABLED": "false",
    }
    try:
        process = subprocess.run(
            [sys.executable, "-m", "app.agent_specs.debug_worker"],
            input=body.model_dump_json(),
            text=True,
            capture_output=True,
            timeout=240,
            check=False,
            cwd=Path(__file__).resolve().parents[3],
            env=env,
        )
        result = json.loads(process.stdout)
        if process.returncode:
            raise HTTPException(502, result.get("message", "isolated debug failed"))
        return result
    except subprocess.TimeoutExpired as error:
        raise HTTPException(504, "isolated debug exceeded 240 seconds") from error
    except json.JSONDecodeError as error:
        raise HTTPException(502, "invalid isolated worker response") from error
