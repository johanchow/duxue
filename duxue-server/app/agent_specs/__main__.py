"""Inspect explicit configuration snapshots or preflight a deployed Admin source."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=('export', 'show', 'validate', 'preflight'))
    parser.add_argument('agent', nargs='?')
    args = parser.parse_args()
    if args.command == 'preflight':
        from app.agent_specs import release_runtime
        from app.bootstrap.settings import (
            settings,  # noqa: F401 - load deployment ENV_FILE.
        )
        from app.infrastructure.ai.components import validate_overrides
        validate_overrides()
        candidate = release_runtime.configured_runtime()
        # A maintenance release must verify the live Admin, not a previous snapshot.
        if os.getenv("AGENT_PREFLIGHT_REQUIRE_LIVE") != "1":
            candidate.restore_cache()
        candidate.tick(acknowledge=False)
        if candidate.current is None:
            reason = candidate.failure_code or 'unavailable'
            raise RuntimeError(f'Admin配置不可用 ({reason})')
        from app.application.capabilities.tutoring.image_review import (
            require_configuration,
        )

        require_configuration(candidate.current[0]['bundle'])
        print('Admin配置已验证：' + candidate.current[1].digest)
        return
    from app.agent_specs.catalog import load_catalog, render_mermaid
    catalog = load_catalog()
    if args.command == 'validate':
        print('Admin configuration snapshot valid')
    elif args.command == 'show':
        if args.agent not in catalog.specs:
            parser.error('show requires a registered workflow')
        print(json.dumps(catalog.expanded(args.agent), ensure_ascii=False, indent=2))
    else:
        path = Path(__file__).resolve().parents[3] / 'docs/technical/agent-flow-current.md'
        path.write_text(render_mermaid(catalog), encoding='utf-8')
        print(path)


if __name__ == '__main__':
    main()
