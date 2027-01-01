#!/usr/bin/python3
"""Prepare fixed accounts and reusable tools in the product-free source VM."""

from __future__ import annotations

import dataclasses
import ast
import hashlib
import json
import os
import pwd
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Callable, Sequence


# Protect direct invocation as well as the sudo launcher, before checkout imports.
if __name__ == '__main__':
    sys.dont_write_bytecode = True

CHECKOUT = Path(__file__).resolve().parents[2]
if str(CHECKOUT) not in sys.path:
    sys.path.insert(0, str(CHECKOUT))

from common.oh_no_parent_control_ui.test_identities import TEST_IDENTITIES
import guest_test_dependencies as guest_tools
from guest_updates import (PLASMA_DISPLAY_MANAGERS, PROVISIONING_USER, account_command, account_session,
                           suppress_first_login, suppress_plasma_welcome)
import vm_config

VM = vm_config.selected(required=False, local=False)
MARKER = Path("/etc/oh-no-parent-control-test-baseline.json")
HOSTNAME = VM.hostname if VM else None
MARKER_PURPOSE = "oh-no-parent-control-test-baseline"
MARKER_VERSION = 2
CLEAN_MARKER_VERSION = 4
INTERACTIVE_SHELL = "/bin/bash"
FORBIDDEN_CHILD_GROUPS = frozenset({"adm", "sudo", "wheel"})
KIOSK_USER = "oh-no-parent-control"
PROVISIONING_ICON = "data/company_icon-128.png"
LEGACY_SCRIPT_FILES = (
    "tests/integration/prepare_vm.py",
    "tests/integration/guest_test_dependencies.py",
    "tests/integration/chinese_language_assets.py",
    "tests/integration/vm_config.py",
    "tests/integration/baseline_guest_entry.py",
    "tests/integration/test_account_password.py",
    "tests/integration/baseline_fixtures.py",
    "tests/integration/baseline_console.py",
    "tests/fixtures/baseline_assets.py",
    "tests/fixtures/native_trust.py",
    "tests/fixtures/native_assets.py",
    "tests/fixtures/build_test_applications.py",
    "tests/fixtures/onpc_test_application.c",
    "tests/fixtures/gui_application.py",
    "common/oh_no_parent_control_ui/gtk_automation.py",
    "config/environment.json",
    "common/oh_no_parent_control_ui/test_identities.py",
)

# Movable fixture sources never enter clean preparation identities.
# gtk_automation remains a shared product input, even though it is no longer
# copied into that checkout for the old fixture compiler.
FIXTURE_SOURCE_FILES = (
    'tests/integration/baseline_fixtures.py',
    'tests/fixtures/baseline_assets.py',
    'tests/fixtures/native_trust.py',
    'tests/fixtures/native_assets.py',
    'tests/fixtures/build_test_applications.py',
    'tests/fixtures/onpc_test_application.c',
    'tests/fixtures/gui_application.py',
)
SCRIPT_FILES = tuple(path for path in LEGACY_SCRIPT_FILES
                     if path not in FIXTURE_SOURCE_FILES or path in (
                         'tests/integration/baseline_fixtures.py', 'tests/fixtures/native_trust.py',
                         'tests/fixtures/native_assets.py')) + (
    'tests/integration/baseline_guest.py', 'tests/integration/prepare_baseline.py',
    'tests/integration/guest_updates.py',
    'tools/build_targets.py',
    'tests/__init__.py', 'tests/fixtures/__init__.py',
    'tests/fixtures/baseline_environment.py', 'tests/fixtures/snap_assets.py',
    'tests/integration/baseline_snaps.py', 'tests/fixtures/build_test_applications.py',
    'tests/fixtures/gui_runtime.py', 'tests/fixtures/gui_application.py',
    'tests/fixtures/flatpak_assets.py', 'tests/integration/baseline_flatpaks.py',
    'tests/fixtures/onpc_test_application.c', PROVISIONING_ICON)


def preparation_files(os_id=None):
    return SCRIPT_FILES


SNAPSHOT_SOURCE_SYMBOLS = {
    'tests/fixtures/build_test_applications.py': (
        '_build_snap', '_build_flatpak', '_compile_native', '_copy_gui_runtime',
        '_write_text', '_set_reproducible_times'),
    'tests/integration/baseline_fixtures.py': (
        'RECORD', 'PURPOSE', 'CLEAN_PURPOSE', 'RETIRE_RECORD', 'environment_files', '_clean_declaration',
        '_prior_environment_files',
        'movable_files', '_present', '_retirement_plan', 'reconcile_clean', 'verify_clean',
        'require', 'accounts', 'directory', 'regular', 'write_record',
        'native_trust_provenance', 'verify_foreign_trust', 'preflight_backend', 'reconcile_backend',
        'NATIVE_RULES_RECORD', 'NATIVE_RULES_PURPOSE', 'NATIVE_RULES_ROOT',
        'NATIVE_RULES_FILE', 'NATIVE_RULES_PENDING', 'NATIVE_RULES_LEGACY',
        'NATIVE_RULES_COMPILED', 'NATIVE_RULES_BACKUP', 'NATIVE_RULES_COMPILER', 'NATIVE_RULES_HEADER',
        'native_compiled_rules', '_compiled_retirement_record', 'verify_native_compiled',
        'verify_clean_compiled', 'refresh_clean_compiled',
        'NATIVE_RULES_SOURCE_PATTERN', '_native_open_rule',
        '_native_rules_source', '_native_rules_record', '_preflight_native_rules',
        'reconcile_native_rules', 'verify_native_rules', 'fixture_accounts',
        'verify_native_policy_sources', 'verify_snaps', 'verify_flatpaks'),
    'tests/fixtures/native_trust.py': (
        'TRUST_RECORD', 'TRUST_FILE', 'TRUST_PENDING', 'TRUST_PURPOSE', 'FIXTURE_RECORD',
        'BACKEND_CONFIG', 'BACKEND_RECORD', 'BACKEND_PENDING', 'BACKEND_PURPOSE',
        'require', 'native_tool_paths', '_backend_line', 'file_backend_sources',
        'file_backend_config', 'validate_backend_record', 'validate_backend_shape',
        'validate_backend_provenance', '_metadata_diagnostic',
        'ForeignTrustMetadataError', 'OwnedTrustMetadataError'),
    'tests/fixtures/native_assets.py': (
        'NATIVE_POLICY_PATHS', 'NATIVE_RULE_MANIFEST', 'NATIVE_STOCK_RULE_NAMES', 'native_stock_rules'),
}


def snapshot_source_projection(relative, contents):
    """Bind shared environment policy without hashing movable fixture builders."""
    wanted = set(SNAPSHOT_SOURCE_SYMBOLS[relative])
    # AST fields and ast.dump defaults vary between host and guest Python
    # releases. Use the AST only to select statements; hash their source bytes.
    lines = contents.decode('utf-8').splitlines(keepends=True)
    selected = []
    for node in ast.parse(contents).body:
        names = ({node.name} if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else
                 {target.id for target in node.targets if isinstance(target, ast.Name)}
                 if isinstance(node, ast.Assign) else set())
        if isinstance(node, (ast.Import, ast.ImportFrom)) or names & wanted:
            start = min([node.lineno, *(item.lineno for item in getattr(node, 'decorator_list', ()))])
            selected.append(''.join(lines[start - 1:node.end_lineno]))
            wanted -= names
    if wanted:
        raise PreparationError('guard:checkout', 'snapshot source projection is incomplete')
    return '\n'.join(selected).encode()


def fixture_boundary(marker, *, hostname=None):
    # Layout classification also runs before refreshing an old baseline.
    # Current dependency readiness is checked separately by capture inspection.
    validate_marker(marker, hostname=hostname, current_dependencies=False)
    return 'clean' if marker['schema_version'] == CLEAN_MARKER_VERSION else 'legacy'


IDENTITIES = TEST_IDENTITIES
DIAGNOSTIC_USER = IDENTITIES[0].username

REQUIRED_CHECKOUT_ENTRIES = (
    "tests/integration/prepare_vm.py",
    "tests/integration/guest_test_dependencies.py",
    "tests/integration/vm_config.py",
    "config/environment.json",
    "tools/build_targets.py",
)

# Each installed-state category has its own fail-closed probes so a partial or
# previously removed installation cannot become a baseline accidentally.
RESIDUE_PATHS = {
    "payload": (
        "/usr/bin/oh-no-parent-control",
        "/usr/bin/oh-no-parent-control-parent",
        "/usr/lib/oh-no-parent-control",
        "/usr/libexec/oh-no-parent-control-broker",
        "/usr/libexec/oh-no-parent-control-migrate-state",
        "/usr/libexec/oh-no-parent-control-uninstall",
        "/usr/libexec/oh-no-parent-control-provision",
        "/usr/libexec/oh-no-parent-control-login-check",
        "/usr/libexec/oh-no-parent-control-session-limit-check",
        "/usr/libexec/oh-no-parent-control-clear-session-runtime-max",
        "/usr/libexec/oh-no-parent-control-execution-policy-ready",
        "/usr/libexec/oh-no-parent-control-execution-policy-probe",
        "/usr/libexec/oh-no-parent-control-package-activation",
        "/usr/libexec/oh-no-parent-control-fedora-pam",
        "/usr/share/oh-no-parent-control",
        "/usr/share/applications/com.puffyslippers.OhNoParentControl.desktop",
        "/usr/share/applications/com.puffyslippers.OhNoParentControl.Parent.desktop",
        "/usr/share/icons/hicolor/512x512/apps/com.puffyslippers.OhNoParentControl.png",
    ),
    "configuration": ("/etc/oh-no-parent-control", "/etc/authselect/custom/oh-no-parent-control"),
    "saved-state": ("/var/lib/oh-no-parent-control",),
    "service-session": (
        "/usr/lib/systemd/system/oh-no-parent-control-broker.service",
        "/usr/lib/systemd/user/oh-no-parent-control-app.service",
        "/usr/lib/systemd/user/oh-no-parent-control-polkit-agent.service",
        "/usr/lib/systemd/user/gnome-session@oh-no-parent-control.target.d",
        "/etc/systemd/system/multi-user.target.wants/oh-no-parent-control-broker.service",
        "/usr/share/dbus-1/system-services/com.puffyslippers.OhNoParentControl1.service",
        "/usr/share/dbus-1/system.d/com.puffyslippers.OhNoParentControl1.conf",
        "/usr/share/dbus-1/interfaces/com.puffyslippers.OhNoParentControl1.xml",
        "/usr/share/gnome-session/sessions/oh-no-parent-control.session",
        "/usr/share/gdm/greeter/wayland-sessions/oh-no-parent-control.desktop",
        "/usr/share/wayland-sessions/oh-no-parent-control.desktop",
    ),
    "pam-polkit": (
        "/usr/share/pam-configs/oh-no-parent-control-session-limits",
        "/usr/share/pam-configs/oh-no-parent-control-kiosk-only",
        "/etc/polkit-1/rules.d/00-oh-no-parent-control-session.rules",
        "/usr/share/polkit-1/rules.d/00-oh-no-parent-control-session.rules",
        "/usr/share/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.child.request-own-access.policy",
        "/usr/share/polkit-1/actions/tech.puffyslippers.com.ohnoparentcontrol.kiosk.request-access.policy",
        "/etc/fapolicyd/rules.d/89-oh-no-parent-control.rules",
        "/etc/fapolicyd/rules.d/01-oh-no-parent-control-deny.rules",
        "/etc/fapolicyd/rules.d/99-oh-no-parent-control-allow.rules",
        "/usr/lib/systemd/system/fapolicyd.service.d/oh-no-parent-control-readiness.conf",
        "/usr/lib/systemd/system/fapolicyd.service.d/oh-no-parent-control-recovery.conf",
        "/usr/lib/systemd/system/display-manager.service.d/oh-no-parent-control.conf",
    ),
    "gnome-extension": (
        "/usr/share/gnome-shell/extensions/oh-no-parent-control@tech.puffyslippers.com",
    ),
    "logs": ("/var/log/oh-no-parent-control",),
}

PAM_FILES_TO_SCAN = (
    "/etc/pam.d/common-account",
    "/etc/pam.d/common-auth",
    "/etc/pam.d/common-session",
    "/etc/gdm3/PreSession/Default",
    "/etc/gdm/PreSession/Default",
    "/etc/pam.d/system-auth",
    "/etc/pam.d/password-auth",
    "/etc/pam.d/gdm-password",
    "/etc/pam.d/gdm-autologin",
    "/etc/pam.d/lightdm",
    "/etc/pam.d/lightdm-autologin",
    "/etc/pam.d/lightdm-greeter",
    "/etc/pam.d/cinnamon",
    "/etc/pam.d/oh-no-parent-control",
)


class PreparationError(RuntimeError):
    """A bounded, operator-safe preparation failure."""

    def __init__(self, category: str, message: str):
        super().__init__(f"[{category}] {message}")
        self.category = category


@dataclasses.dataclass(frozen=True)
class GuestIdentity:
    hostname: str
    machine_id: str
    version: str
    virtualization: str
    os_id: str = 'ubuntu'


@dataclasses.dataclass(frozen=True)
class ExistingAccount:
    username: str
    uid: int
    gid: int
    home: Path


class Runner:
    """Small injectable subprocess boundary; never records command input."""

    def run(
        self,
        command: Sequence[str],
        *,
        input_text: str | None = None,
        check: bool = True,
        timeout: int = 120,
        errors: str = 'strict',
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            list(command),
            check=check,
            input=input_text,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors=errors,
            timeout=timeout,
        )


def _rooted(root: Path, absolute: str) -> Path:
    return root / absolute.removeprefix("/")


def parse_os_release(contents: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in contents.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        try:
            parsed = shlex.split(value, posix=True)
        except ValueError as error:
            raise PreparationError("guard:os", "guest release identity is malformed") from error
        if key in values or len(parsed) > 1:
            raise PreparationError('guard:os', 'guest release identity is ambiguous')
        values[key] = parsed[0] if parsed else ""
    return values


def _read_os_release(path: Path) -> dict[str, str]:
    try:
        return parse_os_release(path.read_text(encoding='utf-8'))
    except OSError as error:
        raise PreparationError('guard:os', 'guest release identity is unavailable') from error


def release_identity(release):
    os_id, version = release.get('ID'), release.get('VERSION_ID')
    if not os_id or not version:
        raise PreparationError('guard:os', 'guest release identity is unavailable')
    return os_id, version


def administrator_groups(os_id):
    if os_id in ('ubuntu', 'linuxmint'):
        return {'adm', 'sudo'}
    if os_id == 'fedora':
        return {'wheel'}
    raise PreparationError('guard:os', 'unsupported administrator group policy')


def snap_enabled():
    """Mint's archive policy excludes snapd even when the store is healthy."""
    return not (VM and VM.mint_cinnamon) and vm_config.snap_is_healthy()


def inspected_release(g, root=None):
    """Verify the actual guest independently of the package builder."""
    release = parse_os_release(g.read_file('/etc/os-release').decode('utf-8'))
    os_id, version = release_identity(release)
    if (os_id == 'linuxmint') != bool(VM and VM.mint_cinnamon):
        raise PreparationError('guard:os', 'Mint guest and configured VM family disagree')
    if os_id == 'linuxmint' and (
            version != '27' or release.get('UBUNTU_CODENAME') != 'resolute'
            or (root is not None and g.inspect_get_arch(root) != 'x86_64')
            or not g.is_file('/etc/linuxmint/info')
            or b'EDITION="Cinnamon"' not in g.read_file('/etc/linuxmint/info').splitlines()
            or not g.is_file('/usr/share/xsessions/cinnamon.desktop')
            or not g.is_file('/usr/share/wayland-sessions/cinnamon-wayland.desktop')
            or not g.is_symlink('/etc/systemd/system/display-manager.service')
            or Path(g.readlink('/etc/systemd/system/display-manager.service')).name != 'lightdm.service'):
        raise PreparationError('guard:os', 'Mint 27 Cinnamon x86_64 with LightDM required')
    return os_id, version


def selinux_policy(contents):
    settings = parse_os_release(contents)
    if settings.get('SELINUX') != 'enforcing' or settings.get('SELINUXTYPE') != 'targeted':
        raise PreparationError('guard:selinux', 'Fedora baseline requires enforcing targeted SELinux')
    return '/etc/selinux/targeted/contexts/files/file_contexts'


def preparation_digest(checkout: Path = CHECKOUT, *, os_id=None, legacy=False) -> str:
    files = LEGACY_SCRIPT_FILES if legacy else preparation_files(os_id)
    # Guest preparation already runs from its staged tree. The host controller
    # uses its captured copy for every digest read in the same operation.
    snapshot = sys.modules.get('tools.vm_source_snapshot')
    if snapshot is not None:
        checkout = snapshot.source_path(checkout)
    return preparation_source_digest(lambda relative: (checkout / relative).read_bytes(), files,
                                     vm_name=None if legacy else os.environ.get(vm_config.VARIABLE))


def preparation_source_digest(read, files, *, vm_name=None):
    """Hash either a host checkout or the exact retained legacy guest sources."""
    digest = hashlib.sha256()
    for relative in files:
        try:
            contents = read(relative)
        except OSError as error:
            raise PreparationError("guard:checkout", "preparation source is incomplete") from error
        if files == SCRIPT_FILES and relative in SNAPSHOT_SOURCE_SYMBOLS:
            contents = snapshot_source_projection(relative, contents)
        if relative == 'config/environment.json':
            # Scheduling and selector aliases do not change the prepared guest.
            # Keep names, disks and other configuration in the proof, but do not
            # invalidate baselines when queue concurrency/enabled flags or IDs
            # change between preparation and app-snapshot execution.
            document = json.loads(contents, object_pairs_hook=vm_config.unique_keys)
            document.pop('concurrency', None)
            document.pop('max_compute_unit', None)
            # Archive location is host-only and may change on a replacement
            # machine without changing any prepared guest input.
            document.pop('backup_root', None)
            # Snap readiness is verified metadata, not source freshness. This
            # permits reusing a Snap-ready baseline with the switch disabled.
            document.pop('snap_is_healthy', None)
            document.pop('snap_tests_enabled', None)
            # Host availability, capacity, SSH aliases and archive locations
            # describe the controller, not prepared guest contents.
            document.pop('hosts', None)
            if files == SCRIPT_FILES:
                profiles = vm_config.vm_profiles(document)
                document.pop('vm_configs')
            for family in document.get('families', []):
                if files == SCRIPT_FILES:
                    family['vms'] = [vm_config.resolve_vm_entry(entry, family, profiles)
                                     for entry in family['vms']]
                    if vm_name is not None:
                        family['vms'] = [entry for entry in family['vms'] if entry['name'] == vm_name]
                    family.pop('parent_config')
                family.pop('compute_unit', None)
                # Movable fixture selection belongs to runtime artifact inputs.
                family.pop('fixture_path', None)
                if files == SCRIPT_FILES:
                    family.pop('vm_tags', None)
                for entry in family['vms']:
                    entry.pop('compute_unit', None)
                    entry.pop('id', None)
                    entry.pop('enabled', None)
                    entry.pop('host', None)
                    if files == SCRIPT_FILES:
                        entry.pop('vm_tags', None)
                        # Hardware templates and unattended media only affect new VMs.
                        entry.pop('vm_config_xml', None)
                        entry.pop('install_iso', None)
            if vm_name is not None:
                document['families'] = [family for family in document['families'] if family['vms']]
                if len(document['families']) != 1 or len(document['families'][0]['vms']) != 1:
                    raise PreparationError('guard:checkout', 'preparation VM is missing or ambiguous')
            contents = json.dumps(document, sort_keys=True, separators=(',', ':')).encode('utf-8')
        digest.update(relative.encode("utf-8") + b"\0")
        digest.update(len(contents).to_bytes(8, "big"))
        digest.update(contents)
    return digest.hexdigest()


def validate_checkout(cwd: Path, checkout: Path = CHECKOUT) -> None:
    if cwd.resolve() != checkout or checkout != checkout.resolve():
        raise PreparationError("guard:checkout", "run from this checkout root inside the configured VM")
    for relative in REQUIRED_CHECKOUT_ENTRIES:
        path = checkout / relative
        if relative == ".git":
            valid = path.is_dir() or path.is_file()
        else:
            valid = path.is_file()
        if not valid:
            raise PreparationError("guard:checkout", "the preparation checkout is incomplete")
    expected_script = checkout / "tests/integration/prepare_vm.py"
    if Path(__file__).resolve() != expected_script:
        raise PreparationError("guard:checkout", "the preparer is not this checkout's copy")


def find_residue(root: Path, runner: Runner, lookup_user: Callable[[str], object], *, os_id='ubuntu') -> str | None:
    package = runner.run(
        (["rpm", "-q", "oh-no-parent-control"] if os_id == 'fedora' else
         ["dpkg-query", "-W", "-f=${db:Status-Status}", "oh-no-parent-control"]),
        check=False,
    )
    if package.returncode == 0 and package.stdout.strip() != "not-installed":
        return "package"
    if package.returncode not in {0, 1}:
        raise PreparationError("guard:residue:package", "installed-package state could not be verified")

    for category, paths in RESIDUE_PATHS.items():
        if any(
            _rooted(root, value).exists() or _rooted(root, value).is_symlink()
            for value in paths
        ):
            return category

    for value in PAM_FILES_TO_SCAN:
        path = _rooted(root, value)
        try:
            contents = path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            continue
        except OSError:
            return "pam-polkit"
        if "oh-no-parent-control" in contents or "pam_oh_no_parent_control.so" in contents:
            return "pam-polkit"

    service = runner.run(
        [
            "systemctl", "show", "oh-no-parent-control-broker.service",
            "--property=LoadState", "--value",
        ],
        check=False,
    )
    if service.returncode != 0:
        raise PreparationError("guard:residue:service-session", "installed-service state could not be verified")
    if service.returncode == 0 and service.stdout.strip() not in {"", "not-found"}:
        return "service-session"

    try:
        lookup_user(KIOSK_USER)
    except KeyError:
        pass
    else:
        return "kiosk-account"
    return None


def validate_environment(
    *,
    root: Path = Path("/"),
    checkout: Path = CHECKOUT,
    cwd: Path | None = None,
    runner: Runner | None = None,
    euid: int | None = None,
    hostname: str | None = None,
    lookup_user: Callable[[str], object] = pwd.getpwnam,
) -> GuestIdentity:
    runner = runner or Runner()
    if (os.geteuid() if euid is None else euid) != 0:
        raise PreparationError("guard:root", "use tools/prepare-vm on the development host")

    virtual = runner.run(["systemd-detect-virt", "--vm"], check=False)
    virtualization = virtual.stdout.strip()
    if virtual.returncode != 0 or not virtualization or virtualization == "none":
        raise PreparationError("guard:virtualization", "this command requires the source virtual machine")
    if not re.fullmatch(r"[a-z0-9_-]+", virtualization):
        raise PreparationError("guard:virtualization", "virtual-machine identity is malformed")

    release = _read_os_release(_rooted(root, "/etc/os-release"))
    os_id, version = release_identity(release)
    if os_id == 'fedora' and _rooted(root, '/sys/fs/selinux/enforce').read_text().strip() != '1':
        raise PreparationError('guard:selinux', 'Fedora preparation requires SELinux enforcing')

    actual_hostname = hostname if hostname is not None else os.uname().nodename
    validate_checkout(cwd or Path.cwd(), checkout)

    residue = find_residue(root, runner, lookup_user, os_id=os_id)
    if residue is not None:
        raise PreparationError(f"guard:residue:{residue}", "product installation or residue is present")

    try:
        machine_id = _rooted(root, "/etc/machine-id").read_text(encoding="ascii").strip()
    except OSError as error:
        raise PreparationError("guard:machine-identity", "guest machine identity is unavailable") from error
    if not re.fullmatch(r"[0-9a-f]{32}", machine_id):
        raise PreparationError("guard:machine-identity", "guest machine identity is malformed")

    return GuestIdentity(actual_hostname, machine_id, version, virtualization, os_id)


def _uid_min(root: Path) -> int:
    path = _rooted(root, "/etc/login.defs")
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[0] == "UID_MIN":
                value = int(fields[1])
                if value >= 1000:
                    return value
                break
    except (OSError, ValueError):
        pass
    raise PreparationError("account:uid-policy", "safe local-user UID policy is unavailable")


def preflight_accounts(
    *,
    root: Path = Path("/"),
    lookup_user: Callable[[str], object] = pwd.getpwnam,
    list_users: Callable[[], Sequence[object]] = pwd.getpwall,
) -> dict[str, ExistingAccount | None]:
    minimum_uid = _uid_min(root)
    uid_names: dict[int, set[str]] = {}
    for account in list_users():
        uid_names.setdefault(int(account.pw_uid), set()).add(str(account.pw_name))
    existing: dict[str, ExistingAccount | None] = {}
    seen_uids: set[int] = set()
    for identity in IDENTITIES:
        try:
            entry = lookup_user(identity.username)
        except KeyError:
            existing[identity.username] = None
            continue
        uid = int(entry.pw_uid)
        gid = int(entry.pw_gid)
        expected_home = Path("/home") / identity.username
        if uid < minimum_uid or uid == 0:
            raise PreparationError("account:system-identity", f"{identity.label} conflicts with a system account")
        if Path(entry.pw_dir) != expected_home:
            raise PreparationError("account:home", f"{identity.label} has a conflicting home directory")
        if uid in seen_uids:
            raise PreparationError("account:uid-collision", "fixed test identities share a UID")
        if uid_names.get(uid) != {identity.username}:
            raise PreparationError("account:uid-collision", f"{identity.label} shares a UID with another account")
        seen_uids.add(uid)
        home = _rooted(root, str(expected_home))
        if home.exists() or home.is_symlink():
            info = home.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_gid != gid:
                raise PreparationError("account:home-ownership", f"{identity.label} has unsafe home ownership")
        existing[identity.username] = ExistingAccount(identity.username, uid, gid, expected_home)
    return existing


def account_commands(existing: dict[str, ExistingAccount | None], *, os_id='ubuntu') -> list[list[str]]:
    commands: list[list[str]] = []
    for identity in IDENTITIES:
        if existing[identity.username] is None:
            commands.append([
                "useradd", "--create-home", "--user-group", "--comment",
                identity.display_name, "--shell", INTERACTIVE_SHELL, identity.username,
            ])
        commands.append([
            "usermod", "--comment", identity.display_name,
            "--shell", INTERACTIVE_SHELL, identity.username,
        ])
        if identity.role == "administrator":
            commands.append(["usermod", "--append", "--groups", ','.join(sorted(administrator_groups(os_id))), identity.username])
        else:
            commands.append(["gpasswd", "--delete", identity.username, "adm"])
            commands.append(["gpasswd", "--delete", identity.username, "sudo"])
            commands.append(["gpasswd", "--delete", identity.username, "wheel"])
    return commands


def _accounts_path(runner: Runner, username: str) -> str:
    result = runner.run([
        "busctl", "--system", "call", "org.freedesktop.Accounts",
        "/org/freedesktop/Accounts", "org.freedesktop.Accounts", "CacheUser", "s", username,
    ])
    fields = shlex.split(result.stdout)
    if len(fields) != 2 or fields[0] != "o" or not re.fullmatch(r"/org/freedesktop/Accounts/User[0-9]+", fields[1]):
        raise PreparationError("account:accounts-service", "AccountsService returned an invalid test-account object")
    return fields[1]


def _set_accounts_property(runner: Runner, path: str, method: str, signature: str, value: str) -> None:
    runner.run([
        "busctl", "--system", "call", "org.freedesktop.Accounts", path,
        "org.freedesktop.Accounts.User", method, signature, value,
    ])


def account_icon_file(username: str, source: str, *, runner: Runner, os_id: str) -> str:
    if os_id != 'fedora':
        return source
    # accountsd is SELinux-confined and cannot ingest assets from the private
    # preparation checkout. Publish the avatar where accountsd keeps its own
    # copies. It never copies files from /usr/share, and Plasma looks only here.
    destination = f'/var/lib/AccountsService/icons/{username}'
    path = Path(destination)
    if path.exists() or path.is_symlink():
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                or info.st_nlink != 1 or info.st_mode & 0o022):
            raise PreparationError('account:icon-path', 'unsafe baseline avatar destination')
    runner.run(['install', '-o', '0', '-g', '0', '-m', '0644', '-T', '--',
                source, destination])
    runner.run(['restorecon', destination])
    return destination


def set_account_icon(runner: Runner, path: str, username: str, source: str, label: str,
                     *, os_id: str) -> None:
    _set_accounts_property(runner, path, "SetIconFile", "s",
                           account_icon_file(username, source, runner=runner, os_id=os_id))
    icon_file = _get_property(runner, path, "IconFile", "s")
    try:
        icon_matches = Path(icon_file).read_bytes() == Path(source).read_bytes()
    except OSError as error:
        raise PreparationError("verify:account-icon", f"{label} icon is unreadable") from error
    if not icon_matches:
        raise PreparationError("verify:account-icon", f"{label} icon differs from the shared asset")


def _get_property(runner: Runner, path: str, name: str, signature: str) -> str:
    result = runner.run([
        "busctl", "--system", "get-property", "org.freedesktop.Accounts", path,
        "org.freedesktop.Accounts.User", name,
    ])
    fields = shlex.split(result.stdout)
    if len(fields) != 2 or fields[0] != signature:
        raise PreparationError("verify:accounts-service", "AccountsService returned a malformed verified property")
    return fields[1]


def _bool(value: str) -> bool:
    if value == "true":
        return True
    if value == "false":
        return False
    raise PreparationError("verify:accounts-service", "AccountsService returned a malformed boolean")


def settings_command(username):
    # These pre-login settings touch only the account's dconf database, on the
    # bus of the user manager that reconcile_accounts runs for them.
    return [*account_command(username), 'gsettings']


def disable_screensaver(username: str, *, runner: Runner) -> None:
    """Disable idle blanking persistently without disabling explicit locking."""
    # Preparation runs before graphical login. Use the account's session bus so
    # dconf writes its own database without root-owned home files.
    prefix = settings_command(username)
    setting = ["org.gnome.desktop.session", "idle-delay"]
    if runner.run([*prefix, "get", *setting]).stdout.strip() == "uint32 0":
        return
    runner.run([*prefix, "set", *setting, "uint32 0"])
    if runner.run([*prefix, "get", *setting]).stdout.strip() != "uint32 0":
        raise PreparationError("verify:screensaver", "idle blanking remains enabled")


def disable_software_updates(username: str, *, runner: Runner) -> None:
    """Keep background package downloads under baseline preparation ownership."""
    settings = settings_command(username)
    schema = 'org.gnome.software'
    if schema not in runner.run([*settings, 'list-schemas']).stdout.splitlines():
        return
    key = [schema, 'download-updates']
    if runner.run([*settings, 'get', *key]).stdout.strip() != 'false':
        runner.run([*settings, 'set', *key, 'false'])
    if runner.run([*settings, 'get', *key]).stdout.strip() != 'false':
        raise PreparationError('verify:software-updates', 'automatic software downloads remain enabled')


def configure_terminal_shortcut(username: str, *, runner: Runner, os_id: str) -> None:
    """Give fixed Fedora desktops the same Ctrl+Alt+T control as Ubuntu."""
    if os_id != 'fedora':
        return
    runner.run(['test', '-x', '/usr/bin/ptyxis'])
    settings = settings_command(username)
    schema = 'org.gnome.settings-daemon.plugins.media-keys'
    path = '/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/onpc-terminal/'
    custom = schema + '.custom-keybinding:' + path
    # Change only this declared baseline binding; retain other custom shortcuts.
    for key, value in (('name', "'Terminal'"), ('command', "'/usr/bin/ptyxis --new-window'"),
                       ('binding', "'<Control><Alt>t'")):
        if runner.run([*settings, 'get', custom, key]).stdout.strip() != value:
            runner.run([*settings, 'set', custom, key, value])
        if runner.run([*settings, 'get', custom, key]).stdout.strip() != value:
            raise PreparationError('verify:terminal-shortcut', 'terminal shortcut differs')
    current = runner.run([*settings, 'get', schema, 'custom-keybindings']).stdout.strip()
    paths = [] if current == '@as []' else ast.literal_eval(current)
    if not isinstance(paths, list) or any(not isinstance(item, str) for item in paths):
        raise PreparationError('verify:terminal-shortcut', 'custom shortcut list is malformed')
    if path not in paths:
        paths.append(path)
        runner.run([*settings, 'set', schema, 'custom-keybindings', repr(paths)])
    observed = runner.run([*settings, 'get', schema, 'custom-keybindings']).stdout.strip()
    if ast.literal_eval(observed) != paths:
        raise PreparationError('verify:terminal-shortcut', 'terminal shortcut is not enabled')


def plasma_defaults(*, sddm: bool) -> None:
    """Start Plasma desktops and the SDDM greeter with NumLock on and no idle blanking.

    KWin starts with NumLock off, unlike GNOME, which remembers it per account.
    The system-wide default covers every account and SDDM's Wayland greeter. The
    product selects SDDM's X11 greeter, which reads SDDM's own setting instead.
    Like GNOME's zero idle delay, Plasma neither dims, turns off nor locks an
    idle screen; explicit locking remains. KWin swallows the key that wakes a
    display it turned off, which a locked desktop otherwise does within a minute.
    """
    files = {'/etc/xdg/kcminputrc': '[Keyboard]\nNumLock=0\n',  # 0 means on.
             '/etc/xdg/powerdevilrc': ''.join(
                 f'[{profile}][Display]\nDimDisplayWhenIdle=false\nTurnOffDisplayWhenIdle=false\n\n'
                 for profile in ('AC', 'Battery', 'LowBattery')),
             '/etc/xdg/kscreenlockerrc': '[Daemon]\nAutolock=false\n'}
    if sddm:
        files['/etc/sddm.conf.d/30-onpc-numlock.conf'] = '[General]\nNumlock=on\n'
    for name, contents in files.items():
        path = Path(name)
        path.write_text(contents)
        path.chmod(0o644)  # Preparation's umask would hide it from the accounts.


CLIPBOARD_BRIDGE = {
    '/usr/local/libexec/onpc-clipboard-bridge': (0o755, r'''#!/bin/sh
# KWin shows Wayland copies to X11 apps only while an X11 window has focus.
# Forward copies to spice-vdagent before the user switches out of the console.
# Re-read on Klipper startup and clipboardHistoryUpdated, ignoring monitor text.
last=
gdbus monitor --session --dest org.kde.klipper --object-path /klipper |
while IFS= read -r _; do
    # Append a sentinel so command substitution preserves trailing newlines.
    text=$(busctl --user --json=short call org.kde.klipper /klipper \
        org.kde.klipper.klipper getClipboardContents 2>/dev/null |
        jq -erj '.data[0] | strings | . + "."') || continue
    [ "$text" != "$last" ] || continue
    last=$text
    [ "$text" != . ] || continue
    # Skip text already held by X11 so the agent's own copies never loop.
    current=$(xclip -selection clipboard -out 2>/dev/null; printf '.')
    if [ "$text" != "$current" ]; then
        printf '%s' "${text%.}" | xclip -selection clipboard -in
    fi
done
'''),
    '/etc/xdg/autostart/onpc-clipboard-bridge.desktop': (0o644, """[Desktop Entry]
Type=Application
Name=SPICE clipboard bridge
Exec=/usr/local/libexec/onpc-clipboard-bridge
OnlyShowIn=KDE;
NoDisplay=true
"""),
}


def share_plasma_clipboard(*, runner: Runner, os_id: str) -> None:
    """Let the SPICE console copy text out of Plasma guests, as it can from GNOME."""
    packages = ['xclip', 'jq', 'glib2' if os_id == 'fedora' else 'libglib2.0-bin']
    if os_id == 'fedora':
        if runner.run(['rpm', '-q', *packages], check=False).returncode != 0:
            runner.run(['dnf5', '--refresh', '-y', 'install', *packages], timeout=1800)
    elif runner.run(['dpkg', '-s', *packages], check=False).returncode != 0:
        runner.run(['apt-get', '-o', 'APT::Update::Error-Mode=any', 'update'], timeout=600)
        runner.run(['env', 'DEBIAN_FRONTEND=noninteractive', 'apt-get', '-o', 'DPkg::Lock::Timeout=120',
                    'install', '--no-install-recommends', '-y', *packages], timeout=1800)
    for name, (mode, contents) in CLIPBOARD_BRIDGE.items():
        path = Path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
        path.chmod(mode)


def reconcile_accounts(
    existing: dict[str, ExistingAccount | None],
    password: str,
    *,
    runner: Runner,
    lookup_user: Callable[[str], object] = pwd.getpwnam,
    list_users: Callable[[], Sequence[object]] = pwd.getpwall,
    os_id: str,
    version: str,
    gnome_desktop: bool = True,
) -> dict[str, dict[str, int | str]]:
    if not password or ":" in password or "\n" in password or "\x00" in password:
        raise PreparationError("password:format", "the shared password contains an unsupported character")

    for command in account_commands(existing, os_id=os_id):
        # An absent membership is already reconciled. Probe it explicitly so
        # repeats do not depend on gpasswd's error codes or suppress failures.
        if command[0] == "gpasswd":
            groups = runner.run(["id", "-nG", command[2]]).stdout.split()
            if command[3] not in groups:
                continue
        runner.run(command)

    # The complete preflight has already rejected an existing path with unsafe
    # type or ownership. Numeric ownership avoids putting account data in logs.
    for identity in IDENTITIES:
        entry = lookup_user(identity.username)
        runner.run([
            "install", "-d", "-o", str(entry.pw_uid), "-g", str(entry.pw_gid),
            "-m", "0750", str(Path("/home") / identity.username),
        ])

    password_input = "".join(f"{identity.username}:{password}\n" for identity in IDENTITIES)
    for identity in IDENTITIES:
        preserve_keyrings(identity, lookup_user=lookup_user)
    runner.run(["chpasswd"], input_text=password_input)

    verified: dict[str, dict[str, int | str]] = {}
    uid_names: dict[int, set[str]] = {}
    for account in list_users():
        uid_names.setdefault(int(account.pw_uid), set()).add(str(account.pw_name))
    seen_uids: set[int] = set()
    for identity in IDENTITIES:
        entry = lookup_user(identity.username)
        path = _accounts_path(runner, identity.username)
        _set_accounts_property(runner, path, "SetRealName", "s", identity.display_name)
        set_account_icon(runner, path, identity.username, identity.icon_file, identity.label,
                         os_id=os_id)
        _set_accounts_property(runner, path, "SetShell", "s", INTERACTIVE_SHELL)
        _set_accounts_property(
            runner, path, "SetAccountType", "i",
            "1" if identity.role == "administrator" else "0",
        )
        _set_accounts_property(runner, path, "SetLocked", "b", "false")

        expected = {
            "Uid": ("t", str(entry.pw_uid)),
            "UserName": ("s", identity.username),
            "RealName": ("s", identity.display_name),
            "LocalAccount": ("b", "true"),
            "SystemAccount": ("b", "false"),
            "AccountType": ("i", "1" if identity.role == "administrator" else "0"),
            "Locked": ("b", "false"),
            "Shell": ("s", INTERACTIVE_SHELL),
        }
        values = {name: _get_property(runner, path, name, sig) for name, (sig, _value) in expected.items()}
        # useradd updates NSS synchronously; AccountsService reloads locality
        # asynchronously. Re-resolve only until that predicate settles, keeping
        # the complete identity/role verification below unchanged.
        deadline = time.monotonic() + 15
        while values['LocalAccount'] == 'false' and time.monotonic() < deadline:
            time.sleep(0.1)
            path = _accounts_path(runner, identity.username)
            values = {name: _get_property(runner, path, name, sig)
                      for name, (sig, _value) in expected.items()}
        for name, (_signature, wanted) in expected.items():
            if values[name] != wanted:
                raise PreparationError("verify:account", f"{identity.label} failed {name} verification")
        if not _bool(values["LocalAccount"]) or _bool(values["SystemAccount"]) or _bool(values["Locked"]):
            raise PreparationError("verify:account", f"{identity.label} failed role-state verification")

        groups_result = runner.run(["id", "-nG", identity.username])
        groups = set(groups_result.stdout.split())
        if identity.role == "administrator":
            if not administrator_groups(os_id).issubset(groups):
                raise PreparationError("verify:groups", f"{identity.label} is not a local administrator")
        elif groups & FORBIDDEN_CHILD_GROUPS:
            raise PreparationError("verify:groups", f"{identity.label} retained an administrative group")

        uid = int(entry.pw_uid)
        if uid in seen_uids:
            raise PreparationError("verify:uid-collision", "fixed test identities share a UID")
        if uid_names.get(uid) != {identity.username}:
            raise PreparationError("verify:uid-collision", f"{identity.label} shares a UID with another account")
        seen_uids.add(uid)
        try:
            suppress_plasma_welcome(identity.username)
        except ValueError as error:
            raise PreparationError('verify:first-login', str(error)) from error
        # A Plasma guest can carry GNOME as a second desktop.
        if os_id == 'linuxmint':
            suppress_first_login(identity.username, os_id, version)
        elif gnome_desktop or shutil.which('gnome-shell'):
            with account_session(identity.username):
                disable_screensaver(identity.username, runner=runner)
                if gnome_desktop:
                    try:
                        suppress_first_login(identity.username, os_id, version)
                    except ValueError as error:
                        raise PreparationError('verify:first-login', str(error)) from error
                    disable_software_updates(identity.username, runner=runner)
                    configure_terminal_shortcut(identity.username, runner=runner, os_id=os_id)
        print(f"prepare-vm: {identity.label} first-login welcome suppression verified", file=sys.stderr)
        verified[identity.username] = {"uid": uid, "role": identity.role}
        print(f"prepare-vm: {identity.label} verified", file=sys.stderr)
    return verified


def marker_document(
    guest: GuestIdentity,
    accounts: dict[str, dict[str, int | str]],
    digest: str,
    *, snap_prepared: bool = True,
) -> dict[str, object]:
    expected_users = {identity.username for identity in IDENTITIES}
    if set(accounts) != expected_users or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise PreparationError("marker:schema", "verified preparation data is incomplete")
    fedora_kde = bool(VM and VM.fedora_kde)
    document: dict[str, object] = {
        "schema_version": CLEAN_MARKER_VERSION,
        "purpose": MARKER_PURPOSE,
        "guest": {
            "hostname": guest.hostname,
            "machine_id": guest.machine_id,
            'os_id': guest.os_id, 'version': guest.version,
            "virtualization": guest.virtualization,
        },
        "preparation_script_sha256": digest,
        "accounts": accounts,
        "snap_prepared": snap_prepared,
        **({'fedora_kde': True} if fedora_kde else {}),
        "test_dependencies": guest_tools.versions(
            guest.os_id, snap_prepared=snap_prepared, fedora_kde=fedora_kde),
    }
    validate_marker(document)
    return document


def validate_marker(document: dict[str, object], *, os_id=None, hostname=None,
                    current_dependencies=True) -> None:
    if set(document) - {'snap_prepared', 'fedora_kde'} != {"schema_version", "purpose", "guest", "preparation_script_sha256", "accounts", "test_dependencies"}:
        raise PreparationError("marker:schema", "preparation record has unexpected fields")
    # Earlier records came from a contract that always required Snap. Preserve
    # their recovery path; every new record writes the verified capability.
    snap_prepared = document.get('snap_prepared', True)
    if type(snap_prepared) is not bool:
        raise PreparationError('marker:schema', 'invalid Snap preparation capability')
    if type(document['schema_version']) is not int or document["schema_version"] not in (MARKER_VERSION, 3, CLEAN_MARKER_VERSION) or document["purpose"] != MARKER_PURPOSE:
        raise PreparationError("marker:schema", "preparation record identity is invalid")
    guest = document["guest"]
    explicit = (document['schema_version'] in (3, CLEAN_MARKER_VERSION)
                and isinstance(guest, dict) and 'os_id' in guest)
    platform = guest.get('os_id') if explicit else 'ubuntu'
    fields = {'hostname', 'machine_id', 'virtualization'} | (
        {'os_id', 'version'} if explicit else {'ubuntu_version'})
    if not isinstance(guest, dict) or set(guest) != fields:
        raise PreparationError("marker:schema", "preparation record guest identity is invalid")
    if (platform not in ('ubuntu', 'fedora', 'linuxmint')
            or (platform == 'linuxmint' and (guest['version'] != '27' or snap_prepared))
            or (document['schema_version'] == 3 and platform != 'fedora')
            or guest['hostname'] != (HOSTNAME if hostname is None else hostname)
            or (os_id is not None and os_id != platform)):
        raise PreparationError("marker:schema", "preparation record guest identity is invalid")
    fedora_kde = document.get('fedora_kde', False)
    if 'fedora_kde' in document and (fedora_kde is not True or platform != 'fedora'
                                     or document['schema_version'] != CLEAN_MARKER_VERSION):
        raise PreparationError('marker:schema', 'invalid Fedora KDE preparation identity')
    dependencies = document['test_dependencies']
    if (not isinstance(dependencies, dict)
            or any(not isinstance(key, str) or not isinstance(value, str)
                   for key, value in dependencies.items())
            or current_dependencies and dependencies != guest_tools.versions(
                platform, snap_prepared=snap_prepared, fedora_kde=fedora_kde)):
        raise PreparationError('marker:dependencies', 'prepared guest tool inventory is incompatible')
    if not isinstance(guest["machine_id"], str) or not re.fullmatch(r"[0-9a-f]{32}", guest["machine_id"]):
        raise PreparationError("marker:schema", "preparation record machine identity is invalid")
    if not isinstance(guest["virtualization"], str) or not re.fullmatch(r"[a-z0-9_-]+", guest["virtualization"]):
        raise PreparationError("marker:schema", "preparation record virtualization identity is invalid")
    digest = document["preparation_script_sha256"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise PreparationError("marker:schema", "preparation record digest is invalid")
    accounts = document["accounts"]
    expected = {identity.username: identity.role for identity in IDENTITIES}
    if not isinstance(accounts, dict) or set(accounts) != set(expected):
        raise PreparationError("marker:schema", "preparation record account map is invalid")
    uids: set[int] = set()
    for username, role in expected.items():
        value = accounts[username]
        if not isinstance(value, dict) or set(value) != {"uid", "role"}:
            raise PreparationError("marker:schema", "preparation record account entry is invalid")
        uid = value["uid"]
        if not isinstance(uid, int) or isinstance(uid, bool) or uid < 1000 or uid in uids or value["role"] != role:
            raise PreparationError("marker:schema", "preparation record account role or UID is invalid")
        uids.add(uid)


def write_marker(path: Path, document: dict[str, object]) -> None:
    validate_marker(document)
    encoded = json.dumps(document, indent=2, sort_keys=True) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.chown(temporary, 0, 0)
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    verify_marker_permissions(path.stat())


def verify_marker_permissions(info: os.stat_result) -> None:
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != 0 or info.st_gid != 0:
        raise PreparationError("marker:permissions", "preparation record ownership or mode verification failed")


def prepare_test_dependencies(*, runner, root=Path('/'), os_id='ubuntu'):
    """Install prerequisites and satisfy the native daemon's package requirement.

    Keep directory services unconfigured. Their supported package reconfiguration
    and identities belong to the selected runtime fixture, after product install.
    """
    snap_prepared = snap_enabled()
    options = {'snap_prepared': snap_prepared, 'fedora_kde': bool(VM and VM.fedora_kde)}
    dependencies = guest_tools.versions(os_id, **options)
    for path in guest_tools.dormant_paths(os_id):
        candidate = _rooted(root, path)
        if candidate.exists() or candidate.is_symlink():
            raise PreparationError('guest-tools:configuration-collision',
                                   'LDAP/SSSD must be unconfigured before preparation')
    if os_id == 'fedora':
        from chinese_language_assets import LocalFiles, preflight
        preflight(LocalFiles(root), os_id)
        try:
            guest_tools.verify_installed(os_id, runner=runner, root=root, **options)
        except ValueError as error:
            if str(error) != 'guest-tools:missing-or-mismatched-package':
                raise PreparationError('guest-tools:package-status', 'package database is ambiguous or unsupported') from error
            runner.run(['dnf5', '--refresh', '-y', 'install', *dependencies], timeout=1800)
        # Match the product's RPM rich dependency against the installed provider.
        platform_requirement = runner.run(
            ['rpm', '-q', '--whatprovides', 'fedora-release-common >= 45'], check=False)
        if platform_requirement.returncode not in (0, 1):
            raise PreparationError('guest-tools:package-status', 'cannot query the native daemon requirement')
        if platform_requirement.returncode == 0:
            runner.run(['dnf5', '--refresh', '--best', '-y', 'install',
                        'fapolicyd >= 2.0.2'], timeout=1800)
            runner.run(['dnf5', '--best', '-y', 'upgrade', 'fapolicyd'], timeout=1800)
        try:
            guest_tools.verify_installed(os_id, runner=runner, root=root, **options)
        except ValueError as error:
            raise PreparationError('guest-tools:verification', 'required Fedora test packages are not configured') from error
        for path in guest_tools.dormant_paths(os_id):
            candidate = _rooted(root, path)
            if candidate.exists() or candidate.is_symlink():
                raise PreparationError('guest-tools:configuration-collision',
                                       'package installation unexpectedly configured directory fixture')
        for unit in ('slapd.service', 'sssd.service'):
            result = runner.run(['systemctl', 'is-active', unit], check=False)
            if result.returncode != 3 or result.stdout.strip() not in {'inactive', 'failed'}:
                raise PreparationError('guest-tools:directory-active', 'directory services must be inactive')
            runner.run(['systemctl', 'disable', unit])
        prepare_ssh(runner=runner, service='sshd.service')
        return
    if os_id not in ('ubuntu', 'linuxmint'):
        raise PreparationError('guard:os', 'unsupported guest tool policy')
    from chinese_language_assets import LocalFiles, preflight, verify as verify_chinese
    if os_id == 'ubuntu':
        preflight(LocalFiles(root))
        sources = _rooted(root, '/etc/apt/sources.list.d/ubuntu.sources')
        original = sources.read_text()
        normalized = guest_tools.ubuntu_archive_sources(original)
        if normalized != original:
            sources.write_text(normalized)
    status = _rooted(root, '/var/lib/dpkg/status')
    requirements = [name + '=' + version for name, version in dependencies.items()]
    try:
        guest_tools.verify_packages(status.read_text(), requirements)
    except ValueError as error:
        if str(error) == 'guest-tools:ambiguous-package-status':
            raise PreparationError('guest-tools:package-status', 'package database is ambiguous') from error
        print('prepare-vm: [stage:dependencies] installing guest test tools', file=sys.stderr)
        if 'slapd' in dependencies:
            runner.run(['debconf-set-selections'], input_text=
                       'slapd slapd/no_configuration boolean true\n')
        runner.run(['apt-get', '-o', 'APT::Update::Error-Mode=any', 'update'], timeout=600)
        runner.run(['env', 'DEBIAN_FRONTEND=noninteractive', 'apt-get',
                    '-o', 'DPkg::Lock::Timeout=120', '--no-remove', 'install',
                    '--no-install-recommends', '-y', *dependencies], timeout=1800)
    try:
        guest_tools.verify_packages(status.read_text(), requirements)
    except ValueError as error:
        raise PreparationError('guest-tools:verification', 'required test packages are not configured') from error
    if os_id == 'linuxmint':
        prepare_ssh(runner=runner, service='ssh.service')
        return
    verify_chinese(LocalFiles(root))
    for path in guest_tools.DORMANT_PATHS:
        candidate = _rooted(root, path)
        if candidate.exists() or candidate.is_symlink():
            raise PreparationError('guest-tools:configuration-collision',
                                   'package installation unexpectedly configured LDAP/SSSD')
    # Disable automatic directory-service startup without terminating processes.
    # A configured/running directory is refused, never adopted or erased.
    for unit in ('slapd.service', 'sssd.service'):
        result = runner.run(['systemctl', 'is-active', unit], check=False)
        if result.returncode != 3 or result.stdout.strip() not in {'inactive', 'failed'}:
            raise PreparationError('guest-tools:directory-active', 'directory services must be inactive')
        runner.run(['systemctl', 'disable', unit])
    prepare_ssh(runner=runner, service='ssh.service')


def ssh_settings(runner, username):
    output = runner.run(['/usr/sbin/sshd', '-T', '-C', f'user={username},host=localhost,addr=127.0.0.1'])
    # OpenSSH may print canonical mixed-case keywords. Values remain case-sensitive.
    return {name.lower(): value for name, value in
            (line.split(' ', 1) for line in output.stdout.splitlines() if ' ' in line)}


def prepare_ssh(*, runner, service):
    runner.run(['ssh-keygen', '-A'])
    runner.run(['systemctl', 'enable', service])
    # The packaged service creates its runtime directory before sshd -t. Socket
    # activation alone need not have created that directory on a fresh guest.
    runner.run(['systemctl', 'start', service])
    runner.run(['/usr/sbin/sshd', '-t'])
    settings = ssh_settings(runner, 'root')
    invalid = [name for name, valid in (
        ('pubkeyauthentication', settings.get('pubkeyauthentication') == 'yes'),
        ('permitrootlogin', settings.get('permitrootlogin') in {
            'yes', 'prohibit-password', 'without-password'}),
        ('authenticationmethods', settings.get('authenticationmethods') == 'any'),
        ('authorizedkeysfile', '.ssh/authorized_keys' in
         settings.get('authorizedkeysfile', '').split()),
    ) if not valid]
    if invalid:
        raise PreparationError('guest-tools:ssh-configuration',
                               'OpenSSH must permit root public-key authentication using .ssh/authorized_keys; '
                               'incompatible settings: ' + ','.join(invalid))
    print('prepare-vm: [stage:dependencies] reusable test tools verified', file=sys.stderr)


def preserve_keyrings(identity, *, lookup_user=pwd.getpwnam, homes=Path('/home')):
    """Rename only a pinned fixture directory; preserve every encrypted byte."""
    import secrets
    account = lookup_user(identity.username)
    descriptor = os.open(homes, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in (identity.username, '.local', 'share'):
            try:
                following = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                    dir_fd=descriptor)
            except FileNotFoundError:
                return
            except OSError:
                raise PreparationError('account:keyring-path', 'unsafe fixture keyring directory') from None
            os.close(descriptor)
            descriptor = following
            info = os.fstat(descriptor)
            if info.st_uid != account.pw_uid or info.st_mode & 0o022:
                raise PreparationError('account:keyring-path', 'unsafe fixture keyring directory')
        try:
            before = os.stat('keyrings', dir_fd=descriptor, follow_symlinks=False)
        except FileNotFoundError:
            return
        if not stat.S_ISDIR(before.st_mode) or before.st_uid != account.pw_uid:
            raise PreparationError('account:keyring-path', 'unsafe fixture keyring directory')
        name = 'onpc-keyring-backup-' + secrets.token_hex(12)
        os.mkdir(name, mode=0o700, dir_fd=descriptor)
        backup = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
        try:
            os.fchown(backup, account.pw_uid, account.pw_gid)
            os.rename('keyrings', 'keyrings', src_dir_fd=descriptor, dst_dir_fd=backup)
            after = os.stat('keyrings', dir_fd=backup, follow_symlinks=False)
            if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                raise PreparationError('account:keyring-changed', 'fixture keyring changed during preparation')
        finally:
            os.close(backup)
    finally:
        os.close(descriptor)


def main(password=None) -> int:
    try:
        vm = vm_config.selected(local=False)
        from test_account_password import validate
        password = validate(password)
        print("prepare-vm: [stage:guard] validating configured source guest", file=sys.stderr)
        runner = Runner()
        guest = validate_environment(runner=runner)
        existing = preflight_accounts()
        digest = preparation_digest()
        prepare_test_dependencies(runner=runner, os_id=guest.os_id)
        if guest.os_id == 'fedora':
            # Unattended installs can leave Fedora configured for a text boot.
            # The graphical target pulls in the display manager and its policy readiness gate.
            target = runner.run(['systemctl', 'get-default']).stdout.strip()
            if target == 'multi-user.target':
                runner.run(['systemctl', 'set-default', 'graphical.target'])
                target = runner.run(['systemctl', 'get-default']).stdout.strip()
            if target != 'graphical.target':
                raise PreparationError('verify:graphical-target', 'Fedora test VMs require a graphical boot')
        snap_prepared = snap_enabled()
        if snap_prepared:
            from baseline_snaps import reconcile as reconcile_snaps
            snaps = reconcile_snaps(digest, runner=runner)
            support = sorted({value['system_support'] for value in snaps.values()
                              if 'system_support' in value})
            print('prepare-vm: [stage:snap-fixtures] strict installed mode verified; '
                  'system-support:' + ','.join(support), file=sys.stderr)
        else:
            print('prepare-vm: Snap preparation disabled for this guest', file=sys.stderr)
        from baseline_flatpaks import reconcile as reconcile_flatpaks
        reconcile_flatpaks(digest, runner=runner)
        print('prepare-vm: [stage:flatpak-fixtures] system runtime and A/H/S apps verified',
              file=sys.stderr)
        print(f"prepare-vm: [stage:hostname] setting test guest hostname to {HOSTNAME}", file=sys.stderr)
        runner.run(["hostnamectl", "set-hostname", HOSTNAME])
        guest = dataclasses.replace(guest, hostname=HOSTNAME)
        print("prepare-vm: [stage:accounts] reconciling four fixed test identities", file=sys.stderr)
        display_manager = runner.run([
            'systemctl', 'show', '--property=Id', '--value', 'display-manager.service',
        ]).stdout.strip()
        plasma = display_manager in PLASMA_DISPLAY_MANAGERS
        if guest.os_id == 'linuxmint':
            if display_manager != 'lightdm.service':
                raise PreparationError('guard:desktop', 'Mint preparation requires LightDM')
        else:
            plasma_defaults(sddm=display_manager == 'sddm.service')
        if plasma:
            share_plasma_clipboard(runner=runner, os_id=guest.os_id)
        accounts = reconcile_accounts(existing, password, runner=runner, os_id=guest.os_id,
                                      version=guest.version, gnome_desktop=not plasma and guest.os_id != 'linuxmint')
        password = ""
        try:
            pwd.getpwnam(PROVISIONING_USER)
        except KeyError:
            pass
        else:
            set_account_icon(runner, _accounts_path(runner, PROVISIONING_USER), PROVISIONING_USER,
                             str(CHECKOUT / PROVISIONING_ICON), "[Provisioning administrator]",
                             os_id=guest.os_id)
            if guest.os_id == 'linuxmint':
                suppress_first_login(PROVISIONING_USER, guest.os_id, guest.version)
        ssh = ssh_settings(runner, DIAGNOSTIC_USER)
        if (ssh.get('passwordauthentication') != 'yes'
                or not {'any', 'password'}.intersection(ssh.get('authenticationmethods', '').split())):
            raise PreparationError('guest-tools:ssh-configuration',
                                   'OpenSSH must accept password login for the prepared diagnostic account')
        print("prepare-vm: [stage:record] writing verified preparation record", file=sys.stderr)
        write_marker(MARKER, marker_document(guest, accounts, digest, snap_prepared=snap_prepared))
        if guest.os_id == 'fedora':
            runner.run(['restorecon', str(MARKER)])
    except (PreparationError, subprocess.SubprocessError, KeyError, OSError, ValueError) as error:
        if isinstance(error, PreparationError):
            detail = str(error)
        elif isinstance(error, subprocess.SubprocessError):
            detail = "[command:failed] a supported system command failed"
            frames = traceback.extract_tb(error.__traceback__)
            locations = ','.join(f'{Path(frame.filename).name}:{frame.name}:{frame.lineno}'
                for frame in frames if Path(frame.filename).name in
                ('prepare_vm.py', 'baseline_snaps.py', 'baseline_flatpaks.py'))
            print(f'prepare-vm: command failure at {locations}; '
                  f'exit:{getattr(error, "returncode", "timeout")}', file=sys.stderr)
            # Fixed operation tokens aid offline recovery without copying
            # command arguments, stderr, account data or password input.
            command = getattr(error, 'cmd', None)
            operations = {'useradd', 'usermod', 'gpasswd', 'id', 'install',
                          'chpasswd', 'runuser', 'hostnamectl', 'busctl'}
            if isinstance(command, (list, tuple)) and command and command[0] in operations:
                operation = command[0]
                if operation == 'runuser':
                    if isinstance(error, subprocess.TimeoutExpired):
                        output = error.stdout or b''
                        stderr = error.stderr or b''
                        if isinstance(output, str):
                            output = output.encode()
                        if isinstance(stderr, str):
                            stderr = stderr.encode()
                        signals = [token.decode() for token in (
                            b'dconf', b'portal', b'gvfs', b'Permission denied', b'No such file',
                            b'Failed to', b'failed to', b'Activating service',
                        ) if token in stderr]
                        print(f'prepare-vm: timed-out command stdout-present:{bool(output.strip())}; '
                              'stderr-categories:' + ','.join(signals), file=sys.stderr)
                if operation == 'busctl' and len(command) > 6 and command[6] in {
                        'CacheUser', 'SetRealName', 'SetIconFile', 'SetShell',
                        'SetAccountType', 'SetLocked'}:
                    operation += '-' + command[6].lower()
                detail = f"[command:failed:{operation}] a supported system command failed"
        elif isinstance(error, KeyError):
            detail = "[verify:account] a fixed test identity was unavailable"
        elif isinstance(error, OSError):
            frames = traceback.extract_tb(error.__traceback__)
            locations = ','.join(f'{frame.name}:{frame.lineno}' for frame in frames
                if Path(frame.filename).name in ('prepare_vm.py', 'baseline_snaps.py', 'baseline_flatpaks.py'))
            print(f'prepare-vm: local operation errno:{error.errno}; at:{locations}', file=sys.stderr)
            detail = "[io:failed] a required local operation failed"
        elif isinstance(error, ValueError):
            frames = traceback.extract_tb(error.__traceback__)
            locations = ','.join(f'{frame.name}:{frame.lineno}' for frame in frames
                if Path(frame.filename).name in ('prepare_vm.py', 'baseline_snaps.py', 'baseline_flatpaks.py'))
            print(f'prepare-vm: validation failed at:{locations}', file=sys.stderr)
            detail = (str(error) if re.fullmatch(
                r'(?:snap|flatpak)-fixtures:[a-z-]+; refresh with tools/prepare-vm', str(error)) else
                '[io:failed] a required local operation failed')
        else:
            detail = "[io:failed] a required local operation failed"
        print(f"prepare-vm: {detail}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("prepare-vm: [password:input] password entry was interrupted", file=sys.stderr)
        return 1
    finally:
        if "password" in locals():
            password = ""
    print("prepare-vm: [outcome:success] product-free accounts and test tools are verified", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
