"""Configure and retire the shared Plasma desktop protection."""

from configparser import ConfigParser, Error as ConfigError
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess

from distro_pam import LOCKER_SERVICES, PAM, VENDOR_PAM, run
from lifecycle_migration import GROUP, STATE_DIRECTORY, erase, read, write


NATIVE_PAM = Path('/etc/oh-no-parent-control')
SHARE = Path('/usr/share/oh-no-parent-control')
LIBEXEC = Path('/usr/libexec')
PLASMA_SESSION = Path('/usr/share/wayland-sessions/plasma.desktop')
PLASMA_COMMAND = Path('/usr/bin/startplasma-wayland')
LOCKER_SOCKET = 'oh-no-parent-control-plasma-locker.socket'
LOCKER_ENDPOINT = Path('/run/oh-no-parent-control-plasma-locker.sock')
LOCKER_WORKERS = 'oh-no-parent-control-plasma-locker@*.service'
SYSTEMD = Path('/run/systemd/system')
RUNTIME = Path('/run/oh-no-parent-control-plasma')
PLASMA_ENV = Path('/etc/xdg/plasma-workspace/env')
EARLY_ENV = '00-oh-no-parent-control.sh'
FINAL_ENV = 'zz-oh-no-parent-control.sh'
TMPFILES = '/usr/lib/tmpfiles.d/oh-no-parent-control-plasma.conf'


def receipt_for(path):
    return STATE_DIRECTORY / ('installed-plasma-' + path.name)


def owned(path, contents=None, *, mode=0o644, check=False, original=None):
    """Journal both possible hashes before replacement and erase the receipt last."""
    receipt = receipt_for(path)
    saved = read(receipt, private=True, optional=True)
    hashes = saved[1].splitlines() if saved else []
    if saved and (not 1 <= len(hashes) <= 2 or any(not re.fullmatch(rb'[0-9a-f]{64}', value) for value in hashes)):
        raise ValueError(f'invalid Plasma integration ownership: {path.name}')
    installed = read(path, optional=True)
    old_hash = hashlib.sha256(installed[1]).hexdigest().encode() if installed else None
    if installed and ((old_hash not in hashes and installed[1] != original) or
                      stat.S_IMODE(installed[0].st_mode) != mode or
                      (path.parent in (PAM, NATIVE_PAM) and (installed[0].st_gid != GROUP or installed[2]))):
        raise ValueError(f'preserving unowned or modified Plasma integration: {path.name}')
    if contents is None:
        if not check and saved:
            if original is None:
                erase(path)
            elif not installed or installed[1] != original:
                write(path, original, mode)
            erase(receipt)
        return bool(saved)
    new_hash = hashlib.sha256(contents).hexdigest().encode()
    if check:
        if old_hash != new_hash:
            raise ValueError(f'Plasma integration not installed: {path.name}')
        return
    if old_hash != new_hash:
        pending = [old_hash, new_hash] if old_hash else [new_hash]
        write(receipt, b'\n'.join(pending) + b'\n')
        write(path, contents, mode)
    if hashes != [new_hash]:
        write(receipt, new_hash + b'\n')


def final_env(manager):
    return PLASMA_ENV / f'zz-oh-no-parent-control-{manager}.sh'


def usable_session():
    entry = read(PLASMA_SESSION, optional=True)
    if not entry or not PLASMA_COMMAND.is_file() or not os.access(PLASMA_COMMAND, os.X_OK):
        return False
    desktop = ConfigParser(interpolation=None)
    desktop.optionxform = str
    try:
        desktop.read_string(entry[1].decode())
        command = desktop.get('Desktop Entry', 'Exec', fallback='')
    except (ConfigError, ValueError):
        return False
    return bool(command) and desktop.get('Desktop Entry', 'Hidden', fallback='false') != 'true'


def locker_original(path, backup, source):
    """Accept a native file verified by the adapter, or its preserved copy."""
    recorded = owned(backup, check=True)
    if source is None:
        # A retired conffile must never shadow new vendor rules on removal.
        return None
    matches, update = source
    for candidate in (path, backup) if recorded else (path,):
        current = read(candidate, optional=True)
        if current and matches(current[1]):
            return current[1]
    if update is not None and os.path.lexists(receipt_for(path)):
        candidate = read(update, optional=True)
        if (candidate and matches(candidate[1]) and stat.S_IMODE(candidate[0].st_mode) == 0o644 and
                candidate[0].st_gid == GROUP and not candidate[2]):
            return candidate[1]
    raise ValueError(f'preserving modified or missing Plasma PAM conffile: {path.name}')


def vendor_rules(service):
    """The rules PAM reads for this service when /etc/pam.d has no copy."""
    for path in (VENDOR_PAM / service, PAM / 'other', VENDOR_PAM / 'other'):
        if read(path, optional=True):
            return path
    raise ValueError(f'native PAM rules are unavailable: {service}')


def locker_files(native_sources, *, refresh=False):
    # Wrap every factor so a limited unlock can complete its native conversation.
    services = LOCKER_SERVICES
    if refresh:
        services = [name for name in services if os.path.lexists(receipt_for(PAM / name))]
        if not services:
            return
    template = read(SHARE / 'pam/oh-no-parent-control-plasma-locker')[1]
    sources = native_sources()
    for service in services:
        path = PAM / service
        backup = NATIVE_PAM / ('pam-' + service)
        original = locker_original(path, backup, sources.get(path))
        if original is not None:
            # Publish the readable substack before atomically replacing the service.
            yield backup, original, None
        native = backup if original is not None else vendor_rules(service)
        yield path, template.replace(b'@NATIVE_SERVICE@', os.fsencode(native)), original
        if original is None and os.path.lexists(receipt_for(backup)):
            # Switch the wrapper first, then retire the superseded copy.
            yield backup, None, None


def prepare_lockers(native_sources, *, refresh=False):
    files = list(locker_files(native_sources, refresh=refresh))
    for path, _, original in files:
        owned(path, check=True, original=original)
    return files


def verify_socket(start_deferred):
    run(['/usr/bin/systemctl', 'is-enabled', '--quiet', LOCKER_SOCKET])
    if not SYSTEMD.is_dir():
        return
    try:
        run(['/usr/bin/systemctl', 'is-active', '--quiet', LOCKER_SOCKET])
    except subprocess.CalledProcessError:
        if start_deferred(LOCKER_SOCKET):
            return
        raise
    info = LOCKER_ENDPOINT.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o666:
        raise ValueError('Plasma locker socket endpoint is unavailable')


def verify_lockers(files, start_deferred):
    for path, contents, original in files:
        owned(path, contents, check=True, original=original)
    for name in ('oh-no-parent-control-plasma-locker-auth', 'oh-no-parent-control-plasma-locker-check'):
        if not read(LIBEXEC / name)[0].st_mode & 0o111:
            raise ValueError('Plasma locker executable is unavailable')
    verify_socket(start_deferred)


def reload_bus():
    if SYSTEMD.is_dir():
        run(['/usr/bin/busctl', '--system', 'call', 'org.freedesktop.DBus',
             '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'ReloadConfig'])


def verify(manager, native_sources, start_deferred):
    marker = final_env(manager)
    if not usable_session():
        if os.path.lexists(marker):
            raise ValueError('Plasma integration is installed without a usable Plasma session')
        return
    verify_lockers(locker_files(native_sources), start_deferred)
    owned(PLASMA_ENV / EARLY_ENV, read(SHARE / 'plasma-env' / EARLY_ENV)[1], check=True)
    owned(marker, read(SHARE / 'plasma-env' / FINAL_ENV)[1], check=True)


@contextmanager
def activation(manager, native_sources, start_socket, start_deferred):
    """Prepare common hooks around the adapter's native manager setup."""
    marker = final_env(manager)
    owned(marker, check=True)
    if not usable_session():
        files = verify_removal(manager, native_sources)
        if files:
            remove(manager, files)
        run(['/usr/bin/systemd-tmpfiles', '--create', TMPFILES])
        yield
        reload_bus()
        return

    early = PLASMA_ENV / EARLY_ENV
    legacy = PLASMA_ENV / FINAL_ENV
    owned(early, check=True)
    if os.path.lexists(receipt_for(legacy)):
        owned(legacy, check=True)
    lockers = prepare_lockers(native_sources)
    early_contents = read(SHARE / 'plasma-env' / EARLY_ENV)[1]
    final_contents = read(SHARE / 'plasma-env' / FINAL_ENV)[1]

    # A failed reconfiguration must leave admission closed until a retry
    # has verified the protections again. Do this after ownership preflight.
    owned(marker)
    if os.path.lexists(receipt_for(legacy)):
        owned(legacy)
    run(['/usr/bin/systemd-tmpfiles', '--create', TMPFILES])
    PLASMA_ENV.mkdir(mode=0o755, parents=True, exist_ok=True)
    owned(early, early_contents)
    for path, contents, original in lockers:
        owned(path, contents, original=original)
    run(['/usr/bin/systemctl', 'enable', LOCKER_SOCKET])
    if SYSTEMD.is_dir():
        start_socket(LOCKER_SOCKET)
    yield
    verify_lockers(lockers, start_deferred)
    owned(early, early_contents, check=True)
    reload_bus()
    owned(marker, final_contents)
    owned(marker, final_contents, check=True)


def refresh_lockers(native_sources):
    """Refresh existing wrappers through a native update without enrolling a desktop."""
    for path, contents, original in prepare_lockers(native_sources, refresh=True):
        owned(path, contents, original=original)


def removal_files(manager, native_sources):
    """Restore each native service before retiring its readable copy."""
    for path in (final_env(manager), PLASMA_ENV / EARLY_ENV, PLASMA_ENV / FINAL_ENV):
        if os.path.lexists(receipt_for(path)):
            yield path, None
    sources = None
    for service in LOCKER_SERVICES:
        path = PAM / service
        backup = NATIVE_PAM / ('pam-' + service)
        wrapper = os.path.lexists(receipt_for(path))
        copy = os.path.lexists(receipt_for(backup))
        if not wrapper and not copy:
            continue
        if sources is None:
            sources = native_sources()
        source = sources.get(path)
        if wrapper:
            yield path, locker_original(path, backup, source)
        else:
            # Removal may already have restored the conffile or erased a
            # retired wrapper. Never drop the only copy behind a live hook.
            current = read(path, optional=True)
            if (not current and source is not None) or (current and os.fsencode(backup) in current[1]):
                raise ValueError(f'missing Plasma integration ownership: {service}')
        if copy:
            yield backup, None


def verify_removal(manager, native_sources):
    files = list(removal_files(manager, native_sources))
    for path, original in files:
        owned(path, check=True, original=original)
    return files


def remove_runtime():
    if not RUNTIME.exists() or not SYSTEMD.is_dir():
        return
    import sys
    sys.path.extend(('/usr/lib/oh-no-parent-control', '/usr/lib/oh-no-parent-control/broker'))
    from gi.repository import Gio, GLib
    from oh_no_parent_control.plasma_policy import PlasmaPolicy

    try:
        PlasmaPolicy(Gio.bus_get_sync(Gio.BusType.SYSTEM, None)).remove()
    except (RuntimeError, GLib.Error) as error:
        raise ValueError('Plasma system-bus policy could not be removed') from error


def remove(manager, files):
    owned_marker = final_env(manager)
    if any(path == owned_marker for path, _ in files):
        erase(owned_marker)  # Retain ownership until the rest of cleanup succeeds.
    if any(path.parent == PAM for path, _ in files):
        if SYSTEMD.is_dir():
            run(['/usr/bin/systemctl', 'stop', LOCKER_SOCKET, LOCKER_WORKERS])
        run(['/usr/bin/systemctl', 'disable', LOCKER_SOCKET])
    remove_runtime()
    for path, original in files:
        owned(path, original=original)
