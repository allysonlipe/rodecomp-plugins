import re
from pathlib import Path

import yaml

ROOT = Path(r"C:\Users\Usuário\Desktop\rodecomp-main\rodecomp-Plugin_Project")
SERVER = ROOT / "ARQUIVOS EXTERNOS" / "Rathena(PT-BR)"
SERVER_DB = SERVER / "db" / "re" / "skill_db.yml"
SKILL_CPP = SERVER / "src" / "map" / "skill.cpp"
OUT = ROOT / "mods" / "skill-aoe-cells" / "src" / "AoeShapeTable.h"

SQUARE, DIAMOND, BAND, LAYOUT, DIRECTIONAL = 1, 2, 3, 4, 5

body = yaml.safe_load(SERVER_DB.read_text(encoding="utf-8"))["Body"]
name_to_id = {str(s["Name"]): int(s["Id"]) for s in body if "Name" in s and "Id" in s}

band_ids = set()
for source in (SERVER / "src" / "map" / "skills").rglob("*.cpp"):
    text = source.read_text(encoding="utf-8", errors="ignore")
    if "map_foreachindir" not in text:
        continue
    for name in re.findall(r"SkillImpl\s*\(\s*([A-Z0-9_]+)\s*\)", text):
        if name in name_to_id:
            band_ids.add(name_to_id[name])

skill_text = SKILL_CPP.read_text(encoding="utf-8", errors="ignore")
init_start = skill_text.index("void skill_init_unit_layout")
init_end = skill_text.index("void skill_init_nounit_layout")
init_block = skill_text[init_start:init_end]

# ---------------------------------------------------------------------------
# Layout extraction
# ---------------------------------------------------------------------------

ARRAY_RE = re.compile(
    r"(?:static\s+)?(?:const\s+)?int32\s+(dx\d*)\s*\[\]\s*=\s*\{([^}]*)\}\s*;\s*"
    r"(?:static\s+)?(?:const\s+)?int32\s+(dy\d*)\s*\[\]\s*=\s*\{([^}]*)\}",
    re.S,
)


def parse_ints(raw):
    return [int(v.strip()) for v in raw.replace("\n", " ").split(",") if v.strip()]


def extract_arrays(snippet):
    result = []
    for match in ARRAY_RE.finditer(snippet):
        dx = parse_ints(match.group(2))
        dy = parse_ints(match.group(4))
        if len(dx) == len(dy):
            result.append(list(zip(dx, dy)))
    return result


def extract_special_layouts():
    """Named layouts from skill_init_unit_layout()'s if/case blocks."""
    marks = list(re.finditer(r"skill_id\s*==\s*([A-Z][A-Z0-9_]*)|case\s+([A-Z][A-Z0-9_]*)\s*:", init_block))
    layouts = {}
    for i, mark in enumerate(marks):
        name = mark.group(1) or mark.group(2)
        stop = marks[i + 1].start() if i + 1 < len(marks) else len(init_block)
        snippet = init_block[mark.end():stop]
        break_pos = snippet.find("break;")
        if break_pos != -1:
            snippet = snippet[:break_pos]
        arrays = extract_arrays(snippet)
        if arrays and name in name_to_id:
            layouts.setdefault(name, arrays)
    return layouts


def extract_directional_layouts():
    """The eight-direction layouts for wall skills."""
    result = {}
    for group in ["firewall", "icewall", "earthstrain", "firerain"]:
        match = re.search(group + r"_unit_pos\s*=\s*pos\s*;", init_block)
        if not match:
            continue
        rest = init_block[match.end():]
        loop = re.search(r"for\s*\(\s*i\s*=\s*0\s*;\s*i\s*<\s*8\s*;\s*i\+\+\s*\)\s*\{", rest)
        if not loop:
            continue
        depth = 0
        body = ""
        for ch in rest[loop.end():]:
            if ch == "{":
                depth += 1
            elif ch == "}":
                if depth == 0:
                    break
                depth -= 1
            body += ch
        arrays = extract_arrays(body)
        if not arrays:
            continue
        if group in ("firewall", "icewall"):
            for direction in range(8):
                if direction & 1:
                    result[(group, direction)] = arrays[0 if direction & 2 else 1]
                else:
                    result[(group, direction)] = arrays[2 if direction % 4 == 0 else 3]
        else:
            for direction in range(8):
                result[(group, direction)] = arrays[0 if direction in (0, 1, 3, 4, 5, 7) else 1]
    return result


special = extract_special_layouts()
directional = extract_directional_layouts()

# ---------------------------------------------------------------------------
# Level helpers
# ---------------------------------------------------------------------------


def level_map(value, key):
    if value is None:
        return {}
    if isinstance(value, list):
        result = {}
        for entry in value:
            if isinstance(entry, dict) and "Level" in entry and key in entry:
                result[int(entry["Level"])] = int(entry[key])
        return result
    return {0: int(value)}


def radius_for(skill):
    values = level_map(skill.get("SplashArea"), "Area")
    if not values:
        return [0] * 16
    default = values.get(0, next(iter(values.values())))
    return [14 if values.get(level, default) < 0 else min(14, values.get(level, default)) for level in range(16)]


def length_for(skill):
    values = level_map(skill.get("ActiveInstance"), "Max")
    return max(0, min(255, max(values.values(), default=0)))


# ---------------------------------------------------------------------------
# Build layout table
# ---------------------------------------------------------------------------

layout_offsets = []
layouts = []


def add_layout(offsets):
    start = len(layout_offsets)
    layout_offsets.extend(offsets)
    layouts.append((start, len(offsets)))
    return len(layouts) - 1


entries = []
for skill in body:
    sid = int(skill.get("Id", 0))
    if sid <= 0:
        continue
    radius = radius_for(skill)
    flags = skill.get("Flags") or {}
    diamond = bool(flags.get("DiamondSplash", False)) if isinstance(flags, dict) else False
    band = sid in band_ids
    if band:
        entries.append((sid, BAND, length_for(skill), 0, 15, radius, -1))
        continue
    if diamond:
        entries.append((sid, DIAMOND, 0, 0, 15, radius, -1))
        continue
    if any(radius):
        entries.append((sid, SQUARE, 0, 0, 15, radius, -1))

# Direction-dependent wall layouts (8 consecutive layouts each).
for group, name in [
    ("firewall", "MG_FIREWALL"),
    ("icewall", "WZ_ICEWALL"),
    ("earthstrain", "WL_EARTHSTRAIN"),
    ("firerain", "RL_FIRE_RAIN"),
]:
    sid = name_to_id.get(name)
    if sid is None or not any(key[0] == group for key in directional):
        continue
    first = len(layouts)
    for direction in range(8):
        add_layout(directional[(group, direction)])
    entries.append((sid, DIRECTIONAL, 0, 0, 15, [0] * 16, first))

# Named static layouts from the server source.
for name, arrays in special.items():
    sid = name_to_id[name]
    if name == "NJ_TATAMIGAESHI":
        for layout, low, high in zip(arrays[:3], [1, 2, 4], [1, 3, 15]):
            entries.append((sid, LAYOUT, 0, low, high, [0] * 16, add_layout(layout)))
    else:
        entries.append((sid, LAYOUT, 0, 0, 15, [0] * 16, add_layout(arrays[0])))

entries.sort(key=lambda item: (item[0], item[3]))

lines = [
    "#ifndef MODS_SKILL_AOE_CELLS_AOE_SHAPE_TABLE_H",
    "#define MODS_SKILL_AOE_CELLS_AOE_SHAPE_TABLE_H",
    "",
    "#include <cstdint>",
    "",
    "namespace SkillAoeCellsShape {",
    "enum Shape : unsigned char { kSquare = 1, kDiamond = 2, kBand = 3, kLayout = 4, kDirectional = 5 };",
    "",
    "struct Offset {",
    "  signed char dx;",
    "  signed char dy;",
    "};",
    "",
    "struct Layout {",
    "  std::int16_t start;",
    "  std::int16_t count;",
    "};",
    "",
    "struct Entry {",
    "  std::int16_t id;",
    "  unsigned char shape;",
    "  unsigned char length;",
    "  unsigned char minLevel;",
    "  unsigned char maxLevel;",
    "  unsigned char radius[16];",
    "  std::int16_t layout;",
    "};",
    "",
    "static const Offset kOffsets[] = {",
]
for dx, dy in layout_offsets:
    lines.append("  {%d,%d}," % (dx, dy))
lines += [
    "};",
    "",
    "static const Layout kLayouts[] = {",
]
for start, count in layouts:
    lines.append("  {%d,%d}," % (start, count))
lines += [
    "};",
    "",
    "static const Entry kEntries[] = {",
]
for sid, shape, length, low, high, radius, layout in entries:
    radii = ",".join(str(v) for v in radius)
    lines.append("  {%d,%d,%d,%d,%d,{%s},%d}," % (sid, shape, length, low, high, radii, layout))
lines += [
    "};",
    "",
    "static const int kEntryCount = sizeof(kEntries) / sizeof(kEntries[0]);",
    "static const int kLayoutCount = sizeof(kLayouts) / sizeof(kLayouts[0]);",
    "",
    "}",
    "",
    "#endif",
    "",
]
OUT.write_text("\n".join(lines), encoding="utf-8", newline="\n")
print("entries", len(entries), "layouts", len(layouts), "offsets", len(layout_offsets), "->", OUT)
