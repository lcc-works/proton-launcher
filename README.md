# Proton Launcher

Run Windows programs (`.exe` / `.msi`) on Linux with Proton — **no Steam required**.

- One-command install: dependencies, the app, and the latest [GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom)
- Clean GTK 4 / libadwaita interface with a game library, per-game settings and live output logs
- Each program gets its own Wine prefix (its own fake `C:` drive), so games don't break each other
- Works on **x86-64 PCs** and **ARM64** (e.g. Raspberry Pi 5) — on ARM it uses GE-Proton's native ARM64 build
- Also picks up any Proton that Steam has installed, if you happen to have Steam

## Install

```bash
git clone https://github.com/lcc-works/proton-launcher.git
cd proton-launcher
./install.sh
```

It asks for your password once to install system packages, then downloads GE-Proton (~600 MB).
Open **Proton Launcher** from your app menu, or run `proton-launcher`.

Installer options:

| Option        | What it does                                                         |
|---------------|----------------------------------------------------------------------|
| `--no-proton` | Skip the GE-Proton download (get it later from the app's menu)       |
| `--no-deps`   | Don't install system packages                                        |
| `--x86`       | ARM only: also install box64 + the x86-64 GE-Proton as a fallback    |

Supported package managers: apt (Debian, Ubuntu, Raspberry Pi OS), dnf (Fedora), pacman (Arch), zypper (openSUSE).
Needs libadwaita 1.5+ (Debian 13, Ubuntu 24.04, Fedora 40 or newer).

## Use

1. Click **+** (or drag an `.exe` onto the window) and pick a Windows program.
2. Press **Play**. The first launch sets up a new prefix and takes a minute.
3. The ⚙ button opens settings: Proton version, launch arguments, environment variables,
   OpenGL mode, Wine settings (`winecfg`), the program's `C:` drive, and its output log.

**Black screen or crash at startup?** Turn on *Use OpenGL Instead of Vulkan*.

Get newer GE-Proton releases any time from **☰ → Manage Proton → Download**.

### Command line

```bash
proton-launcher                         # open the app
proton-launcher setup.exe               # open the app and add setup.exe
proton-launcher run game.exe            # run directly in a terminal
proton-launcher run --wined3d --proton GE-Proton11-18-aarch64 game.exe -windowed
proton-launcher list                    # installed Proton versions (* = default)
proton-launcher install-proton          # download the latest GE-Proton
```

## Where things live

| What                       | Path                                   |
|----------------------------|----------------------------------------|
| Prefixes (game saves!)     | `~/.local/share/proton-launcher/prefixes/` |
| Downloaded Proton versions | `~/.local/share/proton-launcher/protons/`  |
| Library                    | `~/.local/share/proton-launcher/games.json` |
| Proton logs                | `~/.local/share/proton-launcher/logs/`     |

## Uninstall

```bash
./uninstall.sh           # removes the app, keeps prefixes/saves and Proton
./uninstall.sh --purge   # removes everything (asks first)
```

## Limitations

- Games with kernel-level anti-cheat that blocks Wine (e.g. Roblox, Valorant, Fortnite) won't run.
- On ARM, x86 games are emulated, so expect lower performance than on a PC; lighter and older games work best.
- On Raspberry Pi 5 the kernel must use 4K pages: add `kernel=kernel8.img` to `/boot/firmware/config.txt`.

## License

MIT
