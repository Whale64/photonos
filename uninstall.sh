#!/usr/bin/env bash
# Removes PhotonOS. Your notes/todos in ~/.local/share/photonos are kept.
set -e
SUDO=""; [[ $EUID -ne 0 ]] && SUDO="sudo"
$SUDO rm -rf /opt/photonos /opt/photonos.new /opt/photonos.old /usr/local/bin/photon
$SUDO rm -f /etc/sysctl.d/99-photonos-quiet-console.conf
# under sudo, HOME may be /root: clean the profile of the user who ran it
U="${SUDO_USER:-${USER:-$(id -un)}}"
H="$(getent passwd "$U" 2>/dev/null | cut -d: -f6 || true)"
P="${H:-$HOME}/.bash_profile"
if [[ -f "$P" ]] && grep -q "PhotonOS autostart" "$P"; then
    sed -i '/# >>> PhotonOS autostart >>>/,/# <<< PhotonOS autostart <<</d' "$P"
fi
echo "PhotonOS removed. Data left in ~/.config/photonos and ~/.local/share/photonos"
