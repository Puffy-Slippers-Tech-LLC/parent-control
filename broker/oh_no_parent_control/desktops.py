"""Which login managers and desktops a limited child can enter.

A limited child, one whose Malcontent session limits are enabled, enters a
desktop only through a login manager that has a working integration with it.
Each row pairs one manager with the desktops that keep the child's screen time
enforced. Every check reads the manager from the route it decides: the PAM
service at sign-in and logind's Service for a live session. A row takes effect
only where the package installed that manager's hooks.
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

KIOSK_DESKTOP = "oh-no-parent-control"
# X11 starts through Xsession, which runs the account's own startup files
# before the session command, so a limited child's desktop is Wayland.
SESSION_TYPE = "wayland"


@dataclass(frozen=True)
class LoginManager:
    services: tuple[str, ...]          # PAM services that sign in, as patterns
    excluded_services: frozenset[str]  # matching services that never do
    desktops: frozenset[str]           # session entry ids a limited child may start
    live_desktops: frozenset[str]      # logind Desktop of those sessions
    gate_refuses: bool                 # the gate in the shared override refuses
                                       # other desktops; else the manager's own hook
    broker_records_use: bool = False
    broker_enforces_expiry: bool = False
    protects_logind: bool = False
    hooks: Path | None = None          # installed hooks that switch the row on
    requires_child_extension: bool = True

    def signs_in(self, service: str) -> bool:
        return (service not in self.excluded_services
                and any(fnmatchcase(service, pattern) for pattern in self.services))

    @property
    def active(self) -> bool:
        return self.hooks is None or self.hooks.exists()


GNOME_WAYLAND = frozenset({"gnome", "gnome-wayland", "gnome-classic", "gnome-classic-wayland",
                           "ubuntu", "ubuntu-wayland"})
GDM = LoginManager(
    services=("gdm-*",),
    excluded_services=frozenset({"gdm-launch-environment"}),  # the greeter
    desktops=GNOME_WAYLAND,
    # GDM names the session by its entry id, but can open it before it
    # publishes that name, leaving logind's Desktop empty at first.
    live_desktops=GNOME_WAYLAND | {""},
    gate_refuses=True,
)
SDDM = LoginManager(
    services=("sddm",),  # never sddm-greeter or sddm-autologin
    excluded_services=frozenset(),
    desktops=frozenset({"plasma"}),
    live_desktops=frozenset({"KDE"}),  # the entry's DesktopNames
    gate_refuses=False,
    broker_records_use=True,
    broker_enforces_expiry=True,
    protects_logind=True,
    hooks=Path("/usr/libexec/oh-no-parent-control-sddm-session"),
    requires_child_extension=False,
)
LOGIN_MANAGERS = (GDM, SDDM)
DISPLAY_MANAGER_UNIT = Path("/etc/systemd/system/display-manager.service")

# Ungated in the shared Wayland override: GDM's desktops and the station.
# SDDM starts the gated copy of plasma; the gate admits it there.
UNGATED_DESKTOPS = GDM.desktops | {KIOSK_DESKTOP}


def login_manager(service: str) -> LoginManager | None:
    """The installed manager that signs in through this PAM or logind service."""
    return next((manager for manager in LOGIN_MANAGERS
                 if manager.signs_in(service) and manager.active), None)


def paired_session(service: str, desktop: str, kind: str, *, kiosk: bool = False) -> bool:
    """Whether logind's Service, Desktop and Type describe a paired desktop or the station."""
    manager = login_manager(service)
    if manager is None or kind != SESSION_TYPE:
        return False
    if not desktop:
        return "" in manager.live_desktops
    return desktop == KIOSK_DESKTOP if kiosk else desktop in manager.live_desktops


def desktop_pairing(service: str, desktop: str, kind: str) -> LoginManager | None:
    """Return the pairing for a live non-kiosk desktop."""
    manager = login_manager(service)
    if manager is not None and kind == SESSION_TYPE and desktop in manager.live_desktops:
        return manager
    return None


def default_requires_child_extension() -> bool:
    """Choose offline activation when the child has no live desktop pairing."""
    # Keep GDM's durable activation unless the administrator selected SDDM
    # and its hooks are installed. This is never used to authorize entry.
    if login_manager("sddm") is not None:
        try:
            return DISPLAY_MANAGER_UNIT.resolve().name != "sddm.service"
        except (OSError, RuntimeError):
            pass
    return True


def broker_manages_use() -> bool:
    """Whether the broker records use or handles expiry for an installed pairing."""
    return any(manager.active and (manager.broker_records_use or manager.broker_enforces_expiry)
               for manager in LOGIN_MANAGERS)


def needs_logind_protection() -> bool:
    return any(manager.active and manager.protects_logind for manager in LOGIN_MANAGERS)
