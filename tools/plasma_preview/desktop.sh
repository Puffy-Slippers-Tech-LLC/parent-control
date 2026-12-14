#!/bin/bash
# Set up the started Plasma desktop, open the selected app and reload on edits.
set -euo pipefail

app=com.puffyslippers.OhNoParentControl
if [[ $ONPC_PREVIEW_SURFACE == parent ]]; then
    exec kioclient exec "/usr/share/applications/$app.Parent.desktop"
fi

add_widget() {
    # The broker runs this same script to place the widget for a child.
    local script
    script="$(</src/broker/oh_no_parent_control/plasma_panel.js)(true);"
    for _ in {1..60}; do
        if gdbus call --session --dest org.kde.plasmashell --object-path /PlasmaShell \
                --method org.kde.PlasmaShell.evaluateScript "$script" 2>&1 | grep -q onpc-panel-ready; then
            return
        fi
        sleep 0.5
    done
    echo 'Plasma did not accept the panel widget.' >&2
    return 1
}

add_widget
kioclient exec "/usr/share/applications/$app.ChildRequest.desktop"
while inotifywait --quiet --quiet --recursive --event close_write,moved_to,create,delete /src/child; do
    systemctl --user restart plasma-plasmashell.service
done
