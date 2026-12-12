#!/usr/bin/env bash
# Proton Launcher installer — installs dependencies, the app, and the latest GE-Proton.
# No Steam required. Works on x86-64 and ARM64 (e.g. Raspberry Pi 5).
#
#   ./install.sh               everything
#   ./install.sh --no-proton   skip the GE-Proton download
#   ./install.sh --no-deps     don't touch system packages
#   ./install.sh --x86         on ARM: also get x86-64 GE-Proton + box64 (fallback if native has problems)
set -euo pipefail

APP_ID=io.github.protonlauncher.ProtonLauncher
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_DIR="$DATA/proton-launcher/app"
BIN="$HOME/.local/bin"

GET_PROTON=1 DEPS=1 X86=0
for a in "$@"; do
  case "$a" in
    --no-proton) GET_PROTON=0 ;;
    --no-deps)   DEPS=0 ;;
    --x86)       X86=1 ;;
    -h|--help)   sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "Unknown option: $a" >&2; exit 1 ;;
  esac
done

bold=$'\e[1m' green=$'\e[32m' yellow=$'\e[33m' red=$'\e[31m' reset=$'\e[0m'
step() { echo "${bold}==>${reset} ${bold}$*${reset}"; }
ok()   { echo "  ${green}✓${reset} $*"; }
warn() { echo "  ${yellow}!${reset} $*"; }
die()  { echo "${red}error:${reset} $*" >&2; exit 1; }

[[ $EUID -eq 0 ]] && die "Run this as your normal user, not root (it asks for sudo when needed)."

ARCH=$(uname -m)
case "$ARCH" in
  x86_64|amd64) ARCH=x86_64 ;;
  aarch64|arm64) ARCH=aarch64 ;;
  *) die "Unsupported CPU: $ARCH (need x86_64 or aarch64)" ;;
esac

# ---------------------------------------------------------------- dependencies
if command -v apt-get >/dev/null; then PM=apt
elif command -v dnf >/dev/null; then PM=dnf
elif command -v pacman >/dev/null; then PM=pacman
elif command -v zypper >/dev/null; then PM=zypper
else PM=none; fi

pkgs=()
case "$PM" in
  apt)    pkgs=(python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 libvulkan1 mesa-vulkan-drivers
                libgl1 libfreetype6 icoutils xdg-utils ca-certificates) ;;
  dnf)    pkgs=(python3 python3-gobject gtk4 libadwaita vulkan-loader mesa-vulkan-drivers
                mesa-libGL freetype icoutils xdg-utils ca-certificates) ;;
  pacman) pkgs=(python python-gobject gtk4 libadwaita vulkan-icd-loader mesa freetype2
                icoutils xdg-utils ca-certificates) ;;
  zypper) pkgs=(python3 python3-gobject typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 libvulkan1
                Mesa-vulkan-device-select Mesa-libGL1 libfreetype6 icoutils xdg-utils ca-certificates) ;;
esac

# 32-bit graphics libs for older 32-bit Windows games (x86-64 PCs only)
if [[ $ARCH == x86_64 ]]; then
  case "$PM" in
    apt) pkgs+=(libvulkan1:i386 mesa-vulkan-drivers:i386 libgl1:i386 libfreetype6:i386) ;;
    dnf) pkgs+=(vulkan-loader.i686 mesa-vulkan-drivers.i686 mesa-libGL.i686 freetype.i686) ;;
    pacman) grep -q '^\[multilib\]' /etc/pacman.conf 2>/dev/null \
              && pkgs+=(lib32-vulkan-icd-loader lib32-mesa lib32-freetype2) ;;
  esac
fi

# box64 is only needed to run an x86-64 Proton on ARM
if [[ $ARCH == aarch64 && $X86 == 1 ]] && ! command -v box64 >/dev/null; then
  case "$PM" in apt|dnf|pacman|zypper) pkgs+=(box64) ;; esac
fi

missing() {
  local p out=()
  for p in "$@"; do
    case "$PM" in
      apt)    dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "ok installed" || out+=("$p") ;;
      dnf|zypper) rpm -q "$p" >/dev/null 2>&1 || out+=("$p") ;;
      pacman) pacman -Qi "$p" >/dev/null 2>&1 || out+=("$p") ;;
    esac
  done
  echo "${out[@]:-}"
}

if [[ $DEPS == 1 ]]; then
  step "Checking dependencies ($PM, $ARCH)"
  if [[ $PM == none ]]; then
    warn "Unknown package manager — install Python 3, PyGObject, GTK 4, libadwaita and Vulkan drivers yourself."
  else
    read -r -a need <<<"$(missing "${pkgs[@]}")"
    if (( ${#need[@]} )); then
      echo "  Installing: ${need[*]}"
      case "$PM" in
        apt)
          if printf '%s\n' "${need[@]}" | grep -q ':i386' && ! dpkg --print-foreign-architectures | grep -qx i386; then
            sudo dpkg --add-architecture i386
          fi
          sudo apt-get update
          sudo apt-get install -y "${need[@]}" ;;
        dnf)    sudo dnf install -y "${need[@]}" ;;
        pacman) sudo pacman -S --needed --noconfirm "${need[@]}" ;;
        zypper) sudo zypper --non-interactive install "${need[@]}" ;;
      esac
    fi
    ok "System packages ready"
  fi
fi

python3 - <<'EOF' || die "GTK 4 / libadwaita for Python isn't working — see the messages above."
import sys, gi
assert sys.version_info >= (3, 9), "Python 3.9+ needed"
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Adw
v = (Adw.get_major_version(), Adw.get_minor_version())
assert v >= (1, 5), f"libadwaita 1.5+ needed, found {v[0]}.{v[1]}"
EOF
ok "GTK 4 + libadwaita OK"

if [[ $ARCH == aarch64 ]]; then
  ps=$(getconf PAGESIZE)
  if [[ $ps != 4096 ]]; then
    warn "Your kernel uses ${ps}-byte memory pages. Windows emulation needs 4K pages."
    warn "On a Raspberry Pi 5 add 'kernel=kernel8.img' to /boot/firmware/config.txt and reboot."
  fi
fi

# ---------------------------------------------------------------- app
step "Installing Proton Launcher"
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR" "$BIN"
cp -r "$SRC/proton_launcher" "$APP_DIR/"
find "$APP_DIR" -name __pycache__ -prune -exec rm -rf {} +

cat >"$BIN/proton-launcher" <<EOF
#!/bin/sh
PYTHONPATH="$APP_DIR\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m proton_launcher "\$@"
EOF
chmod +x "$BIN/proton-launcher"
ok "Command: $BIN/proton-launcher"

install -Dm644 "$SRC/data/$APP_ID.svg" "$DATA/icons/hicolor/scalable/apps/$APP_ID.svg"
mkdir -p "$DATA/applications"
sed "s|@BIN@|$BIN/proton-launcher|" "$SRC/data/$APP_ID.desktop" >"$DATA/applications/$APP_ID.desktop"
rm -f "$DATA/applications/proton-launcher.desktop"   # entry from older versions
command -v update-desktop-database >/dev/null && update-desktop-database -q "$DATA/applications" || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$DATA/icons/hicolor" 2>/dev/null || true
ok "App menu entry added"

# ---------------------------------------------------------------- Proton
if [[ $GET_PROTON == 1 ]]; then
  step "Getting the latest GE-Proton (~600 MB, this can take a while)"
  "$BIN/proton-launcher" install-proton || warn "Download failed — try again later from the app's menu → Manage Proton."
  if [[ $ARCH == aarch64 && $X86 == 1 ]]; then
    "$BIN/proton-launcher" install-proton --arch x86_64 || warn "x86-64 download failed."
  fi
fi

echo
echo "${green}${bold}Done!${reset} Open ${bold}Proton Launcher${reset} from your app menu, or run: ${bold}proton-launcher${reset}"
case ":$PATH:" in
  *":$BIN:"*) ;;
  *) warn "$BIN isn't on your PATH — add it to use the 'proton-launcher' command in a terminal." ;;
esac
