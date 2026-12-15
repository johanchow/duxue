"""Explicit student labels describe provenance, never correctness or mastery."""

from typing import Literal, get_args

LearnerAction = Literal["oral_expression", "prediction", "observation"]
ACTIONS = get_args(LearnerAction)
ATTEMPTS = {"attempt", *(f"try:{action}" for action in ACTIONS)}


def action_of(kind):
    action = kind.removeprefix("try:") if kind else None
    return action if action in ACTIONS else None
