"""Verify Plasma greeter entry against evidence collected before selection."""

from dataclasses import dataclass
import os
from os import fstat
from pathlib import Path
import re
import stat
import threading
import time

from gi.repository import Gio, GLib

from . import config, desktops


BUS = "org.freedesktop.DBus"
BUS_PATH = "/org/freedesktop/DBus"
PROPERTIES = BUS + ".Properties"
LOGIN = "org.freedesktop.login1"
LOGIN_PATH = "/org/freedesktop/login1"
DISPLAY = "org.freedesktop.DisplayManager"
DISPLAY_PATH = "/org/freedesktop/DisplayManager"
BROKER = "com.puffyslippers.OhNoParentControl1"
BROKER_PATH = "/com/puffyslippers/OhNoParentControl1"
STATION_ACCOUNT = "oh-no-parent-control"
WAYLAND_SESSION_DIRS = (Path("/usr/local/share/wayland-sessions"), Path("/usr/share/wayland-sessions"))
REMOVED_MATCH = (f"type='signal',sender='{LOGIN}',path='{LOGIN_PATH}',"
                 f"interface='{LOGIN}.Manager',member='SessionRemoved'")
OWNER_MATCH = (f"type='signal',sender='{BUS}',path='{BUS_PATH}',"
               f"interface='{BUS}',member='NameOwnerChanged',arg0=")
MATCHES = (REMOVED_MATCH, OWNER_MATCH + f"'{LOGIN}'", OWNER_MATCH + f"'{DISPLAY}'")
SNAPSHOT_ATTEMPTS = 3
# The bus's own default limit for starting a service.
BROKER_START_MS = 25_000


def _call(connection, name, path, interface, method, parameters, signature, *,
          flags=Gio.DBusCallFlags.NO_AUTO_START, timeout_ms=3000):
    return connection.call_sync(
        name, path, interface, method, parameters, GLib.VariantType.new(signature),
        flags, timeout_ms, None,
    ).unpack()


@dataclass(frozen=True)
class VerifiedReturn:
    uid: int
    service: str
    session_id: str
    started_monotonic: int


def launch_command(process, username, *, greeter=False) -> bytes | None:
    """Verify the native helper arguments and return its optional command."""
    args = (process / "cmdline").read_bytes().split(b"\0")
    # Both daemons append the standalone greeter flag after all named options.
    if not args[0] or args[-1] or (greeter and args[-2] != b"--greeter"):
        raise ValueError("unverified Plasma helper arguments")
    pairs = args[1:-2] if greeter else args[1:-1]
    options = dict(zip(pairs[::2], pairs[1::2], strict=True))
    required = {b"--socket", b"--id", b"--user"}
    if greeter:
        required.add(b"--start")
    if (len(options) != len(pairs) // 2 or not required <= options.keys()
            or options.keys() - (required | {b"--start", b"--display-server"})
            or not all(options.values()) or options[b"--user"] != os.fsencode(username)
            or re.fullmatch(rb"[1-9][0-9]*", options[b"--id"]) is None):
        raise ValueError("unverified Plasma helper arguments")
    return options.get(b"--start")


def _helper_origin(manager):
    if os.getuid() != 0 or os.geteuid() != 0:
        raise ValueError("Plasma evidence requires a root hook")
    helper = os.getppid()
    process = Path(f"/proc/{helper}")
    if manager.helper is None or helper <= 1 or not (process / "exe").samefile(manager.helper):
        raise ValueError("unverified Plasma helper")
    fields = (process / "stat").read_bytes().rsplit(b")", 1)[1].split()
    daemon = int(fields[1])
    # Linux exports this in boot-time ticks. Rounding down is conservative.
    started = int(fields[19]) * 1_000_000_000 // os.sysconf("SC_CLK_TCK")
    if daemon <= 1 or started <= 0 or os.getppid() != helper:
        raise ValueError("unverified Plasma helper origin")
    return process, daemon, started


def helper_attempt(manager, username) -> tuple[bytes | None, int]:
    """Bind the PAM attempt to the paired root helper and its launch mode."""
    parent = os.getppid()
    process, _, started = _helper_origin(manager)
    command = launch_command(process, username)
    if os.getppid() != parent:
        raise ValueError("unverified Plasma helper parent")
    return command, started


def wayland_entry(manager, selection, directories=WAYLAND_SESSION_DIRS, *, owner=0):
    """Read the first entry for the selection from the native Wayland search path."""
    desktop = os.path.basename(selection).removesuffix(".desktop") if manager.entry_is_path else selection
    if not desktop or desktop in (".", "..") or "/" in desktop:
        return None
    for directory in directories:
        path = directory / f"{desktop}.desktop"
        try:
            for parent in reversed((directory, *directory.parents)):
                info = parent.lstat()
                if info.st_uid != owner or info.st_mode & 0o022 or not stat.S_ISDIR(info.st_mode):
                    raise ValueError("untrusted Wayland session directory")
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            continue  # The distribution entry may have no gated copy yet.
        with os.fdopen(fd, "rb") as stream:
            info = fstat(stream.fileno())
            if info.st_uid != owner or info.st_mode & 0o022 or not stat.S_ISREG(info.st_mode):
                raise ValueError("untrusted Wayland session entry")
            # The first file shadows later entries with the same ID. Compare
            # the supplied path verbatim, without normalizing links or "..".
            if manager.entry_is_path and selection != str(path):
                return None
            contents = stream.read(65537)
            if len(contents) > 65536 or b"\0" in contents:
                raise ValueError("invalid Wayland session entry")
            entry = GLib.KeyFile()
            entry.load_from_data(contents.decode("utf-8"), len(contents), GLib.KeyFileFlags.NONE)
            keys = entry.get_keys("Desktop Entry")
            if isinstance(keys, tuple):
                keys, _ = keys
            if keys.count("Exec") != 1:
                return None
            return path, os.fsencode(entry.get_string("Desktop Entry", "Exec")), entry, keys
    return None


def station_session_exists(uid):
    """Check logind directly, including sessions from other services."""
    connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    sessions, = _call(connection, LOGIN, LOGIN_PATH, LOGIN + ".Manager", "ListSessions", None, "(a(susso))")
    for _, session_uid, _, _, path in sessions:
        if session_uid == uid:
            properties, = _call(connection, LOGIN, path, PROPERTIES, "GetAll",
                                GLib.Variant("(s)", (LOGIN + ".Session",)), "(a{sv})")
            if properties["State"] != "closing" and properties["Class"] not in ("manager", "manager-early"):
                return True
    return False


def observe_greeter(connection, service, username):
    """Called synchronously in the root greeter's open_session before launch."""
    manager = desktops.greeter_manager(service)
    if manager is None or username != manager.greeter_account:
        return False
    process, daemon, _ = _helper_origin(manager)
    launch_command(process, username, greeter=True)
    # The broker starts on demand. Nothing else asks for it before the first
    # greeter after boot, and a limited child cannot sign in unobserved.
    observed, = _call(connection, BROKER, BROKER_PATH, BROKER, "ObserveGreeter",
                      GLib.Variant("(su)", (service, daemon)), "(b)",
                      flags=Gio.DBusCallFlags.NONE, timeout_ms=BROKER_START_MS)
    return observed


def verified_return(connection, uid, username, service) -> VerifiedReturn | None:
    """For the root account hook after native authentication and account checks."""
    manager = desktops.login_manager(service)
    if manager is None or manager.helper is None:
        return None
    process, daemon, started = _helper_origin(manager)
    if launch_command(process, username) is not None:
        return None
    value = _call(connection, BROKER, BROKER_PATH, BROKER, "GetGreeterReturn",
                  GLib.Variant("(ussut)", (uid, username, service, daemon, started)), "(usst)")
    return VerifiedReturn(*value) if value[2] else None


def verify_fresh_start(connection, uid, username, service) -> bool:
    """Prove a launch command cannot belong to an earlier selected return."""
    manager = desktops.login_manager(service)
    if manager is None or manager.helper is None:
        return False
    process, daemon, started = _helper_origin(manager)
    if launch_command(process, username) is None:
        return False
    verified, = _call(connection, BROKER, BROKER_PATH, BROKER, "VerifyFreshStart",
                      GLib.Variant("(ussut)", (uid, username, service, daemon, started)), "(b)")
    return verified


def _is_station(uid, session_id, properties):
    if (properties.get("User", (None,))[0] != uid or properties.get("Id") != session_id
            or properties.get("Class") != "user" or properties.get("Remote") is not False
            or not desktops.paired_session(properties["Service"], properties.get("Desktop", ""),
                                           properties.get("Type", ""), kiosk=True)):
        return False
    try:
        return config.load(config.CONFIG_PATH).kiosk_uid == uid
    except config.ConfigurationError:
        return False


@dataclass(frozen=True)
class Observation:
    manager: desktops.LoginManager
    display_owner: str
    daemon: int
    logind_owner: str
    fenced_at: int
    candidates: dict
    # No lookup for the station or a name alias may use this observation.
    station_uid: int | None
    # The station and sessions the greeter cannot reuse may end without invalidating
    # evidence for other accounts. Each exemption belongs to one session.
    excluded: dict[str, str]


class GreeterReturnEvidence:
    def __init__(self, connection):
        self.connection = connection
        self._operation = threading.Lock()
        self._lock = threading.Lock()
        self._filter_id = None
        self._matches = []
        self._closed = False
        self._logind_owner = None
        self._changes = 0
        self._observation = None

    def _bus(self, method, argument, signature):
        return _call(self.connection, BUS, BUS_PATH, BUS, method,
                     GLib.Variant("(s)", (argument,)), signature)[0]

    def _incoming(self, _connection, message, incoming, *_args):
        # A filter runs before GDBus completes synchronous replies. A later
        # ListSessions reply therefore cannot overtake a logind removal.
        if not incoming or message.get_message_type() != Gio.DBusMessageType.SIGNAL:
            return message
        with self._lock:
            if (message.get_sender() == self._logind_owner and message.get_path() == LOGIN_PATH
                    and message.get_interface() == LOGIN + ".Manager" and message.get_member() == "SessionRemoved"):
                self._changes += 1
                observed = self._observation
                body = message.get_body()
                if observed is not None and body is not None and body.get_type_string() == "(so)":
                    removed, path = body.unpack()
                    if observed.excluded.get(removed) == path:
                        # logind can recycle IDs, so this excuses one removal.
                        # The next session with this ID could be the greeter's choice.
                        del observed.excluded[removed]
                        return message
                self._observation = None
            elif (message.get_sender() == BUS and message.get_path() == BUS_PATH
                  and message.get_interface() == BUS and message.get_member() == "NameOwnerChanged"
                  and message.get_body().unpack()[0] in (LOGIN, DISPLAY)):
                self._changes += 1
                self._observation = None
        return message

    def _sessions(self, owner):
        rows, = _call(self.connection, owner, LOGIN_PATH, LOGIN + ".Manager", "ListSessions",
                      None, "(a(susso))")
        return rows

    def _properties(self, owner, path):
        properties, = _call(self.connection, owner, path, PROPERTIES, "GetAll",
                            GLib.Variant("(s)", (LOGIN + ".Session",)), "(a{sv})")
        return properties

    def observe(self, service, daemon):
        manager = desktops.greeter_manager(service)
        if manager is None or not self._operation.acquire(blocking=False):
            return False
        try:
            if self._closed:
                return False
            if self._filter_id is None:
                self._filter_id = self.connection.add_filter(self._incoming, None)
            # Confirm the matches are active before reading any evidence.
            for rule in MATCHES[len(self._matches):]:
                _call(self.connection, BUS, BUS_PATH, BUS, "AddMatch",
                      GLib.Variant("(s)", (rule,)), "()")
                self._matches.append(rule)
            # A session can end while they are read, most likely the desktop
            # that has just signed out. Read them again.
            return any(self._snapshot(manager, daemon) for _ in range(SNAPSHOT_ATTEMPTS))
        finally:
            self._operation.release()

    def _snapshot(self, manager, daemon):
        with self._lock:
            changes = self._changes
        display_owner = self._bus("GetNameOwner", DISPLAY, "(s)")
        if self._bus("GetConnectionUnixProcessID", display_owner, "(u)") != daemon:
            return False
        logind_owner = self._bus("GetNameOwner", LOGIN, "(s)")
        with self._lock:
            self._logind_owner = logind_owner
            self._observation = None
        candidates, excluded = {}, {}
        station_uid = None
        for session_id, uid, username, _seat, path in self._sessions(logind_owner):
            try:
                properties = self._properties(logind_owner, path)
            except GLib.Error:
                return False  # It ended after it was listed.
            service = properties.get("Service")
            known_service = isinstance(service, str) and bool(service)
            same_manager = known_service and manager.signs_in(service)
            if (same_manager and username == STATION_ACCOUNT and station_uid in (None, uid)
                    and _is_station(uid, session_id, properties)):
                # The greeter can open while the station is still signing out.
                station_uid = uid
                excluded[session_id] = path
            elif known_service and (not same_manager or properties["State"] == "closing"):
                excluded[session_id] = path
            else:
                # An unidentified service cannot rule out a candidate.
                candidates.setdefault(username, []).append((
                    uid, session_id, path, properties["TimestampMonotonic"],
                    properties["Desktop"], properties["Type"], service,
                ))
        # Seats is read on the daemon's main thread, which also performs
        # selection and starts the PAM helper. A helper already selected
        # by any greeter before this fence must have started by now.
        seats = self.connection.call_sync(
            display_owner, DISPLAY_PATH, PROPERTIES, "Get",
            GLib.Variant("(ss)", (DISPLAY, "Seats")), GLib.VariantType.new("(v)"),
            Gio.DBusCallFlags.NO_AUTO_START, 3000, None,
        ).get_child_value(0).get_variant()
        if seats.get_type_string() != "ao":
            return False
        fenced_at = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
        with self._lock:
            if self._changes != changes:
                return False
            self._observation = Observation(manager, display_owner, daemon, logind_owner,
                                            fenced_at, candidates, station_uid, excluded)
        return True

    def current(self, service: str, helper_started: int) -> bool:
        """Check the attempt still has its original greeter evidence."""
        manager = desktops.login_manager(service)
        with self._lock:
            observed = self._observation
            # A replacement observation necessarily follows the same helper's start.
            return (observed is not None and manager is observed.manager
                    and observed.fenced_at < helper_started <= time.clock_gettime_ns(time.CLOCK_BOOTTIME))

    def lookup(self, uid, username, service, daemon, started, *, fresh=False):
        manager = desktops.login_manager(service)
        if manager is None or not self._operation.acquire(blocking=False):
            return None
        try:
            with self._lock:
                observed = self._observation
            if (observed is None or manager is not observed.manager or daemon != observed.daemon
                    or started <= observed.fenced_at):
                return None
            if observed.station_uid is not None and (uid == observed.station_uid or username == STATION_ACCOUNT):
                return None
            if (self._bus("GetNameOwner", DISPLAY, "(s)") != observed.display_owner
                    or self._bus("GetNameOwner", LOGIN, "(s)") != observed.logind_owner):
                return None
            original = observed.candidates.get(username, ())
            if len(original) != (0 if fresh else 1):
                return None
            current = []
            sessions = self._sessions(observed.logind_owner)
            with self._lock:
                # Removals reach the filter before this reply, so a listed ID
                # that is still excused names the snapshot's own session.
                excluded = observed.excluded.copy()
            for session_id, listed_uid, name, _seat, path in sessions:
                if (name != username and listed_uid != uid) or excluded.get(session_id) == path:
                    continue
                properties = self._properties(observed.logind_owner, path)
                observed_service = properties.get("Service")
                if not isinstance(observed_service, str) or not observed_service:
                    return None
                if observed_service != service:
                    continue
                if fresh:
                    return None
                # Compare every session the greeter could have picked before checking
                # the pairing. Another seat or a changed state is ambiguous.
                timestamp = properties["TimestampMonotonic"]
                if (listed_uid != uid or name != username or properties["User"][0] != uid
                        or properties["Id"] != session_id or properties["Class"] != "user"
                        or properties["State"] != "online" or properties["Remote"] is not False
                        or type(timestamp) is not int or timestamp <= 0
                        or not desktops.paired_session(service, properties["Desktop"], properties["Type"])):
                    return None
                current.append((
                    uid, session_id, path, timestamp, properties["Desktop"], properties["Type"], observed_service,
                ))
            with self._lock:
                if self._observation is not observed:
                    return None
                if fresh:
                    return VerifiedReturn(uid, service, "", 0)
                if current == original:
                    return VerifiedReturn(uid, service, current[0][1], current[0][3])
            return None
        finally:
            self._operation.release()

    def close(self):
        with self._operation:
            self._closed = True
            with self._lock:
                self._observation = None
            if self._filter_id is not None:
                self.connection.remove_filter(self._filter_id)
            for rule in self._matches:
                if self.connection.is_closed():
                    break
                try:
                    _call(self.connection, BUS, BUS_PATH, BUS, "RemoveMatch",
                          GLib.Variant("(s)", (rule,)), "()")
                except GLib.Error:
                    pass  # The bus may close during service shutdown.
