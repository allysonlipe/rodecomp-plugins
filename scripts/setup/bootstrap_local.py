import argparse
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "exe"))
import build_exe  # noqa: E402


def find_source_toolchain(explicit=None):
    if explicit:
        root = Path(explicit)
        tc = build_exe._layout(root, "native" if os.name == "nt" else "wine", f"source ({root})")
        if tc.problems(True):
            raise build_exe.ToolchainNotFound("source toolchain incomplete:\n  " + "\n  ".join(tc.problems(True)))
        return tc
    local = build_exe._from_local_repo()
    if local is not None:
        return local
    td = build_exe._from_td()
    if td is not None and not td.problems(True):
        return td
    vs = build_exe._from_visual_studio(True)
    if vs is not None:
        return vs
    raise build_exe.ToolchainNotFound("no usable source toolchain found (.td cache, VS install, or --source)")


def copy_tree(src, dst):
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def main():
    parser = argparse.ArgumentParser(description="Bootstrap a repo-local standalone toolchain into tools/toolchain")
    parser.add_argument("--source", help="source toolchain root (td layout) to copy from")
    parser.add_argument("--dest", default=str(ROOT / "tools" / "toolchain"), help="destination toolchain root")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    try:
        tc = find_source_toolchain(args.source)
    except build_exe.ToolchainNotFound as e:
        sys.exit(str(e))

    src_root = tc.vc.parent
    dest = Path(args.dest)
    print(f"source: {src_root} ({tc.origin})")
    print(f"dest:   {dest}")
    if args.dry_run:
        print("dry-run: no files copied")
        return

    dest.parent.mkdir(parents=True, exist_ok=True)
    copy_tree(src_root, dest)
    copied = build_exe._layout(dest, "native" if os.name == "nt" else "wine", f"repo-local ({dest})")
    problems = copied.problems(True)
    if problems:
        sys.exit("copied toolchain is incomplete:\n  " + "\n  ".join(problems))

    lock = {
        "source": str(src_root),
        "source_origin": tc.origin,
        "dest": str(dest),
        "msvc": build_exe.MSVC_VERSION,
        "sdk": build_exe.SDK_VERSION,
    }
    (dest.parent / "toolchain.lock.json").write_text(json.dumps(lock, indent=2), encoding="utf-8")
    print("repo-local toolchain ready")


if __name__ == "__main__":
    main()
