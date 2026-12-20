"""Fixed read-only installation probes; customer input owns package changes.

These establish package state, not authenticated input, notice visibility,
payload integrity or readiness. The journey must compare the returned package
digest to VerifiedInputs and separately retain those remaining assertions.
"""

from terminal_observations import SERIAL, VT6

UNRELATED_SCRIPTS = (
    '/var/lib/dpkg/info/libc6:amd64.preinst',
    '/var/lib/dpkg/info/libc6:amd64.postinst',
    '/usr/share/update-notifier/notify-reboot-required',
    '/usr/sbin/dpkg-reconfigure',
)
UNRELATED_ARGV = ('/usr/sbin/dpkg-reconfigure', '--frontend=noninteractive', 'libc6:amd64')


def unrelated_observation(expected=None, *, entry=False):
    """Read genuine distribution identity/integration and system reboot state.

    This read-only supporting result does not establish product UI usability.
    All input guards are repeated immediately at exec.
    """
    import hashlib
    import os
    from pathlib import Path
    import re
    import stat
    import subprocess
    import session_control
    check = session_control.require
    check(session_control.package_format() == 'deb', 'unrelated-package:identity')

    def regular(path):
        item = Path(path)
        info = item.lstat()
        check(item.resolve() == item and stat.S_ISREG(info.st_mode)
              and info.st_uid == info.st_gid == 0 and info.st_nlink == 1
              and not info.st_mode & 0o022 and info.st_size <= 65536,
              'unrelated-package:file-identity')
        return item

    def read(*argv):
        result = subprocess.run(argv, capture_output=True, timeout=30,
            env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'})
        check(result.returncode == 0 and len(result.stdout) <= 65536,
              'unrelated-package:query')
        return result.stdout.decode('utf-8', errors='strict')

    fields = read('/usr/bin/dpkg-query', '-W', '-f=${Package}\\n${Version}\\n${Architecture}\\n${Status}\\n',
                  'libc6:amd64').splitlines()
    check(len(fields) == 4 and fields[0] == 'libc6' and fields[2:] == ['amd64', 'install ok installed']
          and re.fullmatch(r'[0-9][0-9A-Za-z.+:~\-]{0,127}', fields[1]), 'unrelated-package:installed-identity')
    name, version, architecture, _status = fields
    records = []
    for paragraph in read('/usr/bin/apt-cache', 'show', 'libc6:amd64=' + version).split('\n\n'):
        fields = dict(line.split(': ', 1) for line in paragraph.splitlines()
                      if ': ' in line and not line.startswith(' '))
        if fields:
            records.append(fields)
    check(records and all((record.get('Package'), record.get('Version'), record.get('Architecture'),
                           record.get('Origin'), record.get('Source', '').split(' ', 1)[0])
                          == (name, version, architecture, 'Ubuntu', 'glibc') for record in records),
          'unrelated-package:repository-provenance')
    archives = {(record.get('SHA256', ''), record.get('Filename', '')) for record in records}
    check(len(archives) == 1, 'unrelated-package:repository-provenance')
    digest, filename = archives.pop()
    check(re.fullmatch(r'[0-9a-f]{64}', digest)
          and re.fullmatch(r'pool/main/g/glibc/libc6_[0-9A-Za-z.+:~\-]{1,128}_amd64\.deb', filename),
          'unrelated-package:repository-provenance')
    check(read('/usr/bin/dpkg', '--verify', 'libc6:amd64') == '', 'unrelated-package:payload-changed')
    scripts = {}
    for path in UNRELATED_SCRIPTS:
        check(os.access(path, os.X_OK), 'unrelated-package:integration-changed')
        scripts[path] = hashlib.sha256(regular(path).read_bytes()).hexdigest()
    for path, owner in zip(UNRELATED_SCRIPTS[2:], ('update-notifier-common', 'debconf')):
        check(read('/usr/bin/dpkg-query', '-S', path) == f'{owner}: {path}\n',
              'unrelated-package:integration-owner')
        checksums = regular(f'/var/lib/dpkg/info/{owner}.md5sums').read_text().splitlines()
        matches = [fields[0] for line in checksums if len(fields := line.split(None, 1)) == 2
                   and fields[1] == path.lstrip('/')]
        check(matches == [hashlib.md5(regular(path).read_bytes(), usedforsecurity=False).hexdigest()],
              'unrelated-package:integration-changed')
    package = dict(name=name, version=version, architecture=architecture, sha256=digest,
                   filename=filename, origin='Ubuntu', source='glibc', scripts=scripts)
    check(expected is None or package == expected, 'unrelated-package:identity-changed')
    # dpkg-reconfigure also executes these leaves if present. Their discovered
    # absence is part of the finite integration, including dangling-link refusal.
    for leaf in ('prerm', 'config'):
        check(not os.path.lexists('/var/lib/dpkg/info/libc6:amd64.' + leaf),
              'unrelated-package:unexpected-script')
    check(not os.path.lexists('/snap/bin/canonical-livepatch'), 'unrelated-package:livepatch-entry')
    for path in ('/run/oh-no-parent-control-child-trust-reboot',
                 '/run/oh-no-parent-control-reboot-required'):
        check(not os.path.lexists(path), 'unrelated-package:product-activation-pending')
    request = os.path.lexists('/run/reboot-required')
    message = regular('/run/reboot-required').read_text().strip() if request else None
    packages = (regular('/run/reboot-required.pkgs').read_text().splitlines()
                if os.path.lexists('/run/reboot-required.pkgs') else [])
    check('oh-no-parent-control' not in packages, 'unrelated-package:product-request')
    check((not request and not packages) if entry else
          (request and message == '*** System restart required ***' and 'libc6' in packages),
          'unrelated-package:preexisting-request' if entry else 'unrelated-package:system-request')
    return {'package': package, 'integration_verified': True,
            'system_reboot_required': request, 'request_packages': sorted(set(packages)),
            'message': message, 'product_request_absent': True}

COMMON = '''import hashlib,json,pathlib,stat,subprocess
package = 'oh-no-parent-control'
def call(*args):
    result = subprocess.run(args, capture_output=True, text=True, check=True, timeout=15)
    assert len(result.stdout) <= 4194304
    return result.stdout
def regular(path):
    p = pathlib.Path(path)
    s = p.lstat()
    assert p.resolve() == p and stat.S_ISREG(s.st_mode)
    assert s.st_uid == s.st_gid == 0 and s.st_nlink == 1
    assert not stat.S_IMODE(s.st_mode) & 0o022
    return p
def reboot_packages():
    p = pathlib.Path('/run/reboot-required.pkgs')
    # lexists semantics: dangling symlinks must fail, not look absent.
    try:
        p.lstat()
    except FileNotFoundError:
        return []
    raw = regular(str(p)).read_text()
    assert len(raw) <= 65536
    return raw.splitlines()
'''

# Query the complete package database successfully instead of interpreting a
# failed single-package query (which could be a database error) as absence.
# Residual package/config state also disqualifies the clean baseline.
ABSENT = COMMON + '''rows = call('/usr/bin/dpkg-query', '-W', '-f=${Package}\\t${db:Status-Status}\\n').splitlines()
assert rows
for row in rows:
    fields = row.split('\\t')
    assert len(fields) == 2 and all(fields)
    assert fields[0] != package
for name in ('/usr/lib/oh-no-parent-control', '/etc/oh-no-parent-control',
             '/var/lib/oh-no-parent-control', '/usr/bin/oh-no-parent-control',
             '/usr/bin/oh-no-parent-control-parent',
             '/usr/libexec/oh-no-parent-control-broker'):
    try:
        pathlib.Path(name).lstat()
    except FileNotFoundError:
        continue
    raise AssertionError('product-payload-present')
assert package not in reboot_packages()
print('package-absent')
'''

# After the worker has observed the first rejected password and cancelled sudo,
# follow only the systemd-owned getty/login lineage to the proved fixture shell.
# An empty direct-child list establishes that its fixed installer command is no
# longer live without scanning or inferring ownership from process names.
REFUSED = COMMON + '''import os,pwd
rows = call('/usr/bin/dpkg-query', '-W', '-f=${Package}\\t${db:Status-Status}\\n').splitlines()
assert rows
assert all(len(row.split('\\t')) == 2 and all(row.split('\\t')) and
           row.split('\\t')[0] != package for row in rows)
for name in ('/usr/lib/oh-no-parent-control', '/etc/oh-no-parent-control',
             '/var/lib/oh-no-parent-control', '/usr/bin/oh-no-parent-control',
             '/usr/bin/oh-no-parent-control-parent',
             '/usr/libexec/oh-no-parent-control-broker'):
    try:
        pathlib.Path(name).lstat()
    except FileNotFoundError:
        continue
    raise AssertionError('product-payload-present')
assert package not in reboot_packages()
leader = int(call('/usr/bin/systemctl', 'show', 'serial-getty@ttyS0.service',
                  '--property=MainPID', '--value').strip())
assert leader > 1
login = pathlib.Path('/proc') / str(leader)
assert (login/'exe').resolve(strict=True) == pathlib.Path('/usr/bin/login')
children = (login/'task'/str(leader)/'children').read_text().split()
assert len(children) == 1
shell_pid = int(children[0])
assert shell_pid > 1
shell = pathlib.Path('/proc') / str(shell_pid)
assert (shell/'exe').resolve(strict=True) == pathlib.Path('/usr/bin/bash')
fields = (shell/'stat').read_text().rpartition(') ')[2].split()
assert len(fields) >= 20
assert [int(value) for value in fields[2:6]] == [shell_pid,shell_pid,os.makedev(4,64),shell_pid]
uid = pwd.getpwnam('onpc-parent-jamie').pw_uid
identity = dict(line.split(':',1) for line in (shell/'status').read_text().splitlines())
assert [int(value) for value in identity['Uid'].split()] == [uid]*4
assert not (shell/'task'/str(shell_pid)/'children').read_text().split()
print('install-refused-safe')
'''

INSTALLED = COMMON + '''asset = regular('/var/lib/onpc-e2e-assets/package.deb')
expected = [call('/usr/bin/dpkg-deb', '-f', str(asset), field).strip()
            for field in ('Package', 'Version', 'Architecture')]
assert expected[0] == package and all(expected)
assert all('\\n' not in value and '\\t' not in value for value in expected)
actual = call('/usr/bin/dpkg-query', '-W',
              '-f=${Package}\\t${Version}\\t${Architecture}\\t${Status}\\n', package)
assert actual == '\\t'.join([*expected, 'install ok installed']) + '\\n'
regular('/run/reboot-required')
assert package in reboot_packages()
h = hashlib.sha256()
with asset.open('rb') as stream:
    for block in iter(lambda: stream.read(1048576), b''): h.update(block)
print(json.dumps({'package_sha256': h.hexdigest(), 'installed_identity_verified': True,
                  'product_reboot_required': True}, sort_keys=True))
'''

# Reuse the package-derived inventory transferred with the release artifact.
# The controller compares its digest with VerifiedInputs, so changed guest-side
# expectations cannot authorize a result. This probe is read-only and returns
# no paths, group IDs, package output, configuration, or account data.
INSTALLED_LAYOUT = COMMON + '''import grp,os,xml.etree.ElementTree as ET
inventory = regular('/var/lib/onpc-e2e-assets/installed-files.json')
raw = inventory.read_bytes()
assert 2 <= len(raw) <= 4194304
entries = json.loads(raw)
assert isinstance(entries, list) and 0 < len(entries) <= 100000
seen = set()
desktop = '/usr/share/applications/com.puffyslippers.OhNoParentControl.Parent.desktop'
for entry in entries:
    assert isinstance(entry, dict) and set(entry) == {'path','kind','mode','target'}
    name, kind, mode, target = (entry[key] for key in ('path','kind','mode','target'))
    pure = pathlib.PurePosixPath(name) if isinstance(name, str) else None
    assert pure is not None and pure.is_absolute() and name != '/' and '..' not in pure.parts
    assert name not in seen and kind in ('file','symlink')
    assert type(mode) is int and 0 <= mode <= 4095 and isinstance(target, str)
    seen.add(name)
    path = pathlib.Path(name)
    info = path.lstat()
    expected_gid = grp.getgrnam('sudo').gr_gid if name == desktop else 0
    assert info.st_uid == 0 and info.st_gid == expected_gid
    if kind == 'symlink':
        assert stat.S_ISLNK(info.st_mode) and target and os.readlink(path) == target
    else:
        assert target == '' and stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == mode
assert call('/usr/bin/dpkg', '--verify', package) == ''
config = pathlib.Path('/etc/oh-no-parent-control/config.json').lstat()
assert stat.S_ISREG(config.st_mode) and config.st_uid == config.st_gid == 0
assert stat.S_IMODE(config.st_mode) == 384
for name, token in (
    ('/etc/pam.d/common-auth', 'pam_oh_no_parent_control.so'),
    ('/etc/pam.d/common-account', 'pam_malcontent.so'),
    ('/etc/pam.d/common-account', 'pam_oh_no_parent_control.so')):
    text = regular(name).read_text()
    assert len(text) <= 1048576 and token in text
account_stack = regular('/etc/pam.d/common-account').read_text()
assert account_stack.index('pam_malcontent.so') < account_stack.index('pam_oh_no_parent_control.so')
for name in (
    '/usr/share/gdm/greeter/wayland-sessions/oh-no-parent-control.desktop',
    '/usr/share/gnome-session/sessions/oh-no-parent-control.session',
    '/usr/share/polkit-1/rules.d/00-oh-no-parent-control-session.rules'):
    regular(name)
for suffix in ('child.request-own-access', 'kiosk.request-access'):
    name = '/usr/share/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.' + suffix + '.policy'
    path = regular(name)
    assert path.lstat().st_size <= 1048576 and ET.parse(path).getroot().findall('action')
print(json.dumps({'installed_files': len(entries),
                  'inventory_sha256': hashlib.sha256(raw).hexdigest(),
                  'installed_layout_verified': True}, sort_keys=True))
'''

# This setup observation runs before the worker types the install command.
# Only fixed implementation/path fields and the installed package version
# leave the guest; unfamiliar implementations and read errors fail closed.
SUDO_IMPLEMENTATION = COMMON + '''import re
executable = pathlib.Path('/usr/bin/sudo').resolve(strict=True)
assert executable == pathlib.Path('/usr/lib/cargo/bin/sudo')
regular(str(executable))
assert call('/usr/bin/dpkg-query', '-S', str(executable)) == 'sudo-rs: /usr/lib/cargo/bin/sudo\\n'
row = call('/usr/bin/dpkg-query', '-W',
           '-f=${binary:Package}\\t${Version}\\t${db:Status-Status}\\n', 'sudo-rs')
fields = row.rstrip('\\n').split('\\t')
assert len(fields) == 3 and fields[0] == 'sudo-rs' and fields[2] == 'installed'
assert row == '\\t'.join(fields) + '\\n'
assert re.fullmatch(r'[0-9][0-9A-Za-z.+:~\\-]{0,127}', fields[1])
print(json.dumps({'implementation': 'sudo-rs', 'package_version': fields[1],
                  'executable': str(executable)}, sort_keys=True))
'''

# Follow the stock getty/login's direct shell child and its foreground group,
# never a host-wide process search. util-linux login detaches its own terminal
# before forking a child which creates a new session and acquires the terminal.
# This is a separate boundary from login(1): a visible prompt alone does not
# prove who will consume a password. No command or process identity is supplied
# by the worker. sudo may be the distribution's alternatives-managed binary.
SUDO_PASSWORD_STAGES = (
    'terminal-active',
    'fixture-identity', 'getty-leader', 'getty-session', 'getty-terminal',
    'getty-executable', 'getty-credentials', 'getty-child', 'parent-ancestry',
    'foreground-distinct', 'foreground-session', 'parent-session',
    'parent-terminal', 'parent-foreground', 'sudo-command', 'sudo-binary',
    'sudo-executable', 'parent-executable', 'sudo-credentials',
    'parent-credentials', 'parent-stdin', 'sudo-stdin', 'process-continuity',
    'terminal-open', 'terminal-device', 'terminal-attributes', 'terminal-echo',
    'terminal-echo-enabled-stopped', 'terminal-echo-enabled-running',
    'terminal-echo-enabled-terminal-drain', 'terminal-echo-enabled-terminal-read',
    'terminal-echo-enabled-poll', 'terminal-echo-enabled-futex',
    'terminal-echo-enabled-wait-woken', 'terminal-echo-enabled-other',
    'terminal-echo-enabled-unavailable',
) + tuple('getty-' + phase + '-' + check
          for phase in ('initial', 'recipient', 'continuity')
          for check in ('file-stat', 'file-type', 'file-owner', 'file-writable',
                        'exe-resolve', 'exe-mismatch', 'credentials')) + tuple(
    'terminal-echo-enabled-' + wait + '-syscall-' + call + '-queue-' + queue + '-echo-' + echo
    for wait in ('stopped', 'running', 'terminal-drain', 'terminal-read', 'poll',
                 'futex', 'wait-woken', 'other', 'zero', 'unavailable')
    for call in ('running', 'outside', 'other', 'unavailable', 'unsupported',
                 'read', 'write', 'poll', 'futex', 'ioctl', 'ioctl-drain')
    for queue in ('empty', 'pending', 'unavailable')
    for echo in ('characters', 'newline', 'both'))

# A compact fixed-field grammar avoids enumerating the diagnostic cross product.
# These observations are advisory after a latched refusal, never input proof.
LOGIN_RESOLUTION_FIELDS = {
    'error': ('missing', 'permission', 'loop', 'not-directory', 'other'),
    'link': ('expected', 'deleted', 'other', 'missing', 'permission', 'loop', 'not-directory'),
    'target': ('expected', 'other', 'missing', 'permission', 'loop', 'not-directory', 'not-read'),
    'identity': ('same', 'replaced', 'zombie', 'missing', 'unavailable'),
    'leader': ('same', 'changed', 'missing', 'unavailable'),
    'euid': ('root', 'nonroot', 'unavailable'),
    'ptrace': ('set', 'unset', 'unavailable'),
}
LOGIN_RESOLUTION_PATTERN = (
    r'getty-(?:initial|recipient|continuity)-exe-resolve'
    + ''.join('-' + key + '-(?:' + '|'.join(values) + ')'
              for key, values in LOGIN_RESOLUTION_FIELDS.items()))

LOGIN_RESOLUTION_DIAGNOSTICS = '''
def resolution_diagnostic(error, root, before, leader):
    def category(error):
        return {errno.ENOENT: 'missing', errno.ESRCH: 'missing',
                errno.EACCES: 'permission', errno.EPERM: 'permission',
                errno.ELOOP: 'loop', errno.ENOTDIR: 'not-directory'}.get(
                    getattr(error, 'errno', None), 'other')
    detail = {'error': category(error), 'link': 'other', 'target': 'not-read',
              'identity': 'unavailable', 'leader': 'unavailable',
              'euid': 'unavailable', 'ptrace': 'unavailable'}
    # Only the selected process and the fixed expected executable are read.
    # A successful diagnostic reread cannot erase the original failed resolve.
    try:
        target = os.readlink(root/'exe')
        detail['link'] = ('expected' if target == '/usr/bin/login' else
                          'deleted' if target == '/usr/bin/login (deleted)' else 'other')
        if detail['link'] == 'expected':
            try:
                actual = pathlib.Path('/usr/bin/login').resolve(strict=True)
                detail['target'] = 'expected' if actual == pathlib.Path('/usr/bin/login') else 'other'
            except Exception as target_error:
                detail['target'] = category(target_error)
    except Exception as link_error:
        detail['link'] = category(link_error)
    try:
        after = process(leader)[1]
        detail['identity'] = ('replaced' if before[19] != after[19] or before[1:6] != after[1:6]
                              else 'zombie' if after[0] in ('Z', 'X', 'x') else 'same')
    except Exception as identity_error:
        detail['identity'] = 'missing' if category(identity_error) == 'missing' else 'unavailable'
    try:
        current = int(subprocess.run(['systemctl','show',terminal_unit,
            '--property=MainPID','--value'], capture_output=True, text=True,
            check=True, timeout=2).stdout.strip())
        detail['leader'] = 'same' if current == leader else 'missing' if current == 0 else 'changed'
    except Exception:
        pass
    try:
        detail['euid'] = 'root' if os.geteuid() == 0 else 'nonroot'
        rows = dict(line.split(':',1) for line in pathlib.Path('/proc/self/status').read_text().splitlines())
        detail['ptrace'] = 'set' if int(rows['CapEff'].strip(), 16) & (1 << 19) else 'unset'
    except Exception:
        pass
    return ''.join('-' + key + '-' + value for key, value in detail.items())
'''

_SUDO_PASSWORD_BODY = '''import array,errno,fcntl,os,pathlib,pwd,stat,subprocess,termios
''' + LOGIN_RESOLUTION_DIAGNOSTICS + '''
stage = 'fixture-identity'
uid = pwd.getpwnam('onpc-parent-jamie').pw_uid
assert uid > 0
stage = 'terminal-active'
check_active_terminal()
stage = 'getty-leader'
leader = int(subprocess.run(['systemctl','show',terminal_unit,
                            '--property=MainPID','--value'], capture_output=True,
                           text=True, check=True, timeout=10).stdout.strip())
assert leader > 1
device = terminal_device
def process(pid):
    p = pathlib.Path('/proc') / str(pid)
    fields = (p/'stat').read_text().rpartition(') ')[2].split()
    assert len(fields) >= 20
    return p, fields
stage = 'getty-session'
root, root_fields = process(leader)
assert int(root_fields[3]) == leader
stage = 'getty-terminal'
assert [int(v) for v in root_fields[4:6]] == [0,-1]
def ids(p):
    rows = dict(line.split(':',1) for line in (p/'status').read_text().splitlines())
    return [int(v) for v in rows['Uid'].split()]
def login_identity(phase):
    global stage
    prefix = 'getty-' + phase + '-'
    stage = prefix + 'file-stat'
    executable = pathlib.Path('/usr/bin/login')
    info = executable.stat()
    stage = prefix + 'file-type'
    assert stat.S_ISREG(info.st_mode)
    stage = prefix + 'file-owner'
    assert info.st_uid == info.st_gid == 0
    stage = prefix + 'file-writable'
    assert not stat.S_IMODE(info.st_mode) & 0o022
    stage = prefix + 'exe-resolve'
    try:
        actual = (root/'exe').resolve(strict=True)
    except Exception as error:
        stage += resolution_diagnostic(error, root, root_fields, leader)
        raise
    stage = prefix + 'exe-mismatch'
    assert actual == executable
    stage = prefix + 'credentials'
    assert ids(root) == [0]*4
login_identity('initial')
stage = 'getty-child'
children_path = root/'task'/str(leader)/'children'
children = children_path.read_text().split()
assert len(children) == 1
shell = int(children[0])
assert shell > 1 and shell != leader
parent, parent_fields = process(shell)
stage = 'parent-ancestry'
assert int(parent_fields[1]) == leader
stage = 'parent-session'
assert [int(v) for v in parent_fields[2:4]] == [shell,shell]
stage = 'parent-terminal'
assert int(parent_fields[4]) == device
stage = 'foreground-distinct'
pid = int(parent_fields[5])
assert pid > 1 and pid not in (leader,shell)
stage = 'foreground-session'
proc, fields = process(pid)
assert [int(v) for v in fields[2:6]] == [pid,shell,device,pid]
stage = 'parent-foreground'
assert int(fields[1]) == shell
def snapshot(phase):
    global stage
    stage = 'terminal-active'
    check_active_terminal()
    login_identity(phase)
    stage = 'sudo-command'
    assert (proc/'cmdline').read_bytes().split(b'\\0') == expected_args
    stage = 'sudo-binary'
    executable = pathlib.Path('/usr/bin/sudo').resolve(strict=True)
    info = executable.stat()
    assert stat.S_ISREG(info.st_mode) and info.st_uid == info.st_gid == 0
    assert not stat.S_IMODE(info.st_mode) & 0o022
    stage = 'sudo-executable'
    assert (proc/'exe').resolve(strict=True) == executable
    stage = 'parent-executable'
    assert (parent/'exe').resolve(strict=True) == pathlib.Path('/usr/bin/bash')
    stage = 'sudo-credentials'
    assert ids(proc) == [uid,0,0,0]
    stage = 'parent-credentials'
    assert ids(parent) == [uid]*4
    def serial_stdin(p):
        info = (p/'fd/0').stat()
        assert stat.S_ISCHR(info.st_mode) and info.st_rdev == device
    stage = 'parent-stdin'
    serial_stdin(parent)
    stage = 'sudo-stdin'
    serial_stdin(proc)
    stage = 'process-continuity'
    assert children_path.read_text().split() == children
    current = [process(value)[1] for value in (leader,pid,shell)]
    for before, after in zip((root_fields,fields,parent_fields), current):
        assert before[1:6] == after[1:6] and before[19] == after[19]
snapshot('recipient')
stage = 'terminal-open'
fd = os.open(terminal_path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_NOFOLLOW)
try:
    stage = 'terminal-device'
    info = os.fstat(fd)
    assert stat.S_ISCHR(info.st_mode) and info.st_rdev == device
    stage = 'terminal-attributes'
    flags = termios.tcgetattr(fd)[3]
    if flags & termios.ECHO:
        # ECHONL echoes only the separately sent Enter, never the printable
        # password. sudo-rs deliberately retains it during hidden input.
        # Character echo remains forbidden; exact prompt/recipient proof,
        # continuity, capture sealing and terminal refusal are separate gates.
        echo = ('both' if flags & termios.ECHO and flags & termios.ECHONL
                else 'characters' if flags & termios.ECHO else 'newline')
        # Advisory refusal detail only: never expose raw process state, wait
        # symbols, exception text or terminal bytes. Follow only the recipient
        # already proved above and recheck identity before accepting the detail.
        stage = 'terminal-echo-enabled-unavailable'
        state = process(pid)[1][0]
        detail = 'unavailable'
        try:
            wait = (proc/'wchan').read_text().strip()
            detail = {'0': 'zero', 'tty_wait_until_sent': 'terminal-drain',
                      'n_tty_read': 'terminal-read',
                      'n_tty_wait_for_input': 'terminal-read',
                      'do_poll': 'poll', 'do_sys_poll': 'poll',
                      'futex_wait_queue': 'futex', 'futex_wait': 'futex',
                      'wait_woken': 'wait-woken'}.get(wait, 'other')
        except Exception:
            pass
        if state in ('T', 't'):
            detail = 'stopped'
        elif state == 'R':
            detail = 'running'
        # Read only the proved process. Never emit register values, addresses,
        # fd numbers, syscall numbers or output bytes. Unknown ABI stays unknown.
        call = 'unavailable'
        try:
            values = (proc/'syscall').read_text().split()
            if values == ['running']:
                call = 'running'
            elif len(values) == 3 and values[0] == '-1':
                call = 'outside'
            elif len(values) == 9:
                number = int(values[0])
                call = 'unsupported'
                with (proc/'exe').open('rb') as binary:
                    header = binary.read(20)
                # ELF64, little endian, EM_X86_64; no compat syscall decoding.
                if (os.uname().machine == 'x86_64' and len(header) == 20
                        and header[:6] == bytes([127,69,76,70,2,1])
                        and header[18:20] == bytes([62,0])):
                    call = {0: 'read', 1: 'write', 7: 'poll', 16: 'ioctl',
                            202: 'futex', 271: 'poll'}.get(number, 'other')
                    if number == 16 and int(values[2], 16) in (termios.TCSETSW, termios.TCSETSF):
                        target = (proc/'fd'/str(int(values[1], 16))).stat()
                        if stat.S_ISCHR(target.st_mode) and target.st_rdev == device:
                            call = 'ioctl-drain'
        except Exception:
            call = 'unavailable'
        queue = 'unavailable'
        try:
            count = array.array('i', [0])
            fcntl.ioctl(fd, termios.TIOCOUTQ, count, True)
            if count[0] >= 0:
                queue = 'pending' if count[0] else 'empty'
        except Exception:
            pass
        snapshot('continuity')
        stage = ('terminal-echo-enabled-' + detail + '-syscall-' + call
                 + '-queue-' + queue + '-echo-' + echo)
        raise AssertionError
    snapshot('continuity')
finally:
    os.close(fd)
print(result_prefix + '-safe')
'''

# Return only a fixed first-failing condition, including read/race failures.
# A refusal exits the guest probe normally solely so the guarded transport can
# collect it; the controller MUST reject it before authorizing any input.
# Never serialize exceptions, argv, identities or authentication terminal data.
def _sudo_password_program(action, command, *, terminal=SERIAL, label=''):
    # Called only below with reviewed constants. Scenarios cannot supply argv
    # or reuse an installation proof to authorize a reboot password.
    prefix = label + action + '-password'
    argv = [b'/usr/bin/sudo', b'-k', b'-p',
            ('\nONPC-' + action.upper() + '-PASSWORD: ').encode(), b'--',
            *command, b'']
    return (terminal + f'expected_args = {argv!r}\nresult_prefix = {prefix!r}\n'
            + "stage = 'fixture-identity'\ntry:\n"
            + ''.join('    ' + line + '\n' for line in _SUDO_PASSWORD_BODY.splitlines())
            + "except Exception:\n    print(result_prefix + '-rejected:' + stage)\n")


SUDO_PASSWORD = _sudo_password_program('install', [
    b'/usr/bin/apt-get', b'install', b'-y', b'/var/lib/onpc-e2e-assets/package.deb'])
REBOOT_PASSWORD = _sudo_password_program('reboot', [
    b'/usr/bin/systemctl', b'--no-ask-password', b'reboot'])
VT6_SUDO_PASSWORD = _sudo_password_program('install', [
    b'/usr/bin/apt-get', b'install', b'-y', b'/var/lib/onpc-e2e-assets/package.deb'],
    terminal=VT6, label='vt6-')
VT6_REBOOT_PASSWORD = _sudo_password_program('reboot', [
    b'/usr/bin/systemctl', b'--no-ask-password', b'reboot'], terminal=VT6, label='vt6-')
