#!/usr/bin/python3 -I
"""Own a custom authselect profile without overwriting administrator PAM edits."""
from __future__ import annotations

import argparse
from functools import partial
import grp
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

if __name__ == '__main__':
    sys.path.insert(0, '/usr/lib/oh-no-parent-control/lifecycle')
from distro_pam import (CHECK_MODULE, FILES, LOCKER_SERVICES, PLASMA_LOGIN_SERVICES, PLASMA_RECEIPT_PREFIX,
                        SELINUX_ENFORCE, SESSION_CHECK, TIME_CHECK, check_autologin_tail, logical_lines, reaches,
                        session_registration, time_policy, verify, verify_desktop_references,
                        verify_searchable_pam_directory, verify_session)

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
RUNTIME_TYPE = b'system_dbusd_var_run_t'
RUNTIME_MODES = {'limits.conf': (0o644,), 'system.kdeglobals': (0o600, 0o640)}
PROFILE_DIGEST = re.compile(r'[a-f0-9]{64}')


def run(*arguments, text=True):
    # DNF highlights any scriptlet output, so report authselect's status only on failure.
    result = subprocess.run(['authselect', *arguments], text=text, stdout=subprocess.PIPE,
                            env={**os.environ, 'LC_ALL': 'C'})
    if result.returncode and text:
        print(result.stdout, end='', file=sys.stderr)
    result.check_returncode()
    return result


def selection():
    values = run('current', '--raw').stdout.split()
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
    fd, temporary = tempfile.mkstemp(dir=STATE.parent, prefix='.onpc-authselect-')
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(record, stream)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, STATE)
        sync_directory(STATE.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def check_profile_file(path, expected, mode):
    secure(path)
    info = path.stat()
    if stat.S_IMODE(info.st_mode) != mode or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('package authselect profile changed; preserving it')
    return info


def write_profile_file(path, contents, mode, *, expected):
    # A leftover temporary file from a killed process stays outside the
    # profile inventory. Publish complete bytes and preserve native metadata.
    descriptor, temporary = tempfile.mkstemp(dir=PROFILE_DIR.parent, prefix='.onpc-authselect-')
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            fd = stream.fileno()
            if 'system.posix_acl_access' in os.listxattr(fd):
                os.removexattr(fd, 'system.posix_acl_access')
            if expected is not None:
                group = check_profile_file(path, expected, mode).st_gid
                if os.fstat(fd).st_gid != group:
                    os.fchown(fd, -1, group)
                for name in os.listxattr(path):
                    value = os.getxattr(path, name)
                    if name not in os.listxattr(fd) or os.getxattr(fd, name) != value:
                        os.setxattr(fd, name, value)
            os.fchmod(fd, mode)
            stream.write(contents)
            stream.flush()
            os.fsync(fd)
        if expected is None:
            os.link(temporary, path, follow_symlinks=False)
        else:
            check_profile_file(path, expected, mode)
            os.replace(temporary, path)
        sync_directory(PROFILE_DIR)
    finally:
        Path(temporary).unlink(missing_ok=True)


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
    # RPM 6.0 loads the signing keys on the first dbMatch, asking for the
    # transaction lock already held by our caller. Use the separate keyring
    # lock of newer RPMs for that read alone. Keep native verification flags.
    if os.environ.get('ONPC_RPM_SCRIPTLET') == '1' and not rpm.expandMacro('%{?_keyring_lockpath}'):
        rpm.addMacro('_rpmlock_path', '%{_dbpath}/.keyring.lock')
        try:
            transaction.getKeyring(autoload=True)
        finally:
            rpm.delMacro('_rpmlock_path')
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
    if ('auth substack password-auth' not in entries(normal, 'auth') or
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
                       or not isinstance(v, str) or not PROFILE_DIGEST.fullmatch(v)
                       for k, v in record['files'].items())
                or record.get('phase') not in ('creating', 'prepared', 'installed', 'restored')):
            raise ValueError('invalid original authselect selection')
        if 'pending' in record:
            validate_pending_profile(record)
        return record
    return None


def verify_profile_files(record):
    current = digests()
    if not record['files'] or current != record['files']:
        raise ValueError('package authselect profile changed; preserving it')


def effective_digests():
    return {name: hashlib.sha256((PAM_DIR / name).read_bytes()).hexdigest() for name in PAM_FILES}


def verify_selected_output(selected):
    run('check')
    for name in PAM_FILES:
        path = PAM_DIR / name
        output = run('test', selected[0], f'--{name}', *selected[1:], text=False).stdout
        header, _, expected = output.partition(b'\n')
        preamble, separator, active = path.read_bytes().partition(b'\n\n')
        comments = preamble.split(b'\n')
        # Both supported authselect releases write four comment lines before
        # the rendered rules. The test command prints a heading and two
        # trailing newlines around the same rendering.
        if (header != b'File ' + os.fsencode(path) + b':' or not expected.endswith(b'\n\n') or not separator
                or len(comments) != 4 or comments[0] != b'# Generated by authselect'
                or b'\r' in preamble or not all(line.startswith(b'# ') for line in comments)
                or active != expected.removesuffix(b'\n\n')):
            raise ValueError(f'authselect generated PAM changed in {name}; preserving it')


def published_profile_files(record):
    return record['files'] | {name: write[1] for name, write in record.get('pending', {}).get('files', {}).items()}


def validate_pending_profile(record):
    pending = record['pending']
    original = record['original']
    allowed = {*PAM_FILES, *('locker-' + name for name in PAM_FILES)}
    if (not isinstance(pending, dict) or pending.get('selection') not in (original, [PROFILE, *original[1:]])
            or pending.get('phase') not in ('creating', 'prepared', 'installed')
            or not isinstance(pending.get('effective'), dict) or pending['effective'].keys() != set(PAM_FILES)
            or any(not isinstance(value, str) or not PROFILE_DIGEST.fullmatch(value)
                   for value in pending['effective'].values())
            or not isinstance(pending.get('files'), dict) or not pending['files']
            or not pending['files'].keys() <= allowed):
        raise ValueError('invalid pending authselect profile')
    for name, write in pending['files'].items():
        if not isinstance(write, list) or len(write) != 3:
            raise ValueError('invalid pending authselect profile')
        before, after, mode = write
        original_digest = record['files'].get(name)
        if (not isinstance(after, str) or not PROFILE_DIGEST.fullmatch(after)
                or type(mode) is not int or not 0 <= mode <= 0o7777 or mode & 0o022
                or (before is None and (name in PAM_FILES or original_digest is not None or mode != 0o644))
                or (before is not None and (not isinstance(before, str) or
                    hashlib.sha256(before.encode()).hexdigest() != original_digest))):
            raise ValueError('invalid pending authselect profile')


def recover_profile(record, current):
    pending = record['pending']
    selected = [PROFILE, *record['original'][1:]]
    if current not in (pending['selection'], selected):
        raise ValueError('authselect selection changed; preserving it')
    owned = record['files']
    actual = digests()
    expected = published_profile_files(record)
    fully_published = actual == expected
    restore = []
    for name, (before, after, mode) in pending['files'].items():
        path = PROFILE_DIR / name
        digest = actual.pop(name, None)
        old_digest = owned.get(name)
        if digest not in (old_digest, after) or (digest is not None and stat.S_IMODE(path.stat().st_mode) != mode):
            raise ValueError('package authselect profile changed; preserving it')
        if digest != old_digest:
            restore.append((path, before, mode, digest))
    if actual != {name: digest for name, digest in owned.items() if name not in pending['files']}:
        raise ValueError('package authselect profile changed; preserving it')
    if current == pending['selection'] and effective_digests() == pending['effective']:
        # Authselect never switched. The same journal can recover another
        # interruption while restoring the original templates.
        for path, before, mode, digest in restore:
            if before is None:
                check_profile_file(path, digest, mode)
                path.unlink()
            else:
                write_profile_file(path, before.encode(), mode, expected=digest)
        sync_directory(PROFILE_DIR)
        verify_profile_files(record)
        record['phase'] = pending['phase']
    else:
        if current != selected or record['phase'] != 'prepared' or not fully_published:
            raise ValueError('authselect generated PAM changed; preserving it')
        # A same-name switch can leave the selection alone. Accept it only
        # when authselect confirms the entire owned profile's generated PAM.
        verify_selected_output(selected)
        record['files'] = expected
    del record['pending']
    save(record)


def publish_profile(record, selection, replacement):
    pending = {}
    for path, contents in replacement.items():
        expected = record['files'].get(path.name)
        current = path.read_bytes().decode() if expected is not None else None
        if current is not None and hashlib.sha256(current.encode()).hexdigest() != expected:
            raise ValueError('package authselect profile changed; preserving it')
        if current != contents:
            digest = hashlib.sha256(contents.encode()).hexdigest()
            mode = stat.S_IMODE(path.stat().st_mode) if current is not None else 0o644
            pending[path.name] = [current, digest, mode]
    if pending:
        record['pending'] = {'selection': selection, 'phase': record['phase'],
                             'effective': effective_digests(), 'files': pending}
        validate_pending_profile(record)
        save(record)
        for name, (_, _, mode) in pending.items():
            path = PROFILE_DIR / name
            write_profile_file(path, replacement[path].encode(), mode, expected=record['files'].get(name))
            if name not in PAM_FILES:
                locker_copy_rules(path)
    if digests() != published_profile_files(record):
        raise ValueError('package authselect profile changed; preserving it')
    record['phase'] = 'prepared'
    save(record)


def verify_prepared_profile():
    run('check')
    record = read_record()
    if (record is None or 'pending' in record or record['phase'] != 'installed' or record['original'][0] != 'local' or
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
    # An invalid authselect receipt also prevents abort-remove from restoring
    # Plasma admission. Refuse before changing the station shell or PAM hooks.
    read_record()
    return files, adapters


def remove_desktop(*, transaction=None):
    """Withdraw only owned desktop integration, leaving shared PAM enabled."""
    import plasma

    with plasma.lifecycle.barriers():
        withdraw_desktop(transaction=transaction)


def withdraw_desktop(*, transaction=None):
    import plasma

    files, adapters = verify_desktop_removal(transaction=transaction)
    if not has_desktop_state() and not any(os.path.lexists(plasma.RUNTIME / name) for name in RUNTIME_MODES):
        # A previous removal may already have retired the native policy.
        return
    inspect_runtime(relabel=True)
    retire_saved_wrappers(path for path, _ in files)
    plasma.remove(MANAGER, files)
    for path in adapters:
        plasma.owned(path)
    verify_desktop_references('fedora', directory=PAM_DIR, vendor_directory=VENDOR_PAM)


def inspect_runtime(*, required=False, relabel=False):
    """Check or repair only the runtime directory and the two owned files."""
    import plasma

    runtime = plasma.RUNTIME
    if not required and not os.path.lexists(runtime):
        return
    active = SELINUX_ENFORCE.exists()
    with plasma.lifecycle.directory(runtime) as descriptor:
        directory = os.fstat(descriptor)
        if (directory.st_gid != plasma.GROUP or stat.S_IMODE(directory.st_mode) != 0o755 or
                {'system.posix_acl_access', 'system.posix_acl_default'}.intersection(os.listxattr(descriptor))):
            raise ValueError('unsafe Plasma policy directory')
        files = {}
        for name, modes in RUNTIME_MODES.items():
            path = runtime / name
            value = plasma.read(path, optional=True)
            if value is not None:
                if not runtime_file_group(value[0].st_gid, plasma.GROUP) or stat.S_IMODE(value[0].st_mode) not in modes:
                    raise ValueError(f'unsafe Plasma runtime file: {path}')
                if name == 'limits.conf' and 'system.posix_acl_access' in value[2]:
                    raise ValueError(f'unsafe Plasma runtime file ACL: {path}')
                files[path] = value
        if files:
            policy = plasma.runtime_policy()
            limits = files.get(runtime / 'limits.conf')
            if limits is not None:
                try:
                    policy.policy_uids(limits[1])
                except RuntimeError as error:
                    raise ValueError(str(error)) from error
            locker = files.get(runtime / 'system.kdeglobals')
            if locker is not None and locker[1] != policy.LOCKER_CONFIG:
                raise ValueError('unrecognized Plasma locker policy file')
        if not active:
            return
        if relabel:
            plasma.run(['/usr/sbin/restorecon', *(str(path) for path in (runtime, *files))])
        directory_label = os.getxattr(descriptor, 'security.selinux')
        labels = [(path, (plasma.read(path) if relabel else value)[2].get('security.selinux', b''))
                  for path, value in files.items()]
        for path, label in [(runtime, directory_label), *labels]:
            if label.split(b':', 3)[2:3] != [RUNTIME_TYPE]:
                raise ValueError(f'wrong SELinux type on Plasma runtime path: {path}')


def runtime_file_group(group, root_group):
    if group == root_group:
        return True
    # Fedora's broker writes as root with primary group wheel.
    try:
        return group == grp.getgrnam('wheel').gr_gid
    except KeyError:
        return False


def desktop_integrations():
    import plasma

    return (plasma.final_env(MANAGER), plasma.PLASMA_ENV / plasma.EARLY_ENV, plasma.PLASMA_ENV / plasma.FINAL_ENV,
            Path(plasma.STATION_SHELL), *(plasma.NATIVE_PAM / ('pam-' + name) for name in LOCKER_SERVICES),
            *(PAM_DIR / name for name in (*ADAPTERS, *LOCKER_SERVICES)))


def has_desktop_state():
    import plasma

    marker = plasma.final_env(MANAGER)
    return (os.path.lexists(marker) or os.path.lexists(plasma.admission_suspension(MANAGER)) or
            any(os.path.lexists(plasma.receipt_for(path)) for path in desktop_integrations()))


def desktop_setup_needed():
    import plasma

    # Recorded state is a setup already begun. Only configuration retries it.
    print('yes' if not has_desktop_state() and plasma.setup_needed(MANAGER, manager_installed) else 'no')


def withdraw_admission():
    import plasma

    marker = plasma.final_env(MANAGER)
    if os.path.lexists(marker):
        plasma.suspend_admission(plasma.admission_suspension(MANAGER))
        plasma.owned(marker, check=True)
        # Keep the receipt for retry and removal, but leave no live marker
        # that a native RPM trigger could use to reopen an interrupted setup.
        plasma.erase(marker)


def install():
    """Prepare PAM and label the runtime before the lifecycle's first reload."""
    import plasma

    withdraw_admission()
    eligible = plasma.usable_session() and manager_installed()
    if eligible and not os.path.lexists(plasma.RUNTIME):
        plasma.create_runtime()
    inspect_runtime(required=eligible, relabel=True)
    configure('install', plasma=eligible)


def verify_manager_adapters(adapters):
    import plasma

    for name, contents in adapters.items():
        plasma.owned(PAM_DIR / name, contents.encode(), check=True)


def start_socket(unit):
    import plasma

    plasma.run(['/usr/bin/systemctl', 'start', unit])


def activate():
    import plasma

    if not has_desktop_state() and not (plasma.usable_session() and manager_installed()):
        return
    with plasma.lifecycle.barriers():
        withdraw_admission()
        transaction = rpm_database()
        if not plasma.usable_session() or not manager_installed(transaction=transaction):
            withdraw_desktop(transaction=transaction)
            return
        verify_prepared_profile()
        plasma.verify_pam_search_path(PAM_DIR, publishing=True)
        adapters = plasma_adapters(owned_services=owned_manager_adapters())
        with plasma.activation(MANAGER, partial(locker_sources, transaction=transaction), start_socket,
                               vendor_source=partial(locker_vendor_rules, transaction=transaction),
                               prepare_runtime=partial(inspect_runtime, required=True, relabel=True)):
            for name, contents in adapters.items():
                plasma.owned(PAM_DIR / name, contents.encode())
            verify_manager_adapters(adapters)


def verify_desktop():
    import plasma

    transaction = rpm_database()
    if not plasma.usable_session() or not manager_installed(transaction=transaction):
        if has_desktop_state():
            raise ValueError('Plasma integration remains without a usable native desktop')
        return
    if os.path.lexists(plasma.admission_suspension(MANAGER)):
        raise ValueError('Plasma admission remains suspended')
    inspect_runtime(required=True)
    verify_prepared_profile()
    verify_manager_adapters(plasma_adapters(owned_services=owned_manager_adapters()))
    plasma.verify(MANAGER, partial(locker_sources, transaction=transaction),
                  vendor_source=partial(locker_vendor_rules, transaction=transaction))


def refresh():
    """Reconcile existing integration after RPM finishes changing native PAM."""
    import plasma

    marker = plasma.final_env(MANAGER)
    suspension = plasma.admission_suspension(MANAGER)
    native_backups = [plasma.NATIVE_PAM / ('pam-' + name) for name in LOCKER_SERVICES]
    integrations = desktop_integrations()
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
        if (active_marker and native_manager and plasma.usable_session() and
                not os.path.lexists(STATE.with_name('migration-in-progress'))):
            inspect_runtime(required=True)
            plasma.verify(MANAGER, partial(locker_sources, transaction=transaction),
                          vendor_source=partial(locker_vendor_rules, transaction=transaction))
            plasma.reload_bus(require_live=True)
            plasma.resume_admission(suspension)


def configure(action, *, plasma=False):
    current = selection()
    record = read_record()
    if record and 'pending' in record:
        # Recover only attested output. Never force or regenerate edited PAM.
        recover_profile(record, current)
    run('check')  # Never use --force or adopt locally edited generated stacks.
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
            verify_profile_files(record)
        else:
            run('create-profile', 'oh-no-parent-control', '-b', record['original'][0])
            # Keep the pristine profile attested separately from pending edits.
            record['files'] = digests()
            record['phase'] = 'creating'
            save(record)
            if plasma:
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
        publish_profile(record, current, replacement)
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
        expected = published_profile_files(record)
        if digests() != expected:
            raise ValueError('package authselect profile changed; preserving it')
        record.pop('pending', None)
        record['files'] = expected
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
        verify_profile_files(record)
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
    actions = {'install': install, 'remove': partial(configure, 'remove'), 'refresh': refresh,
               'activate-desktop': activate, 'verify-desktop': verify_desktop,
               'desktop-setup-needed': desktop_setup_needed,
               'verify-desktop-removal': verify_desktop_removal, 'remove-desktop': remove_desktop}
    parser.add_argument('action', choices=tuple(actions))
    arguments = parser.parse_args()
    if os.geteuid() != 0:
        parser.exit(1, 'fedora-pam: must run as root\n')
    try:
        actions[arguments.action]()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'fedora-pam: {error}\n')
