#!/usr/bin/env bash
# Remove Proton Launcher.
#   ./uninstall.sh          remove the app (keeps your games, prefixes/saves and Proton downloads)
#   ./uninstall.sh --purge  also delete prefixes (game saves!), Proton downloads and settings
set -euo pipefail
APP_ID=io.github.protonlauncher.ProtonLauncher
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"

rm -rf "$DATA/proton-launcher/app"
rm -f "$HOME/.local/bin/proton-launcher" \
      "$DATA/applications/$APP_ID.desktop" \
      "$DATA/icons/hicolor/scalable/apps/$APP_ID.svg"
rm -rf "${XDG_CACHE_HOME:-$HOME/.cache}/proton-launcher"
echo "Proton Launcher removed."

if [[ ${1:-} == --purge ]]; then
  echo "This deletes $DATA/proton-launcher — every prefix (including game saves) and downloaded Proton."
  read -r -p "Type 'delete' to confirm: " ans
  if [[ $ans == delete ]]; then
    rm -rf "$DATA/proton-launcher"
    echo "All data deleted."
  else
    echo "Kept your data."
  fi
else
  echo "Your prefixes, saves and Proton downloads are still in $DATA/proton-launcher"
fi
