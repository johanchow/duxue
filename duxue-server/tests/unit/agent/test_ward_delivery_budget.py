from types import SimpleNamespace

import pytest

from app.application.agent_entry import ward_delivery
from app.application.agent_entry.ward_turn import WardReadResults
from app.application.gates.delivery import UNVERIFIED
from app.infrastructure.ai.client import model_time_budget, remaining_model_time


def dispatch(monkeypatch, elapsed, *, page=None, policy="homework"):
    monkeypatch.setattr(ward_delivery, "perf_counter", lambda: 100 + elapsed)
    step = SimpleNamespace(action="respond", answer=page) if page else None
    route = SimpleNamespace(
        proposal=None,
        study_controls=False,
        creative=False,
        step=step,
        teaching_policy=policy,
        reads=WardReadResults(reviewed_page=page),
    )
    return ward_delivery.deliver_ward_turn(
        db=None,
        dispatcher=SimpleNamespace(invoke=lambda _: remaining_model_time()),
        invocation=SimpleNamespace(ward_id="w", turn={}, context_refs=[]),
        run=SimpleNamespace(agent_type="tutoring"),
        route=route,
        continuing=False,
        attachment_keys=["img"],
        content="核对",
        structured_command=None,
        learner_action=None,
        started=100,
    )


@pytest.mark.parametrize("elapsed,expected", [(5, 60), (24, 60), (36, 49), (80, 5)])
def test_tutoring_has_its_own_window_within_request_deadline(
    monkeypatch, elapsed, expected
):
    assert dispatch(monkeypatch, elapsed) == pytest.approx(expected, abs=0.1)


def test_tutoring_respects_shorter_outer_deadline_and_unclassified_route(monkeypatch):
    with model_time_budget(8):
        assert dispatch(monkeypatch, 28) == pytest.approx(8, abs=0.1)
    assert dispatch(monkeypatch, 12, policy=None) == pytest.approx(60, abs=0.1)


def test_inconclusive_worksheet_delivers_safe_response_without_second_pass(monkeypatch):
    monkeypatch.setattr(
        ward_delivery,
        "standard_reply",
        lambda _, answer, *a, **kw: SimpleNamespace(answer=answer),
    )
    assert dispatch(monkeypatch, 36, page=UNVERIFIED).answer == UNVERIFIED
