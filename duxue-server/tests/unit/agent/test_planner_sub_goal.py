import pytest
from jsonschema import validate

from app.agent_specs.education_workspace import SkillChoice


@pytest.mark.parametrize('value', [None, '', '  \n\t', '制作错题课件'])
@pytest.mark.parametrize('action', ['run_skill', 'finish'])
def test_optional_sub_goal_wire_schema_and_normalization(value, action):
    payload = {'skill': 'general', 'action': action, 'sub_goal': value}
    validate(payload, SkillChoice.model_json_schema())
    assert SkillChoice.model_validate(payload).sub_goal == (value if value and value.strip() else None)


def test_omitted_sub_goal_remains_optional():
    assert SkillChoice(skill='general', action='finish').sub_goal is None
