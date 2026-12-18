"""Bounded, optional comparisons. Never execute expressions from the plan."""

import json
import math
import time
from html.parser import HTMLParser


class _Plans(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = []

    def handle_starttag(self, tag, attrs):
        self.values.extend(v for k, v in attrs if k == "data-dx-checks")


def _number(x):
    return type(x) in (float, int) and abs(x) <= 1e12


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _validate(c):
    _require(isinstance(c, dict), "检查项须为对象")
    op = c.get("op")
    extra = {
        "equal": {"then"},
        "ratio": {"then", "factor"},
        "opposite": {"then"},
        "approx": {"expected"},
        "undefined": set(),
        "conservation": {"parts"},
    }
    _require(
        isinstance(op, str)
        and op in extra
        and set(c) == {"set", "op", "field"} | extra[op],
        "检查项字段错误",
    )
    for k in ("set", "then"):
        if k in c:
            values = c[k]
            _require(
                isinstance(values, dict)
                and 0 < len(values) <= 8
                and all(_number(x) for x in values.values()),
                "无效设值",
            )
    if "then" in c:
        _require(
            c["set"].keys() == c["then"].keys() and c["set"] != c["then"],
            "对照须改变相同输入组的值",
        )
    if op == "ratio":
        _require(_number(c["factor"]) and c["factor"] not in (0, 1), "无效比例")
    if op == "approx":
        _require(_number(c["expected"]), "无效期望值")
    parts = c.get("parts", [])
    _require(
        isinstance(parts, list) and (op != "conservation" or 2 <= len(parts) <= 8),
        "守恒须指定分量",
    )
    keys = [c["field"], *parts]
    _require(
        all(isinstance(k, str) and 0 < len(k) <= 40 for k in keys)
        and len(set(keys)) == len(keys),
        "无效读数键",
    )
    return keys


_SAMPLE = """async ({setting, keys}) => {
  if (!window.__DX_STAGE_STATE__) return null;
  const read = () => window.__DX_STAGE_STATE__('parameters');
  const inputs = Array.from(document.querySelectorAll('input[data-dx-param]'));
  for (const [name, value] of Object.entries(setting)) {
    const el = inputs.find(e => e.dataset.dxParam === name);
    if (!el || el.disabled || !Object.hasOwn(read().parameters, name)) return null;
    el.value = String(value);
    if (!el.validity.valid) return null;
    for (const type of ['input','change']) el.dispatchEvent(new Event(type,{bubbles:true}));
  }
  await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done())));
  const {parameters, observations} = read();
  if (!observations || Object.entries(setting).some(([k,v]) => parameters[k] !== v)) return null;
  return keys.map(k => Object.hasOwn(observations,k) ? observations[k] : 'missing');
}"""


def _compare(c, a, b):
    op = c["op"]
    if op == "undefined":
        return a[0] is None
    if not all(_number(v) for v in a + b):
        return False
    x = a[0]
    if op == "conservation":
        target = sum(a[1:])
    elif op == "approx":
        target = c["expected"]
    elif op == "equal":
        target = b[0]
    elif op == "opposite":
        return x * b[0] < 0
    else:
        if x == 0 or b[0] == 0:
            return False
        return math.isclose(b[0], x * c["factor"], rel_tol=1e-3, abs_tol=1e-9)
    return math.isclose(x, target, rel_tol=1e-3, abs_tol=1e-9)


def verify_checks(page, source):
    """Run last, after screenshot and smoke tests. The browser context is then discarded."""
    if "data-dx-checks" not in source.lower():
        return [], []
    evidence = []
    start = time.monotonic()
    try:
        parser = _Plans()
        parser.feed(source)
        if not parser.values:
            return [], []
        _require(
            len(parser.values) == 1
            and parser.values[0]
            and len(parser.values[0]) <= 4096,
            "仅允许一个非空检查清单",
        )
        checks = json.loads(parser.values[0])
        _require(isinstance(checks, list) and 1 <= len(checks) <= 6, "须有 1–6 项检查")
        for c in checks:
            keys = _validate(c)
            samples = []
            for setting in [c["set"]] + ([c["then"]] if "then" in c else []):
                _require(time.monotonic() - start < 2, "采样超时")
                values = page.evaluate(_SAMPLE, {"setting": setting, "keys": keys})
                _require(
                    isinstance(values, list)
                    and len(values) == len(keys)
                    and all(v is None or _number(v) for v in values),
                    "设值未生效或缺少可见读数",
                )
                samples.append(values)
            _require(
                _compare(c, samples[0], samples[1] if len(samples) > 1 else []),
                f"{c['op']} {c['field']} 实测 {samples} 不符合预期",
            )
            evidence.append({"check": c, "samples": samples})
    except (ValueError, RecursionError, AssertionError) as e:
        return [f"data-dx-checks 第{len(evidence) + 1}项失败 {str(e)[:180]}"], []
    return [], evidence
