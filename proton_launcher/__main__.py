"""proton-launcher — run Windows programs with Proton, no Steam needed.

  proton-launcher                      open the app
  proton-launcher run GAME.exe [ARGS]  run a program directly
  proton-launcher list                 list Proton versions
  proton-launcher install-proton       download the latest GE-Proton
"""
import argparse
import subprocess
import sys
from pathlib import Path

from . import core


def _bar(frac, msg):
    width = 30
    filled = int(width * frac)
    sys.stderr.write(f"\r[{'#' * filled}{'.' * (width - filled)}] {msg:<45}")
    sys.stderr.flush()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="proton-launcher", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="open the app (default)")
    sub.add_parser("list", help="list Proton versions")
    ip = sub.add_parser("install-proton", help="download the latest GE-Proton")
    ip.add_argument("--arch", choices=["x86_64", "aarch64"], help="build to get (default: this machine)")
    r = sub.add_parser("run", help="run a Windows program")
    r.add_argument("exe")
    r.add_argument("args", nargs=argparse.REMAINDER)
    r.add_argument("--proton", help="Proton name (see `list`)")
    r.add_argument("--prefix", help="prefix folder (default: one per program)")
    r.add_argument("--wined3d", action="store_true", help="OpenGL instead of Vulkan")
    r.add_argument("--log", action="store_true", help="write a Proton log")
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] not in sub.choices and not argv[0].startswith("-"):
        from .ui import run                # `proton-launcher game.exe` → open in the app
        return run(argv)
    a = ap.parse_args(argv)

    if a.cmd in (None, "gui"):
        from .ui import run
        return run()

    if a.cmd == "install-proton":
        try:
            name = core.install_ge_proton(a.arch, _bar)
        except Exception as e:
            sys.stderr.write(f"\nFailed: {e}\n")
            return 1
        sys.stderr.write(f"\n{name} ready.\n")
        return 0

    protons = core.find_protons()
    if a.cmd == "list":
        default = core.default_proton(protons)
        for n, p in protons.items():
            print(f"{'*' if n == default else ' '} {n:<28} {core.proton_arch(p):<8} {p}")
        if not protons:
            print("No Proton installed. Run: proton-launcher install-proton", file=sys.stderr)
        return 0

    name = a.proton or core.default_proton(protons)
    if not name:
        sys.exit("No Proton installed. Run: proton-launcher install-proton")
    if name not in protons:
        sys.exit(f"Unknown Proton '{name}'. Have: {', '.join(protons)}")
    exe = Path(a.exe).resolve()
    prefix = a.prefix or core.default_prefix(exe)
    print(f"[{name}] prefix: {prefix}", file=sys.stderr)
    p = core.launch(protons[name], exe, prefix, " ".join(a.args), a.wined3d, a.log, capture=False)
    return p.wait()


if __name__ == "__main__":
    sys.exit(main())
