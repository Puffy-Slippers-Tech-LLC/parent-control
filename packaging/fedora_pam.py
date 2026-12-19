#!/usr/bin/python3 -I
"""Own a custom authselect profile without overwriting administrator PAM edits."""
from __future__ import annotations

import argparse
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
from distro_pam import (CHECK_MODULE, FILES, LOCKER_SERVICES, SESSION_CHECK, TIME_CHECK,
                        check_autologin_tail, logical_lines, reaches, session_registration,
                        time_policy, verify, verify_session)

PROFILE = 'custom/oh-no-parent-control'
PROFILE_DIR = Path('/etc/authselect/custom/oh-no-parent-control')
STATE = Path('/var/lib/oh-no-parent-control/fedora-authselect.json')
STACK = Path('/usr/share/oh-no-parent-control/pam/managed-stack')
PAM_DIR = Path('/etc/pam.d')
VENDOR_PAM = Path('/usr/lib/pam.d')
PAM_FILES = FILES['fedora']
BEGIN = '# BEGIN Oh No! Parent Control managed PAM\n'
END = '# END Oh No! Parent Control managed PAM\n'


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
        verify('fedora', installed=installed, directory=PAM_DIR)
    except ValueError as error:
        raise ValueError(f'PAM integration does not match the requested state: {error}') from error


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


def plasma_adapters(*, native_profile=False):
    """Render only. The desktop installer owns publication and removal."""
    normal = VENDOR_PAM / 'plasmalogin'
    automatic = VENDOR_PAM / 'plasmalogin-autologin'
    greeter = VENDOR_PAM / 'plasmalogin-greeter'
    for path in (normal, automatic, greeter):
        secure(path)
        if os.path.lexists(PAM_DIR / path.name):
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


def configure(action, *, plasma=False):
    run('check')  # Never use --force or adopt locally edited generated stacks.
    current = selection()
    record = None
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
    if action == 'remove' and record is None:
        verify_pam(installed=False)
        return
    native_auth = {}
    if action == 'install' and plasma:
        original = current if record is None else record['original']
        if original[0] != 'local':
            raise ValueError('unsupported plasmalogin authselect profile; preserving it')
        check_password_auth(prepared=False)
        plasma_adapters(native_profile=current[0] != PROFILE)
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
        replacement = {}
        expected_auth = {}
        stack = STACK.read_text()
        for name in PAM_FILES:
            path = PROFILE_DIR / name
            secure(path)
            contents = path.read_text()
            previous = ''
            if existing:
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
                    if copy.name not in record['files'] or entries(copy, 'auth') != native:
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
            adapters = plasma_adapters()
        record['phase'] = 'installed'
        save(record)
        if plasma:
            return adapters
    else:
        if current != [PROFILE, *record['original'][1:]]:
            if current == record['original'] and record['phase'] == 'restored':
                verify_pam(installed=False)
                return
            raise ValueError('authselect selection changed; resolve it before removal')
        if digests() != record['files']:
            raise ValueError('package authselect profile changed; preserving it')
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
    parser.add_argument('action', choices=('install', 'remove'))
    arguments = parser.parse_args()
    if os.geteuid() != 0:
        parser.exit(1, 'fedora-pam: must run as root\n')
    try:
        configure(arguments.action)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'fedora-pam: {error}\n')
