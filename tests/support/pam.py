"""Real libpam dispatch for host tests, with the host audit transport doubled."""

import ctypes
import subprocess
import sys
from types import SimpleNamespace

from tests.support.modules import load_module
from tests.support.paths import ROOT
from tools.test_storage import scratch_descriptors


_audit = None


def load_private_pam(directory):
    """Load the audit double before libpam resolves its audit_open symbol.

    Private account names and stacks must neither write host audit events nor
    depend on permission to open its netlink socket. Only that transport is
    replaced; libpam still dispatches modules and returns their real results.
    All host-side libpam users share this loader so load order is consistent.
    Exec'd children and installed-system probes retain the real audit library.
    """
    global _audit
    if _audit is None:
        output = directory / 'pam-audit.so'
        subprocess.run(
            ['cc', '-shared', '-fPIC', '-Wall', '-Wextra', '-Werror',
             '-o', str(output), str(ROOT / 'tests/support/pam_audit_fixture.c')],
            check=True, capture_output=True, text=True, timeout=30,
            pass_fds=scratch_descriptors(),
        )
        # Keep the symbol provider loaded for libpam's process lifetime.
        _audit = ctypes.CDLL(str(output), mode=ctypes.RTLD_GLOBAL)
    return ctypes.CDLL('libpam.so.0')


def prepare_locker_directories(root):
    """Model system directory permissions inside the private lifecycle tree."""
    (root / 'etc/oh-no-parent-control').mkdir()
    for name in ('etc', 'etc/pam.d', 'etc/oh-no-parent-control', 'usr', 'usr/lib', 'usr/lib/pam.d'):
        (root / name).chmod(0o755)


def fedora_machine(tmp_path, monkeypatch):
    """Render the packaged profiles with private paths and an authselect double."""
    monkeypatch.setitem(sys.modules, 'distro_pam', load_module('fixture_distro_pam', ROOT / 'packaging/distro_pam.py'))
    helper = load_module('fixture_fedora_pam', ROOT / 'packaging/fedora_pam.py')
    for key, relative in (
        ('PROFILE_DIR', 'etc/authselect/custom/oh-no-parent-control'),
        ('STATE', 'var/lib/oh-no-parent-control/fedora-authselect.json'),
        ('STACK', 'usr/share/oh-no-parent-control/pam/managed-stack'),
        ('PAM_DIR', 'etc/pam.d'),
        ('VENDOR_PAM', 'usr/lib/pam.d'),
    ):
        monkeypatch.setattr(helper, key, tmp_path / relative)
    distro = sys.modules['distro_pam']
    monkeypatch.setattr(distro, 'PAM', helper.PAM_DIR)
    monkeypatch.setattr(distro, 'VENDOR_PAM', helper.VENDOR_PAM)
    helper.STATE.parent.mkdir(parents=True)
    helper.STACK.parent.mkdir(parents=True)
    helper.PAM_DIR.mkdir(parents=True)
    helper.PAM_DIR.parent.chmod(0o755)
    stage = load_module('fixture_pam_stage', ROOT / 'packaging/stage_distribution.py')
    helper.STACK.write_text(stage.pam_stack(ROOT))
    original = ('auth sufficient pam_unix.so nullok\nauth required pam_deny.so\n'
                'account required pam_unix.so\n'
                'password sufficient pam_unix.so\n-session optional pam_systemd.so\n')
    for name in helper.PAM_FILES:
        (helper.PAM_DIR / name).write_text(original)
    current = ['local', 'with-fingerprint', 'with-faillock']
    commands = []

    def fixture_secure(path, *, directory=False):
        # Simulate root ownership in this unprivileged tree; retain the real
        # no-link/type checks. No global paths or authselect command is used.
        assert path.is_relative_to(tmp_path)
        if path.is_symlink() or not (path.is_dir() if directory else path.is_file()):
            raise ValueError('unsafe fixture ownership or substituted path')

    def run(*arguments, capture=False):
        commands.append(arguments)
        if arguments[0] == 'current':
            return SimpleNamespace(stdout=' '.join(current) + '\n')
        if arguments[0] == 'create-profile':
            for directory in (helper.PROFILE_DIR.parents[1], helper.PROFILE_DIR.parent, helper.PROFILE_DIR):
                if not directory.exists():
                    directory.mkdir()
                    directory.chmod(0o755)
            # Authselect's profile must not inherit a group-writable test umask.
            for name in (*helper.PAM_FILES, 'README'):
                path = helper.PROFILE_DIR / name
                path.write_text('fixture' if name == 'README' else original)
                path.chmod(0o644)
        elif arguments[0] == 'select':
            current[:] = arguments[1:]
            for name in helper.PAM_FILES:
                contents = (helper.PROFILE_DIR / name).read_text() if current[0] == helper.PROFILE else original
                (helper.PAM_DIR / name).write_text(contents)
        return SimpleNamespace(stdout='')

    monkeypatch.setattr(helper, 'secure', fixture_secure)
    monkeypatch.setattr(helper, 'run', run)
    return helper, current, commands


def plasma_vendor(helper):
    """Representative Fedora rules, with the login manager's native includes."""
    helper.VENDOR_PAM.mkdir(parents=True)
    (helper.VENDOR_PAM / 'plasmalogin').write_text(
        'auth [success=done ignore=ignore default=bad] pam_selinux_permit.so\n'
        'auth substack password-auth\n'
        'account required pam_nologin.so\n'
        'account include password-auth\n'
        'password include password-auth\n'
        'session required pam_selinux.so open\n'
        'session include password-auth\n')
    (helper.VENDOR_PAM / 'plasmalogin-autologin').write_text(
        'auth required pam_permit.so\n'
        'account required pam_nologin.so\n'
        'account include system-auth\n'
        'session include system-auth\n')
    (helper.VENDOR_PAM / 'plasmalogin-greeter').write_text(
        'auth required pam_permit.so\naccount required pam_permit.so\n'
        'session optional pam_systemd.so\n')
