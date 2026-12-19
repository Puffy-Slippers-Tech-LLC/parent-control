"""Bounded system diagnostics collected locally, with no network or identity export.

The only textual outputs are shipped categories and numeric upstream versions.
Dependency collection is limited to a fixed troubleshooting list.
All external errors become fixed states without formatting their messages.
"""

from datetime import datetime
import json
import os
from pathlib import Path
import platform
import subprocess
import time

from .diagnostic_privacy import account_counts, category, version
from .platform_support import distribution_id

PACKAGE = "oh-no-parent-control"
# Keep the declared runtime roots synchronized with debian/control (tested).
RUNTIME_ROOTS = (
    "accountsservice", "acl", "adduser", "apparmor", "debconf", "dbus-daemon", "dbus-user-session",
    "fapolicyd", "gdm3", "gir1.2-adw-1", "gir1.2-gstreamer-1.0", "gir1.2-gtk-4.0",
    "gir1.2-malcontent-0", "gir1.2-webkit-6.0", "gjs", "gnome-kiosk", "gnome-session-bin",
    "gnome-session-common", "gnome-shell", "plasma-session-wayland", "qml6-module-org-kde-layershell", "sddm",
    "gstreamer1.0-plugins-base", "gstreamer1.0-plugins-good", "gtk-update-icon-cache",
    "libapparmor1", "libglib2.0-bin", "liblmdb0", "libpam-malcontent", "libpam-runtime", "malcontent",
    "mate-polkit-bin", "polkitd", "python3", "python3-apt", "python3-gi",
    "python3-gi-cairo", "python3-requests", "python3-yaml", "sudo", "systemd-sysusers", "systemd-tmpfiles",
    "update-notifier", "update-notifier-common", "xserver-xorg",
)
PACKAGE_NAMES = frozenset(RUNTIME_ROOTS) | frozenset((
    PACKAGE, "quill", "gjs", "mutter", "systemd", "dbus", "dbus-daemon",
    "libc6", "libgcc-s1", "libstdc++6", "libpam0g", "libpam-modules",
    "libpam-modules-bin", "libsystemd0", "libudev1", "libcap2", "libcap2-bin",
    "libglib2.0-0t64", "libglib2.0-data", "libgtk-4-1", "libgtk-4-common",
    "libadwaita-1-0", "libwebkitgtk-6.0-4", "libjavascriptcoregtk-6.0-1",
    "libmalcontent-0-0", "libmalcontent-ui-1-1", "libaccountsservice0",
    "libpolkit-gobject-1-0", "libpolkit-agent-1-0", "libgjs0g", "libmozjs-140-0",
    "libgstreamer1.0-0", "libgstreamer-plugins-base1.0-0", "libgstreamer-gl1.0-0",
    "libcairo2", "libcairo-gobject2", "libpango-1.0-0", "libpangocairo-1.0-0",
    "libgdk-pixbuf-2.0-0", "libgirepository-1.0-1", "libgirepository-2.0-0",
    "gir1.2-glib-2.0", "gir1.2-gdkpixbuf-2.0", "gir1.2-pango-1.0",
    "python3-minimal", "python3.14", "python3.14-minimal", "libpython3.14-stdlib",
    "libpython3.14-minimal", "libpython3-stdlib", "python3-cairo",
    "python3-certifi", "python3-charset-normalizer", "python3-idna",
    "python3-urllib3", "ca-certificates", "openssl", "tzdata", "dconf-service",
    "dconf-gsettings-backend", "gsettings-desktop-schemas", "gnome-settings-daemon", "gnome-shell-common",
    "libwayland-client0", "libwayland-server0", "libx11-6", "libxkbcommon0",
    "libdrm2", "libegl1", "libgl1", "libgbm1", "libepoxy0", "libpipewire-0.3-0",
    "libpulse0", "libasound2t64", "zlib1g", "libssl3t64", "libapt-pkg7.0",
))
RPM_GNOME = ("gdm", "gnome-shell")
RPM_PLASMA = ("plasma-login-manager", "plasma-workspace", "kwin", "kscreenlocker", "layer-shell-qt")
RPM_DIAGNOSTIC_PACKAGES = (
    "accountsservice", "fapolicyd", "gnome-kiosk", "gjs",
    "malcontent", "polkit", "systemd", "dbus", "dbus-daemon", "glib2", "gtk4", "libadwaita",
    "webkitgtk6.0", "malcontent-libs", "malcontent-pam", "python3",
    "python3-gobject", "python3-requests", "dconf", *RPM_GNOME, *RPM_PLASMA,
)
PACKAGE_NAMES = PACKAGE_NAMES | frozenset(RPM_DIAGNOSTIC_PACKAGES)
ARCHITECTURES = ("amd64", "arm64", "armhf", "i386", "ppc64el", "s390x", "riscv64", "all",
                 "x86_64", "aarch64", "ppc64le", "noarch")
OS_IDS = ("ubuntu", "kubuntu", "debian", "fedora")
DESKTOPS = ("plasma", "gnome", "gnome-kiosk", "unknown")
LOGIN_MANAGERS = ("sddm", "plasmalogin", "gdm", "unknown")
MAX_DEPENDENCIES = 2048
# These versions explain the application's principal integration boundaries.
# Do not walk their dependency closures or enumerate unrelated installed software.
DIAGNOSTIC_PACKAGES = (
    "accountsservice", "fapolicyd", "gdm3", "gnome-kiosk", "gnome-shell", "gjs",
    "malcontent", "polkitd", "systemd", "dbus", "libglib2.0-0t64", "libgtk-4-1",
    "libadwaita-1-0", "libwebkitgtk-6.0-4", "libmalcontent-0-0",
    "libpam-malcontent", "python3", "python3-apt", "python3-gi", "python3-requests",
)
DESKTOP_ALTERNATIVES = {"gdm3": "sddm", "gnome-shell": "plasma-session-wayland"}
STATES = ("complete", "partial", "unavailable")
MAX_DISPLAYS = 32
ZONES = frozenset(json.loads(Path(__file__).with_name("diagnostic_timezones.json").read_text()))


def _bounded_read(path, limit=65536):
    with Path(path).open("r", encoding="utf-8") as stream:
        value = stream.read(limit + 1)
    if len(value) > limit:
        raise ValueError("Diagnostic source limit")
    return value


def timezone_info():
    """Resolve only an approved zone name; never export TZ or a symlink path."""
    name = "unknown"
    try:
        override = os.environ.get("TZ")
        if override is not None:
            candidate = override.removeprefix(":")
            candidate = candidate.removeprefix("/usr/share/zoneinfo/")
            name = category(candidate, ZONES)
        else:
            target = str(Path("/etc/localtime").resolve())
            name = category(target.removeprefix("/usr/share/zoneinfo/"), ZONES)
        # Numeric offset reflects the calling frontend's effective timezone,
        # including valid POSIX TZ overrides whose name is deliberately omitted.
        offset = datetime.now().astimezone().utcoffset()
        seconds = int(offset.total_seconds()) if offset is not None else None
    except (OSError, ValueError, OverflowError):
        seconds = None
    return {"name": name, "utc_offset_seconds": seconds}


def _dependency_row(name, raw_version, architecture, status="installed"):
    return {"name": category(name, PACKAGE_NAMES, "[Dependency]"),
            "version": version(raw_version),
            "architecture": category(architecture, ARCHITECTURES), "status": status}


def dependency_info(cache=None, *, deadline=None, manager="unknown"):
    """Select the available package backend, independently of OS branding."""
    rows = [_dependency_row("quill", "2.0.3", "all", "bundled")]
    status = "complete"
    deadline = time.monotonic() + 10 if deadline is None else deadline
    try:
        if cache is None:
            try:
                import apt
            except ImportError:
                return _rpm_dependency_info(deadline=deadline, manager=manager)
            cache = apt.Cache(memonly=True)
        for name in DIAGNOSTIC_PACKAGES:
            if time.monotonic() >= deadline:
                status = "partial"
                break
            alternative = DESKTOP_ALTERNATIVES.get(name)
            if manager == "sddm" and alternative:
                name = alternative
            installed = cache[name].installed if name in cache else None
            if installed is None and manager == "unknown" and alternative and alternative in cache:
                name, installed = alternative, cache[alternative].installed
            if installed is None:
                status = "partial"
                rows.append(_dependency_row(name, "", "unknown", "missing"))
            else:
                rows.append(_dependency_row(name, installed.version, installed.architecture))
        rows.sort(key=lambda row: tuple(row[key] for key in ("name", "architecture", "version", "status")))
    except Exception:
        # Includes missing APT bindings and malformed package metadata. Their
        # exception messages and package records must never reach diagnostics.
        status = "unavailable"
        rows = [_dependency_row("quill", "2.0.3", "all", "bundled")]
    return {"status": status, "packages": rows}


def _rpm_dependency_info(*, deadline, manager):
    """One read-only RPM query for fixed names; no installed-software inventory."""
    bundled = _dependency_row("quill", "2.0.3", "all", "bundled")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return {"status": "partial", "packages": [bundled]}
    try:
        result = subprocess.run(
            ["/usr/libexec/oh-no-parent-control-kiosk-packages"],
            check=False, text=True, capture_output=True, timeout=remaining,
            env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"},
        )
        if len(result.stdout) > 65536:
            raise ValueError("Diagnostic RPM query failed")
        packages = {}
        missing_messages = {f"package {name} is not installed" for name in RPM_DIAGNOSTIC_PACKAGES}
        missing = set()
        for line in result.stdout.splitlines():
            if line in missing_messages:
                missing.add(line)
                continue
            fields = line.split("\t")
            if len(fields) != 3 or fields[0] not in RPM_DIAGNOSTIC_PACKAGES:
                raise ValueError("Invalid diagnostic RPM row")
            name, raw_version, architecture = fields
            if name in packages:
                # Parallel-installable packages (e.g. multilib) are represented
                # deterministically by one reviewed version/architecture row.
                packages[name] = min(packages[name], _dependency_row(name, raw_version, architecture),
                                     key=lambda row: (row["architecture"], row["version"]))
            else:
                packages[name] = _dependency_row(name, raw_version, architecture)
        # rpm -q can return the number of missing packages. A complete
        # desktop installation normally lacks the other desktop's packages.
        if result.returncode not in (0, 1, len(missing)):
            raise ValueError("Diagnostic RPM query failed")
        if manager == "plasmalogin":
            omit = RPM_GNOME
        elif manager == "gdm":
            omit = RPM_PLASMA
        else:
            # No supported selection. Report installed alternatives together
            # without inferring a manager from the requesting desktop.
            omit = set(RPM_GNOME + RPM_PLASMA) - packages.keys()
        rows = [packages.get(name, _dependency_row(name, "", "unknown", "missing"))
                for name in RPM_DIAGNOSTIC_PACKAGES if name not in omit]
        status = "partial" if any(row["status"] == "missing" for row in rows) else "complete"
        return {"status": status, "packages": sorted([bundled, *rows], key=lambda row: row["name"])}
    except Exception:
        # RPM stderr, origins, revisions and exception messages are never exported.
        return {"status": "unavailable", "packages": [bundled]}


def local_account_roles(connection, *, excluded_uid=None, deadline=None, limit=None):
    """Read local human roles; identities are transient lookup keys only.

    /etc/passwd UIDs locate AccountsService objects and the broker's saved
    preferences. Callers discard these lookup keys before serialization.
    No GetAll, real names, icons, groups or homes are requested from the service.
    Root, system/service users and the reserved product kiosk are excluded.
    """
    from gi.repository import Gio, GLib

    roles, seen = [], set()
    complete = True
    deadline = time.monotonic() + 5 if deadline is None else deadline

    def call(path, interface, method, parameters, reply_type):
        remaining_ms = int((deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            raise TimeoutError
        return connection.call_sync(
            "org.freedesktop.Accounts", path, interface, method, parameters,
            GLib.VariantType.new(reply_type), Gio.DBusCallFlags.NONE,
            min(250, remaining_ms), None,
        ).unpack()[0]

    try:
        lines = _bounded_read("/etc/passwd").splitlines()
        for line in lines:
            fields = line.split(":")
            if len(fields) != 7:
                complete = False
                continue
            if (not fields[2].isdigit() or not 1000 <= int(fields[2]) <= 2**32 - 1 or
                    fields[0] == "oh-no-parent-control" or
                    fields[6] in ("", "/usr/sbin/nologin", "/sbin/nologin", "/bin/false", "/usr/bin/false",
                                  "/usr/libexec/oh-no-parent-control-nologin")):
                continue
            uid = int(fields[2])
            if uid == excluded_uid or uid in seen:
                continue
            seen.add(uid)
            if time.monotonic() >= deadline or (limit is not None and len(roles) >= limit):
                complete = False
                break
            try:
                path = call(
                    "/org/freedesktop/Accounts", "org.freedesktop.Accounts", "FindUserById",
                    GLib.Variant("(x)", (uid,)), "(o)",
                )
                if path != f"/org/freedesktop/Accounts/User{uid}":
                    complete = False
                    continue
                properties = {}
                for prop in ("LocalAccount", "SystemAccount", "AccountType"):
                    properties[prop] = call(
                        path, "org.freedesktop.DBus.Properties", "Get",
                        GLib.Variant("(ss)", ("org.freedesktop.Accounts.User", prop)), "(v)",
                    )
                if any(type(properties[prop]) is not bool for prop in ("LocalAccount", "SystemAccount")):
                    complete = False
                elif properties["LocalAccount"] is not True or properties["SystemAccount"] is not False:
                    continue
                elif type(properties["AccountType"]) is int and properties["AccountType"] in (0, 1):
                    roles.append((uid, "administrator" if properties["AccountType"] == 1 else "non-administrator"))
                else:
                    complete = False
            except Exception:
                complete = False
    except (OSError, ValueError, UnicodeError):
        return "unavailable", []
    return "complete" if complete else "partial", roles


def account_info(connection):
    """Export aggregate roles only, never the transient local lookup keys."""
    status, roles = local_account_roles(connection)
    counts = account_counts((role for _uid, role in roles), complete=status == "complete")
    return {**counts, "status": status}


def monitor_snapshot(display):
    """Read GDK on the GTK thread. Wayland does not identify a primary monitor."""
    try:
        monitors = display.get_monitors()
        if not 0 < monitors.get_n_items() <= MAX_DISPLAYS:
            return None
        rows = []
        for monitor in monitors:
            size = monitor.get_geometry()
            scale = monitor.get_scale() if hasattr(monitor, "get_scale") else monitor.get_scale_factor()
            rows.append({"width": round(size.width * scale), "height": round(size.height * scale),
                         "scale": scale, "primary": None})
        return validate_display_info({"status": "partial", "monitors": rows, "text_scale": None})
    except Exception:
        return None


def display_info(connection=None):
    """Project the calling session's active modes; discard all monitor identities."""
    from gi.repository import Gio, GLib

    try:
        connection = connection or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = connection.call_sync(
            "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig",
            "org.gnome.Mutter.DisplayConfig", "GetCurrentState", None,
            GLib.VariantType.new("(ua((ssss)a(siiddada{sv})a{sv})a(iiduba(ssss)a{sv})a{sv})"),
            Gio.DBusCallFlags.NO_AUTO_START, 2000, None)
        _, monitors, logical, _ = reply.unpack()
        if len(monitors) > MAX_DISPLAYS or len(logical) > MAX_DISPLAYS:
            raise ValueError("Display count limit")
        rows = []
        for _, _, scale, _, primary, specs, _ in logical:
            if len(specs) > MAX_DISPLAYS:
                raise ValueError("Display count limit")
            for spec in specs:
                matches = [modes for identity, modes, _ in monitors if identity == spec]
                if len(matches) != 1 or len(matches[0]) > 512:
                    raise ValueError("Invalid active display")
                current = [mode for mode in matches[0] if mode[6].get("is-current") is True]
                if len(current) != 1:
                    raise ValueError("Invalid active mode")
                _, width, height, *_ = current[0]
                rows.append({"width": width, "height": height, "scale": scale, "primary": primary})
        result = {"status": "complete", "monitors": rows,
                  "text_scale": Gio.Settings.new("org.gnome.desktop.interface").get_double("text-scaling-factor")}
        validate_display_info(result)
        return result
    except Exception:
        # No connector, vendor, serial, mode ID, environment or error text survives.
        return {"status": "unavailable", "monitors": [], "text_scale": None}


def validate_display_info(value):
    if (type(value) is not dict or set(value) != {"status", "monitors", "text_scale"}
            or value["status"] not in STATES or type(value["status"]) is not str
            or type(value["monitors"]) is not list or len(value["monitors"]) > MAX_DISPLAYS):
        raise ValueError("Invalid display diagnostics")
    def scale(item):
        return type(item) in (int, float) and 0.01 <= item <= 16
    if value["text_scale"] is not None and not scale(value["text_scale"]):
        raise ValueError("Invalid display text scale")
    for row in value["monitors"]:
        if type(row) is not dict or set(row) != {"width", "height", "scale", "primary"}:
            raise ValueError("Invalid display diagnostic fields")
        if (any(type(row[key]) is not int or not 1 <= row[key] <= 65536 for key in ("width", "height"))
                or not scale(row["scale"]) or (type(row["primary"]) is not bool
                    and not (value["status"] == "partial" and row["primary"] is None))):
            raise ValueError("Invalid display diagnostic values")
    return value


def _desktop():
    names = os.environ.get("XDG_CURRENT_DESKTOP", "").lower().split(":")
    if "gnome-kiosk" in names:
        return "gnome-kiosk"
    if "kde" in names or "plasma" in names:
        return "plasma"
    return "gnome" if "gnome" in names else "unknown"


def collect_system_info(connection):
    from broker.oh_no_parent_control.desktops import configured_login_manager

    desktop, manager = _desktop(), configured_login_manager()
    dependencies = dependency_info(manager=manager)
    os_info = {"id": "unknown", "version": "unknown"}
    try:
        # Select fields rather than serializing os-release (which may contain
        # support URLs, custom host branding and arbitrary vendor metadata).
        release = dict(line.split("=", 1) for line in _bounded_read("/etc/os-release").splitlines()
                       if "=" in line and not line.startswith("#"))
        os_id = distribution_id(release.get("ID", "").strip('"'), manager=manager)
        os_info = {"id": category(os_id, OS_IDS),
                   "version": version(release.get("VERSION_ID", "").strip('"'))}
    except (OSError, ValueError, UnicodeError):
        pass
    app_version = "unknown"
    try:
        data = Path("/usr/share/oh-no-parent-control/app.json")
        if not data.exists():
            data = Path(__file__).resolve().parents[2] / "data/app.json"
        app_version = version(json.loads(_bounded_read(data)).get("version"))
    except (OSError, ValueError, UnicodeError, AttributeError):
        pass
    return validate_system_info({
        "schema": 1, "app_version": app_version, "os": os_info, "kernel": version(platform.release()),
        "architecture": category(platform.machine(), ("x86_64", "aarch64", "armv7l", "i686", "ppc64le", "s390x", "riscv64")),
        "timezone": timezone_info(),
        "session_type": category(os.environ.get("XDG_SESSION_TYPE"), ("wayland", "x11", "tty")),
        "desktop": desktop, "login_manager": manager,
        "accounts": account_info(connection), "dependencies": dependencies,
        "displays": ({"status": "unavailable", "monitors": [], "text_scale": None}
                     if desktop == "plasma" else display_info()),
    })


def validate_system_info(value):
    """Fail closed at construction, ZIP reading, and transport validation."""
    def mapping(item, keys):
        if type(item) is not dict or set(item) != set(keys.split()):
            raise ValueError("Invalid system diagnostic fields")

    def choice(item, allowed):
        if type(item) is not str or item not in allowed:
            raise ValueError("Invalid system diagnostic category")

    def numeric_version(item):
        if type(item) is not str or item != version(item):
            raise ValueError("Invalid system diagnostic version")

    # Display information is additive; older retained reports remain readable.
    has_displays = type(value) is dict and "displays" in value
    has_desktop = type(value) is dict and "desktop" in value
    mapping(value, "schema app_version os kernel architecture timezone session_type accounts dependencies"
            + (" displays" if has_displays else "") + (" desktop login_manager" if has_desktop else ""))
    if has_desktop:
        choice(value["desktop"], DESKTOPS)
        choice(value["login_manager"], LOGIN_MANAGERS)
    if has_displays:
        validate_display_info(value["displays"])
    if type(value["schema"]) is not int or value["schema"] != 1:
        raise ValueError("Invalid system diagnostic schema")
    mapping(value["os"], "id version")
    numeric_version(value["app_version"])
    choice(value["os"]["id"], (*OS_IDS, "unknown"))
    numeric_version(value["os"]["version"])
    numeric_version(value["kernel"])
    choice(value["architecture"], ("x86_64", "aarch64", "armv7l", "i686", "ppc64le", "s390x", "riscv64", "unknown"))
    choice(value["session_type"], ("wayland", "x11", "tty", "unknown"))
    mapping(value["timezone"], "name utc_offset_seconds")
    choice(value["timezone"]["name"], ZONES | {"unknown"})
    offset = value["timezone"]["utc_offset_seconds"]
    if offset is not None and (type(offset) is not int or not -86400 < offset < 86400):
        raise ValueError("Invalid diagnostic timezone offset")
    mapping(value["accounts"], "administrators non_administrators status")
    choice(value["accounts"]["status"], STATES)
    for key in ("administrators", "non_administrators"):
        count = value["accounts"][key]
        if type(count) is not int or not 0 <= count <= 65536:
            raise ValueError("Invalid diagnostic account count")
    mapping(value["dependencies"], "status packages")
    choice(value["dependencies"]["status"], STATES)
    rows = value["dependencies"]["packages"]
    if type(rows) is not list or len(rows) > MAX_DEPENDENCIES:
        raise ValueError("Invalid diagnostic dependency count")
    for row in rows:
        mapping(row, "name version architecture status")
        choice(row["name"], PACKAGE_NAMES | {"[Dependency]"})
        numeric_version(row["version"])
        choice(row["architecture"], (*ARCHITECTURES, "unknown"))
        choice(row["status"], ("installed", "missing", "bundled"))
    return value
