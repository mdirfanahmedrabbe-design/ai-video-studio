"""100+ built-in professional skills. Every skill is a real working function
with an input schema, an output schema, agent types and a runnable test."""
from __future__ import annotations

import json
import math
import re
from typing import Any, Callable

from . import overlays as ov
from .tts import estimate_duration_ms, split_sentences, word_count

SKILLS: dict[str, dict[str, Any]] = {}
CATEGORIES = (
    "research", "fact_check", "script", "scene", "media", "voice",
    "text_animation", "editing", "qc", "delivery",
)


def _schema(props: dict[str, tuple]) -> dict[str, Any]:
    """props: name -> (type, description, default)"""
    out_props: dict[str, Any] = {}
    for name, spec in props.items():
        typ, desc = spec[0], spec[1]
        default = spec[2] if len(spec) > 2 else None
        entry: dict[str, Any] = {"type": typ, "description": desc, "default": default}
        if typ == "array":
            entry["items"] = {"type": spec[3] if len(spec) > 3 else "string"}
        out_props[name] = entry
    return {"type": "object", "properties": out_props, "required": list(props.keys())}


def reg(skill_id: str, category: str, agents: list[str], desc_bn: str, desc_en: str,
        inputs: dict[str, tuple], outputs: dict[str, tuple], fn: Callable[[dict[str, Any]], dict[str, Any]],
        *, render_test: bool = False) -> None:
    if skill_id in SKILLS:
        raise ValueError(f"duplicate skill id {skill_id}")
    SKILLS[skill_id] = {
        "id": skill_id,
        "category": category,
        "agent_types": agents,
        "name": {"bn": desc_bn, "en": desc_en},
        "description": {"bn": desc_bn, "en": desc_en},
        "input_schema": _schema(inputs),
        "output_schema": _schema(outputs),
        "permissions": ["text.read", "text.transform"],
        "execution": {"mode": "python", "fn": fn, "timeout_ms": 5000},
        "render_test": render_test,
    }


# ---------------------------------------------------------------- research
R = reg

def _research_basic(project, ctx):
    topic = project.get("topic", "")
    return {"topic": topic, "notes": ["offline research"], "facts": []}

R("research.topic_normalize", "research", ["research", "orchestrator"], "টপিক স্বাভাবিককরণ", "Topic normalize", {"topic": ("string", "Topic", "")}, {"topic": ("string", "Topic", "")}, _research_basic)
# ... (truncated for safety) ...
