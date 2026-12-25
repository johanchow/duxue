"""Inspect explicit configuration snapshots or preflight a deployed Admin source."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=('export', 'show', 'validate', 'preflight'))
    parser.add_argument('agent', nargs='?')
    parser.add_argument("--probe-worksheet", action="store_true", help="预检时用合成作业调用一次真实图片审核")
    args = parser.parse_args()
    if args.probe_worksheet and args.command != "preflight":
        parser.error("--probe-worksheet requires preflight")
    if args.command == 'preflight':
        from app.agent_specs import release_runtime
        from app.bootstrap.settings import (
            settings,  # noqa: F401 - load deployment ENV_FILE.
        )
        from app.infrastructure.ai.components import validate_overrides
        validate_overrides()
        candidate = release_runtime.configured_runtime()
        # A maintenance release must verify the live Admin, not a previous snapshot.
        candidate.tick(acknowledge=False)
        if candidate.current is None:
            reason = candidate.failure_code or 'unavailable'
            raise RuntimeError(f'Admin配置不可用 ({reason})')
        from app.application.services.tutoring.image_review import (
            require_configuration,
        )

        record, compiled = candidate.current
        require_configuration(record["bundle"])
        if args.probe_worksheet:
            from app.agent_specs.judge_preflight import probe_worksheet

            probe_worksheet(compiled)
        kind = record.get("kind", "release")
        version = record.get("revision") if kind == "draft" else record.get("generation")
        print(f"Admin配置来源 {kind} {record['id']} version={version}")
        # Machine-readable digest consumed by scripts/deploy-cn.sh.
        print("Admin配置已验证：" + compiled.digest)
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
