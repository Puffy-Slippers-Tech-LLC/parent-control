#!/bin/sh
# Start Plasma inside labwc the way SDDM does. The login scripts affect its theme.
# labwc's own 1024x768 is smaller than any real desktop.
wlr-randr --output X11-1 --custom-mode 1600x900
# labwc keeps running without its window. Stop the preview when the window closes.
{
    while wlr-randr | grep --quiet X11-1; do sleep 1; done
    labwc --exit
} &
unset DISPLAY XAUTHORITY
export DESKTOP_SESSION=plasma
exec /etc/sddm/wayland-session /usr/bin/startplasma-wayland
