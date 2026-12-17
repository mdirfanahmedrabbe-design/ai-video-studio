"""Skills registry: 100+ built-in skills, enable/disable, run + run test,
and the Custom Skill Center (JSON manifest validation, unsafe permissions
rejected, import/export)."""
from __future__ import annotations

import json
import re
import tempfile
import time
from datetime import datetime, timezone
from typing import Any

from . import db
from .key_manager import AGENTS as GEMINI_AGENTS
SKILL_AGENT_TYPES = (
    "research", "fact_check", "script", "scene", "media", "voice",
    "text_animation", "editing", "qc", "delivery", "visual", "quality", "orchestrator",
)
# Skills may be tagged with a broader set of agent types than the Gemini
# key-manager agents (which only cover model-selection agents).
AGENTS = SKILL_AGENT_TYPES
from .skills_builtin import CATEGORIES, SKILLS, count_skills

ALLOWED_PERMISSIONS = {"text.read", "text.transform", "overlay.create", "network.fetch"}
UNSAFE_PERMISSION_HINTS = (
    "shell", "exec", "process", "spawn", "file", "fs.", "disk", "secret", "env", "key",
    "admin", "root", "sudo", "network.any", "network.unrestricted", "system", "install",
)
DECLARATIVE_OPS = (
    "template", "prefix", "suffix", "uppercase", "lowercase", "title", "regex_replace",
    "word_count", "json_pick", "join_lines", "concat",
)
CUSTOM_ID_RE = re.compile(r"^custom\.[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")


class SkillError(ValueError):
    pass


class SkillNotFound(KeyError):
    pass


class SkillDisabled(SkillError):
    pass


class UnsafePermissionError(SkillError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------ custom manifests
def validate_manifest(manifest: Any) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise SkillError("Manifest must be a JSON object")
    required = ["id", "name", "version", "description", "agent_types", "inputs", "outputs", "permissions", "execution"]
    for key in required:
        if key not in manifest:
            raise SkillError(f"Manifest is missing required field '{key}'")
    sid = manifest["id"]
    if not isinstance(sid, str) or not CUSTOM_ID_RE.match(sid) or len(sid) > 64:
        raise SkillError("Skill id must look like 'custom.vendor.skill_name' (lowercase letters, digits, underscores, dots), max 64 chars")
    if sid in SKILLS:
        raise SkillError(f"Skill id '{sid}' collides with a built-in skill")
    name = manifest["name"]
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise SkillError("Skill name must be a non-empty string (max 80 chars)")
    version = manifest["version"]
    if not isinstance(version, str) or not re.match(r"^\d+\.\d+(\.\d+)?([-+][A-Za-z0-9\.]+)?$", version):
        raise SkillError("Version must look like 1.0 or 1.0.0")
    if not isinstance(manifest["description"], str) or len(manifest["description"]) > 1000:
        raise SkillError("Description must be a string (max 1000 chars)")
    agents = manifest["agent_types"]
    if not isinstance(agents, list) or not agents or any(a not in AGENTS for a in agents):
        raise SkillError(f"agent_types must be a non-empty list using: {', '.join(AGENTS)}")
    for field in ("inputs", "outputs"):
        if not isinstance(manifest[field], dict):
            raise SkillError(f"'{field}' must be a JSON Schema object")
    perms = manifest["permissions"]
    if not isinstance(perms, list) or any(not isinstance(p, str) for p in perms):
        raise SkillError("permissions must be a list of strings")
    unsafe = [p for p in perms if p not in ALLOWED_PERMISSIONS]
    if unsafe:
        raise UnsafePermissionError(
            "Unsafe permission rejected: " + ", ".join(unsafe) +
            f". Allowed permissions: {', '.join(sorted(ALLOWED_PERMISSIONS))}"
        )
    execution = manifest["execution"]
    if not isinstance(execution, dict):
        raise SkillError("execution must be an object with mode and timeout_ms")
    mode = execution.get("mode")
    if mode not in ("declarative", "http"):
        raise SkillError("execution.mode must be 'declarative' or 'http'")
    timeout_ms = execution.get("timeout_ms", 3000)
    if not isinstance(timeout_ms, int) or not (100 <= timeout_ms <= 30000):
        raise SkillError("execution.timeout_ms must be an integer between 100 and 30000")
    if mode == "declarative":
        op = execution.get("op")
        if op not in DECLARATIVE_OPS:
            raise SkillError(f"execution.op must be one of: {', '.join(DECLARATIVE_OPS)}")
        if not isinstance(execution.get("params", {}), dict):
            raise SkillError("execution.params must be an object")
        if "network.fetch" in perms:
            raise SkillError("The 'network.fetch' permission is only valid for execution.mode 'http'")
    if mode == "http":
        url = execution.get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise SkillError("execution.url must be an https:// URL for http mode")
        if "network.fetch" not in perms:
            raise SkillError("http mode requires the 'network.fetch' permission (listed explicitly in permissions)")
        method = execution.get("method", "POST")
        if method not in ("POST", "GET"):
            raise SkillError("execution.method must be POST or GET")
    normalized = {
        "id": sid,
        "name": name.strip(),
        "version": version,
        "description": manifest["description"].strip(),
        "agent_types": list(agents),
        "inputs": manifest["inputs"],
        "outputs": manifest["outputs"],
        "permissions": list(perms),
        "execution": {**execution, "timeout_ms": timeout_ms},
    }
    return normalized


def _run_declarative(execution: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    op = execution.get("op")
    params = execution.get("params") or {}
    text = str(inputs.get("text", params.get("text", "")))
    if op == "prefix":
        return {"text": f"{params.get('prefix', '')}{text}"}
    if op == "suffix":
        return {"text": f"{text}{params.get('suffix', '')}"}
    if op == "uppercase":
        return {"text": text.upper()}
    if op == "lowercase":
        return {"text": text.lower()}
    if op == "title":
        return {"text": text.title()}
    if op == "template":
        try:
            rendered = str(params.get("template", "{text}")).format(**{**params, **inputs, "text": text})
        except Exception as exc:
            raise SkillError(f"template render failed: {exc}") from exc
        return {"text": rendered}
    if op == "regex_replace":
        return {"text": re.sub(str(params.get("pattern", "")), str(params.get("replacement", "")), text)}
    if op == "word_count":
        words = [w for w in re.split(r"\s+", text.strip()) if w]
        return {"text": text, "words": len(words)}
    if op == "json_pick":
        data = json.loads(text or "{}")
        key = str(params.get("key", ""))
        return {"value": data.get(key) if isinstance(data, dict) else None, "text": str(data.get(key, ""))}
    if op == "join_lines":
        items = inputs.get("items") or []
        return {"text": str(params.get("separator", "\n")).join(str(i) for i in items)}
    if op == "concat":
        parts = inputs.get("parts") or []
        return {"text": str(params.get("separator", " ")).join(str(p) for p in parts)}
    raise SkillError(f"Unsupported declarative op '{op}'")


def _run_http(execution: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    import httpx

    url = execution["url"]
    timeout = execution.get("timeout_ms", 3000) / 1000.0
    headers = {"content-type": "application/json", "user-agent": "AIVideoProductionStudio/1.0 custom-skill"}
    for k, v in (execution.get("headers") or {}).items():
        if isinstance(k, str) and isinstance(v, str) and k.lower() not in ("host", "authorization", "cookie"):
            headers[k] = v
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            if execution.get("method", "POST") == "GET":
                resp = client.get(url, params={k: str(v) for k, v in inputs.items()}, headers=headers)
            else:
                resp = client.post(url, json=inputs, headers=headers)
    except httpx.TimeoutException as exc:
        raise SkillError(f"custom skill timed out after {execution.get('timeout_ms')} ms") from exc
    except httpx.HTTPError as exc:
        raise SkillError(f"custom skill network error: {exc}") from exc
    if resp.status_code != 200:
        raise SkillError(f"custom skill endpoint returned HTTP {resp.status_code}")
    try:
        data = resp.json()
    except Exception as exc:
        raise SkillError("custom skill endpoint did not return JSON") from exc
    if not isinstance(data, dict):
        raise SkillError("custom skill endpoint must return a JSON object")
    return data


# ------------------------------------------------------------------ registry
def _custom_rows(user_id: str) -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM custom_skills WHERE user_id=? ORDER BY created_at", (user_id,))
    out = []
    for r in rows:
        try:
            manifest = json.loads(r["manifest_json"])
        except Exception:
            continue
        out.append({"manifest": manifest, "enabled": bool(r["enabled"]), "created_at": r["created_at"], "updated_at": r["updated_at"]})
    return out


def _builtin_enabled_map(user_id: str) -> dict[str, bool]:
    rows = db.query("SELECT skill_id, enabled FROM skill_state WHERE user_id=?", (user_id,))
    return {r["skill_id"]: bool(r["enabled"]) for r in rows}


def _serialize(skill: dict[str, Any], enabled: bool) -> dict[str, Any]:
    return {
        "id": skill["id"],
        "name": skill["name"],
        "category": skill["category"],
        "description": skill["description"],
        "agent_types": skill["agent_types"],
        "inputs_schema": skill["inputs_schema"],
        "outputs_schema": skill["outputs_schema"],
        "enabled": enabled,
        "builtin": bool(skill.get("builtin", False)),
        "version": skill.get("version", "1.0.0"),
    }


def list_skills(user_id: str, category: str | None = None, q: str | None = None) -> dict[str, Any]:
    enabled_map = _builtin_enabled_map(user_id)
    items = [_serialize(s, enabled_map.get(s["id"], True)) for s in SKILLS.values()]
    for row in _custom_rows(user_id):
        m = row["manifest"]
        items.append({
            "id": m["id"], "name": {"bn": m["name"], "en": m["name"]}, "category": "custom",
            "description": {"bn": m.get("description", ""), "en": m.get("description", "")},
            "agent_types": m.get("agent_types", []), "inputs_schema": m.get("inputs", {}),
            "outputs_schema": m.get("outputs", {}), "enabled": row["enabled"], "builtin": False,
            "version": m.get("version", "1.0.0"), "permissions": m.get("permissions", []),
            "execution": m.get("execution", {}),
        })
    total = len(items)
    enabled_count = sum(1 for i in items if i["enabled"])
    if category:
        items = [i for i in items if i["category"] == category]
    if q:
        needle = q.lower()
        def match(i: dict[str, Any]) -> bool:
            hay = " ".join([i["id"], i["name"].get("bn", ""), i["name"].get("en", ""), i["description"].get("bn", ""), i["description"].get("en", "")]).lower()
            return needle in hay
        items = [i for i in items if match(i)]
    cats = {c: sum(1 for i in items if i["category"] == c) for c in CATEGORIES}
    return {"skills": items, "total": total, "enabled_count": enabled_count, "filtered": len(items),
            "categories": cats, "builtin_total": count_skills()}


def get_skill_meta(user_id: str, skill_id: str) -> dict[str, Any]:
    if skill_id in SKILLS:
        enabled = _builtin_enabled_map(user_id).get(skill_id, True)
        return _serialize(SKILLS[skill_id], enabled)
    for row in _custom_rows(user_id):
        if row["manifest"]["id"] == skill_id:
            m = row["manifest"]
            return {**m, "enabled": row["enabled"], "builtin": False,
                    "name": {"bn": m["name"], "en": m["name"]},
                    "description": {"bn": m["description"], "en": m["description"]},
                    "inputs_schema": m.get("inputs", {}), "outputs_schema": m.get("outputs", {})}
    raise SkillNotFound(skill_id)


def is_enabled(user_id: str, skill_id: str) -> bool:
    if skill_id in SKILLS:
        return _builtin_enabled_map(user_id).get(skill_id, True)
    for row in _custom_rows(user_id):
        if row["manifest"]["id"] == skill_id:
            return row["enabled"]
    return False


def set_enabled(user_id: str, skill_id: str, enabled: bool) -> dict[str, Any]:
    if skill_id in SKILLS:
        if db.is_postgres():
            db.execute(
                "INSERT INTO skill_state (user_id, skill_id, enabled) VALUES (?,?,?) "
                "ON CONFLICT (user_id, skill_id) DO UPDATE SET enabled=EXCLUDED.enabled",
                (user_id, skill_id, 1 if enabled else 0),
            )
        else:
            db.execute(
                "INSERT INTO skill_state (user_id, skill_id, enabled) VALUES (?,?,?) "
                "ON CONFLICT(user_id, skill_id) DO UPDATE SET enabled=excluded.enabled",
                (user_id, skill_id, 1 if enabled else 0),
            )
        return {"id": skill_id, "enabled": bool(enabled)}
    for row in _custom_rows(user_id):
        if row["manifest"]["id"] == skill_id:
            db.execute("UPDATE custom_skills SET enabled=?, updated_at=? WHERE user_id=? AND id=?",
                       (1 if enabled else 0, _now(), user_id, skill_id))
            return {"id": skill_id, "enabled": bool(enabled)}
    raise SkillNotFound(skill_id)


def _inputs_with_defaults(schema: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    props = (schema or {}).get("properties") or {}
    merged: dict[str, Any] = {}
    for name, spec in props.items():
        if name in inputs:
            merged[name] = inputs[name]
        elif "default" in spec:
            merged[name] = spec["default"]
        elif name in ((schema or {}).get("required") or []):
            raise SkillError(f"Missing required input '{name}'")
    for name, value in inputs.items():
        merged.setdefault(name, value)
    # light type checks for required fields
    for name in (schema or {}).get("required") or []:
        if name not in merged:
            raise SkillError(f"Missing required input '{name}'")
        expected = ((schema or {}).get("properties") or {}).get(name, {}).get("type")
        value = merged[name]
        ok = True
        if expected == "string":
            ok = isinstance(value, str)
        elif expected == "integer":
            ok = isinstance(value, int) and not isinstance(value, bool)
        elif expected == "number":
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        elif expected == "array":
            ok = isinstance(value, list)
        elif expected == "object":
            ok = isinstance(value, dict)
        elif expected == "boolean":
            ok = isinstance(value, bool)
        if not ok:
            raise SkillError(f"Input '{name}' must be of type {expected}")
    return merged


def _validate_outputs(schema: dict[str, Any], output: Any) -> None:
    if not isinstance(output, dict):
        raise SkillError("Skill output must be a JSON object")
    for name in (schema or {}).get("required") or []:
        if name not in output:
            raise SkillError(f"Skill output is missing '{name}'")


def _execute(skill: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    return skill["fn"](inputs)


def run_skill(user_id: str, skill_id: str, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    inputs = inputs or {}
    started = time.perf_counter()
    if skill_id in SKILLS:
        skill = SKILLS[skill_id]
        if not is_enabled(user_id, skill_id):
            raise SkillDisabled(f"Skill '{skill_id}' is disabled")
        merged = _inputs_with_defaults(skill["inputs_schema"], inputs)
        output = _execute(skill, merged)
        _validate_outputs(skill["outputs_schema"], output)
    else:
        row = next((r for r in _custom_rows(user_id) if r["manifest"]["id"] == skill_id), None)
        if not row:
            raise SkillNotFound(skill_id)
        if not row["enabled"]:
            raise SkillDisabled(f"Custom skill '{skill_id}' is disabled")
        manifest = row["manifest"]
        skill = {
            "id": skill_id, "inputs_schema": manifest.get("inputs", {}),
            "outputs_schema": manifest.get("outputs", {}),
        }
        merged = _inputs_with_defaults(skill["inputs_schema"], inputs)
        execution = manifest.get("execution", {})
        if execution.get("mode") == "declarative":
            output = _run_declarative(execution, merged)
        else:
            output = _run_http(execution, merged)
        # validate declared output keys when the schema lists properties
        props = (skill["outputs_schema"] or {}).get("properties") or {}
        for name in (skill["outputs_schema"] or {}).get("required") or []:
            if name not in output:
                raise SkillError(f"Skill output is missing '{name}'")
        if not props and not output:
            raise SkillError("Skill returned no output")
    elapsed = int(round((time.perf_counter() - started) * 1000))
    return {"ok": True, "skill_id": skill_id, "output": output, "duration_ms": elapsed}


def run_test(user_id: str, skill_id: str) -> dict[str, Any]:
    """Run a skill with its schema defaults and verify the output contract."""
    started = time.perf_counter()
    try:
        meta = get_skill_meta(user_id, skill_id)
        schema = meta["inputs_schema"]
        defaults = {name: spec.get("default") for name, spec in (schema.get("properties") or {}).items()}
        result = run_skill(user_id, skill_id, defaults)
        extra: dict[str, Any] = {}
        if skill_id in SKILLS and SKILLS[skill_id].get("render_test"):
            from .overlays import render_overlay

            overlay = result["output"]["overlay"]
            with tempfile.TemporaryDirectory() as tmp:
                img, bbox = render_overlay(overlay, 1280, 720, out_path=f"{tmp}/overlay.png")
                alpha = img.getchannel("A").getextrema()[1]
                extra = {"rendered": True, "bbox": bbox, "max_alpha": alpha, "width": img.width, "height": img.height}
                if alpha == 0:
                    raise SkillError("rendered overlay is empty")
        return {"ok": True, "skill_id": skill_id, "passed": True, "output": result["output"], "extra": extra,
                "duration_ms": int(round((time.perf_counter() - started) * 1000))}
    except Exception as exc:
        return {"ok": False, "skill_id": skill_id, "passed": False, "error": str(exc),
                "duration_ms": int(round((time.perf_counter() - started) * 1000))}


# ------------------------------------------------------------- custom skills
def add_custom_skill(user_id: str, manifest: Any, enabled: bool = False) -> dict[str, Any]:
    normalized = validate_manifest(manifest)
    existing = db.query_one("SELECT id FROM custom_skills WHERE id=?", (normalized["id"],))
    if existing:
        raise SkillError(f"Custom skill '{normalized['id']}' already exists. Delete it first or use update.")
    now = _now()
    db.execute(
        "INSERT INTO custom_skills (id, user_id, manifest_json, enabled, created_at, updated_at) VALUES (?,?,?,?,?,?)",
        (normalized["id"], user_id, json.dumps(normalized, ensure_ascii=False), 1 if enabled else 0, now, now),
    )
    return {"id": normalized["id"], "enabled": bool(enabled), "manifest": normalized}


def update_custom_skill(user_id: str, skill_id: str, manifest: Any) -> dict[str, Any]:
    normalized = validate_manifest(manifest)
    if normalized["id"] != skill_id:
        raise SkillError("Manifest id must match the skill id being updated")
    row = db.query_one("SELECT enabled FROM custom_skills WHERE user_id=? AND id=?", (user_id, skill_id))
    if not row:
        raise SkillNotFound(skill_id)
    db.execute("UPDATE custom_skills SET manifest_json=?, updated_at=? WHERE user_id=? AND id=?",
               (json.dumps(normalized, ensure_ascii=False), _now(), user_id, skill_id))
    return {"id": skill_id, "enabled": bool(row["enabled"]), "manifest": normalized}


def delete_custom_skill(user_id: str, skill_id: str) -> None:
    row = db.query_one("SELECT id FROM custom_skills WHERE user_id=? AND id=?", (user_id, skill_id))
    if not row:
        raise SkillNotFound(skill_id)
    db.execute("DELETE FROM custom_skills WHERE user_id=? AND id=?", (user_id, skill_id))


def export_custom_skills(user_id: str) -> dict[str, Any]:
    return {"version": 1, "exported_at": _now(), "skills": [r["manifest"] for r in _custom_rows(user_id)]}


def import_custom_skills(user_id: str, pipeline: Any) -> dict[str, Any]:
    skills = pipeline.get("skills") if isinstance(pipeline, dict) else pipeline
    if not isinstance(skills, list):
        raise SkillError("Import payload must be a list of manifests or {skills: [...]}")
    imported, rejected = [], []
    for manifest in skills:
        try:
            normalized = validate_manifest(manifest)
            existing = db.query_one("SELECT id FROM custom_skills WHERE id=?", (normalized["id"],))
            now = _now()
            if existing:
                db.execute("UPDATE custom_skills SET manifest_json=?, updated_at=? WHERE id=? AND user_id=?",
                           (json.dumps(normalized, ensure_ascii=False), now, normalized["id"], user_id))
            else:
                db.execute(
                    "INSERT INTO custom_skills (id, user_id, manifest_json, enabled, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                    (normalized["id"], user_id, json.dumps(normalized, ensure_ascii=False), 0, now, now),
                )
            imported.append(normalized["id"])
        except Exception as exc:
            rejected.append({"id": manifest.get("id") if isinstance(manifest, dict) else None, "error": str(exc)})
    return {"imported": imported, "rejected": rejected}
