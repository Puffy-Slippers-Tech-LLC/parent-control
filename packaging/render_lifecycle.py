"""Inline the shared lifecycle into distribution scripts at package build time.

Pre-install and post-removal scripts must work without an installed Python
helper or a checkout. Debian's generated debhelper body stays at its original
boundary; RPM embeds the same standalone shell in its scriptlets.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PHASES = ('preinst', 'postinst', 'prerm', 'postrm')
TOKEN = re.compile(r'@([a-z_]+)@')
SCALARS = frozenset(('gdm_presession_dir', 'service_command', 'delete_account',
                     'admin_group', 'kiosk_distribution'))


def fragments(root: Path, distribution: str) -> dict[str, str]:
    if distribution not in ('ubuntu', 'fedora'):
        raise ValueError('unsupported packaging distribution')
    content = (root / 'packaging' / f'{distribution}.inc').read_text()
    parts = re.split(r'^# @([a-z_]+)@\n', content, flags=re.MULTILINE)
    if parts[0].strip() or len(parts) % 2 != 1:
        raise ValueError('invalid distro fragment file')
    values = {}
    for name, value in zip(parts[1::2], parts[2::2]):
        if name in values:
            raise ValueError(f'duplicate distro fragment: {name}')
        values[name] = value.rstrip('\n')
    for name, action in (('execution_policy_flags', 'flags'),
                         ('execution_policy_restore_classification', 'restore-stock'),
                         ('execution_policy_cleanup', 'cleanup')):
        if distribution == 'fedora':
            script = embedded_fedora_policy(root, action)
            if action == 'restore-stock':
                script = 'original_stock_policy=$(\n' + script + '\n)'
            values[name] = script
        else:
            values[name] = ''
    if distribution == 'ubuntu':
        for name in ('execution_policy_install', 'execution_policy_check_remove',
                     'execution_policy_remove_rule'):
            values[name] = ''
    values['log_tree_cleanup'] = embedded_log_cleanup(root)
    values['grant_retirement'] = (root / 'packaging/lifecycle/grants.inc').read_text().rstrip('\n')
    values['confinement_finish_remove'] = embedded_confinement_finish_remove(root)
    values['kiosk_pre_unpack'] = embedded_kiosk_pre_unpack(root)
    values['kiosk_distribution'] = distribution
    values['desktop_stop_expiry'] = """    if [ -d /run/systemd/system ] &&
       [ -f /usr/lib/systemd/system/oh-no-parent-control-plasma-expiry.service ]; then
        systemctl stop oh-no-parent-control-plasma-expiry.service >/dev/null
    fi"""
    return values


def embedded_confinement_finish_remove(root: Path) -> str:
    # The package payload (including its Python helper and PAM module) has
    # already gone. Embed the same ownership-checked transaction for both
    # distributions; standalone vendor PAM denial remains until it succeeds.
    source = (root / 'packaging/lifecycle_migration.py').read_text()
    return ("/usr/bin/python3 -I - <<'ONPC_CONFINEMENT_FINISH_REMOVE'\n" + source +
            "\nimport sys\ntry:\n    finish_remove()\n    retire_policy()\nexcept Exception:\n    print('oh-no-parent-control: confinement cleanup failed; preserving admission barrier', file=sys.stderr)\n    sys.exit(1)\nONPC_CONFINEMENT_FINISH_REMOVE")


def embedded_kiosk_pre_unpack(root: Path) -> str:
    """Close the owned station and retain rollback bytes before unpacking."""
    source = (root / 'packaging/lifecycle_migration.py').read_text()
    return ("if getent passwd oh-no-parent-control >/dev/null || "
            "[ -e /var/lib/oh-no-parent-control/kiosk-confinement.json ] || "
            "[ -L /var/lib/oh-no-parent-control/kiosk-confinement.json ]; then\n"
            "/usr/bin/python3 -I - <<'ONPC_KIOSK_PRE_UNPACK'\n" + source +
            "\nimport sys\ntry:\n    prepare_install()\n"
            "except Exception as error:\n    print(f'oh-no-parent-control: kiosk upgrade preparation failed: {error}; preserving recovery state', file=sys.stderr)\n"
            "    sys.exit(1)\nONPC_KIOSK_PRE_UNPACK\nfi")


def embedded_fedora_policy(root: Path, action: str) -> str:
    """Scriptlets must survive an absent or already erased product payload."""
    source = (root / 'packaging/fedora_execution_policy.py').read_text()
    return f"/usr/bin/python3 -B - {action} <<'ONPC_FEDORA_EXECUTION_POLICY'\n{source}\nONPC_FEDORA_EXECUTION_POLICY"


def embedded_purge_phase(root: Path) -> str:
    source = (root / 'packaging/purge.py').read_text().split("if __name__ == '__main__':", 1)[0]
    return ("onpc_remove_phase=$(\n/usr/bin/python3 -B - <<'ONPC_NATIVE_PURGE_INTENT'\n" +
            source + "\ntry:\n    print(rpm_removal_phase())\nexcept (OSError, ValueError, subprocess.CalledProcessError) as error:\n    print(f'purge: {error}', file=sys.stderr)\n    sys.exit(1)\nONPC_NATIVE_PURGE_INTENT\n)\n" +
            'case "$onpc_remove_phase" in remove|purge) set -- "$onpc_remove_phase" ;; *) exit 1 ;; esac\n')


def embedded_log_cleanup(root: Path) -> str:
    # APT postrm and RPM postun must retain the same guards after the payload
    # has been erased. Do not import a removed product module or helper.
    source = (root / 'packaging/purge.py').read_text().split("if __name__ == '__main__':", 1)[0]
    return ("log_tree_cleanup() {\n/usr/bin/python3 -B - \"$@\" <<'ONPC_LOG_TREE_CLEANUP'\n" +
            source + "\ntry:\n    log_cleanup_main()\nexcept OSError as error:\n    print(f'purge:log-cleanup-os-error errno={error.errno}', file=sys.stderr)\n    sys.exit(1)\nexcept ValueError as error:\n    print(f'purge: {error}', file=sys.stderr)\n    sys.exit(1)\nONPC_LOG_TREE_CLEANUP\n}\n")


def render(root: Path, distribution: str, phase: str) -> str:
    if phase not in PHASES:
        raise ValueError('unsupported lifecycle phase')
    source = (root / 'packaging/lifecycle' / f'{phase}.in').read_text()
    values = fragments(root, distribution)

    def substitute(match):
        value = values[match.group(1)]
        # Block slots can be immediately followed by the next command, while
        # scalar slots (paths, group, command) remain on the same line.
        if match.group(1) not in SCALARS and source[match.end():match.end() + 1] != '\n':
            value += '\n'
        return value

    return TOKEN.sub(substitute, source)


def expand_debian(root: Path, staging: Path) -> None:
    for phase in PHASES:
        target = staging / 'DEBIAN' / phase
        source = target.read_text()
        before, after = render(root, 'ubuntu', phase).split('#DEBHELPER#', 1)
        for marker, value in (('#ONPC-LIFECYCLE-BEFORE#', before),
                              ('#ONPC-LIFECYCLE-AFTER#', after)):
            if source.count(marker) != 1:
                raise ValueError(f'missing lifecycle slot in {target}')
            source = source.replace(marker, value)
        target.write_text(source)


def rpm_scripts(root: Path, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    scripts = {}
    for phase in PHASES:
        scripts[phase] = render(root, 'fedora', phase).replace('#DEBHELPER#', '')
        (output / phase).write_text(scripts[phase])
    prefixes = {
        'pre': ('preinst', 'if [ "$1" -gt 1 ]; then set -- upgrade previous; else set -- install; fi\n'),
        'posttrans': ('postinst', 'export ONPC_RPM_SCRIPTLET=1\nset -- configure\n'),
        'preun': ('prerm', '''if [ "$1" -ne 0 ]; then exit 0; fi
export ONPC_RPM_SCRIPTLET=1
set -- remove
# RPM has no abort-remove callback. A read-only refusal can still encounter
# a committed grant retirement from a previous erase.
onpc_erase_stage=preflight
trap 'status=$?
    if [ "$status" -ne 0 ]; then
        /bin/sh /usr/share/oh-no-parent-control/lifecycle/postinst abort-remove "$onpc_erase_stage" || true
    fi
    exit "$status"' 0
'''),
        'postun': ('postrm', 'if [ "$1" -ne 0 ]; then exit 0; fi\nonpc_rpm_final_erase=1\n' + embedded_purge_phase(root)),
    }
    for name, (phase, prefix) in prefixes.items():
        # RPM expands macros even in scriptlets supplied through -f. These
        # files are literal shell/Python, including runtime RPM/DNF query
        # formats such as %{NAME}; none of their percent signs are spec macros.
        # Installed standalone lifecycle scripts above do not pass through RPM.
        source = '#!/bin/sh\nset -e\n' + prefix + scripts[phase]
        (output / f'rpm-{name}').write_text(source.replace('%', '%%'))
    source = '#!/bin/sh\nset -e\n' + embedded_fedora_policy(root, 'capture') + '\n'
    (output / 'rpm-pretrans').write_text(source.replace('%', '%%'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    debian = commands.add_parser('debian')
    debian.add_argument('--staging', type=Path, required=True)
    rpm = commands.add_parser('rpm')
    rpm.add_argument('--output', type=Path, required=True)
    standalone = commands.add_parser('standalone')
    standalone.add_argument('--distribution', choices=('ubuntu', 'fedora'), required=True)
    standalone.add_argument('--phase', choices=PHASES, required=True)
    standalone.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    if arguments.command == 'debian':
        expand_debian(ROOT, arguments.staging)
    elif arguments.command == 'rpm':
        rpm_scripts(ROOT, arguments.output)
    else:
        arguments.output.write_text(render(ROOT, arguments.distribution, arguments.phase).replace('#DEBHELPER#', ''))


if __name__ == '__main__':
    main()
