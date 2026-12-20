"""Pair login managers with the desktops where they enforce limits.

A limited child, one whose Malcontent session limits are enabled, enters a
desktop only through a login manager that has a working integration with it.
Each row pairs one manager with the desktops that keep the child's screen time
enforced. Every check reads the manager from the route it decides: the PAM
service at sign-in and logind's Service for a live session. A row takes effect
only where the package installed that manager's hooks. Admission can also
depend on the running distribution.
"""

from __future__ import annotations

import os
import re
import stat
import sysconfig
from dataclasses import dataclass
from fnmatch import fnmatchcase
from os import fstat, lstat
from pathlib import Path

KIOSK_DESKTOP = "oh-no-parent-control"
# X11 starts through Xsession, which runs the account's own startup files
# before the session command, so a limited child's desktop is Wayland.
SESSION_TYPE = "wayland"
PLASMA_ENV_DIR = Path("/etc/xdg/plasma-workspace/env")
OS_RELEASE_PATHS = (Path("/etc/os-release"), Path("/usr/lib/os-release"))
OS_RELEASE_LIMIT = 64 * 1024


def _read_os_release() -> str:
    local, vendor = OS_RELEASE_PATHS
    try:
        info = lstat(local)
    except FileNotFoundError:
        path = vendor
    else:
        path = local
        if stat.S_ISLNK(info.st_mode):
            # The stock system link may point to the fixed vendor file.
            if info.st_uid != 0 or local.resolve(strict=True) != vendor:
                raise ValueError("untrusted os-release link")
            path = vendor
    with open(path, "rb", opener=lambda name, flags:
              os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as release:
        info = fstat(release.fileno())
        if info.st_uid != 0 or info.st_mode & 0o022 or not stat.S_ISREG(info.st_mode):
            raise ValueError("untrusted os-release file")
        data = release.read(OS_RELEASE_LIMIT + 1)
    if len(data) > OS_RELEASE_LIMIT:
        raise ValueError("os-release file is too large")
    return data.decode("utf-8")


def _running_os_id() -> str | None:
    # Read the OS identity, without inheriting environment variables or
    # interpreting shell syntax. ID_LIKE is not an identity.
    try:
        release = _read_os_release()
    except (OSError, RuntimeError, ValueError):
        return None
    os_id = None
    for line in release.split("\n"):
        name, _, value = line.partition("=")
        if name.strip() != "ID":
            continue
        match = re.fullmatch(r"""(?P<quote>['"]?)(?P<id>[a-z0-9._-]+)(?P=quote)""", value)
        if name != "ID" or match is None or os_id is not None:
            return None
        os_id = match["id"]
    return os_id


@dataclass(frozen=True)
class LoginManager:
    unit: str                         # configured display manager's service unit
    services: tuple[str, ...]          # PAM services that sign in, as patterns
    greeter_service: str
    automatic_service: str
    desktops: frozenset[str]           # session entry ids a limited child may start
    live_desktops: frozenset[str]      # logind Desktop of those sessions
    gate_refuses: bool                 # the gate in the shared override refuses
                                       # other desktops; else the manager's own hook
    end_action: str                    # how the broker ends a desktop session
    greeter_account: str = ""
    helper: Path | None = None         # native helper for the verified greeter route
    entry_is_path: bool = False        # DESKTOP_SESSION is an absolute entry path
    broker_records_use: bool = False
    broker_enforces_expiry: bool = False
    protects_logind: bool = False
    hooks: Path | None = None          # final environment script that enables the row
    requires_child_extension: bool = True
    limited_desktop_os_ids: frozenset[str] | None = None
    supports_admission_suspension: bool = False

    def signs_in(self, service: str) -> bool:
        return (service != self.greeter_service
                and any(fnmatchcase(service, pattern) for pattern in self.services))

    @property
    def active(self) -> bool:
        return self.hooks is None or self.hooks.is_file()

    def admits_limited_desktop(self) -> bool:
        """Whether this pairing can admit a limited child now."""
        if self.limited_desktop_os_ids is not None and _running_os_id() not in self.limited_desktop_os_ids:
            return False
        if self.supports_admission_suspension and self.hooks is not None:
            # Any entry at this path closes admission, including a substituted
            # link. The live pairing still owns usage, expiry and protection.
            try:
                lstat(self.hooks.with_suffix(".disabled"))
            except FileNotFoundError:
                pass
            except OSError:
                return False
            else:
                return False
        return True


GNOME_WAYLAND = frozenset({"gnome", "gnome-wayland", "gnome-classic", "gnome-classic-wayland",
                           "ubuntu", "ubuntu-wayland"})
GDM = LoginManager(
    unit="gdm.service",
    # Logind may still report gdm-autologin for a retained GNOME desktop.
    # The sign-in check refuses new automatic entry for a limited child.
    services=("gdm-*",),
    greeter_service="gdm-launch-environment",
    automatic_service="gdm-autologin",
    desktops=GNOME_WAYLAND,
    # GDM names the session by its entry id, but can open it before it
    # publishes that name, leaving logind's Desktop empty at first.
    live_desktops=GNOME_WAYLAND | {""},
    gate_refuses=True,
    # After a clean exit GDM switches to the sign-in screen, even when another
    # session is in front.
    end_action="Kill",
)


def _plasma_login_manager(service: str, *, helper: Path,
                          os_ids: frozenset[str], entry_is_path: bool = False,
                          supports_admission_suspension: bool = False) -> LoginManager:
    return LoginManager(
        unit=f"{service}.service",
        services=(service,),  # greeter and autologin are separate services
        greeter_service=f"{service}-greeter",
        automatic_service=f"{service}-autologin",
        greeter_account=service,
        helper=helper,
        entry_is_path=entry_is_path,
        desktops=frozenset({"plasma"}),
        live_desktops=frozenset({"KDE"}),  # the entry's DesktopNames
        gate_refuses=False,
        # End through the session leader so Plasma can clean up its services.
        end_action="Terminate",
        broker_records_use=True,
        broker_enforces_expiry=True,
        protects_logind=True,
        hooks=PLASMA_ENV_DIR / f"zz-oh-no-parent-control-{service}.sh",
        requires_child_extension=False,
        limited_desktop_os_ids=os_ids,
        supports_admission_suspension=supports_admission_suspension,
    )


SDDM = _plasma_login_manager(
    "sddm",
    helper=Path(f"/usr/lib/{sysconfig.get_config_var('MULTIARCH')}/sddm/sddm-helper"),
    os_ids=frozenset({"ubuntu", "kubuntu"}),
)
PLASMA_LOGIN = _plasma_login_manager(
    "plasmalogin",
    helper=Path("/usr/libexec/plasmalogin-helper"),
    os_ids=frozenset({"fedora"}),
    entry_is_path=True,
    supports_admission_suspension=True,
)
LOGIN_MANAGERS = (GDM, SDDM, PLASMA_LOGIN)
AUTOMATIC_SIGN_IN_SERVICES = frozenset(manager.automatic_service for manager in LOGIN_MANAGERS)
DISPLAY_MANAGER_UNIT = Path("/etc/systemd/system/display-manager.service")

# Only GDM exempts its own desktops from the gate. Both Plasma managers
# need it on every entry. The station's own entry already starts the gate.
GDM_UNGATED_DESKTOPS = GDM.desktops | {KIOSK_DESKTOP}


def login_manager(service: str) -> LoginManager | None:
    """The installed manager that signs in through this PAM or logind service."""
    return next((manager for manager in LOGIN_MANAGERS
                 if manager.signs_in(service) and manager.active), None)


def greeter_manager(service: str) -> LoginManager | None:
    """The installed manager whose greeter supplies verified return evidence."""
    return next((manager for manager in LOGIN_MANAGERS
                 if manager.greeter_service == service and manager.helper is not None and manager.active), None)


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


def _configured_manager() -> LoginManager | None:
    try:
        unit = DISPLAY_MANAGER_UNIT.resolve().name
    except (OSError, RuntimeError):
        return None
    if unit == "gdm3.service":
        unit = GDM.unit
    return next((manager for manager in LOGIN_MANAGERS if manager.unit == unit), None)


def configured_login_manager() -> str:
    """Report the selected display manager regardless of which hooks are installed."""
    manager = _configured_manager()
    return manager.unit.removesuffix(".service") if manager is not None else "unknown"


def default_login_manager() -> LoginManager:
    """Choose the default pairing for offline configuration."""
    return _configured_manager() or GDM


def default_requires_child_extension() -> bool:
    """Choose offline activation when the child has no live desktop pairing."""
    return default_login_manager().requires_child_extension


def broker_manages_use() -> bool:
    """Whether the broker records use or handles expiry for an installed pairing."""
    return any(manager.active and (manager.broker_records_use or manager.broker_enforces_expiry)
               for manager in LOGIN_MANAGERS)


def needs_logind_protection() -> bool:
    return any(manager.active and manager.protects_logind for manager in LOGIN_MANAGERS)
