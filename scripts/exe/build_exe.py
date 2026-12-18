"""Build every unit in data/compile.json, link them into Ragexe.exe (+ .pdb, .map) and post-process it.

Optional and local: clank checks and merges never run this, and it does not
need td. It compiles with the exact compiler flags of data/compile.json using
the first MSVC v142 (14.29) + Windows SDK 10.0.19041 toolchain it finds:

  1. --toolchain DIR, or the RODECOMP_TOOLCHAIN environment variable: a
     directory laid out like td's toolchain (VC/Tools/MSVC/14.29.30133 and
     Program Files/Windows Kits/10).
  2. tools/toolchain in this repository (repo-local, standalone).
  3. .td/config.json, when `td setup` / `td toolchain install` ran here.
  4. A regular Visual Studio / Build Tools install found with vswhere, with
     the "MSVC v142 - VS 2019 C++ x64/x86 build tools (v14.29-16.11)" and
     "Windows 10 SDK (10.0.19041.0)" components:
         vs_buildtools.exe --add Microsoft.VisualStudio.Component.VC.14.29.16.11.x86.x64
                           --add Microsoft.VisualStudio.Component.Windows10SDK.19041

Vendor DLL imports (Bink, Granny, Stove, ...) come from scripts/exe/imports/*.def,
the exact import table of the original executable, so a declaration that does
not match the real DLL export fails at link time.

Compiles are incremental: a unit is rebuilt only when its flags, its source or
one of the headers it included (recorded with /showIncludes) changed; a project
file whose mtime moved but whose content did not (checkout, branch switch) does
not count. Objects go through a machine-wide cache (~/.clank/cache/exe, native
toolchains only; RODECOMP_OBJECT_CACHE=off or =<dir>), so a fresh worktree reuses
what another checkout compiled. Compilers take machine-wide slots shared with td
(~/.clank/slots; TD_COMPILE_SLOTS, default one per CPU), so several builds at
once do not oversubscribe the machine. Nothing recompiled and an exe from the
same link inputs present: the link is skipped.

Pipeline, in this order:
  1. compile   every unit of data/compile.json (+ EXE_ONLY_UNITS and mod units)
  2. link      Ragexe.exe, Ragexe.pdb, Ragexe.map
  3. patch     scripts/exe/postprocess.py applies core/mod binary patches in order

    python scripts/exe/build_exe.py                     # compile + link + patch, fail on any error
    python scripts/exe/build_exe.py --force-multiple    # accept duplicate definitions
    python scripts/exe/build_exe.py --link-only         # relink objects from a previous run (+ patch)
    python scripts/exe/build_exe.py --no-postprocess    # leave the linked exe unpatched
    python scripts/exe/build_exe.py --toolchain DIR     # use this toolchain directory
    python scripts/exe/build_exe.py --mods-dir mods --profile default
    python scripts/exe/build_exe.py --local-only        # never download/install toolchain
"""

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postprocess  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent
EXE_DIR = Path(__file__).resolve().parent
INCLUDE_NOTE = "Note: including file:"
MSVC_VERSION = "14.29.30133"
SDK_VERSION = "10.0.19041.0"
SYSTEM_LIBS = [
    "kernel32.lib", "user32.lib", "gdi32.lib", "advapi32.lib", "winmm.lib", "ws2_32.lib",
    "ole32.lib", "oleaut32.lib", "uuid.lib", "shell32.lib", "imm32.lib", "version.lib",
    "comctl32.lib", "comdlg32.lib", "shlwapi.lib", "wininet.lib", "gdiplus.lib", "bcrypt.lib",
    "dxguid.lib", "ddraw.lib", "d3d9.lib", "dinput8.lib", "dbghelp.lib", "crypt32.lib",
    "iphlpapi.lib", "psapi.lib", "wintrust.lib", "winhttp.lib", "netapi32.lib",
]


class ToolchainNotFound(Exception):
    pass


def _decode_output(data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("mbcs" if os.name == "nt" else "latin-1", errors="replace")


class Toolchain:
    def __init__(self, vc, kits, kind, origin, env=None):
        self.vc = Path(vc)
        self.kits = Path(kits)
        self.kind = kind
        self.origin = origin
        self.msvc = self.vc / "Tools" / "MSVC" / MSVC_VERSION
        self.bin = self.msvc / "bin" / "Hostx64" / "x86"
        self.env = dict(os.environ)
        self.env.update(env or {})

    def problems(self, link=True):
        missing = []
        if not (self.bin / "cl.exe").exists():
            missing.append(str(self.bin / "cl.exe"))
        if not (self.kits / "Include" / SDK_VERSION / "um" / "windows.h").exists():
            missing.append(str(self.kits / "Include" / SDK_VERSION / "um" / "windows.h"))
        if link:
            if not (self.msvc / "lib" / "x86" / "msvcrt.lib").exists():
                missing.append(str(self.msvc / "lib" / "x86" / "msvcrt.lib"))
            if not (self.kits / "Lib" / SDK_VERSION / "um" / "x86" / "kernel32.Lib").exists():
                missing.append(str(self.kits / "Lib" / SDK_VERSION / "um" / "x86" / "kernel32.Lib"))
        return missing

    def expand(self, value, native_paths=False):
        path = (lambda p: str(p)) if native_paths else self.path
        root = self.vc.parent
        if self.kits != root / "Program Files" / "Windows Kits" / "10":
            for sep in ("\\", "/"):
                value = value.replace(f"${{TC}}{sep}Program Files{sep}Windows Kits{sep}10", path(self.kits))
                value = value.replace(f"${{TC}}{sep}VC", path(self.vc))
        value = value.replace("${TC}", path(root))
        source = str(ROOT) if native_paths else self.path(ROOT)
        return value.replace("${SRC}", source.replace("\\", "/"))

    def path(self, p):
        if self.kind == "native":
            return str(p)
        return subprocess.run(["winepath", "-w", str(p)], capture_output=True, text=True, check=True).stdout.strip()

    def lib_env(self):
        sdk_lib = self.kits / "Lib" / SDK_VERSION
        return ";".join(self.path(p) for p in (
            self.msvc / "lib" / "x86", self.msvc / "atlmfc" / "lib" / "x86", sdk_lib / "ucrt" / "x86", sdk_lib / "um" / "x86"))

    def run(self, tool, args, env=None, cwd=None):
        exe = str(self.bin / tool)
        command = [exe, *args] if self.kind == "native" else ["wine", exe, *args]
        result = subprocess.run(command, env=env or self.env, cwd=cwd, capture_output=True)
        result.stdout = _decode_output(result.stdout)
        result.stderr = _decode_output(result.stderr)
        return result


def _layout(root, kind, origin, env=None):
    root = Path(root)
    return Toolchain(root / "VC", root / "Program Files" / "Windows Kits" / "10", kind, origin, env)


def _from_td():
    try:
        config = json.loads((ROOT / ".td" / "config.json").read_text(encoding="utf-8"))
        runner = config["runners"]["ragnarok"]
        return _layout(runner["toolchainRoot"], runner["type"], ".td/config.json", runner.get("env", {}))
    except (OSError, KeyError, ValueError, TypeError):
        return None


def _windows_kits_roots():
    roots = []
    try:
        import winreg
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows Kits\Installed Roots",
                                    0, winreg.KEY_READ | view) as key:
                    roots.append(Path(winreg.QueryValueEx(key, "KitsRoot10")[0]))
            except OSError:
                pass
    except ImportError:
        pass
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            roots.append(Path(base) / "Windows Kits" / "10")
    return list(dict.fromkeys(roots))


def _from_visual_studio(link):
    if os.name != "nt":
        return None
    kits = _windows_kits_roots()
    for vc in (path / "VC" for path in _vs_installs()):
        for kit in kits:
            candidate = Toolchain(vc, kit, "native", f"Visual Studio ({vc.parent})")
            if not candidate.problems(link):
                return candidate
    return None


VS_COMPONENTS = ["Microsoft.VisualStudio.Component.VC.14.29.16.11.x86.x64", "Microsoft.VisualStudio.Component.Windows10SDK.19041"]
BUILD_TOOLS_URL = "https://aka.ms/vs/17/release/vs_buildtools.exe"


def _vs_installs():
    base = os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
    vswhere = Path(base) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.exists():
        return []
    result = subprocess.run([str(vswhere), "-all", "-products", "*", "-format", "json", "-utf8"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return [Path(i["installationPath"]) for i in json.loads(result.stdout or "[]") if i.get("installationPath")]
    except ValueError:
        return []


def install_build_tools():
    add = [arg for component in VS_COMPONENTS for arg in ("--add", component)]
    installs = _vs_installs()
    installer = Path(os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)") / "Microsoft Visual Studio" / "Installer" / "setup.exe"
    if installs and installer.exists():
        command = [str(installer), "modify", "--installPath", str(installs[0]), *add, "--passive", "--norestart"]
        print(f"adding the components to {installs[0]} with the Visual Studio Installer...", flush=True)
    else:
        import tempfile
        import urllib.request
        bootstrapper = Path(tempfile.gettempdir()) / "vs_buildtools.exe"
        print(f"downloading {BUILD_TOOLS_URL}...", flush=True)
        urllib.request.urlretrieve(BUILD_TOOLS_URL, bootstrapper)
        command = [str(bootstrapper), *add, "--passive", "--wait", "--norestart"]
        print("installing Visual Studio Build Tools (several GB, this takes a while)...", flush=True)
    code = subprocess.run(command).returncode
    if code not in (0, 3010):
        raise ToolchainNotFound(f"the Visual Studio Installer failed with exit code {code}")


def _not_found_message(td, link):
    hint = ""
    if td is not None:
        hint = f"\n.td/config.json points to {td.vc.parent}, which lacks:\n  " + "\n  ".join(td.problems(link))
    return (
        f"no MSVC {MSVC_VERSION} (v142) + Windows SDK {SDK_VERSION} toolchain found.{hint}\n"
        "Either install them with the Visual Studio Installer (Build Tools 2019 or later):\n"
        f"  vs_buildtools.exe --add {VS_COMPONENTS[0]} --add {VS_COMPONENTS[1]}\n"
        "or pass --toolchain DIR / set RODECOMP_TOOLCHAIN to a td-layout toolchain directory\n"
        "(e.g. one installed by `td toolchain install`, or place it in tools/toolchain).")


def _from_local_repo():
    candidates = [ROOT / "tools" / "toolchain", ROOT / ".tools" / "toolchain"]
    for root in candidates:
        if not root.exists():
            continue
        tc = _layout(root, "native" if os.name == "nt" else "wine", f"repo-local ({root})")
        if not tc.problems(True):
            return tc
    return None


def find_toolchain(explicit=None, link=True, offer_install=True):
    explicit = explicit or os.environ.get("RODECOMP_TOOLCHAIN")
    if explicit:
        tc = _layout(explicit, "native" if os.name == "nt" else "wine", f"--toolchain/RODECOMP_TOOLCHAIN ({explicit})")
        missing = tc.problems(link)
        if missing:
            raise ToolchainNotFound(f"{explicit} is not a usable toolchain, missing:\n  " + "\n  ".join(missing))
        return tc
    if os.environ.get("RODECOMP_OFFLINE", "") in ("1", "true", "yes"):
        offer_install = False
    local = _from_local_repo()
    if local is not None:
        return local
    td = _from_td()
    if td is not None:
        if td.kind not in ("native", "wine"):
            raise ToolchainNotFound(f"td runner '{td.kind}' is not supported; use td's native (Windows) or wine runner")
        if not td.problems(link):
            return td
    vs = _from_visual_studio(link)
    if vs is not None:
        return vs
    message = _not_found_message(td, link)
    local_hint = "\nYou can place a repo-local toolchain at tools/toolchain or run scripts/setup/bootstrap_local.py."
    if not (offer_install and os.name == "nt" and sys.stdin.isatty()):
        raise ToolchainNotFound(message + local_hint)
    print(message, file=sys.stderr)
    try:
        answer = input(f"\nInstall MSVC {MSVC_VERSION} + Windows SDK {SDK_VERSION} now with the Visual Studio Installer? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        raise ToolchainNotFound("toolchain not installed" + local_hint)
    install_build_tools()
    vs = _from_visual_studio(link)
    if vs is None:
        raise ToolchainNotFound("the installer finished but the toolchain is still not found:\n" + message + local_hint)
    return vs


def load_mod_plan(mods_dir=None, profile=None, enabled=None, include_core_patches=True):
    if mods_dir is None and profile is None and enabled is None:
        return None
    scripts_mods = ROOT / "scripts" / "mods"
    if str(scripts_mods.parent) not in sys.path:
        sys.path.insert(0, str(scripts_mods.parent))
    from mods.loader import resolve_mods
    if mods_dir is None:
        mods_dir = ROOT / "mods"
    return resolve_mods(Path(mods_dir), enabled_ids=enabled, profile_name=profile, include_core_patches=include_core_patches)


def build_import_libs(tc, out_dir, extra_defs=None):
    lib_dir = out_dir / "importlibs"
    lib_dir.mkdir(exist_ok=True)
    libs = []
    defs = [*sorted((EXE_DIR / "imports").glob("*.def")), *(Path(d) for d in (extra_defs or []))]
    for definition in defs:
        lib = lib_dir / (definition.stem + ".lib")
        result = tc.run("lib.exe", ["/nologo", "/MACHINE:X86", f"/DEF:{tc.path(definition)}", f"/OUT:{tc.path(lib)}"])
        if result.returncode != 0:
            sys.exit(f"import library {definition.name} failed:\n{result.stdout}{result.stderr}")
        libs.append(lib)
    return libs


EXE_ONLY_UNITS = {
    "Recovered/nProtect/GameGuard.cpp": ("Source/Security/NProtectGameGuardMgr.cpp", []),
    "Recovered/jsoncons/JsonCppLoaderGlue.cpp": ("Source/Resource/Json/JsonCppLoader.cpp", ["Recovered/jsoncons/include"]),
    "Recovered/GPak/PakAuxiliary.cpp": ("Source/Archive/GPak.cpp", []),
}


def _resolve_source_path(unit_key, mod_plan):
    unit_key = str(unit_key).replace("\\", "/")
    if mod_plan:
        rep = mod_plan.get("replace_units", {}).get(unit_key)
        if rep:
            return Path(rep["path"])
    return ROOT / unit_key


def exe_units(config, mod_plan=None):
    # returns unit_key -> (shape, extra_includes(list[str]), source_path(Path))
    units = {}
    for unit, shape in config["units"].items():
        src = _resolve_source_path(unit, mod_plan)
        units[unit] = (shape, [], src)
    for unit, (flags_of, includes) in EXE_ONLY_UNITS.items():
        if mod_plan and unit in mod_plan.get("replace_units", {}):
            src = Path(mod_plan["replace_units"][unit]["path"])
        else:
            src = _resolve_source_path(unit, mod_plan)
        units[unit] = (config["units"][flags_of], list(includes), src)
    if mod_plan:
        for item in mod_plan.get("add_units", []) or []:
            unit = item["unit"]
            if item.get("shape") is not None:
                shape = item["shape"]
            elif item.get("shape_of"):
                shape = config["units"][item["shape_of"]]
            else:
                raise ValueError(f"add_units '{unit}' requires shape or shape_of")
            units[unit] = (shape, list(item.get("extra_includes", []) or []), Path(item["path"]))
        for item in mod_plan.get("exe_only_units", []) or []:
            unit = item["unit"]
            if item.get("shape") is not None:
                shape = item["shape"]
            elif item.get("flags_of"):
                shape = config["units"][item["flags_of"]]
            else:
                raise ValueError(f"exe_only_units '{unit}' requires shape or flags_of")
            units[unit] = (shape, list(item.get("extra_includes", []) or []), Path(item["path"]))
    return units


def unit_prelude(unit, mod_plan=None):
    unit = str(unit).replace("\\", "/")
    if mod_plan:
        ov = mod_plan.get("prelude_overrides", {}).get(unit)
        if ov:
            p = Path(ov["path"])
            return p if p.is_file() else None
        # search mod prelude dirs
        for d in mod_plan.get("prelude_dirs", []) or []:
            p = Path(d) / f"{unit}.h"
            if p.is_file():
                return p
    project = json.loads((ROOT / "data" / "decomp.json").read_text(encoding="utf-8"))
    directory = project.get("unitPrelude")
    if not directory:
        return None
    path = ROOT / directory / f"{unit}.h"
    return path if path.is_file() else None


def _alive(pid):
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


class Slots:
    STALE_MS = 30 * 60_000

    def __init__(self):
        self.dir = Path.home() / ".clank" / "slots"
        self.dir.mkdir(parents=True, exist_ok=True)
        try:
            self.count = max(1, int(os.environ.get("TD_COMPILE_SLOTS", "")))
        except ValueError:
            self.count = os.cpu_count() or 1

    def _stale(self, path):
        try:
            text = path.read_text().split()
            pid, since = int(text[0]), int(text[1])
        except (OSError, ValueError, IndexError):
            try:
                return time.time() * 1000 - path.stat().st_mtime * 1000 > self.STALE_MS
            except OSError:
                return False
        return not _alive(pid) or time.time() * 1000 - since > self.STALE_MS

    def acquire(self):
        while True:
            for i in range(self.count):
                path = self.dir / f"{i}.slot"
                try:
                    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                except PermissionError:
                    continue
                except FileExistsError:
                    if self._stale(path):
                        try:
                            path.unlink(missing_ok=True)
                        except PermissionError:
                            pass
                    continue
                with os.fdopen(fd, "w") as f:
                    f.write(f"{os.getpid()} {int(time.time() * 1000)}\n")
                return path
            time.sleep(0.05)

    @staticmethod
    def release(path):
        for _ in range(100):
            try:
                path.unlink(missing_ok=True)
                return
            except PermissionError:
                time.sleep(0.05)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class ObjectCache:
    MAX_ENTRIES = 8

    def __init__(self, tc, hash_file):
        setting = os.environ.get("RODECOMP_OBJECT_CACHE", "")
        off = setting in ("off", "0") or tc.kind != "native"
        self.dir = None if off else Path(setting or Path.home() / ".clank" / "cache" / "exe")
        self.hash_file = hash_file
        self.root = str(ROOT)
        self.troot = tc.path(ROOT)
        cl = tc.bin / "cl.exe"
        info = cl.stat()
        self.compiler = f"{cl}\0{info.st_size}\0{info.st_mtime_ns}"
        self.tree = self._tree_list() if self.dir else None

    @staticmethod
    def _tree_list():
        project = json.loads((ROOT / "data" / "decomp.json").read_text(encoding="utf-8"))
        paths = []
        for directory in sorted(set(project.get("sourceDirs", []) + project.get("includeDirs", []))):
            base = ROOT / directory
            if not base.exists():
                continue
            for dirpath, dirnames, filenames in os.walk(base):
                rel = Path(dirpath).relative_to(ROOT).as_posix()
                paths.extend(f"{rel}/{name}" for name in filenames)
        return _sha("\n".join(sorted(paths)).encode())

    def _project(self, path):
        try:
            return Path(path).resolve().is_relative_to(ROOT.resolve())
        except Exception:
            return path.lower().startswith(self.root.lower())

    def key(self, args, unit, prelude, env, source_path):
        norm = [a.replace(self.troot, "${ROOT}").replace(self.root, "${ROOT}") for a in args if not a.startswith("/Fo")]
        parts = [self.compiler, self.tree, json.dumps(env, sort_keys=True), *norm, unit,
                 str(source_path), self.hash_file(str(source_path)),
                 str(prelude and Path(prelude)), prelude and self.hash_file(str(prelude))]
        return _sha("\0".join(str(p) for p in parts).encode())

    def _manifest(self, key):
        return self.dir / "manifests" / key[:2] / f"{key}.json"

    def _entries(self, key):
        try:
            entries = json.loads(self._manifest(key).read_text(encoding="utf-8"))
            return entries if isinstance(entries, list) else []
        except (OSError, ValueError):
            return []

    def restore(self, key, obj):
        if not self.dir:
            return None
        for entry in self._entries(key):
            if not entry.get("deps"):
                continue
            ok = True
            for dep_path, h in entry["deps"].items():
                if self.hash_file(dep_path) != h:
                    ok = False
                    break
            if not ok:
                continue
            src = self.dir / "objects" / entry["out"][:2] / f"{entry['out']}.obj"
            try:
                shutil.copyfile(src, obj)
                os.utime(src)
            except OSError:
                continue
            return list(entry["deps"].keys())
        return None

    def store(self, key, obj, headers):
        if not self.dir:
            return
        try:
            deps = {}
            for path in headers:
                h = self.hash_file(path)
                if h is None:
                    return
                deps[str(Path(path))] = h
            data = obj.read_bytes()
            out = _sha(data)
            dst = self.dir / "objects" / out[:2] / f"{out}.obj"
            if not dst.exists():
                _write_atomic(dst, data)
            entries = [e for e in self._entries(key) if e["out"] != out and e["deps"] != deps]
            _write_atomic(self._manifest(key), json.dumps([{"out": out, "deps": deps}, *entries][:self.MAX_ENTRIES]).encode())
        except OSError:
            pass


def _write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    try:
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)


def compile_units(tc, config, out_dir, jobs, mod_plan=None):
    env = dict(tc.env)
    for key, value in config["env"].items():
        env[key] = tc.expand(value)

    stamps = {}
    hashes = {}

    def native(path):
        path = str(path)
        if os.name == "nt" and os.path.isabs(path) and not path.startswith("\\\\?\\"):
            return "\\\\?\\" + os.path.normpath(path)
        return path

    def stamp(path):
        path = str(path)
        if path not in stamps:
            try:
                info = os.stat(native(path))
                stamps[path] = [info.st_mtime_ns, info.st_size]
            except OSError:
                stamps[path] = None
        return stamps[path]

    def hash_file(path):
        path = str(path)
        if path not in hashes:
            try:
                hashes[path] = _sha(Path(native(path)).read_bytes())
            except OSError:
                hashes[path] = None
        return hashes[path]

    def unchanged(path, saved):
        now = stamp(path)
        if now is None:
            return False
        if now == saved[:2]:
            return True
        return len(saved) > 2 and now[1] == saved[1] and hash_file(path) == saved[2]

    def record_dep(path):
        s = stamp(path)
        if s is None:
            return None
        return [*s, hash_file(path)]

    def record_deps(paths, required):
        deps = {}
        for path in paths:
            rec = record_dep(path)
            if rec is not None:
                deps[str(path)] = rec
        return deps if all(str(p) in deps for p in required) else None

    def up_to_date(obj, record, key):
        if not obj.exists() or record is None or record.get("key") != key:
            return False
        return all(unchanged(path, saved) for path, saved in record["deps"].items())

    cache = ObjectCache(tc, hash_file)
    slots = Slots()

    mod_extra_includes = []
    mod_defines = []
    if mod_plan:
        mod_extra_includes = mod_plan.get("extra_include_dirs", []) or []
        mod_defines = mod_plan.get("defines", []) or []

    def build(item):
        unit, (shape, includes, source_path) = item
        obj = out_dir / (unit.replace("/", "_").replace("\\", "_") + ".obj")
        deps_file = obj.with_suffix(".deps.json")
        extra = [f"/I{tc.path(ROOT / directory)}" for directory in includes if not Path(directory).is_absolute()]
        extra += [f"/I{tc.path(directory)}" for directory in includes if Path(directory).is_absolute()]
        extra += [f"/I{tc.path(d)}" for d in mod_extra_includes]
        extra_defs = [f"/D{d}" for d in mod_defines]
        prelude = unit_prelude(unit, mod_plan)
        forced = [f"/FI{tc.path(prelude)}"] if prelude else []
        args = [*(tc.expand(a) for a in config["shapes"][shape]), *extra, *extra_defs, *forced, "/Z7", f"/Fo{tc.path(obj)}", tc.path(source_path)]
        key = "\x00".join([str(source_path), *args])
        try:
            record = json.loads(deps_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record = None
        if up_to_date(obj, record, key):
            return unit, obj, 0, "", "up to date"
        deps_file.unlink(missing_ok=True)
        cache_key = cache.key(args, unit, prelude, config["env"], source_path)
        headers = cache.restore(cache_key, obj)
        if headers is not None:
            deps = record_deps([source_path, *([prelude] if prelude else []), *headers], [source_path])
            if deps is not None:
                deps_file.write_text(json.dumps({"key": key, "deps": deps}), encoding="utf-8")
            return unit, obj, 0, "", "cached"
        slot = slots.acquire()
        try:
            result = tc.run("cl.exe", [*args, "/showIncludes"], env=env, cwd=ROOT)
        finally:
            slots.release(slot)
        output = []
        headers = []
        for line in (result.stdout + result.stderr).splitlines():
            if line.startswith(INCLUDE_NOTE):
                headers.append(line[len(INCLUDE_NOTE):].strip())
            else:
                output.append(line)
        if result.returncode == 0:
            deps = record_deps([source_path, *([prelude] if prelude else []), *headers], [source_path])
            if deps is not None:
                deps_file.write_text(json.dumps({"key": key, "deps": deps}), encoding="utf-8")
            cache.store(cache_key, obj, [str(source_path), *([str(prelude)] if prelude else []), *[str(h) for h in headers]])
        return unit, obj, result.returncode, "\n".join(output), "compiled"

    items = list(exe_units(config, mod_plan).items())
    results = [None] * len(items)
    progress = Progress(len(items))
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        pending = {pool.submit(build, item): index for index, item in enumerate(items)}
        for future in concurrent.futures.as_completed(pending):
            result = future.result()
            results[pending[future]] = result
            progress.update(result)
    progress.finish()
    failures = [r for r in results if r[2] != 0]
    for unit, _, _, output, _ in failures:
        print(f"== {unit}")
        print("\n".join(line for line in output.splitlines() if " error " in line or "fatal error" in line))
    how = Counter(r[4] for r in results)
    print(f"compiled {len(results) - len(failures)}/{len(results)} units ({how['up to date']} up to date, "
          f"{how['cached']} from the object cache, {how['compiled']} compiled)")
    return [r[1] for r in results if r[2] == 0], len(failures), how["up to date"] == len(results)


class Progress:
    def __init__(self, total):
        self.total = total
        self.done = self.rebuilt = self.failed = 0
        self.tty = sys.stderr.isatty()
        self.next_step = 10
        self.width = 0

    def update(self, result):
        unit, _, code, _, how = result
        self.done += 1
        self.rebuilt += 1 if how == "compiled" else 0
        self.failed += 1 if code != 0 else 0
        counts = f"[{self.done}/{self.total}] {self.rebuilt} rebuilt" + (f", {self.failed} failed" if self.failed else "")
        if self.tty:
            line = f"{counts}  {unit}"
            self.width = max(self.width, len(line))
            sys.stderr.write("\r" + line.ljust(self.width))
            sys.stderr.flush()
        else:
            if code != 0:
                print(f"failed: {unit}", file=sys.stderr, flush=True)
            if self.done * 100 >= self.next_step * self.total:
                print(counts, file=sys.stderr, flush=True)
                while self.next_step * self.total <= self.done * 100:
                    self.next_step += 10

    def finish(self):
        if self.tty and self.width:
            sys.stderr.write("\r" + " " * self.width + "\r")
            sys.stderr.flush()


def link(tc, objects, out_dir, extra_args):
    rsp = out_dir / "link.rsp"
    rsp.write_text("\n".join([*(f'"{tc.path(o)}"' for o in objects), *extra_args]), encoding="mbcs" if sys.platform == "win32" else "utf-8")
    exe = out_dir / "Ragexe.exe"
    outputs = (exe, exe.with_suffix(".pdb"), exe.with_suffix(".map"))
    for stale in outputs:
        stale.unlink(missing_ok=True)
    args = ["/nologo", "/MACHINE:X86", "/SUBSYSTEM:WINDOWS", "/LARGEADDRESSAWARE",
            "/DEBUG:FULL", f"/PDB:{tc.path(exe.with_suffix('.pdb'))}", f"/MAP:{tc.path(exe.with_suffix('.map'))}",
            "/INCREMENTAL:NO", "/OPT:REF", "/OPT:ICF",
            "/ERRORLIMIT:0", f"/OUT:{tc.path(exe)}", f"@{tc.path(rsp)}", *SYSTEM_LIBS]
    result = tc.run("link.exe", args)
    if result.returncode != 0:
        for partial in outputs:
            partial.unlink(missing_ok=True)
    return result.returncode, result.stdout + result.stderr, exe


def summarize(log, out_dir):
    (out_dir / "link.log").write_text(log, encoding="utf-8")
    duplicates = sorted(set(re.findall(r'(?:error LNK2005|warning LNK4006): "([^"]+)"', log)))
    unresolved = sorted(set(a or b for a, b in re.findall(r'unresolved external symbol (?:"[^"]+" \((\S+)\)|(\S+))', log)))
    print(f"link log: {out_dir / 'link.log'}")
    print(f"duplicate definitions: {len(duplicates)}")
    for symbol in duplicates:
        print(f"  {symbol}")
    print(f"unresolved symbols: {len(unresolved)}")
    codes = Counter(re.findall(r"error (LNK\d+)", log))
    if codes:
        print("linker errors: " + ", ".join(f"{code} x{count}" for code, count in codes.most_common()))


def _patch_files(mod_plan, no_postprocess):
    if no_postprocess:
        return []
    if mod_plan:
        return [Path(p["path"]) for p in mod_plan.get("binary_patches", [])]
    return [*sorted((EXE_DIR / "patches").glob("*.py")), EXE_DIR / "postprocess.py"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(ROOT / "build" / "exe"), help="output directory")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="parallel compiles")
    parser.add_argument("--force-multiple", action="store_true", help="link despite duplicate definitions (/FORCE:MULTIPLE)")
    parser.add_argument("--link-only", action="store_true", help="reuse the objects from a previous run")
    parser.add_argument("--toolchain", help="toolchain directory (td layout) or repo-local tools/toolchain")
    parser.add_argument("--no-postprocess", action="store_true", help="skip binary patches")
    parser.add_argument("--local-only", action="store_true", help="do not download/install toolchains")
    parser.add_argument("--mods-dir", default=str(ROOT / "mods"), help="mods directory")
    parser.add_argument("--profile", default=None, help="mod profile name (mods/profiles/<name>.json)")
    parser.add_argument("--mods", default=None, help="comma-separated enabled mod ids (overrides profile)")
    parser.add_argument("--no-core-patches", action="store_true", help="do not include scripts/exe/patches core patches")
    args = parser.parse_args()

    if args.local_only:
        os.environ["RODECOMP_OFFLINE"] = "1"

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    config = json.loads((ROOT / "data" / "compile.json").read_text(encoding="utf-8"))
    enabled = [m.strip() for m in args.mods.split(",") if m.strip()] if args.mods is not None else None
    mod_plan = None
    try:
        if enabled is not None or args.profile is not None or (Path(args.mods_dir).exists() and any((Path(args.mods_dir) / "profiles").glob("*.json"))):
            mod_plan = load_mod_plan(args.mods_dir, profile=args.profile, enabled=enabled, include_core_patches=not args.no_core_patches)
    except Exception as e:
        sys.exit(f"mod resolution failed: {e}")
    if mod_plan:
        print(f"mods: profile={mod_plan['profile'].get('name')} enabled={','.join(mod_plan.get('enabled', [])) or '(none)'} binary_patches={len(mod_plan.get('binary_patches', []))}")

    try:
        tc = find_toolchain(args.toolchain, offer_install=not args.local_only)
    except ToolchainNotFound as error:
        sys.exit(str(error))
    tc.env["LIB"] = tc.lib_env()
    print(f"toolchain: {tc.msvc} + {tc.kits} ({tc.kind}, from {tc.origin})", flush=True)

    all_up_to_date = False
    unit_map = exe_units(config, mod_plan)
    if args.link_only:
        objects = [out_dir / (unit.replace("/", "_").replace("\\", "_") + ".obj") for unit in unit_map]
        compile_failures = 0
    else:
        objects, compile_failures, all_up_to_date = compile_units(tc, config, out_dir, args.jobs, mod_plan=mod_plan)

    extra = ["/FORCE:MULTIPLE"] if args.force_multiple else []
    exe = out_dir / "Ragexe.exe"
    stamp_file = out_dir / "link.stamp.json"
    patch_files = _patch_files(mod_plan, args.no_postprocess)
    inputs = link_inputs(objects, extra, args.no_postprocess, patch_files, mod_plan)
    try:
        previous = json.loads(stamp_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = None
    if (all_up_to_date and not compile_failures and exe.exists() and previous
            and previous["inputs"] == inputs and previous.get("exe") == exe.stat().st_mtime_ns):
        print(f"up to date: {exe}")
        sys.exit(0)
    stamp_file.unlink(missing_ok=True)

    print(f"linking {len(objects)} objects...", flush=True)
    extra_defs = mod_plan.get("extra_import_defs", []) if mod_plan else []
    extra_link_inputs = [Path(p) for p in (mod_plan.get("extra_link_inputs", []) if mod_plan else [])]
    code, log, exe = link(tc, [*objects, *build_import_libs(tc, out_dir, extra_defs=extra_defs), *extra_link_inputs], out_dir, extra)
    summarize(log, out_dir)
    if code == 0:
        print(f"built {exe}")
        if not args.no_postprocess:
            try:
                if mod_plan:
                    postprocess.run(exe, patch_paths=patch_files, check_overlaps=True)
                else:
                    postprocess.run(exe)
            except postprocess.PatchError as error:
                exe.unlink(missing_ok=True)
                sys.exit(f"postprocess failed, removed {exe}: {error}")
        if not compile_failures:
            stamp_file.write_text(json.dumps({"inputs": inputs, "exe": exe.stat().st_mtime_ns}), encoding="utf-8")
    sys.exit(1 if code != 0 or compile_failures else 0)


def link_inputs(objects, extra, no_postprocess, patch_files=None, mod_plan=None):
    files = [Path(__file__), *sorted((EXE_DIR / "imports").glob("*.def")), EXE_DIR / "postprocess.py"]
    if patch_files is None:
        patch_files = [] if no_postprocess else sorted((EXE_DIR / "patches").glob("*.py"))
    files.extend([Path(p) for p in patch_files if Path(p).exists()])
    if mod_plan:
        for m in mod_plan.get("mods", []) or []:
            mf = Path(m.get("_manifest", ""))
            if mf.exists():
                files.append(mf)
        for item in mod_plan.get("replace_units", {}).values():
            p = Path(item["path"])
            if p.exists():
                files.append(p)
        for item in mod_plan.get("add_units", []) + mod_plan.get("exe_only_units", []):
            p = Path(item["path"])
            if p.exists():
                files.append(p)
        for item in mod_plan.get("prelude_overrides", {}).values():
            p = Path(item["path"])
            if p.exists():
                files.append(p)
        for p in mod_plan.get("extra_link_inputs", []) or []:
            p = Path(p)
            if p.exists():
                files.append(p)
    digest = hashlib.sha256()
    seen = set()
    for f in files:
        try:
            key = str(Path(f).resolve())
            if key in seen:
                continue
            seen.add(key)
            data = Path(f).read_bytes()
        except OSError:
            continue
        digest.update(Path(f).name.encode() + b"\0" + data + b"\0")
    plan_digest = ""
    if mod_plan:
        try:
            from mods.loader import plan_to_jsonable
            plan_digest = _sha(json.dumps(plan_to_jsonable(mod_plan), sort_keys=True).encode())
        except Exception:
            plan_digest = _sha(str(mod_plan).encode())
    return {"objects": [str(o) for o in objects], "extra": extra, "postprocess": not no_postprocess, "files": digest.hexdigest(), "mod_plan": plan_digest}


if __name__ == "__main__":
    main()
