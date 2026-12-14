#!/bin/bash
# Link the product's installed paths to the checkout at /src, so edits are live.
# Follow _install-product-files in the Makefile when installed paths change.
set -euo pipefail

share=/usr/share
extension=$share/gnome-shell/extensions/oh-no-parent-control@tech.puffyslippers.com
preview=/src/tools/plasma_preview
app=com.puffyslippers.OhNoParentControl

install -d "$extension/schemas" "$share/plasma/plasmoids" "$share/oh-no-parent-control"
ln -s /src/child/*.js /src/child/*.mjs /src/data/{brand.json,app_logo_gnome_launcher.png} \
    /src/common/oh_no_parent_control_ui/{messages.json,languages.json,diagnostic_catalog.json,locale} \
    "$extension/"
cp /src/child/schemas/*.xml "$extension/schemas/"
glib-compile-schemas "$extension/schemas"
ln -s /src/child/plasma "$share/plasma/plasmoids/com.puffyslippers.ohnoParentControl"
ln -s /src/data/*.{json,png,svg} "$share/oh-no-parent-control/"
ln -s "/src/data/dbus-1/services/$app.Plasma.service" "$share/dbus-1/services/"
ln -s /src/data/applications/$app.{Parent,ChildRequest,ChildPreferences}.desktop "$share/applications/"
ln -s /src/data/app_logo_gnome_launcher.png "$share/icons/hicolor/512x512/apps/$app.png"
gtk-update-icon-cache --quiet --force "$share/icons/hicolor"

# The product's commands, running the checkout with sample data.
ln -s "$preview/app.sh" /usr/bin/oh-no-parent-control-child
ln -s "$preview/app.sh" /usr/bin/oh-no-parent-control-parent
# Its presence tells the Parent App that SDDM signs children in to Plasma.
ln -s /bin/false /usr/libexec/oh-no-parent-control-sddm-session

# Approvals use the development preview's action, which grants nothing.
sed "s/@PREVIEW_OWNER_UID@/$(id -u onpc-child-jordan)/" /src/config/com.puffyslippers.onpc.preview.policy \
    > "$share/polkit-1/actions/com.puffyslippers.onpc.preview.policy"
ln -s /src/config/00-onpc-preview.rules /etc/polkit-1/rules.d/
install -d -m 1777 /run/onpc-preview/state

ln -s "$preview/desktop.desktop" /etc/xdg/autostart/onpc-preview.desktop
install -d /etc/xdg/plasma-workspace/env
ln -s /src/data/plasma-env/*.sh /etc/xdg/plasma-workspace/env/

# Nobody touches the preview while they edit. Keep Plasma from locking it.
install -d /run/oh-no-parent-control-plasma
printf '%s\n' '[Daemon]' 'Autolock[$i]=false' > /run/oh-no-parent-control-plasma/kscreenlockerrc
