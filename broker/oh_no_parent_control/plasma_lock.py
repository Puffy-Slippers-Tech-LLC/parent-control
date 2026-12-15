"""Observe KWin's native lock at the kernel boundary on Plasma Wayland."""

import codecs
import ctypes
import fcntl
import os
import re
import select
import socket
import stat
import sysconfig
import time
from contextlib import ExitStack, contextmanager
from functools import lru_cache
from pathlib import Path


_PROC = Path("/proc")
_KWIN = Path("/usr/bin/kwin_wayland")
_LIBEXEC = ("/usr/libexec", "/usr/lib/libexec", f"/usr/lib/{sysconfig.get_config_var('MULTIARCH')}/libexec")
_GREETERS = tuple(Path(directory) / "kscreenlocker_greet" for directory in _LIBEXEC)
# Plasma 6.8 and later run PAM in this direct child of the greeter.
_WORKERS = tuple(Path(directory) / "kscreenlocker_worker" for directory in _LIBEXEC)
LOCK_SCREEN_PROGRAMS = (*_GREETERS, *_WORKERS)
_DRM_CARD = re.compile(r"/dev/dri/card[0-9]+")


class PlasmaSessionMismatch(RuntimeError):
    """Logind could not bind the compositor to the selected desktop."""


def _executable_matches(process, installed):
    try:
        info = installed.stat()
    except FileNotFoundError:
        return False
    return (info.st_uid == 0 and stat.S_ISREG(info.st_mode) and not info.st_mode & 0o022
            and os.path.samestat(info, (process / "exe").stat()))


def _parent_pid(process):
    with (process / "stat").open("rb") as process_stat:
        return int(process_stat.read(4096).rsplit(b") ", 1)[1].split()[1])


def _exited(pidfd):
    poller = select.poll()
    poller.register(pidfd, select.POLLIN)
    return bool(poller.poll(0))


def _environment(process, names):
    """Read the start environment as getenv would: the first entry of each name wins."""
    with (process / "environ").open("rb") as source:
        environment = source.read(1_048_577)
    if len(environment) > 1_048_576:
        raise ValueError("oversized Plasma process environment")
    values = {}
    for item in environment.split(b"\0"):
        name, equals, value = item.partition(b"=")
        if equals and name in names:
            values.setdefault(name, value)
    return values


def _belongs_to(process, uid):
    expected = [str(uid).encode()] * 4
    with (process / "status").open("rb") as status:
        return next((line.split()[1:] == expected
                     for line in status if line.startswith(b"Uid:")), False)


def _locker_ids(uid, deadline):
    names = tuple(str(path) for path in _GREETERS)
    with os.scandir(_PROC) as entries:
        for entry in entries:
            if time.monotonic() >= deadline:
                return
            if not entry.name.isdigit():
                continue
            process = Path(entry.path)
            try:
                # The exe link narrows discovery. A pinned process and inode
                # comparison establish identity, including for nondumpable greeters.
                if os.readlink(process / "exe") in names and _belongs_to(process, uid):
                    yield int(entry.name)
            except OSError:
                continue


def _pin(stack, pid):
    descriptor = os.pidfd_open(pid)
    stack.callback(os.close, descriptor)
    return descriptor


def _config_path(path):
    # QDir::cleanPath collapses even the leading // that POSIX normpath preserves.
    return os.path.normpath(path).replace(b"//", b"/", 1)


@contextmanager
def verified_compositor(pid, uid, config_directory=None):
    """Bind a locker configuration reload to the packaged compositor."""
    with ExitStack() as processes:
        pidfd = _pin(processes, pid)
        process = _PROC / str(pid)
        if _exited(pidfd):
            raise ProcessLookupError("Plasma compositor exited before locker configuration")
        if not _executable_matches(process, _KWIN) or not _belongs_to(process, uid):
            raise RuntimeError("Plasma locker does not belong to the native compositor")
        if config_directory is not None:
            # Qt decodes these values as UTF-8.
            env = {name: value.removeprefix(codecs.BOM_UTF8) for name, value in
                   _environment(process, {b"XDG_CONFIG_DIRS", b"XDG_CONFIG_HOME"}).items()}
            system_config = os.fsencode(config_directory)
            search = env.get(b"XDG_CONFIG_DIRS", b"").split(b":")
            config_home = env.get(b"XDG_CONFIG_HOME")
            # KConfig reads the last directory first. Qt keeps the first
            # occurrence of each cleaned path, so an earlier alias defeats
            # the final entry. Compare XDG_CONFIG_DIRS lexically because
            # /proc/self can mean different things to the broker and KWin.
            # Separately keep the writable config home off the policy directory.
            if (search[-1] != system_config
                    or any(_config_path(item) == system_config for item in search[:-1])
                    or (config_home and (_config_path(config_home) == system_config
                                         or Path(os.fsdecode(config_home)).resolve() == config_directory))):
                raise RuntimeError("Plasma compositor does not read the locker policy location")
        yield
        if _exited(pidfd):
            raise ProcessLookupError("Plasma compositor exited during locker configuration")
        if not _executable_matches(process, _KWIN):
            raise RuntimeError("Plasma compositor changed during locker configuration")


@lru_cache(maxsize=1)
def _libc():
    library = ctypes.CDLL(None, use_errno=True)
    library.pidfd_getfd.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint)
    library.getsockopt.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint))
    return library


def _duplicate_fd(stack, pidfd, target):
    descriptor = _libc().pidfd_getfd(pidfd, target, 0)
    if descriptor < 0:
        raise OSError(ctypes.get_errno(), "could not inspect Plasma session descriptor")
    stack.callback(os.close, descriptor)
    return descriptor


def _locker_channel(stack, process, pidfd):
    # KWin opens this private Wayland connection for the lock screen when it
    # locks and closes it at unlock. Every Plasma 6 release passes it this way.
    value = _environment(process, {b"WAYLAND_SOCKET"}).get(b"WAYLAND_SOCKET", b"")
    if len(value) > 10 or not value.isdigit() or int(value) > 2**31 - 1:
        raise ValueError("invalid Plasma locker descriptor")
    return _duplicate_fd(stack, pidfd, int(value))


def _socket_option(descriptor, option, words=1):
    # Do not wrap the duplicate in a Python socket. Its default timeout could
    # change O_NONBLOCK on the original greeter's file description as well.
    value = (ctypes.c_uint * words)()
    length = ctypes.c_uint(ctypes.sizeof(value))
    if _libc().getsockopt(descriptor, socket.SOL_SOCKET, option, value, ctypes.byref(length)) < 0:
        raise OSError(ctypes.get_errno(), "could not inspect Plasma locker socket")
    if length.value != ctypes.sizeof(value):
        raise ValueError("invalid Plasma locker socket option")
    return tuple(value)


def native_lock_active(uid, deadline, compositor_matches_session, *, locker_pid=None):
    """Confirm a current direct greeter child and its private channel to the seat compositor.

    A locker_pid names the PAM peer: the greeter itself, or on Plasma 6.8 and
    later its PAM worker, which the kernel kills when the greeter exits.
    """
    if not hasattr(os, "pidfd_open"):
        return False
    for pid in (locker_pid,) if locker_pid is not None else _locker_ids(uid, deadline):
        if time.monotonic() >= deadline:
            return False
        try:
            with ExitStack() as processes:
                greeter_pidfd = _pin(processes, pid)
                greeter = _PROC / str(pid)
                worker_pidfd = None
                if locker_pid is not None and any(_executable_matches(greeter, path) for path in _WORKERS):
                    if not _belongs_to(greeter, uid):
                        continue
                    worker, worker_pidfd, parent = greeter, greeter_pidfd, _parent_pid(greeter)
                    greeter_pidfd, greeter = _pin(processes, parent), _PROC / str(parent)
                    # A live worker still parented here proves the pinned PID is its greeter.
                    if _exited(worker_pidfd) or _parent_pid(worker) != parent:
                        continue
                if (not any(_executable_matches(greeter, path) for path in _GREETERS)
                        or not _belongs_to(greeter, uid)):
                    continue
                channel = _locker_channel(processes, greeter, greeter_pidfd)
                if (_socket_option(channel, socket.SO_DOMAIN) != (socket.AF_UNIX,)
                        or _socket_option(channel, socket.SO_TYPE) != (socket.SOCK_STREAM,)):
                    continue
                peer_pid, peer_uid, _ = _socket_option(channel, socket.SO_PEERCRED, 3)
                if peer_pid <= 1 or peer_uid != uid:
                    continue
                compositor_pidfd = _pin(processes, peer_pid)
                compositor = _PROC / str(peer_pid)
                if not _executable_matches(compositor, _KWIN) or not _belongs_to(compositor, uid):
                    continue
                if _parent_pid(greeter) != peer_pid:
                    continue
                # KWin opens this connection before it starts the greeter in
                # the locked state, and closes it when unlocking. A greeter can
                # briefly outlive unlock, so its PID alone is insufficient.
                # This check never reads or writes the channel.
                poller = select.poll()
                poller.register(channel, select.POLLRDHUP)
                poller.register(greeter_pidfd, select.POLLIN)
                poller.register(compositor_pidfd, select.POLLIN)
                if worker_pidfd is not None:
                    poller.register(worker_pidfd, select.POLLIN)
                if not poller.poll(0) and compositor_matches_session(peer_pid) and not poller.poll(0):
                    return time.monotonic() < deadline
        except (AttributeError, OSError, ValueError, IndexError):
            continue
    return False


def _card_descriptors(pid, deadline):
    with os.scandir(_PROC / str(pid) / "fd") as entries:
        for entry in entries:
            if time.monotonic() >= deadline:
                return
            try:
                if _DRM_CARD.fullmatch(os.readlink(entry.path)):
                    yield int(entry.name)
            except FileNotFoundError:
                continue


@lru_cache(maxsize=1)
def _udev():
    library = ctypes.CDLL("libudev.so.1")
    for name, result, arguments in (
        ("udev_new", ctypes.c_void_p, ()),
        ("udev_unref", ctypes.c_void_p, (ctypes.c_void_p,)),
        ("udev_device_new_from_devnum", ctypes.c_void_p, (ctypes.c_void_p, ctypes.c_char, ctypes.c_uint64)),
        ("udev_device_unref", ctypes.c_void_p, (ctypes.c_void_p,)),
        ("udev_device_get_property_value", ctypes.c_char_p, (ctypes.c_void_p, ctypes.c_char_p)),
    ):
        function = getattr(library, name)
        function.restype = result
        function.argtypes = arguments
    return library


def _device_seat(device_number):
    library = _udev()
    udev = library.udev_new()
    if not udev:
        return None
    with ExitStack() as resources:
        resources.callback(library.udev_unref, udev)
        device = library.udev_device_new_from_devnum(udev, b"c", device_number)
        if not device:
            return None
        resources.callback(library.udev_device_unref, device)
        return library.udev_device_get_property_value(device, b"ID_SEAT") or b"seat0"


def owns_seat_device(compositor_pid, logind_pid, seat, deadline):
    """Match the open file description logind passed to KWin via TakeDevice."""
    try:
        with ExitStack() as stack:
            logind = _pin(stack, logind_pid)
            compositor = _pin(stack, compositor_pid)
            poller = select.poll()
            poller.register(logind, select.POLLIN)
            poller.register(compositor, select.POLLIN)
            cards = []
            for number in _card_descriptors(logind_pid, deadline):
                card = _duplicate_fd(stack, logind, number)
                device = os.fstat(card)
                if (stat.S_ISCHR(device.st_mode) and _DRM_CARD.fullmatch(os.readlink(f"/proc/self/fd/{card}"))
                        and _device_seat(device.st_rdev) == seat.encode()):
                    cards.append(card)
            if not cards:
                return False
            # Driver fdinfo (including drm-client-id) is optional. Compare the
            # kernel objects directly: another open of the same card must fail.
            for number in _card_descriptors(compositor_pid, deadline):
                with ExitStack() as candidate:
                    fd = _duplicate_fd(candidate, compositor, number)
                    if any(fcntl.fcntl(fd, fcntl.F_DUPFD_QUERY, card) == 1 for card in cards):
                        return not poller.poll(0) and time.monotonic() < deadline
    except (AttributeError, OSError):
        pass
    return False
