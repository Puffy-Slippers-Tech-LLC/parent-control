"""Desktop session ids that keep a limited child's screen time enforced.

GDM names a session by its session file id and publishes the same id as
XDG_SESSION_DESKTOP. GNOME Shell enforces the allowance in the GNOME ids;
the Kiosk Station is its own session. Every other desktop is gated for a
child with screen-time limits.
"""

GNOME_ALLOWANCE_DESKTOPS = frozenset({
    "gnome", "gnome-wayland", "gnome-xorg", "gnome-classic", "gnome-classic-wayland", "gnome-classic-xorg",
    "ubuntu", "ubuntu-wayland", "ubuntu-xorg",
})
KIOSK_DESKTOP = "oh-no-parent-control"
# The sessions a limited child can start: X11 is refused for them (Xsession
# runs the account's own startup files before the session command).
UNGATED_DESKTOPS = frozenset(
    desktop for desktop in GNOME_ALLOWANCE_DESKTOPS if not desktop.endswith("-xorg")) | {KIOSK_DESKTOP}
