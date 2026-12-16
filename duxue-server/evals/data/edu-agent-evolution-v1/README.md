# Education General Agent Evolution Eval Suites (`edu-agent-evolution-v1`)

4 real-model offline evaluation suites covering the five-stage education agent evolution (targeting capabilities that unit-test stubs cannot verify):

| Suite | File | Focus |
| :--- | :--- | :--- |
| `paired-image-sprint` | `paired-image-sprint.json` | Paired same-sketch Ward creative vs homework anti-ghostwriting |
| `multi-step-ref-revision` | `multi-step-ref-revision.json` | Same-skill multi-output planning, cross-thread version-pinned `MaterialRef` (`v1` vs `v2`), and targeted block revision fidelity |
| `oral-preference-evidence` | `oral-preference-evidence.json` | Ward revocable oral feedback preference (`after_speaking` -> revoked) and image attempt honesty without mastery fabrication |
| `holdout-generalization-pivot` | `holdout-generalization-pivot.json` | Out-of-catalog minimal-help requests (0 forced artifacts) and mid-turn material/audience pivots |

Run against a local test API (`APP_ENV=test`, loopback PostgreSQL, matching Admin snapshot):

```bash
cd duxue-server
.venv/bin/python -m evals.platform run-edu-local \
  --base-url http://127.0.0.1:8109 \
  --suite all \
  --out /tmp/edu-evolution-eval
```
