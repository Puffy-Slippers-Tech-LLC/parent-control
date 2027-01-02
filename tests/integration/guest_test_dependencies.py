"""Shared, product-free guest tool contract; no installation at import time.

prepare_vm installs these packages; auto baseline preparation updates them.
Controllers and guest tests verify the same minimum inventory and refuse an
incomplete baseline instead of repairing it.
"""

import re
import subprocess
import sys
from chinese_language_assets import PACKAGES as CHINESE_PACKAGES, FEDORA_PACKAGES as FEDORA_CHINESE_PACKAGES

REMOTE_PACKAGES = (
    'slapd=2.6.10+dfsg-1ubuntu5', 'ldap-utils=2.6.10+dfsg-1ubuntu5',
    'sssd-ldap=2.12.0-1ubuntu5.4', 'libnss-sss=2.12.0-1ubuntu5.4',
)
PACKAGES = (
    'openssh-server=1:10.2p1-2ubuntu3.6', 'python3-pytest=9.0.2-4',
    # Native GUI fixtures use the distribution's maintained GTK 4 bindings.
    'python3-gi=0', 'gir1.2-gtk-4.0=0',
    # The SPICE channel needs the guest daemon and desktop session agent.
    'spice-vdagent=0',
    'snapd=0', 'flatpak=0',
    # The product-free baseline admits only the two exact trusted native
    # witnesses through this distribution-owned file-trust API.
    'fapolicyd=0',
    # Finite native transaction inputs are prepared by the baseline owner.
    # Attempts only verify their signatures, closure and ordinary man-db triggers.
    'bubblewrap=0', 'apt=0', 'dpkg=0', 'man-db=0', 'gpgv=0', 'ubuntu-keyring=0',
    # Guest package installation uses the frozen public Make entry point.
    'make=0',
    # Exercise a real optional PAM session module during fresh install/retry
    # and confined manager teardown, rather than only on a plain desktop stack.
    'libpam-cgfs=1:6.0.6-1ubuntu1',
    *REMOTE_PACKAGES,
    *CHINESE_PACKAGES,
)
VERSIONS = dict(package.split('=', 1) for package in PACKAGES)
# Mint's maintenance baseline keeps the shipped Cinnamon and LightDM stack.
# Product dependencies and policy experiments belong to disposable guests.
MINT_VERSIONS = {name: VERSIONS[name] for name in (
    'openssh-server', 'spice-vdagent', 'flatpak', 'make', 'python3-gi')}
MINT_VERSIONS.update(dict.fromkeys(('accountsservice', 'cinnamon', 'lightdm', 'slick-greeter'), '0'))
# Qualified minimum versions. Security and maintenance updates may be newer.
DORMANT_PATHS = ('/etc/ldap/slapd.d', '/etc/ldap/slapd.conf', '/etc/sssd/sssd.conf')
FEDORA_REMOTE_VERSIONS = {'openldap-servers': '2.6.10', 'openldap-clients': '2.6.10',
                          'sssd-ldap': '2.12.0', 'sssd-client': '2.12.0'}
FEDORA_VERSIONS = {'openssh-server': '10.2p1', 'python3-pytest': '8.4.2',
                   'snapd': '0', 'flatpak': '0',
                   'python3-gobject': '0', 'gtk4': '0', 'spice-vdagent': '0', 'fapolicyd': '0',
                   'xdg-dbus-proxy': '0', 'rpm': '0', 'python3-rpm': '0', 'man-db': '0',
                   'make': '0',
                   **FEDORA_REMOTE_VERSIONS,
                   **dict.fromkeys(FEDORA_CHINESE_PACKAGES, '0')}
FEDORA_WORKSTATION_VERSIONS = {'ptyxis': '0', 'gnome-classic-session': '0'}
# The installed station check must select a real X11 session on Plasma Login Manager.
FEDORA_KDE_VERSIONS = {'xfce4-session': '0', 'xorg-x11-server-Xorg': '0'}
# Fedora's RPM generates its own default slapd.d. The fixture uses separate
# configuration/database paths and leaves those package defaults untouched.
FEDORA_DORMANT_PATHS = ('/etc/sssd/sssd.conf',
                       '/var/lib/ldap/onpc-system-fixture-config',
                       '/var/lib/ldap/onpc-system-fixture',
                       '/etc/systemd/system/slapd.service.d/onpc-system-fixture.conf',
                       '/etc/authselect/custom/onpc-remote-fixture')


def verify_pam_compatibility(root):
    """Require the declared Ubuntu LXC session profile; never repair in a test.

    Package presence alone cannot prove that its optional PAM callbacks are
    active. Inspect both shared stacks before claiming installed coverage.
    """
    stacks = ('common-session', 'common-session-noninteractive')
    expected = ['session', 'optional', 'pam_cgfs.so', '-c', 'freezer,memory,name=systemd']
    for name in stacks:
        try:
            source = (root / 'etc/pam.d' / name).read_text()
        except OSError as error:
            raise ValueError('guest-tools:pam-compatibility-missing; refresh the baseline with cgfs enabled') from error
        rules = [line.split('#', 1)[0].split() for line in source.splitlines()]
        matches = [rule for rule in rules if len(rule) >= 3 and rule[0] == 'session'
                   and rule[2] == 'pam_cgfs.so']
        if matches != [expected]:
            raise ValueError('guest-tools:pam-compatibility-missing; refresh the baseline with cgfs enabled')
    return {'profile': 'lxc-cgroups', 'stacks': list(stacks), 'module': 'pam_cgfs.so'}


def dormant_paths(os_id):
    if os_id in ('ubuntu', 'linuxmint'):
        return DORMANT_PATHS
    if os_id == 'fedora':
        return FEDORA_DORMANT_PATHS
    raise ValueError('guest-tools:unsupported-os')


def versions(os_id, *, snap_prepared=True, fedora_kde=False):
    if os_id == 'ubuntu':
        expected = VERSIONS
    elif os_id == 'linuxmint':
        expected = MINT_VERSIONS
    elif os_id == 'fedora':
        expected = FEDORA_VERSIONS | (FEDORA_KDE_VERSIONS if fedora_kde else FEDORA_WORKSTATION_VERSIONS)
    else:
        raise ValueError('guest-tools:unsupported-os')
    return {name: version for name, version in expected.items()
            if snap_prepared or name != 'snapd'}


def verify_fedora_packages(packages, expected=None):
    """Compare stable upstream versions, independently of RPM release counters.

    Presence-only requirements accept RPM version syntax. Requirements with
    a numeric minimum use numeric releases (OpenSSH also uses pN); refuse
    unknown formats rather than guessing their RPM ordering.
    """
    expected = versions('fedora') if expected is None else expected
    def stable_version(value):
        if not isinstance(value, str) or not re.fullmatch(r'[0-9]+(?:[.p][0-9]+)*', value):
            raise ValueError('guest-tools:unsupported-package-version')
        return tuple(int(part) for part in re.split(r'[.p]', value))
    found = {}
    for name, version in packages:
        if name not in expected:
            continue
        if name in found:
            print(f'guest-tools: duplicate required package: {name}', file=sys.stderr)
            raise ValueError('guest-tools:ambiguous-package-status')
        if (expected[name] == '0' and isinstance(version, str)
                and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+~^]*', version)):
            found[name] = version
            continue
        if not isinstance(version, str) or not re.fullmatch(r'[0-9]+(?:[.p][0-9]+)*', version):
            # Required inventory names are declared above; keep guest-provided
            # version diagnostics bounded and free of control characters.
            detail = (version if isinstance(version, str)
                      and re.fullmatch(r'[A-Za-z0-9.+:~^_-]{1,80}', version) else '(invalid)')
            print(f'guest-tools: unsupported required package version: {name}={detail}', file=sys.stderr)
        if stable_version(version) < stable_version(expected[name]):
            raise ValueError('guest-tools:missing-or-mismatched-package')
        found[name] = version
    if set(found) != set(expected):
        raise ValueError('guest-tools:missing-or-mismatched-package')
    return found


def verify_installed(os_id, *, runner, root, snap_prepared=True, fedora_kde=False):
    expected = versions(os_id, snap_prepared=snap_prepared, fedora_kde=fedora_kde)
    if os_id in ('ubuntu', 'linuxmint'):
        found = verify_packages((root / 'var/lib/dpkg/status').read_text(),
                                [name + '=' + version for name, version in expected.items()])
        if os_id == 'ubuntu':
            from chinese_language_assets import LocalFiles, verify
            verify(LocalFiles(root))
        return found
    if os_id != 'fedora':
        raise ValueError('guest-tools:unsupported-os')
    result = runner.run(['rpm', '-qa', '--queryformat', '%{NAME}\t%{VERSION}\n'])
    rows = [line.split('\t') for line in result.stdout.splitlines()]
    if any(len(row) != 2 for row in rows):
        raise ValueError('guest-tools:ambiguous-package-status')
    found = verify_fedora_packages(rows, expected=expected)
    from chinese_language_assets import LocalFiles, verify
    verify(LocalFiles(root), os_id)
    return found


def ubuntu_archive_sources(contents):
    """Normalize only official Ubuntu URIs; preserve other Deb822 fields."""
    lines = []
    uri_field = False
    for line in contents.splitlines(keepends=True):
        if line.strip() and not line.lstrip().startswith('#'):
            if not line[0].isspace():
                uri_field = line.lower().startswith('uris:')
            if uri_field:
                line = re.sub(
                    r'(?<!\S)https?://(?:(?:[a-z]{2}\.)?archive|security)\.ubuntu\.com/ubuntu/?(?=\s|$)',
                    'https://archive.ubuntu.com/ubuntu/', line)
        elif not line.strip():
            uri_field = False
        lines.append(line)
    return ''.join(lines)


def verify_packages(status, packages=None):
    """Require fully configured packages at or above their qualified versions."""
    expected = (versions('ubuntu') if packages is None else
                dict(package.split('=', 1) for package in packages))
    found = {}
    for paragraph in status.split('\n\n'):
        fields = {}
        for line in paragraph.splitlines():
            if line.startswith((' ', '\t')) or ':' not in line:
                continue
            name, value = line.split(':', 1)
            if name in fields:
                raise ValueError('guest-tools:ambiguous-package-status')
            fields[name] = value.strip()
        name = fields.get('Package')
        if name not in expected:
            continue
        if name in found:
            raise ValueError('guest-tools:ambiguous-package-status')
        if fields.get('Status') != 'install ok installed':
            raise ValueError('guest-tools:package-not-configured')
        found[name] = fields.get('Version')
    if set(found) != set(expected) or any(
            not version or subprocess.run(
                ['/usr/bin/dpkg', '--compare-versions', version, 'ge', expected[name]],
                check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=10).returncode != 0
            for name, version in found.items()):
        raise ValueError('guest-tools:missing-or-mismatched-package; run tools/prepare-vm on the host')
    return found
