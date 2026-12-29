#!/bin/bash
# User-level install; no sudo required. Existing SQLite data is not touched.
set -euo pipefail
src="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
share="${XDG_DATA_HOME:-$HOME/.local/share}"
dest="$share/pickguide/app"
bin="$HOME/.local/bin"
apps="$share/applications"
command -v python3 >/dev/null || { echo "Python 3 is required."; exit 1; }
install -d -m 700 "$share/pickguide" "$dest"
install -d "$bin" "$apps"
# Stop the previous installed server so it will serve the new modules on relaunch.
# The caller should close the app window and finish saving before upgrading.
python3 "$src/local_app.py" --stop-installed
for file in local_app.py data_pull.py injury_intelligence.py learning.py market_watch.py matchup_intelligence.py playoff_context.py index.html data.mjs model.mjs app.mjs analysis.mjs profiles.mjs context.mjs; do
  install -m 644 "$src/$file" "$dest/$file"
done
# A wrapper resolves the XDG data directory each time.
cat > "$bin/pickguide" <<'WRAPPER'
#!/bin/sh
exec python3 "${XDG_DATA_HOME:-$HOME/.local/share}/pickguide/app/local_app.py" "$@"
WRAPPER
chmod 755 "$bin/pickguide"
cat > "$apps/pickguide.desktop" <<DESKTOP
[Desktop Entry]
Name=PickGuide
Comment=NFL Pick'em decision support
Exec="$bin/pickguide"
Icon=applications-games
Terminal=false
Type=Application
Categories=Game;Sports;
StartupNotify=false
DESKTOP
chmod 644 "$apps/pickguide.desktop"
command -v update-desktop-database >/dev/null && update-desktop-database "$apps" || true
echo "PickGuide installed. Open it from Linux apps or run $bin/pickguide"
echo "Local database: $share/pickguide/pickguide.sqlite3"
