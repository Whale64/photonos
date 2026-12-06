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
# Build the new copy next to the old one and only swap once it works, so a failed copy
# (e.g. a full SD card) never leaves you without a working PhotonOS. Old files are removed.
STAGE="$PREFIX.new"
$SUDO rm -rf "$STAGE"
$SUDO mkdir -p "$STAGE"
$SUDO cp -r "$SRC/photon" "$STAGE/" || { $SUDO rm -rf "$STAGE"; echo "Copy failed (is the SD card full?). Your old PhotonOS is untouched."; exit 1; }
$SUDO find "$STAGE" -name '__pycache__' -prune -exec rm -rf {} +
$SUDO python3 -m compileall -q "$STAGE/photon" || true
if ! python3 -c "import sys; sys.path.insert(0, '$STAGE'); import photon.shell, photon.apps; assert photon.__file__.startswith('$STAGE')" 2>/dev/null; then
    $SUDO rm -rf "$STAGE"; echo "The new version failed a self-test. Your old PhotonOS is untouched."; exit 1
fi
$SUDO rm -rf "$PREFIX.old"
[[ -d "$PREFIX" ]] && $SUDO mv "$PREFIX" "$PREFIX.old"
$SUDO mv "$STAGE" "$PREFIX"
$SUDO rm -rf "$PREFIX.old"

$SUDO tee "$BIN" >/dev/null <<SH
#!/bin/sh
# load the installed copy even if the current folder has a "photon" directory in it
exec python3 -c "import sys; sys.path.insert(0, '$PREFIX'); from photon.shell import start; start()" "\$@"
SH
$SUDO chmod 755 "$BIN"
c "Installed PhotonOS $(python3 -c "import sys; sys.path.insert(0, '$PREFIX'); import photon; print(photon.VERSION)") - run 'photon' to start"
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
    $SUDO apt-get install -y mpg123 traceroute gpm || { $SUDO apt-get update && $SUDO apt-get install -y mpg123 traceroute gpm; } || true
    # if gpm won't talk to PhotonOS, it reads the mouse itself, which needs the "input" group
    getent group input >/dev/null && $SUDO usermod -aG input "$TARGET_USER" 2>/dev/null || true
fi

if ask "Add support for graphical apps (opens them on the Pi's monitor next to a stats panel, plus the Web browser, ~120 MB)?"; then
    GUI_PKGS="sway foot xwayland cage fonts-dejavu-core surf x11-utils xdotool"
    $SUDO apt-get install -y $GUI_PKGS || { $SUDO apt-get update && $SUDO apt-get install -y $GUI_PKGS; } || true
    for g in video render input; do
        getent group "$g" >/dev/null && $SUDO usermod -aG "$g" "$TARGET_USER" 2>/dev/null || true
    done
    c "Graphics support added. Install apps from GUI Setup in PhotonOS."
fi

# Keep kernel chatter (like "Undervoltage detected") off the Pi's screen: it scrolls PhotonOS's display.
# Messages still go to the system log (journalctl -k). Remove the file to undo.
if [[ -d /etc/sysctl.d ]]; then
    echo "kernel.printk = 3 4 1 3" | $SUDO tee /etc/sysctl.d/99-photonos-quiet-console.conf >/dev/null || true
    $SUDO sysctl -q -w kernel.printk="3 4 1 3" 2>/dev/null || true
fi

if [[ -f /etc/default/console-setup ]] && ask "Use the crisp Terminus console font (recommended for the Pi screen)?"; then
    # FullCyrSlav has the half blocks and shades PhotonOS draws (other sets show them as #)
    for kv in CODESET=FullCyrSlav FONTFACE=Terminus FONTSIZE=8x16; do
        k=${kv%%=*}; v=${kv#*=}
        if grep -q "^$k=" /etc/default/console-setup; then
            $SUDO sed -i "s/^$k=.*/$k=\"$v\"/" /etc/default/console-setup
        else
            echo "$k=\"$v\"" | $SUDO tee -a /etc/default/console-setup >/dev/null
        fi
    done
    # --save updates the cached copy that boot loads; without it the old font comes back at reboot
    $SUDO setupcon --force --save 2>/dev/null || $SUDO setupcon --save 2>/dev/null || true
    c "Console font set to Terminus"
fi

echo
c "Done! Type 'photon' to launch, or reboot to boot straight into it."
