"""Composition root for the optional, isolated math adapter."""

import os

from app.infrastructure.math_engine.adapter import (
    MathEngineAdapter,
    SubprocessMathEngineAdapter,
)


def math_engine():
    mode = os.environ.get("MATH_ENGINE_MODE", "socket").strip().lower()
    app_env = os.environ.get("APP_ENV", "").strip().lower()
    if app_env not in {"local", "test"} and mode != "socket":
        raise ValueError(f"APP_ENV={app_env or 'unset'} requires MATH_ENGINE_MODE=socket")
    if mode == "subprocess":
        return SubprocessMathEngineAdapter()
    if mode != "socket":
        raise ValueError("MATH_ENGINE_MODE must be 'socket' or 'subprocess'")
    return MathEngineAdapter(
        os.environ.get("MATH_ENGINE_SOCKET", "/run/math/engine.sock")
    )


def tutoring_workflow(db):
    from app.application.services.tutoring.tutoring_workflow import TutoringWorkflow

    return TutoringWorkflow(db, math_engine=math_engine(), release_db_before_model=True)
