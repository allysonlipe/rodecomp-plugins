import difflib
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
MOD_ID_RE = re.compile(r"^[a-zA-Z0-9_-]+$")


class ModError(Exception):
    pass


def _read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        if default is None:
            raise ModError(f"missing file: {path}")
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as e:
        raise ModError(f"invalid json in {path}: {e}") from e


def _norm_path(p):
    return str(Path(p)).replace("\\", "/")


def _read_text(path):
    return Path(path).read_text(encoding="utf-8-sig")


def _write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _merged_path(root, unit):
    root = Path(root)
    h = hashlib.sha1(unit.encode("utf-8")).hexdigest()[:12]
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", unit.replace("/", "__"))
    return root / "build" / "mod_merged" / f"{h}__{safe}"


def _change_ops(orig_lines, mod_lines):
    ops = []
    sm = difflib.SequenceMatcher(None, orig_lines, mod_lines)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        ops.append({
            "tag": tag,
            "i1": i1, "i2": i2,
            "span_end": i2 if i2 > i1 else i1 + 1,
            "new": tuple(mod_lines[j1:j2]),
        })
    return ops


def merge_replaced_unit(root, unit, replacements):
    """Merge multiple full-file replacements of the same unit against original source.
    replacements: [{"mod": id, "path": path}, ...] in enabled order.
    Returns {"path": merged_path, "mod": "merged", "mods": [...], "sources": [...]}.
    Raises ModError if modifications overlap/conflict in the original content.
    """
    root = Path(root)
    orig_path = root / unit
    if not orig_path.exists():
        raise ModError(f"cannot merge replacements for '{unit}': original file not found at {orig_path}")
    orig_text = _read_text(orig_path)
    orig_lines = orig_text.splitlines(keepends=True)

    accepted = []  # (mod, i1, i2, span_end, new_tuple)
    for rep in replacements:
        mod_id = rep["mod"]
        mod_lines = _read_text(rep["path"]).splitlines(keepends=True)
        if mod_lines == orig_lines:
            continue
        for op in _change_ops(orig_lines, mod_lines):
            i1, i2, span_end, new = op["i1"], op["i2"], op["span_end"], op["new"]
            for ex in accepted:
                if i1 < ex["span_end"] and ex["i1"] < span_end:
                    if ex["i1"] == i1 and ex["i2"] == i2 and ex["new"] == new:
                        break
                    raise ModError(
                        f"compile conflict: mods '{ex['mod']}' and '{mod_id}' modify overlapping parts of '{unit}' "
                        f"(original lines {i1+1}-{max(i2,i1+1)})"
                    )
            else:
                accepted.append({"mod": mod_id, "i1": i1, "i2": i2, "span_end": span_end, "new": new})

    if not accepted:
        # all identical to original (unlikely) - just use first
        return {"path": str(Path(replacements[0]["path"]).resolve()), "mod": replacements[0]["mod"], "mods": [r["mod"] for r in replacements]}

    # Apply all non-overlapping changes relative to original
    result = []
    cursor = 0
    for ch in sorted(accepted, key=lambda x: (x["i1"], x["i2"])):
        if ch["i1"] < cursor:
            raise ModError(f"compile conflict: overlapping merged changes in '{unit}'")
        result.extend(orig_lines[cursor:ch["i1"]])
        result.extend(list(ch["new"]))
        cursor = ch["i2"]
    result.extend(orig_lines[cursor:])

    merged_path = _merged_path(root, unit)
    _write_text(merged_path, "".join(result))
    return {
        "path": str(merged_path.resolve()),
        "mod": "merged",
        "mods": [r["mod"] for r in replacements],
        "sources": [str(Path(r["path"]).resolve()) for r in replacements],
    }


def discover_mods(mods_dir):
    mods_dir = Path(mods_dir)
    result = {}
    if not mods_dir.exists():
        return result
    for child in sorted(mods_dir.iterdir()):
        if not child.is_dir():
            continue
        manifest_path = child / "mod.json"
        if not manifest_path.exists():
            continue
        mod = _read_json(manifest_path)
        mod_id = mod.get("id") or child.name
        if not MOD_ID_RE.match(str(mod_id)):
            raise ModError(f"invalid mod id '{mod_id}' in {manifest_path}")
        if mod_id in result:
            raise ModError(f"duplicate mod id '{mod_id}'")
        mod.setdefault("id", mod_id)
        mod["_dir"] = child
        mod["_manifest"] = manifest_path
        result[mod_id] = mod
    return result


def load_profile(mods_dir, profile_name=None):
    mods_dir = Path(mods_dir)
    if profile_name is None:
        profile_name = "default"
    profile_path = mods_dir / "profiles" / f"{profile_name}.json"
    data = _read_json(profile_path, default={"enabled": []})
    enabled = data.get("enabled", [])
    if not isinstance(enabled, list):
        raise ModError(f"profile {profile_path}: 'enabled' must be a list")
    options = data.get("options", {}) if isinstance(data.get("options", {}), dict) else {}
    return {"name": profile_name, "path": profile_path if profile_path.exists() else None, "enabled": enabled, "options": options}


def resolve_mods(mods_dir, enabled_ids=None, profile_name=None, include_core_patches=True):
    mods_dir = Path(mods_dir)
    available = discover_mods(mods_dir)
    if enabled_ids is None:
        profile = load_profile(mods_dir, profile_name)
        enabled_ids = profile.get("enabled", [])
    else:
        profile = {"name": "explicit", "path": None, "enabled": list(enabled_ids), "options": {}}

    ordered = []
    seen = set()
    for mod_id in enabled_ids:
        if mod_id not in available:
            raise ModError(f"enabled mod not found: {mod_id}")
        if mod_id in seen:
            raise ModError(f"mod enabled more than once: {mod_id}")
        seen.add(mod_id)
        ordered.append(available[mod_id])

    # dependency/conflict checks
    enabled_set = {m["id"] for m in ordered}
    for mod in ordered:
        for req in mod.get("requires", []) or []:
            if req not in enabled_set:
                raise ModError(f"mod '{mod['id']}' requires '{req}'")
        for conflict in mod.get("conflicts", []) or []:
            if conflict in enabled_set:
                raise ModError(f"mod conflict: '{mod['id']}' conflicts with '{conflict}'")

    plan = {
        "root": str(ROOT),
        "mods_dir": str(mods_dir),
        "profile": profile,
        "enabled": [m["id"] for m in ordered],
        "mods": ordered,
        "binary_patches": [],
        "replace_units": {},
        "add_units": [],
        "exe_only_units": [],
        "extra_include_dirs": [],
        "defines": [],
        "prelude_overrides": {},
        "prelude_dirs": [],
        "extra_import_defs": [],
        "extra_link_inputs": [],
        "source_patches": [],
        "unit_meta": {},
    }

    if include_core_patches:
        core_dir = ROOT / "scripts" / "exe" / "patches"
        if core_dir.exists():
            try:
                import importlib.util
                import sys
                spec = importlib.util.spec_from_file_location("rodecomp_postprocess", ROOT / "scripts" / "exe" / "postprocess.py")
                postprocess = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(postprocess)
                for p in postprocess.discover(core_dir):
                    plan["binary_patches"].append({"path": str(p), "source": "core", "mod": None})
            except Exception:
                for p in sorted(core_dir.glob("[0-9][0-9][0-9][0-9]_*.py")):
                    plan["binary_patches"].append({"path": str(p), "source": "core", "mod": None})

    # compile/binary merge with compatibility checks
    replaced_by = {}   # unit -> [mod_id, ...]
    replace_sources = {}  # unit -> [{"mod": id, "path": path}, ...]
    added_by = {}
    prelude_by = {}
    binary_names = {}

    for mod in ordered:
        mod_dir = Path(mod["_dir"])
        mod_id = mod["id"]
        compile_cfg = mod.get("compile", {}) or {}

        for inc in compile_cfg.get("extra_include_dirs", []) or []:
            path = (mod_dir / inc).resolve()
            if str(path) not in plan["extra_include_dirs"]:
                plan["extra_include_dirs"].append(str(path))

        for d in compile_cfg.get("defines", []) or []:
            if d not in plan["defines"]:
                plan["defines"].append(d)

        for d in compile_cfg.get("prelude_dirs", []) or []:
            path = (mod_dir / d).resolve()
            if str(path) not in plan["prelude_dirs"]:
                plan["prelude_dirs"].append(str(path))

        for d in compile_cfg.get("extra_import_defs", []) or []:
            path = (mod_dir / d).resolve()
            s = str(path)
            if s not in plan["extra_import_defs"]:
                plan["extra_import_defs"].append(s)

        for d in compile_cfg.get("extra_link_inputs", []) or []:
            path = (mod_dir / d).resolve()
            if not path.exists():
                raise ModError(f"mod '{mod_id}' extra_link_input not found: {path}")
            s = str(path)
            if s not in plan["extra_link_inputs"]:
                plan["extra_link_inputs"].append(s)

        for unit, src in (compile_cfg.get("replace_units", {}) or {}).items():
            unit = _norm_path(unit)
            src_path = (mod_dir / src).resolve()
            if not src_path.exists():
                raise ModError(f"mod '{mod_id}' replace_units source not found: {src_path}")
            replaced_by.setdefault(unit, []).append(mod_id)
            replace_sources.setdefault(unit, []).append({"mod": mod_id, "path": str(src_path)})

        for item in (compile_cfg.get("add_units", []) or []):
            if isinstance(item, str):
                item = {"file": item}
            src_path = (mod_dir / item["file"]).resolve()
            if not src_path.exists():
                raise ModError(f"mod '{mod_id}' add_units source not found: {src_path}")
            unit_key = _norm_path(item.get("unit", item["file"]))
            if unit_key in added_by or unit_key in replaced_by:
                owner = added_by.get(unit_key) or ",".join(replaced_by.get(unit_key, []))
                raise ModError(f"compile conflict: unit '{unit_key}' provided by '{owner}' and '{mod_id}'")
            added_by[unit_key] = mod_id
            plan["add_units"].append({
                "unit": unit_key,
                "path": str(src_path),
                "shape_of": item.get("shape_of"),
                "shape": item.get("shape"),
                "extra_includes": [str((mod_dir / x).resolve()) if not Path(x).is_absolute() else str(Path(x)) for x in (item.get("extra_includes", []) or [])],
                "mod": mod_id,
            })

        for item in (compile_cfg.get("exe_only_units", []) or []):
            src_path = (mod_dir / item["file"]).resolve()
            if not src_path.exists():
                raise ModError(f"mod '{mod_id}' exe_only_units source not found: {src_path}")
            unit_key = _norm_path(item.get("unit", item["file"]))
            if unit_key in added_by or unit_key in replaced_by:
                owner = added_by.get(unit_key) or ",".join(replaced_by.get(unit_key, []))
                raise ModError(f"compile conflict: unit '{unit_key}' provided by '{owner}' and '{mod_id}'")
            added_by[unit_key] = mod_id
            plan["exe_only_units"].append({
                "unit": unit_key,
                "path": str(src_path),
                "flags_of": item.get("flags_of"),
                "shape": item.get("shape"),
                "extra_includes": [str((mod_dir / x).resolve()) if not Path(x).is_absolute() else str(Path(x)) for x in (item.get("extra_includes", []) or [])],
                "mod": mod_id,
            })

        for unit, src in (compile_cfg.get("prelude_overrides", {}) or {}).items():
            unit = _norm_path(unit)
            src_path = (mod_dir / src).resolve()
            if not src_path.exists():
                raise ModError(f"mod '{mod_id}' prelude source not found: {src_path}")
            if unit in prelude_by:
                raise ModError(f"compile conflict: prelude for '{unit}' overridden by '{prelude_by[unit]}' and '{mod_id}'")
            prelude_by[unit] = mod_id
            plan["prelude_overrides"][unit] = {"path": str(src_path), "mod": mod_id}

        for bp in (mod.get("binary_patches", []) or []):
            if isinstance(bp, str):
                bp = {"file": bp}
            if bp.get("enabled", True) is False:
                continue
            src_path = (mod_dir / bp["file"]).resolve()
            if not src_path.exists():
                raise ModError(f"mod '{mod_id}' binary patch not found: {src_path}")
            key = src_path.stem
            if key in binary_names and binary_names[key] != str(src_path):
                raise ModError(f"binary patch id conflict: '{key}' provided by multiple sources")
            binary_names[key] = str(src_path)
            plan["binary_patches"].append({"path": str(src_path), "source": "mod", "mod": mod_id, "meta": bp})

        for sp in (mod.get("source_patches", []) or []):
            if isinstance(sp, str):
                sp = {"file": sp}
            src_path = (mod_dir / sp["file"]).resolve()
            if not src_path.exists():
                raise ModError(f"mod '{mod_id}' source patch not found: {src_path}")
            plan["source_patches"].append({"path": str(src_path), "strip": sp.get("strip", 1), "mod": mod_id})

    # Resolve replaced units: allow multiple mods if their changes do not overlap in the original source
    for unit, reps in replace_sources.items():
        if len(reps) == 1:
            plan["replace_units"][unit] = {"path": str(Path(reps[0]["path"]).resolve()), "mod": reps[0]["mod"], "mods": [reps[0]["mod"]]}
        else:
            plan["replace_units"][unit] = merge_replaced_unit(ROOT, unit, reps)

    return plan


def effective_binary_patch_paths(plan):
    return [Path(p["path"]) for p in plan.get("binary_patches", [])]


def plan_to_jsonable(plan):
    data = dict(plan)
    data["mods"] = [m["id"] for m in plan.get("mods", [])]
    data["binary_patches"] = [{"path": p["path"], "source": p.get("source"), "mod": p.get("mod")} for p in plan.get("binary_patches", [])]
    data["extra_link_inputs"] = list(plan.get("extra_link_inputs", []) or [])
    ru = {}
    for unit, item in (plan.get("replace_units", {}) or {}).items():
        if isinstance(item, dict):
            ru[unit] = {k: v for k, v in item.items() if k != "new"}
        else:
            ru[unit] = item
    data["replace_units"] = ru
    return data
