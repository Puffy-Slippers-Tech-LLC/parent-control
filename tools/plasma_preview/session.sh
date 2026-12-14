#!/bin/bash
# Run the selected surface in this login session, in a window on the host desktop.
set -euo pipefail

export DISPLAY=/run/onpc-preview/x11
if [[ $ONPC_PREVIEW_SURFACE == kiosk ]]; then
    # The request station runs GNOME Kiosk on Kubuntu too, with MATE's password dialog.
    /usr/libexec/polkit-mate-authentication-agent-1 &
    export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/src:/src/kiosk
    exec python3 -m oh_no_parent_control_kiosk.preview
fi
# labwc's window can be moved and resized, and KWin fills it. On GNOME, KWin's own
# Wayland window has no frame and its X11 window misplaces clicks.
exec labwc --config-dir /src/tools/plasma_preview/labwc --session /src/tools/plasma_preview/plasma.sh
