#!/usr/bin/env bash
# PhotonOS installer for Raspberry Pi OS Lite (64-bit). Run as your normal user: ./install.sh
set -euo pipefail

PREFIX=/opt/photonos
BIN=/usr/local/bin/photon
REPO_TARBALL="https://github.com/Whale64/photonos/archive/refs/heads/main.tar.gz"
YES=0; UPDATE=0
for arg in "$@"; do
    case "$arg" in
        -y|--yes) YES=1 ;;
        --update) UPDATE=1 ;;   # used by the Updater app: install files only, no questions
    esac
done

# Running from a checkout? Otherwise (e.g. `curl ... | bash`) download the latest code first.
SRC=""
if [[ -n "${BASH_SOURCE[0]:-}" && -f "$(dirname "${BASH_SOURCE[0]}")/photon/shell.py" ]]; then
    SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
else
    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    printf '\033[1;36m%s\033[0m\n' "Downloading PhotonOS..."
    curl -fsSL "$REPO_TARBALL" | tar -xz -C "$TMP" --strip-components=1 || {
        echo "Download failed. Check the Pi's internet connection and try again."; exit 1; }
    SRC="$TMP"
fi

c() { printf '\033[1;36m%s\033[0m\n' "$*"; }
ask() {  # ask "question" -> returns 0 for yes
    [[ $YES == 1 ]] && return 0
    if (exec </dev/tty) 2>/dev/null; then
        read -r -p "  $1 [Y/n] " a </dev/tty || a=n
    else
        a=n  # no keyboard (unattended install): skip optional steps
    fi
    [[ -z "$a" || "$a" =~ ^[Yy] ]]
}
SUDO=""; [[ $EUID -ne 0 ]] && SUDO="sudo"
TARGET_USER="${SUDO_USER:-${USER:-$(id -un)}}"
TARGET_HOME="$(getent passwd "$TARGET_USER" 2>/dev/null | cut -d: -f6 || true)"
TARGET_HOME="${TARGET_HOME:-$HOME}"

cat <<'LOGO'

   █▀█ █ █ █▀█ ▀█▀ █▀█ █▄ █   █▀█ █▀▀
   █▀▀ █▀█ █ █  █  █ █ █ ▀█   █ █ ▀▀█
   ▀   ▀ ▀ ▀▀▀  ▀  ▀▀▀ ▀  ▀   ▀▀▀ ▀▀▀
     the light-speed shell for Raspberry Pi

LOGO

command -v python3 >/dev/null || { c "Installing python3..."; $SUDO apt-get update && $SUDO apt-get install -y python3; }
python3 -c "import curses" 2>/dev/null || { echo "python3 curses module missing"; exit 1; }

c "Installing PhotonOS to $PREFIX"
$SUDO rm -rf "$PREFIX"
$SUDO mkdir -p "$PREFIX"
$SUDO cp -r "$SRC/photon" "$PREFIX/"
$SUDO find "$PREFIX" -name '__pycache__' -prune -exec rm -rf {} +
$SUDO python3 -m compileall -q "$PREFIX/photon" || true

$SUDO tee "$BIN" >/dev/null <<SH
#!/bin/sh
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m photon "\$@"
SH
$SUDO chmod 755 "$BIN"
c "Installed PhotonOS $(PYTHONPATH=$PREFIX python3 -c 'import photon; print(photon.VERSION)') - run 'photon' to start"
if [[ $UPDATE == 1 ]]; then
    c "Update complete. Your settings and data were kept."
    exit 0
fi

echo
if ask "Start PhotonOS automatically when you log in on the Pi's screen (tty1)?"; then
    PROFILE="$TARGET_HOME/.bash_profile"
    if ! grep -q "PhotonOS autostart" "$PROFILE" 2>/dev/null; then
        { [[ -f "$PROFILE" ]] || echo '[ -f ~/.profile ] && . ~/.profile'
          cat <<'BLOCK'

# >>> PhotonOS autostart >>>
if [ -z "$SSH_CONNECTION" ] && [ "$(tty)" = "/dev/tty1" ] && command -v photon >/dev/null 2>&1; then
    photon
fi
# <<< PhotonOS autostart <<<
BLOCK
        } >> "$PROFILE"
        chown "$TARGET_USER": "$PROFILE" 2>/dev/null || $SUDO chown "$TARGET_USER": "$PROFILE"
    fi
    c "Autostart enabled (toggle any time in Settings)"
    if command -v raspi-config >/dev/null && ask "Also enable console auto-login (boot straight into PhotonOS)?"; then
        $SUDO raspi-config nonint do_boot_behaviour B2 && c "Console auto-login enabled"
    fi
fi

if ask "Install optional extras (music player, traceroute, mouse support on the Pi screen)?"; then
    $SUDO apt-get install -y mpg123 traceroute gpm || true
fi

if ask "Add support for graphical apps (opens them full-screen on the Pi's monitor, ~60 MB)?"; then
    $SUDO apt-get install -y cage xwayland || true
    for g in video render input; do
        getent group "$g" >/dev/null && $SUDO usermod -aG "$g" "$TARGET_USER" 2>/dev/null || true
    done
    c "Graphics support added. Install apps from GUI Setup in PhotonOS."
fi

if [[ -f /etc/default/console-setup ]] && ask "Use the crisp Terminus console font (recommended for the Pi screen)?"; then
    $SUDO sed -i 's/^FONTFACE=.*/FONTFACE="Terminus"/; s/^FONTSIZE=.*/FONTSIZE="8x16"/' /etc/default/console-setup
    $SUDO setupcon 2>/dev/null || true
    c "Console font set to Terminus"
fi

echo
c "Done! Type 'photon' to launch, or reboot to boot straight into it."
