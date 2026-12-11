#!/usr/bin/python3 -I
"""Temporary Kubuntu sign-in fixture, installed only by baseline preparation."""

import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile


NAME = 'onpc-test-kde-login'
HELPER = Path('/etc') / NAME
PROFILE = Path('/usr/share/pam-configs') / NAME
SDDM_CONFIG = Path('/etc/sddm.conf.d') / f'90-{NAME}.conf'
ACCOUNT = Path('/etc/pam.d/common-account')
SESSION = Path('/etc/pam.d/common-session')
PLASMA = Path('/usr/share/wayland-sessions/plasma.desktop')

# A precise match makes a changed or reordered product stack use stock PAM.
# The additional profile calls Malcontent itself and skips only this block.
STOCK_TIME = (
    'account [success=5 default=ignore] pam_succeed_if.so quiet service = systemd-user',
    'account [success=4 default=ignore] pam_succeed_if.so quiet user = oh-no-parent-control',
    'account [success=3 default=ignore] pam_succeed_if.so quiet user ingroup sudo',
    'account [success=2 default=ignore] pam_exec.so quiet quiet_log '
    '/usr/libexec/oh-no-parent-control-session-limit-check',
    'account required pam_malcontent.so',
    'account required pam_oh_no_parent_control.so',
)
ACCOUNT_HOOK = f'account [success=ignore default=2] pam_exec.so quiet quiet_log {HELPER}'
ACCOUNT_TAIL = (
    ACCOUNT_HOOK,
    'account requisite pam_malcontent.so',
    f'account [success={len(STOCK_TIME)} default=ignore] pam_succeed_if.so quiet service = sddm',
)
SESSION_HOOK = f'session requisite pam_exec.so type=open_session quiet quiet_log {HELPER}'


def enabled(vm):
    return (vm.family or '').startswith('kubuntu')


def profile_rules():
    from common.oh_no_parent_control_ui.test_identities import TEST_IDENTITIES

    children = ':'.join(item.username for item in TEST_IDENTITIES if item.role == 'standard')
    scope = f'pam_succeed_if.so quiet service = sddm user in {children}'
    return (f'account [success=ignore default=3] {scope}', *ACCOUNT_TAIL), (
        f'session [success=ignore default=1] {scope}', SESSION_HOOK)


def payloads(helper):
    account, session = profile_rules()
    profile = ('Name: ONPC VM Plasma Wayland login\nDefault: no\nPriority: 1001\n'
               'Account-Type: Additional\nAccount:\n' +
               ''.join(f' {line.removeprefix("account ")}\n' for line in account) +
               'Session-Interactive-Only: yes\nSession-Type: Additional\nSession:\n' +
               ''.join(f' {line.removeprefix("session ")}\n' for line in session))
    # The packaged GDM gate shadows Plasma under /usr/local/share. Give SDDM
    # the distro entries so a permitted sign-in starts the real Plasma command.
    return {
        HELPER: (helper, 0o755),
        SDDM_CONFIG: (f'[Wayland]\nSessionDir={PLASMA.parent}\n'.encode(), 0o644),
        PROFILE: (profile.encode(), 0o644),
    }


def pam_lines(contents):
    return tuple(line for raw in contents.decode().splitlines()
                 if (line := ' '.join(raw.partition('#')[0].split())))


def has_block(lines, block):
    return sum(lines[index:index + len(block)] == block for index in range(len(lines))) == 1


def account_ready(contents):
    lines = pam_lines(contents)
    return lines.count(ACCOUNT_HOOK) == 1 and has_block(lines, ACCOUNT_TAIL + STOCK_TIME)


def session_directory_ready():
    # SDDM reads local snippets in order and its main file last. Refuse a
    # subsequent local override of this fixture's Wayland session directory.
    later = sorted(path for path in SDDM_CONFIG.parent.glob('*.conf') if path > SDDM_CONFIG)
    for path in (*later, Path('/etc/sddm.conf')):
        if not os.path.lexists(path):
            continue
        group = ''
        for raw in path.read_text().splitlines():
            line = raw.strip()
            if line.startswith('['):
                group = line
            elif group == '[Wayland]' and line.partition('=')[0].strip() == 'SessionDir':
                return False
    return SDDM_CONFIG.read_text() == f'[Wayland]\nSessionDir={PLASMA.parent}\n' and PLASMA.is_file()


def pam_result(environment):
    if environment.get('PAM_SERVICE') != 'sddm':
        return 1
    try:
        if not session_directory_ready():
            return 1
        if environment.get('PAM_TYPE') == 'account':
            return int(not (account_ready(ACCOUNT.read_bytes()) and
                           pam_lines(SESSION.read_bytes()).count(SESSION_HOOK) == 1))
    except (OSError, UnicodeError):
        return 1
    if environment.get('PAM_TYPE') == 'open_session':
        return int(not (environment.get('DESKTOP_SESSION') == 'plasma' and
                        environment.get('XDG_SESSION_TYPE') == 'wayland'))
    return 1


def verify_installed():
    manager = subprocess.run(['/usr/bin/systemctl', 'show', '--property=Id', '--value',
                              'display-manager.service'], check=True, capture_output=True, text=True)
    if manager.stdout.strip() != 'sddm.service' or pam_result({
            'PAM_SERVICE': 'sddm', 'PAM_TYPE': 'account'}) != 0:
        raise SystemExit('KDE login fixture is inactive after product installation')


def reconcile(enabled, *, runner):
    files = payloads(Path(__file__).read_bytes())
    present = []
    for path, (contents, mode) in files.items():
        if not os.path.lexists(path):
            continue
        info = path.lstat()
        if (path.resolve() != path or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                info.st_uid != 0 or info.st_gid != 0 or stat.S_IMODE(info.st_mode) != mode or
                path.read_bytes() != contents):
            raise ValueError('KDE login fixture file has unexpected identity or contents')
        present.append(path)
    if enabled:
        if not PLASMA.is_file():
            raise ValueError('KDE login fixture requires the Plasma Wayland session file')
        SDDM_CONFIG.parent.mkdir(mode=0o755, exist_ok=True)
        for path, (contents, mode) in files.items():
            parent = path.parent.stat()
            if (path.parent.resolve(strict=True) != path.parent or parent.st_uid != 0 or
                    parent.st_gid != 0 or parent.st_mode & 0o022):
                raise ValueError('KDE login fixture directory is unsafe')
            if path in present:
                continue
            # pam-auth-update ignores profile filenames ending in ~.
            with tempfile.NamedTemporaryFile(dir=path.parent, suffix='~') as staging:
                staging.write(contents)
                staging.flush()
                os.fchmod(staging.fileno(), mode)
                os.fsync(staging.fileno())
                os.link(staging.name, path)
        if not session_directory_ready():
            raise ValueError('SDDM has a conflicting local Wayland session directory')
        runner.run(['/usr/sbin/pam-auth-update', '--enable', NAME], input_text='')
    elif present:
        runner.run(['/usr/sbin/pam-auth-update', '--remove', NAME], input_text='')
        if any(str(HELPER).encode() in path.read_bytes() for path in (ACCOUNT, SESSION)):
            raise ValueError('KDE login fixture is still selected; preserving its files')
        # Remove the profile first so a later PAM update cannot select it.
        for path in reversed(present):
            path.unlink()


def verify(guest, enabled):
    from baseline_fixtures import regular, require
    from tools.vm_source_snapshot import read_bytes

    for path, (contents, mode) in payloads(read_bytes(__file__)).items():
        path = str(path)
        if enabled:
            regular(guest, path, 0, 0, mode)
            require(guest.read_file(path) == contents, 'guest:kde-login-fixture-contents')
        else:
            require(not guest.exists(path) and not guest.is_symlink(path), 'guest:kde-login-fixture-retained')
    for path, block in zip((ACCOUNT, SESSION), profile_rules()):
        lines = pam_lines(guest.read_file(str(path))) if guest.exists(str(path)) else ()
        if enabled:
            require(has_block(lines, block), 'guest:kde-login-pam-profile-not-selected')
        else:
            require(all(str(HELPER) not in line for line in lines), 'guest:kde-login-pam-profile-retained')


if __name__ == '__main__':
    if sys.argv[1:] == ['--verify-installed']:
        verify_installed()
    else:
        raise SystemExit(pam_result(os.environ))
