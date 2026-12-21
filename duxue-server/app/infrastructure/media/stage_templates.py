"""Golden Template Registry, Joint Parameter Reachability Validation, and Offline Assembly (MathStage v4)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

_TEMPLATES_DIR = Path(__file__).resolve().parent / "vendor" / "templates"

TemplateChangeKind = Literal["presentation_only", "scientific_params", "pedagogical_semantics"]


class BuoyancyCaochongConfig(BaseModel):
    """Constrained teaching configuration for the verified Caochong buoyancy golden template."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(default="曹冲称象 · 等量代换浮力实验", min_length=1, max_length=60)
    subject_name: str = Field(default="大象", min_length=1, max_length=12)
    weight_item_name: str = Field(default="石头", min_length=1, max_length=12)
    boat_mass_kg: int = Field(default=800, ge=200, le=2000)
    target_mass_kg: int = Field(default=2000, ge=400, le=2800)
    hull_area_m2: float = Field(default=4.0, ge=2.0, le=10.0)
    hull_height_m: float = Field(default=0.9, ge=0.6, le=1.8)
    stone_presets_kg: list[int] = Field(default_factory=lambda: [50, 100, 200], min_length=1, max_length=4)
    max_stones: int = Field(default=60, ge=10, le=120)
    show_formula: bool = False
    grade_hint: str = Field(default="小学高年级", max_length=30)

    @model_validator(mode="after")
    def validate_physical_and_joint_reachability(self):
        rho = 1000.0
        draft_empty = self.boat_mass_kg / (rho * self.hull_area_m2)
        draft_target = (self.boat_mass_kg + self.target_mass_kg) / (rho * self.hull_area_m2)
        if not (0 < draft_empty < draft_target < self.hull_height_m * 0.94):
            raise ValueError(
                f"船体尺度与载荷不匹配：空船吃水 {draft_empty:.3f}m、"
                f"满载吃水 {draft_target:.3f}m 须严格小于安全船高 {self.hull_height_m * 0.94:.3f}m"
            )
        if len(set(self.stone_presets_kg)) != len(self.stone_presets_kg):
            raise ValueError("stone_presets_kg 不能包含重复重量")
        for w in self.stone_presets_kg:
            if w < 10 or w > 1000:
                raise ValueError(f"单块重量 {w}kg 超出合理范围 [10, 1000]")
            if self.target_mass_kg % w != 0:
                raise ValueError(
                    f"联合参数不可达：{self.subject_name}体重 {self.target_mass_kg}kg "
                    f"无法由每块 {w}kg 的整块{self.weight_item_name}精确恢复水线"
                )
            needed = self.target_mass_kg // w
            if needed < 1 or needed > self.max_stones:
                raise ValueError(
                    f"联合参数不可达：每块 {w}kg 需要 {needed} 块，超出允许上限 max_stones={self.max_stones}"
                )
        return self


TEMPLATE_CATALOG: dict[str, dict[str, Any]] = {
    "buoyancy_caochong": {
        "id": "buoyancy_caochong",
        "version": "1.0.0",
        "title": "曹冲称象 · 等量代换浮力实验",
        "use_when": "曹冲称象故事、等量代换称重与浮力吃水线对照实验（空船→大象上船→画水线→离船→装石头对齐水线→换石重验证）",
        "js_file": "buoyancy-caochong.js",
        "mount_fn": "mountBuoyancyCaochong",
        "schema": BuoyancyCaochongConfig,
        "scientific_fields": frozenset(
            {"boat_mass_kg", "target_mass_kg", "hull_area_m2", "hull_height_m", "stone_presets_kg", "max_stones"}
        ),
        "presentation_fields": frozenset({"show_formula", "grade_hint"}),
        "semantic_fields": frozenset({"title", "subject_name", "weight_item_name"}),
    }
}


def list_template_catalog() -> list[dict[str, str]]:
    """Compact golden template descriptors for courseware.plan routing."""
    return [
        {"id": meta["id"], "title": meta["title"], "use_when": meta["use_when"]}
        for meta in TEMPLATE_CATALOG.values()
    ]


@lru_cache(maxsize=16)
def _load_template_js(filename: str) -> str:
    return (_TEMPLATES_DIR / filename).read_text(encoding="utf-8")


def classify_template_change(
    template_id: str,
    previous: dict[str, Any],
    updated: dict[str, Any],
) -> TemplateChangeKind:
    """Classify a template config edit into presentation_only / scientific_params / pedagogical_semantics."""
    meta = TEMPLATE_CATALOG[template_id]
    changed = {
        k
        for k in set(previous) | set(updated)
        if previous.get(k) != updated.get(k)
    }
    if changed & meta["semantic_fields"]:
        return "pedagogical_semantics"
    if changed & meta["scientific_fields"]:
        return "scientific_params"
    return "presentation_only"


def assemble_template_html(
    template_id: str,
    raw_config: dict[str, Any] | None = None,
) -> tuple[str, tuple[str, ...], dict[str, Any]]:
    """Validate config (including joint reachability) and deterministically assemble offline HTML."""
    if template_id not in TEMPLATE_CATALOG:
        raise ValueError(f"未知的黄金母版 ID: {template_id}")
    meta = TEMPLATE_CATALOG[template_id]
    validated = meta["schema"].model_validate(raw_config or {})
    cfg_dict = validated.model_dump(mode="json")
    template_js = _load_template_js(meta["js_file"])

    safe_cfg = json.dumps(cfg_dict, ensure_ascii=False).replace("</", "<\\/")
    html = (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f"<title>{cfg_dict['title']}</title>\n"
        "</head>\n"
        '<body class="dx-stage">\n'
        '<div id="dx-app"></div>\n'
        f"<script data-dx-template=\"{template_id}\">{template_js}</script>\n"
        "<script>\n"
        "(function(){\n"
        f"  var cfg = {safe_cfg};\n"
        f"  window.MathStageTemplates.{meta['mount_fn']}('#dx-app', cfg);\n"
        "})();\n"
        "</script>\n"
        "</body>\n"
        "</html>"
    )
    libs: list[str] = ["kit", "shell"]
    if cfg_dict.get("show_formula"):
        libs.append("katex")
    return html, tuple(libs), cfg_dict
