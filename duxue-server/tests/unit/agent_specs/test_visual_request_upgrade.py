from app.agent_specs.configuration import read_snapshot


def test_upgrade_is_idempotent_preserves_models_and_checks_source_digest():
    from copy import deepcopy

    import pytest

    from scripts.upgrade_visual_request import upgrade

    source = read_snapshot()
    updated = upgrade(source)
    assert upgrade(updated)['bundle'] == updated['bundle']
    assert updated['bundle']['files']['agents/tutoring.turn.json']['models'] == source['bundle']['files']['agents/tutoring.turn.json']['models']
    assert updated['migration_source']['digest'] == source['digest']
    broken = deepcopy(source)
    broken['digest'] = 'invalid'
    with pytest.raises(ValueError, match='digest'):
        upgrade(broken)
