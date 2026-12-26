"""Declare a tool on its handler without global registration side effects."""

from typing import get_type_hints

from pydantic import TypeAdapter


def input_schema(arguments: type) -> dict:
    """Export Pydantic's schema without display-only labels in the wire contract."""
    schema = TypeAdapter(arguments).json_schema()
    schema.pop("title", None)
    for field in schema.get("properties", {}).values():
        field.pop("title", None)
        if "enum" in field:
            # An enum already fixes all allowable values, including their types.
            field.pop("type", None)
    return schema


def tool(
    tool_id: str,
    *,
    domain: str,
    description: str,
    timeout_ms: int,
    roles: tuple[str, ...],
    access: str = "read",
):
    def decorate(handler):
        arguments = get_type_hints(handler, include_extras=True)["args"]
        handler.tool_spec = {
            "kind": "tool",
            "id": tool_id,
            "handler_id": tool_id,
            "description": description,
            "owner_domain": domain,
            "access": access,
            "timeout_ms": timeout_ms,
            "allowed_roles": list(roles),
            "input_schema": input_schema(arguments),
            "output_schema": {"type": "object"},
        }
        return handler

    return decorate
