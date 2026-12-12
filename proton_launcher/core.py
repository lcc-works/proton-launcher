"""Core logic: finding/downloading Proton, prefixes, launching. No GUI imports."""
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "proton-launcher"
PROTONS = DATA / "protons"
PREFIXES = DATA / "prefixes"
LOGS = DATA / "logs"
ICONS = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "proton-launcher/icons"
GAMES = DATA / "games.json"
FAKE_STEAM = DATA / "steam"  # stand-in for STEAM_COMPAT_CLIENT_INSTALL_PATH when Steam is absent

GE_API = "https://api.github.com/repos/GloriousEggroll/proton-ge-custom/releases/latest"
UA = {"User-Agent": "proton-launcher"}

STEAM_ROOTS = [
    Path.home() / ".local/share/Steam",
    Path.home() / ".steam/steam",
    Path.home() / ".steam/root",
    Path.home() / ".var/app/com.valvesoftware.Steam/data/Steam",
]


# ------------------------------------------------------------------ Proton discovery
def host_arch():
    m = platform.machine().lower()
    return "aarch64" if m in ("aarch64", "arm64") else "x86_64"


def steam_root():
    for r in STEAM_ROOTS:
        if (r / "steamapps").is_dir():
            return r.resolve()
    return None


def _steam_libraries(root):
    libs = {root / "steamapps"}
    vdf = root / "steamapps/libraryfolders.vdf"
    if vdf.is_file():
        for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(errors="ignore")):
            libs.add(Path(m.group(1)) / "steamapps")
    return [p for p in libs if p.is_dir()]


def find_protons():
    """{name: path}. Our own downloads first (newest first), then anything Steam has."""
    found = {}
    if PROTONS.is_dir():
        for c in sorted(PROTONS.iterdir(), key=_version_key, reverse=True):
            if (c / "proton").is_file():
                found[c.name] = c
    root = steam_root()
    cands = []
    if root:
        for lib in _steam_libraries(root):
            cands += sorted((lib / "common").glob("Proton*"))
        cands += sorted((root / "compatibilitytools.d").glob("*"))
    for c in cands:
        if (c / "proton").is_file() and c.name not in found:
            found[c.name] = c.resolve()
    return found


def _version_key(p):
    return [int(x) for x in re.findall(r"\d+", p.name)] or [0]


def proton_arch(proton_dir):
    """Best guess at which CPU a Proton build targets."""
    d = Path(proton_dir)
    if "aarch64" in d.name or (d / "files/lib/wine/aarch64-unix").is_dir():
        return "aarch64"
    return "x86_64"


def default_proton(protons=None):
    protons = protons if protons is not None else find_protons()
    arch = host_arch()
    for name, path in protons.items():  # prefer a native build
        if proton_arch(path) == arch:
            return name
    return next(iter(protons), None)


# ------------------------------------------------------------------ GE-Proton download
def latest_ge_release(arch=None):
    """Return (tag, tarball_url, sha_url, size) for the newest GE-Proton for `arch`."""
    arch = arch or host_arch()
    with urllib.request.urlopen(urllib.request.Request(GE_API, headers=UA), timeout=30) as r:
        rel = json.load(r)
    assets = {a["name"]: a for a in rel["assets"]}
    tag = rel["tag_name"]
    for name in (f"{tag}-{arch}.tar.gz", f"{tag}.tar.gz" if arch == "x86_64" else None):
        if name and name in assets:
            sha = assets.get(name.replace(".tar.gz", ".sha512sum"))
            return tag, assets[name]["browser_download_url"], sha and sha["browser_download_url"], assets[name]["size"]
    raise RuntimeError(f"{tag} has no build for {arch}")


def install_ge_proton(arch=None, progress=None, cancelled=lambda: False):
    """Download + verify + unpack the latest GE-Proton. Returns the install name.

    progress(fraction 0..1, message) is called from this thread.
    """
    arch = arch or host_arch()
    progress = progress or (lambda f, m: None)
    progress(0, "Checking for the latest GE-Proton…")
    tag, url, sha_url, size = latest_ge_release(arch)
    name = f"{tag}-{arch}" if arch != "x86_64" else tag
    dest = PROTONS / name
    if (dest / "proton").is_file():
        progress(1, f"{name} is already installed")
        return name

    PROTONS.mkdir(parents=True, exist_ok=True)
    tmp = PROTONS / f".{name}.tar.gz.part"
    h = hashlib.sha512()
    done = 0
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or size or 0)
        while chunk := r.read(1 << 20):
            if cancelled():
                tmp.unlink(missing_ok=True)
                raise RuntimeError("Cancelled")
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if total:
                progress(0.9 * done / total, f"Downloading {tag}… {done >> 20} / {total >> 20} MB")

    if sha_url:
        progress(0.9, "Verifying…")
        with urllib.request.urlopen(urllib.request.Request(sha_url, headers=UA), timeout=30) as r:
            expected = r.read().decode().split()[0]
        if expected.lower() != h.hexdigest():
            tmp.unlink(missing_ok=True)
            raise RuntimeError("Checksum mismatch — download was corrupted, try again")

    progress(0.92, "Unpacking…")
    staging = PROTONS / f".{name}.unpack"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    with tarfile.open(tmp) as t:
        t.extractall(staging, filter="tar" if hasattr(tarfile, "data_filter") else None)
    tmp.unlink()
    inner = [p for p in staging.iterdir() if (p / "proton").is_file()]
    if not inner:
        shutil.rmtree(staging, ignore_errors=True)
        raise RuntimeError("Unexpected archive layout")
    shutil.rmtree(dest, ignore_errors=True)
    inner[0].rename(dest)
    shutil.rmtree(staging, ignore_errors=True)
    progress(1, f"Installed {name}")
    return name


def remove_proton(name):
    p = PROTONS / name
    if p.parent == PROTONS and p.is_dir():
        shutil.rmtree(p)


# ------------------------------------------------------------------ launching
def default_prefix(exe):
    return PREFIXES / (re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(exe).stem) or "default")


def build_env(proton_dir, prefix, wined3d=False, log=False, extra_env=""):
    env = os.environ.copy()
    prefix = Path(prefix)
    prefix.mkdir(parents=True, exist_ok=True)
    client = steam_root()
    if client is None:
        FAKE_STEAM.mkdir(parents=True, exist_ok=True)
        client = FAKE_STEAM
    env.update({
        "STEAM_COMPAT_DATA_PATH": str(prefix),
        "STEAM_COMPAT_CLIENT_INSTALL_PATH": str(client),
        "STEAM_COMPAT_INSTALL_PATH": str(prefix),
        "WINEPREFIX": str(prefix / "pfx"),
    })
    env.setdefault("SteamAppId", "0")
    env.setdefault("SteamGameId", "0")
    env.setdefault("UMU_ID", "0")              # GE-Proton protonfixes: "no specific game"
    env.setdefault("PROTON_USE_XALIA", "0")    # accessibility helper; noisy, not needed
    env.setdefault("BOX64_LOG", "0")
    env.setdefault("BOX64_NOBANNER", "1")
    if wined3d:
        env["PROTON_USE_WINED3D"] = "1"
    if log:
        LOGS.mkdir(parents=True, exist_ok=True)
        env["PROTON_LOG"] = "1"
        env["PROTON_LOG_DIR"] = str(LOGS)
    for tok in shlex.split(extra_env or ""):
        if "=" in tok:
            k, v = tok.split("=", 1)
            env[k] = v
    return env


def command(proton_dir, exe, args=""):
    exe = str(exe)
    argv = shlex.split(args or "")
    if exe.lower().endswith(".msi"):
        argv = ["msiexec", "/i", exe, *argv]
    else:
        argv = [exe, *argv]
    return [sys.executable, str(Path(proton_dir) / "proton"), "run", *argv]


def launch(proton_dir, exe, prefix, args="", wined3d=False, log=False, extra_env="", capture=True):
    env = build_env(proton_dir, prefix, wined3d, log, extra_env)
    cwd = Path(exe).parent if Path(exe).is_file() else Path.home()
    kw = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace") if capture else {}
    return subprocess.Popen(command(proton_dir, exe, args), env=env, cwd=str(cwd),
                            start_new_session=True, **kw)


def kill_prefix(proton_dir, prefix, proc=None):
    env = build_env(proton_dir, prefix)
    for ws in ("files/bin/wineserver", "dist/bin/wineserver"):
        p = Path(proton_dir) / ws
        if p.is_file():
            subprocess.run([str(p), "-k"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            break
    if proc and proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


# ------------------------------------------------------------------ icons
def exe_icon(exe):
    """Extract a PNG icon from an .exe (needs icoutils). Returns a path or None."""
    exe = Path(exe)
    if not exe.is_file() or not shutil.which("wrestool") or not shutil.which("icotool"):
        return None
    key = hashlib.sha1(f"{exe}:{exe.stat().st_mtime}".encode()).hexdigest()[:16]
    out = ICONS / f"{key}.png"
    if out.is_file():
        return out
    work = ICONS / f".{key}"
    try:
        work.mkdir(parents=True, exist_ok=True)
        subprocess.run(["wrestool", "-x", "-t", "14", "-o", str(work), str(exe)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        for ico in work.glob("*.ico"):
            subprocess.run(["icotool", "-x", "-o", str(work), str(ico)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        pngs = sorted(work.glob("*.png"), key=lambda p: p.stat().st_size, reverse=True)
        if pngs:
            shutil.copy(pngs[0], out)
            return out
    except Exception:
        pass
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return None


# ------------------------------------------------------------------ library
def load_games():
    try:
        return json.loads(GAMES.read_text())
    except Exception:
        return []


def save_games(games):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = GAMES.with_suffix(".tmp")
    tmp.write_text(json.dumps(games, indent=2))
    tmp.replace(GAMES)
