#!/usr/bin/python3 -I
"""Own a custom authselect profile without overwriting administrator PAM edits."""
from __future__ import annotations

import argparse
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

if __name__ == '__main__':
    sys.path.insert(0, '/usr/lib/oh-no-parent-control/lifecycle')
from distro_pam import (CHECK_MODULE, FILES, LOCKER_SERVICES, PLASMA_LOGIN_SERVICES, PLASMA_RECEIPT_PREFIX,
                        SESSION_CHECK, TIME_CHECK, check_autologin_tail, logical_lines, reaches, session_registration,
                        time_policy, verify, verify_desktop_references, verify_searchable_pam_directory,
                        verify_session)

PROFILE = 'custom/oh-no-parent-control'
PROFILE_DIR = Path('/etc/authselect/custom/oh-no-parent-control')
STATE = Path('/var/lib/oh-no-parent-control/fedora-authselect.json')
STACK = Path('/usr/share/oh-no-parent-control/pam/managed-stack')
PAM_DIR = Path('/etc/pam.d')
VENDOR_PAM = Path('/usr/lib/pam.d')
MANAGER = 'plasmalogin'
ADAPTERS = (MANAGER, 'plasmalogin-greeter')
PAM_FILES = FILES['fedora']
BEGIN = '# BEGIN Oh No! Parent Control managed PAM\n'
END = '# END Oh No! Parent Control managed PAM\n'
RPM_DIGESTS = {8: ('sha256', 64), 9: ('sha384', 96), 10: ('sha512', 128)}


def run(*arguments, capture=False):
    return subprocess.run(['authselect', *arguments], check=True, text=True,
                          stdout=subprocess.PIPE if capture else None)


def selection():
    values = run('current', '--raw', capture=True).stdout.split()
    if not values or any(not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_/-]*', v) or '..' in v
                         for v in values):
        raise ValueError('invalid authselect selection')
    return values


def secure(path: Path, *, directory=False):
    # Root-owned ancestors, including custom-profile and private state roots.
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('unsafe authselect path ancestor')
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError('unsafe authselect ownership or substituted path')


def digests():
    secure(PROFILE_DIR, directory=True)
    result = {}
    for path in sorted(PROFILE_DIR.rglob('*')):
        if path.is_dir() and not path.is_symlink():
            secure(path, directory=True)
            continue
        secure(path)
        result[path.relative_to(PROFILE_DIR).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def save(record):
    # The shared preinst has already created and checked the private state root.
    secure(STATE.parent, directory=True)
    if STATE.exists() or STATE.is_symlink():
        secure(STATE)
    temporary = STATE.with_suffix('.pending')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(record, stream)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, STATE)
    finally:
        temporary.unlink(missing_ok=True)


def verify_pam(*, installed):
    try:
        verify('fedora', installed=installed, directory=PAM_DIR, vendor_directory=VENDOR_PAM)
    except ValueError as error:
        raise ValueError(f'PAM integration does not match the requested state: {error}') from error


def digest_matches(algorithm, digest, contents):
    return hashlib.new(algorithm, contents).hexdigest() == digest


def rpm_database():
    import rpm

    transaction = rpm.TransactionSet()
    if transaction.openDB() != 0:
        raise ValueError('could not open the installed RPM database')
    return transaction


def rpm_sources(paths, *, transaction=None):
    """Read current digests for exact installed paths, without an RPM subprocess."""
    import rpm

    if transaction is None:
        transaction = rpm_database()
    sources = {}
    for path, owner in paths.items():
        digests = set()
        for header in transaction.dbMatch(rpm.RPMDBI_INSTFILENAMES, str(path)):
            filenames = header['filenames']
            if not filenames or filenames.count(str(path)) != 1 or header['name'] != owner:
                raise ValueError(f'unexpected RPM ownership for {path}')
            algorithm, length = RPM_DIGESTS.get(header['filedigestalgo'], (None, 0))
            checksums = header['filedigests']
            if algorithm is None or not checksums or len(checksums) != len(filenames):
                raise ValueError(f'unsupported RPM digest metadata for {path}')
            digest = checksums[filenames.index(str(path))]
            if not isinstance(digest, str) or not re.fullmatch(rf'[0-9a-f]{{{length}}}', digest):
                raise ValueError(f'invalid RPM digest for {path}')
            digests.add((algorithm, digest))
        if len(digests) > 1:
            raise ValueError(f'conflicting installed RPM digests for {path}')
        if digests:
            sources[path] = partial(digest_matches, *digests.pop())
    return sources


def locker_sources(*, transaction=None):
    paths = {PAM_DIR / name: 'plasma-workspace' for name in LOCKER_SERVICES}
    return {path: (matches, path.with_suffix('.rpmnew'))
            for path, matches in rpm_sources(paths, transaction=transaction).items()}


def verified_vendor(path, matches):
    import plasma

    value = plasma.read(path, optional=True)
    if not value and matches is None:
        return False
    if value is None or matches is None or not plasma.standard_pam_file(value) or not matches(value[1]):
        raise ValueError(f'preserving modified or missing Fedora PAM rules: {path}')
    return True


def locker_vendor_rules(service, *, transaction=None):
    """Check the effective vendor service or PAM's native other fallback."""
    paths = {VENDOR_PAM / service: 'plasma-workspace', PAM_DIR / 'other': 'pam', VENDOR_PAM / 'other': 'pam'}
    sources = rpm_sources(paths, transaction=transaction)
    for path in paths:
        if verified_vendor(path, sources.get(path)):
            return path
    raise ValueError(f'native PAM rules are unavailable: {service}')


def manager_installed(*, transaction=None):
    import plasma

    paths = {VENDOR_PAM / service: 'plasma-login-manager' for service in PLASMA_LOGIN_SERVICES}
    sources = rpm_sources(paths, transaction=transaction)
    present = [verified_vendor(path, sources.get(path)) for path in paths]
    if not any(present):
        return False
    if not all(present):
        raise ValueError('incomplete native Plasma Login Manager PAM services')
    plasma.verify_pam_search_path(VENDOR_PAM)
    return True


def retire_saved_wrappers(paths):
    import plasma

    for path in paths:
        if path.parent != PAM_DIR or path.name not in LOCKER_SERVICES:
            continue
        hashes = plasma.owned_hashes(path)
        if not hashes:
            continue
        saved = path.with_suffix('.rpmsave')
        try:
            info = saved.lstat()
        except FileNotFoundError:
            continue
        # An unrelated, modified or substituted RPM save remains available.
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != plasma.lifecycle.OWNER or
                info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o644):
            continue
        value = plasma.read(saved, optional=True)
        if value and plasma.standard_pam_file(value) and hashlib.sha256(value[1]).hexdigest().encode() in hashes:
            plasma.erase(saved)


# Only the normal Plasma service needs the native result before the managed
# block. All other services keep the original Unix rule in its original place.
UNIX = 'account required pam_unix.so'
BEFORE = ('account [success=1 auth_err=ignore default=die] pam_succeed_if.so quiet service != plasmalogin\n'
          'account [success=ok default=die] pam_unix.so\n')
AFTER = 'account [success=1 auth_err=ignore default=die] pam_succeed_if.so quiet service = plasmalogin\n'


def entries(path, kind):
    return rules(path.read_text(), kind)


def rules(text, kind):
    return [row for row in logical_lines(text) if row.partition(' ')[0] in (kind, '-' + kind, '@include')]


def locker_auth(name, previous):
    """Contain native early successes for lockers even during wrapper replacement."""
    auth = entries(PAM_DIR / name, 'auth')
    prefix = rules(previous, 'auth')
    native = auth[len(prefix):]
    if (auth[:len(prefix)] != prefix or not native or
            any(re.match(r'@include |-?auth include ', row) for row in native)):
        raise ValueError(f'unsupported locker authentication policy in {name}')
    # Keep the effective native rules intact. All other services still use
    # the original template. For a locker, the second common check revalidates
    # the exemption after the prompt and jumps over that same native sequence.
    copy = PROFILE_DIR / ('locker-' + name)
    guard = ('auth [success=2 auth_err=ignore default=die] pam_succeed_if.so quiet '
             f'service notin {":".join(LOCKER_SERVICES)}\n'
             f'auth substack {copy}\n'
             f'auth [ignore={len(native)} default=die] {CHECK_MODULE}\n')
    return copy, native, guard


def locker_copy_rules(copy):
    secure(copy)
    if (stat.S_IMODE(copy.lstat().st_mode) != 0o644 or
            'system.posix_acl_access' in os.listxattr(copy, follow_symlinks=False)):
        raise ValueError(f'locker authentication copy is not readable to users: {copy.name}')
    return entries(copy, 'auth')


def verify_locker_directories(*, preparing=False):
    # PAM opens the absolute substack path as the unprivileged locker user.
    directories = (PROFILE_DIR, *PROFILE_DIR.parents[:3])
    if preparing:
        directories = tuple(path for path in directories if os.path.lexists(path))
    for index, directory in enumerate(directories):
        # The deepest existing directory would supply any inherited ACLs.
        secure(directory, directory=True)
        verify_searchable_pam_directory(directory, publishing=preparing and index == 0)


def check_password_auth(*, prepared):
    # Inspect the effective selection, including enabled authselect features.
    # Never substitute local's Unix rule for different native account policy.
    account = entries(PAM_DIR / 'password-auth', 'account')
    managed = [f'account required {CHECK_MODULE} kiosk', *time_policy('fedora')['account']]
    guarded = [*logical_lines(BEFORE), *managed, *logical_lines(AFTER), UNIX]
    if account != guarded and (prepared or account not in ([UNIX], [*managed, UNIX])):
        raise ValueError('unsupported plasmalogin password-auth account policy; preserving it')
    automatic = entries(PAM_DIR / 'system-auth', 'account')
    if automatic[:len(managed)] == managed:
        automatic = automatic[len(managed):]
    elif prepared:
        raise ValueError('missing plasmalogin-autologin system-auth account checks')
    check_autologin_tail(automatic, 'plasmalogin-autologin')


def plasma_adapters(*, native_profile=False, owned_services=()):
    """Render only. The desktop installer owns publication and removal."""
    normal = VENDOR_PAM / 'plasmalogin'
    automatic = VENDOR_PAM / 'plasmalogin-autologin'
    greeter = VENDOR_PAM / 'plasmalogin-greeter'
    for path in (normal, automatic, greeter):
        secure(path)
        if path.name not in owned_services and os.path.lexists(PAM_DIR / path.name):
            raise ValueError(f'preserving local PAM service: {path.name}')
    if entries(normal, 'account') != ['account required pam_nologin.so', 'account include password-auth']:
        raise ValueError('unsupported plasmalogin account policy')
    auth = entries(normal, 'auth')
    if ('auth sufficient pam_selinux_permit.so' not in auth or
            'auth substack password-auth' not in auth or
            'password include password-auth' not in entries(normal, 'password')):
        raise ValueError('unsupported plasmalogin authentication or password policy')
    if 'auth required pam_permit.so' not in entries(automatic, 'auth'):
        raise ValueError('unsupported plasmalogin-autologin authentication')
    account = entries(automatic, 'account')
    boundary = reaches(account, 'account include system-auth')
    check_autologin_tail(account[boundary + 1:], automatic.name)
    for service, name in ((normal, 'password-auth'), (automatic, 'system-auth')):
        outer = entries(service, 'session')
        index = reaches(outer, 'session include ' + name)
        inner = entries(PAM_DIR / name, 'session')
        if native_profile:
            # Preview the single prepended rule before changing the selection.
            inner.insert(0, SESSION_CHECK)
        verify_session(outer[:index] + inner + outer[index + 1:], registration=True)
    # The greeter has its own stack, without either common include.
    if any(row.split()[-1] in ('system-auth', 'password-auth') for row in logical_lines(greeter.read_text())):
        raise ValueError('unsupported plasmalogin-greeter common stack')
    session = entries(greeter, 'session')
    session_registration(session)
    observe = f'session optional pam_exec.so quiet quiet_log type=open_session {TIME_CHECK} --observe-greeter'
    reaches([*session, observe], observe)
    return {
        normal.name: (f'auth include {normal}\n'
                      f'account requisite {CHECK_MODULE} reset\n'
                      'account requisite pam_nologin.so\n'
                      'account include password-auth\n'
                      f'password substack {normal}\n'
                      'password [success=2 default=ignore] pam_succeed_if.so quiet user = oh-no-parent-control\n'
                      'password [success=1 default=ignore] pam_succeed_if.so quiet user ingroup wheel\n'
                      f'password requisite {CHECK_MODULE} renew\n'
                      f'session include {normal}\n'),
        greeter.name: (f'auth include {greeter}\naccount include {greeter}\n'
                       f'password include {greeter}\nsession include {greeter}\n'
                       f'{observe}\n'),
    }


def owned_manager_adapters():
    recorded = [name for name in ADAPTERS
                if os.path.lexists(STATE.with_name(PLASMA_RECEIPT_PREFIX + name))]
    if recorded:
        import plasma

        for name in recorded:
            if not plasma.owned(PAM_DIR / name, check=True):
                raise ValueError(f'missing ownership for {name}')
    return recorded


def read_record():
    if STATE.exists() or STATE.is_symlink():
        secure(STATE)
        record = json.loads(STATE.read_text())
        original = record.get('original') if isinstance(record, dict) else None
        if (not isinstance(record, dict) or record.get('version') != 1
                or not isinstance(original, list) or not original
                or any(not isinstance(v, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_/-]*', v)
                       or '..' in v for v in original)
                or original[0] == PROFILE or not isinstance(record.get('files'), dict)
                or any(not isinstance(k, str) or Path(k).is_absolute() or '..' in Path(k).parts
                       or not isinstance(v, str) or not re.fullmatch(r'[a-f0-9]{64}', v)
                       for k, v in record['files'].items())
                or record.get('phase') not in ('creating', 'prepared', 'installed', 'restored')):
            raise ValueError('invalid original authselect selection')
        return record
    return None


def verify_prepared_profile():
    run('check')
    record = read_record()
    if (record is None or record['phase'] != 'installed' or record['original'][0] != 'local' or
            selection() != [PROFILE, *record['original'][1:]] or digests() != record['files']):
        raise ValueError('Plasma Login Manager requires the unchanged prepared authselect profile')
    verify_pam(installed=True)
    check_password_auth(prepared=True)
    verify_locker_directories()
    stack = rules(STACK.read_text(), 'auth')
    for name in PAM_FILES:
        managed, _, _ = (PROFILE_DIR / name).read_text().partition(END)
        copy, native, guard = locker_auth(name, managed)
        if rules(managed, 'auth') != stack + logical_lines(guard) or locker_copy_rules(copy) != native:
            raise ValueError(f'locker authentication policy changed in {name}')


def verify_desktop_removal(*, transaction=None):
    """Check planned restoration and remaining native services before any writes."""
    import plasma

    if transaction is None:
        transaction = rpm_database()
    files = plasma.verify_removal(MANAGER, partial(locker_sources, transaction=transaction),
                                  vendor_source=partial(locker_vendor_rules, transaction=transaction))
    adapters = [PAM_DIR / name for name in owned_manager_adapters()]
    if adapters:
        plasma.verify_pam_search_path(PAM_DIR, publishing=True)
        manager_installed(transaction=transaction)
    restored = dict(files)
    restored.update(dict.fromkeys(adapters))
    verify_desktop_references('fedora', directory=PAM_DIR, vendor_directory=VENDOR_PAM, restored=restored)
    return files, adapters


def remove_desktop(*, transaction=None):
    """Withdraw only owned desktop integration, leaving shared PAM enabled."""
    import plasma

    files, adapters = verify_desktop_removal(transaction=transaction)
    retire_saved_wrappers(path for path, _ in files)
    plasma.remove(MANAGER, files)
    for path in adapters:
        plasma.owned(path)
    verify_desktop_references('fedora', directory=PAM_DIR, vendor_directory=VENDOR_PAM)


def refresh():
    """Reconcile existing integration after RPM finishes changing native PAM."""
    import plasma

    marker = plasma.final_env(MANAGER)
    suspension = plasma.admission_suspension(MANAGER)
    native_backups = [plasma.NATIVE_PAM / ('pam-' + name) for name in LOCKER_SERVICES]
    integrations = (marker, plasma.PLASMA_ENV / plasma.EARLY_ENV, plasma.PLASMA_ENV / plasma.FINAL_ENV,
                    *native_backups,
                    *(PAM_DIR / name for name in (*ADAPTERS, *LOCKER_SERVICES)))
    if not os.path.lexists(marker) and not any(os.path.lexists(plasma.receipt_for(path)) for path in integrations):
        if os.path.lexists(suspension):
            plasma.verify_admission_suspension(suspension)
        return
    # Leave the live marker available to accounting, expiry and bus policy.
    # Once published, the separate suspension survives failures and reboot.
    if os.path.lexists(marker.parent):
        plasma.suspend_admission(suspension)
    with plasma.lifecycle.barriers():
        # A concurrent refresh may have completed while this one started.
        if os.path.lexists(marker.parent):
            plasma.suspend_admission(suspension)
        active_marker = plasma.owned(marker, check=True) and os.path.lexists(marker)
        transaction = rpm_database()
        native_manager = manager_installed(transaction=transaction)
        verify_prepared_profile()
        owned_adapters = owned_manager_adapters()
        if owned_adapters:
            plasma.verify_pam_search_path(PAM_DIR, publishing=True)
        adapters = plasma_adapters(owned_services=owned_adapters) if native_manager else {}
        for backup in native_backups:
            if os.path.lexists(plasma.receipt_for(backup)):
                plasma.owned(backup, check=True)
        lockers = plasma.prepare_lockers(partial(locker_sources, transaction=transaction), refresh=True,
                                        vendor_source=partial(locker_vendor_rules, transaction=transaction))
        if active_marker and native_manager and (
                set(owned_adapters) != set(ADAPTERS) or
                {path.name for path, _, _ in lockers if path.parent == PAM_DIR} != set(LOCKER_SERVICES)):
            raise ValueError('Plasma admission is missing owned PAM services')
        retire_saved_wrappers(path for path, _, _ in lockers)
        plasma.apply_lockers(lockers)
        for name in owned_adapters:
            path = PAM_DIR / name
            if name in adapters:
                contents = adapters[name].encode()
                plasma.owned(path, contents)
                plasma.owned(path, contents, check=True)
            else:
                plasma.owned(path)
        if active_marker and native_manager and plasma.usable_session():
            if plasma.owned(marker, check=True) and os.path.lexists(marker):
                plasma.resume_admission(suspension)


def configure(action, *, plasma=False):
    run('check')  # Never use --force or adopt locally edited generated stacks.
    current = selection()
    record = read_record()
    if action == 'remove' and record is None:
        verify_pam(installed=False)
        return
    native_auth = {}
    if action == 'install' and plasma:
        verify_locker_directories(preparing=True)
        original = current if record is None else record['original']
        if original[0] != 'local':
            raise ValueError('unsupported plasmalogin authselect profile; preserving it')
        check_password_auth(prepared=False)
        owned_adapters = owned_manager_adapters()
        plasma_adapters(native_profile=current[0] != PROFILE, owned_services=owned_adapters)
        if current[0] != PROFILE:
            native_auth = {name: locker_auth(name, '') for name in PAM_FILES}
    if record is None:
        if current[0] == PROFILE or PROFILE_DIR.exists() or PROFILE_DIR.is_symlink():
            raise ValueError('reserved authselect profile already exists; preserving it')
        if 'without-nullok' in current[1:]:
            raise ValueError('current PAM profile disallows the passwordless kiosk; preserving it')
        record = dict(version=1, original=current, files={}, phase='creating')
        save(record)
    if action == 'install':
        if current not in (record['original'], [PROFILE, *record['original'][1:]]):
            raise ValueError('authselect selection changed; preserving it')
        existing = PROFILE_DIR.exists() or PROFILE_DIR.is_symlink()
        if existing:
            if not record['files'] or digests() != record['files']:
                raise ValueError('package authselect profile changed; preserving it')
        else:
            run('create-profile', 'oh-no-parent-control', '-b', record['original'][0])
            if plasma:
                # Record the pristine, unselected profile before any locker
                # permission check can fail. A retry can reuse this exact copy.
                record['files'] = digests()
                record['phase'] = 'creating'
                save(record)
                verify_locker_directories(preparing=True)
        managed_profile = existing and record['phase'] != 'creating'
        replacement = {}
        expected_auth = {}
        stack = STACK.read_text()
        for name in PAM_FILES:
            path = PROFILE_DIR / name
            secure(path)
            contents = path.read_text()
            previous = ''
            if managed_profile:
                if not contents.startswith(BEGIN) or contents.count(END) != 1:
                    raise ValueError('invalid owned managed PAM block')
                previous, contents = contents.split(END, 1)
            else:
                if 'pam_malcontent.so' in contents or 'pam_oh_no_parent_control.so' in contents:
                    raise ValueError('base profile has conflicting parental-control PAM modules')
            managed = BEFORE + stack + AFTER if plasma and name == 'password-auth' else stack
            if plasma:
                copy, native, guard = native_auth.get(name) or locker_auth(name, previous)
                if os.path.lexists(copy):
                    if copy.name not in record['files'] or locker_copy_rules(copy) != native:
                        raise ValueError(f'preserving conflicting locker PAM file: {copy.name}')
                else:
                    replacement[copy] = '\n'.join(native) + '\n'
                managed += guard
                expected_auth[name] = rules(managed, 'auth') + native
            replacement[path] = BEGIN + managed + END + contents
        for path, contents in replacement.items():
            if path.name in PAM_FILES:
                path.write_text(contents)
            else:
                with path.open('x') as stream:
                    stream.write(contents)
                    os.fchmod(stream.fileno(), 0o644)
                locker_copy_rules(path)
        record['files'] = digests()
        record['phase'] = 'prepared'
        save(record)
        run('select', PROFILE, *record['original'][1:])
        run('check')
        verify_pam(installed=True)
        if plasma:
            if selection() != [PROFILE, *record['original'][1:]]:
                raise ValueError('plasmalogin authselect features changed')
            for name, expected in expected_auth.items():
                if entries(PAM_DIR / name, 'auth') != expected:
                    raise ValueError(f'locker authentication policy changed in {name}')
            check_password_auth(prepared=True)
            adapters = plasma_adapters(owned_services=owned_manager_adapters())
        record['phase'] = 'installed'
        save(record)
        if plasma:
            return adapters
    else:
        selected = current == [PROFILE, *record['original'][1:]]
        if not selected:
            if current != record['original'] or record['phase'] not in ('creating', 'restored'):
                raise ValueError('authselect selection changed; resolve it before removal')
            if record['phase'] == 'restored' or not os.path.lexists(PROFILE_DIR):
                verify_pam(installed=False)
                return
        if not record['files'] or digests() != record['files']:
            raise ValueError('package authselect profile changed; preserving it')
        verify_desktop_references('fedora', directory=PAM_DIR, vendor_directory=VENDOR_PAM)
        if selected:
            run('select', *record['original'])
            run('check')
        verify_pam(installed=False)
        # Only our verified files; never follow links or delete foreign additions.
        for name in record['files']:
            (PROFILE_DIR / name).unlink()
        for path in sorted(PROFILE_DIR.rglob('*'), reverse=True):
            path.rmdir()
        PROFILE_DIR.rmdir()
        record['phase'] = 'restored'
        save(record)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('install', 'remove', 'refresh', 'verify-desktop-removal', 'remove-desktop'))
    arguments = parser.parse_args()
    if os.geteuid() != 0:
        parser.exit(1, 'fedora-pam: must run as root\n')
    try:
        if arguments.action == 'refresh':
            refresh()
        elif arguments.action == 'verify-desktop-removal':
            verify_desktop_removal()
        elif arguments.action == 'remove-desktop':
            remove_desktop()
        else:
            configure(arguments.action)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'fedora-pam: {error}\n')
