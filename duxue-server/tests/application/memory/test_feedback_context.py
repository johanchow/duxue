import pytest
from sqlalchemy.exc import OperationalError

from app.application.commands.memory import (
    MemoryAccessDenied,
    SqlAlchemyMemoryCommandService,
    SqlAlchemyMemoryFacade,
)
from app.application.queries.context_builder import ContextBuilder
from tests.support.factories import create_ward


def test_feedback_is_opt_in_scoped_and_revocable(db, monkeypatch):
    ward, other = create_ward(db), create_ward(db)
    commands, reader = SqlAlchemyMemoryCommandService(db), SqlAlchemyMemoryFacade(db)

    def context(action, actor=ward):
        return ContextBuilder(reader).build(
            run_id="another-run",
            ward_id=actor.id,
            actor_id=actor.id,
            actor_role="ward",
            agent_type="tutoring",
            context_refs=[],
            learner_action=action,
        )

    commands.change_feedback(ward.id, "after_speaking", 0)
    oral = context("oral_expression")
    assert oral.session["feedback_timing"] == "after_speaking"
    assert oral.session["current_instruction_takes_precedence"]
    assert "after_speaking" not in str(oral.trace_snapshot())
    assert "feedback_timing" not in context("prediction").session
    assert "feedback_timing" not in context("oral_expression", other).session
    with pytest.raises(MemoryAccessDenied):
        reader.feedback(ward.id, other.id, "ward")
    commands.change_feedback(ward.id, "immediate", 1)
    assert context("oral_expression").session["feedback_timing"] == "immediate"
    commands.change_feedback(ward.id, None, 2)
    assert "feedback_timing" not in context("oral_expression").session

    def unavailable(*args):
        raise OperationalError("offline", None, None)

    monkeypatch.setattr(reader, "resolve_context", unavailable)
    assert context("oral_expression").session == {"learner_action": "oral_expression"}
