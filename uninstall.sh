#!/usr/bin/env bash
# Removes PhotonOS. Your notes/todos in ~/.local/share/photonos are kept.
set -e
SUDO=""; [[ $EUID -ne 0 ]] && SUDO="sudo"
$SUDO rm -rf /opt/photonos /opt/photonos.new /opt/photonos.old /usr/local/bin/photon
$SUDO rm -f /etc/sysctl.d/99-photonos-quiet-console.conf
P="${HOME}/.bash_profile"
if [[ -f "$P" ]] && grep -q "PhotonOS autostart" "$P"; then
    sed -i '/# >>> PhotonOS autostart >>>/,/# <<< PhotonOS autostart <<</d' "$P"
fi
echo "PhotonOS removed. Data left in ~/.config/photonos and ~/.local/share/photonos"
