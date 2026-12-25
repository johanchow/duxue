"""Inventory exposes real definitions and exact workflow topology."""


def test_catalog_reports_running_release_generation(client, monkeypatch):
    from types import SimpleNamespace

    from app.agent_specs import release_runtime
    from app.agent_specs.admin_bundle import compile_bundle
    from app.agent_specs.configuration import snapshot_bundle

    compiled = compile_bundle(snapshot_bundle())
    release = {"id": "test-release", "generation": "28"}
    monkeypatch.setattr(
        release_runtime, "runtime", SimpleNamespace(current=(release, compiled))
    )
    monkeypatch.setenv("AGENT_ADMIN_INTERNAL_TOKEN", "inventory-test")
    monkeypatch.setenv("APP_ENV", "test")

    response = client.get(
        "/internal/agent-admin/catalog",
        headers={"Authorization": "Bearer inventory-test"},
    )
    assert response.status_code == 200
    assert response.json()["runtime"]["revision"] == "28"


def test_catalog_exposes_all_agents_and_workflows(client, monkeypatch):
    from app.agent_specs.catalog import load_catalog
    from app.agent_specs.definitions import base_definitions

    monkeypatch.setenv("AGENT_ADMIN_INTERNAL_TOKEN", "inventory-test")
    monkeypatch.setenv("APP_ENV", "test")
    response = client.get(
        "/internal/agent-admin/catalog",
        headers={"Authorization": "Bearer inventory-test"},
    )
    assert response.status_code == 200
    data = response.json()
    definitions = base_definitions()
    expected = {u.id for u in definitions.units.values() if u.kind == "agent"} | set(
        definitions.code_agents
    )
    assert {a["id"] for a in data["agents"]} == expected
    assert data["counts"]["agents"] == len(expected)
    assert data["counts"]["model_agents"] + data["counts"]["code_agents"] == len(
        expected
    )
    assert set(data["workflows"]) == set(load_catalog().specs)
    for agent in data["agents"]:
        assert agent["name"] and agent["description"] and agent["workflows"]
        assert data["definitions"][agent["id"]]["id"] == agent["id"]
        for workflow_id in agent["workflows"]:
            workflow = data["workflows"][workflow_id]
            assert workflow["invocation_agent"] == agent["id"] or any(
                n["ref"] == agent["id"] for n in workflow["nodes"]
            )
    for key, workflow in data["workflows"].items():
        from app.agent_specs.admin_bundle import _artifact_document

        assert workflow == _artifact_document(
            load_catalog().spec(key).model_dump(mode="json", by_alias=True)
        )
    assert data["source"] == "admin-snapshot"
    assert data["counts"]["gates"] == len(definitions.code_gates) + sum(
        u.kind == "gate" for u in definitions.units.values()
    )


def test_inventory_includes_gate_and_tool_types_and_workflow_descriptions():
    from app.agent_specs.inventory import management_inventory

    from app.agent_specs.configuration import snapshot_bundle
    data = management_inventory(snapshot_bundle())
    assert {item["id"] for item in data["components"]} == set(data["definitions"])
    assert len(data["components"]) == data["counts"]["components"]
    assert (
        len([item for item in data["components"] if item["kind"] == "gate"])
        == data["counts"]["gates"]
    )
    assert set(data["workflow_descriptions"]) == set(data["workflows"])
    assert all(data["workflow_descriptions"].values())
    components = {item["id"]: item for item in data["components"]}
    assert components["tutoring.leak-judge"]["type"] == "model-judge"
    assert components["tutoring.leak-judge"]["editable"] is True
    assert components["tutoring.widget_guidelines"]["editable"] is True
    assert components["tutoring.get_task_context"]["editable"] is True
    assert components["tutoring.get_task_context"]["editable_fields"] == [
        "display_name",
        "description",
    ]
    for item in data["components"]:
        assert item["description"] and item["name"] and item["type"]


def test_workflow_descriptions_require_admin_and_do_not_compile_a_bundle(client, monkeypatch):
    from app.api.v1 import agent_admin

    monkeypatch.setenv("AGENT_ADMIN_INTERNAL_TOKEN", "inventory-test")
    monkeypatch.setenv("APP_ENV", "test")

    def reject(_bundle):
        raise ValueError("code compatibility mismatch")

    monkeypatch.setattr(agent_admin, "compile_bundle", reject)
    url = "/internal/agent-admin/workflow-descriptions"
    assert client.get(url).status_code == 401
    response = client.get(url, headers={"Authorization": "Bearer inventory-test"})
    assert response.status_code == 200
    assert "逐页读卷" in response.json()["edu-worksheet-grading"]


def test_tool_inventory_uses_bound_handlers_and_snapshot():
    from app.api.v1.agent_admin import _catalog
    from app.agent_specs.configuration import snapshot_bundle
    from app.agent_runtime.tool_catalog import bootstrap_tools

    data = _catalog(snapshot_bundle())
    tools = {row["id"]: row for row in data["runtime_tools"]}
    assert set(tools) == {doc["id"] for doc in bootstrap_tools().values()}
    assert tools["math.compute"]["handler"].endswith("atomic.operations.handle_math_compute")
    assert tools["math.compute"]["skills"]
    assert tools["media.edit_image"]["model_setting"] == "IMAGE_EDIT_MODEL"
    assert {row["workflow"] for row in tools.values() if row["workflow"]} == {
        "interactive-courseware", "tutoring-blueprint"
    }
    for row in tools.values():
        assert bool(row["workflow"]) == (".tools.workflows." in row["handler"])
