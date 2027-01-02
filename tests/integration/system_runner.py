#!/usr/bin/python3
"""Run installed-system pytest on the configured VM, resetting its retained snapshot.

Root host controller. No product installation command executes on the host.
All VM/storage operations are injectable; imports have no machine side effects.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext, ExitStack
from dataclasses import dataclass, replace
import fcntl
import hashlib
import importlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET

# Root runs must not create private bytecode caches in the developer checkout,
# including when this controller is invoked directly instead of through make.
if __name__ == '__main__':
    sys.dont_write_bytecode = True

import prepare_baseline as baseline
from system_case_ids import (BY_ID, UNBOUND_CASES, UPGRADE_HISTORIES, identity_for_case, parse_recording_ids,
                             validate_inventory)
from system_removal_ownership import OWNERSHIP_GROUPS
from system_removal_identity import IDENTITY_FILESYSTEM_GROUPS

ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = '/var/tmp/onpc-system-input'
TAG = 'onpc-system-run:'
QUALIFICATION_CASE = 'test_method_role_matrix[ListManagedUsers-parent1]'
QUALIFICATION_FAILURE = 'harness:qualification-failure'
REMOVAL_PHASES = ('removal', 'removed-rebooted', 'reinstalled-rebooted',
                  'purged-rebooted', 'purge-reinstalled-rebooted')
FIRST_CONFIGURE_CASE = 'test_first_configuration_interruption_retry'
FIRST_CONFIGURE_PHASES = ('first-configure', 'first-configure-rebooted')
PLASMA_REFRESH_CASE = 'test_plasma_native_pam_refresh'
PLASMA_REFRESH_PHASE = 'plasma-native-refresh'
PREVIOUS_POLICY_CASE = 'test_previous_package_policy_preservation'
PREVIOUS_POLICY_PHASES = ('previous-policy', 'installed', 'rebooted')
# This history uses the same old-package/update/reboot phases.
SAVED_GRANT_UPDATE_CASE = 'test_saved_grant_update'
PREVIOUS_HISTORY_CASES = (PREVIOUS_POLICY_CASE, SAVED_GRANT_UPDATE_CASE)
TRUSTED_FIXTURES_CASE = 'test_trusted_native_upgrade_fixtures'
TRUSTED_FIXTURES_PHASE = 'trusted-fixtures'
NATIVE_UPDATE_CASE = 'test_native_dependency_update_retained_session'
ENFORCEMENT_STARTUP_CASE = 'test_enforcement_startup_failure_recovery'
FIREFOX_ENTRY_CASE = 'test_firefox_hard_block_at_desktop_entry'
ENTRY_RETRY_CASE = 'test_broker_retries_app_blocks_after_entry'
ENTRY_ORDERING_CASE = 'test_desktop_entry_ordering'
GNOME_LOCK_CASE = 'test_gnome_lock_at_zero'
GNOME_LOCK_FAMILIES = ('ubuntu26.04-x86_64', 'fedora44-x86_64', 'fedora45-x86_64')
# System 334 sends one key once the guest has shown which of the child's screens takes it.
GNOME_LOCK_KEYS = {'gnome-lock-first-key': 'locked', 'gnome-lock-second-key': 'locked',
                   'gnome-lock-report-key': 'locked', 'gnome-lock-open-key': 'open'}
# These histories use the same native fixture and real child sign-ins.
ENTRY_PHASE_CASES = {ENTRY_RETRY_CASE: ('retry-child-login', 'retry-child-unlock'),
                     ENTRY_ORDERING_CASE: (
                         'ordering-child-cancelled', 'ordering-child-unobserved', 'ordering-child-renewal',
                         'ordering-child-login', 'ordering-child-expired', 'ordering-child-return',
                         'ordering-child-zero', 'ordering-child-granted'),
                     GNOME_LOCK_CASE: ('gnome-lock-child-login', 'gnome-lock-child-return', *GNOME_LOCK_KEYS)}
# Entries that start at a new greeter.
FRESH_ENTRIES = ('firefox-child-entry', 'retry-child-login', 'ordering-child-cancelled', 'ordering-child-renewal',
                 'ordering-child-login', 'gnome-lock-child-login')
# A Plasma greeter must refuse these right passwords. The value is
# `fixture_desktop_plan`'s last reading. The guest ends an `interrupted`
# attempt itself, so nothing is read after its password.
REFUSED_ENTRIES = {'ordering-child-cancelled': 'interrupted', 'ordering-child-unobserved': 'refused',
                   'ordering-child-renewal': 'refused', 'ordering-child-expired': 'refused',
                   'ordering-child-zero': 'time-denied'}
ENTRY_RETRY_PHASE = 'entry-retry'
ENFORCEMENT_STARTUP_PHASE = 'enforcement-startup'
BROKER_STARTUP_CASE = 'test_broker_policy_startup_failure_recovery'
BROKER_STARTUP_PHASE = 'broker-startup'
USAGE_CHECKPOINT_CASE = 'test_active_usage_checkpoint_retry'
USAGE_CHECKPOINT_PHASE = 'usage-checkpoint'
ATTACHED_ENTRY_PHASES = ('extension', 'extension-login', ENTRY_RETRY_PHASE, USAGE_CHECKPOINT_PHASE, 'startup')
SAVED_TIME_LOCK_CASE = 'test_saved_time_lock_before_capture'
SAVED_TIME_LOCK_PHASE = 'saved-time-lock'
SAVED_TIME_ORDINARY_PHASE = 'saved-time-lock-ordinary'
SAVED_TIME_LOCK_PHASES = (SAVED_TIME_LOCK_PHASE, SAVED_TIME_ORDINARY_PHASE)


@dataclass(frozen=True)
class History:
    case_id: str
    phases: tuple[str, ...]
    prerequisites: tuple[str, ...]
    start: str = 'baseline'
    package_format: str | None = None


PAM_CASE = 'test_pam_environment_installation_variants'
PAM_VARIANTS = ('plain', 'distro-profile', 'administrator-override', 'pending-vendor')
PAM_HISTORIES = tuple(
    History(f'{PAM_CASE}[{variant}]',
            (f'pam-{variant}', f'pam-{variant}-rebooted',
             f'pam-{variant}-configured-rebooted', f'pam-{variant}-removed-rebooted'), ())
    for variant in PAM_VARIANTS)
PAM_PHASES = tuple(phase for history in PAM_HISTORIES for phase in history.phases)


REMOVAL_HISTORIES = (
    History('test_remove_reboot_reinstall', REMOVAL_PHASES, ('installed', 'rebooted')),
    History('test_aborted_cleanup_rollback_retry', ('rollback', 'rollback-rearmed-rebooted'),
            ('rollback-installed', 'rollback-rebooted')),
    *(History(f'test_interrupted_finalization_retry[{variant}]',
              (variant, variant + '-retry-rebooted'),
              (variant + '-installed', variant + '-rebooted'))
      for variant in ('denial-publication', 'account-finalization')),
    *(History(f'test_ownership_refusal_retry[{group}]',
              tuple(phase for variant in variants
                    for phase in (variant if variant == group else variant + '-reinstalled-rebooted',
                                  variant + '-retry-rebooted')),
              (group + '-installed', group + '-rebooted'))
      for group, variants in OWNERSHIP_GROUPS.items()),
    *(History(f'test_identity_filesystem_refusal_retry[{group}]',
              tuple(phase for variant in variants
                    for phase in (variant if variant == group else variant + '-reinstalled-rebooted',
                                  variant + '-retry-rebooted')),
              (group + '-installed', group + '-rebooted'))
      for group, variants in IDENTITY_FILESYSTEM_GROUPS.items()),
    History('test_rpm_posterase_recovery',
            ('rpm-posterase', 'rpm-posterase-reinstalled-rebooted'),
            ('rpm-posterase-installed', 'rpm-posterase-rebooted'), package_format='rpm'),
)
REMOVAL_FAMILIES = {
    'test_ownership_refusal_retry': tuple(
        history.case_id for history in REMOVAL_HISTORIES
        if history.case_id.startswith('test_ownership_refusal_retry[')),
    'test_identity_filesystem_refusal_retry': tuple(
        history.case_id for history in REMOVAL_HISTORIES
        if history.case_id.startswith('test_identity_filesystem_refusal_retry[')),
}
ROLLBACK_PHASES = (*REMOVAL_HISTORIES[1].prerequisites, *REMOVAL_HISTORIES[1].phases)
PHASE_SEMANTICS = {phase: semantic for history in REMOVAL_HISTORIES[1:]
                   for phase, semantic in zip(history.prerequisites, ('installed', 'rebooted'))}
PHASE_ORDER = (TRUSTED_FIXTURES_PHASE, 'previous-policy', 'installed', 'rebooted', *FIRST_CONFIGURE_PHASES, *PAM_PHASES, *REMOVAL_PHASES,
               *(phase for history in REMOVAL_HISTORIES[1:]
                 for phase in (*history.prerequisites, *history.phases)),
               'authorization', 'enforcement', ENTRY_RETRY_PHASE, 'session', *SAVED_TIME_LOCK_PHASES,
               'extension', 'extension-login',
               USAGE_CHECKPOINT_PHASE, 'startup',
               ENFORCEMENT_STARTUP_PHASE, BROKER_STARTUP_PHASE, PLASMA_REFRESH_PHASE)
AREA_SOURCES = {
    'package': ROOT / 'tests/system/test_install_smoke.py',
    'removal': ROOT / 'tests/system/test_removal.py',
    'authorization': ROOT / 'tests/system/test_authorization.py',
    'enforcement': ROOT / 'tests/system/test_enforcement.py',
    'session': ROOT / 'tests/system/test_session_expiry.py',
    'extension': ROOT / 'tests/system/test_extension_monitor.py',
    'startup': ROOT / 'tests/system/test_extension_startup.py',
}
COMMON_SELECTED_INPUTS = (
    ('tests/fixtures/baseline_environment.py', 'baseline_environment.py'),
    ('tests/fixtures/baseline_assets.py', 'baseline_assets.py'),
    ('tests/fixtures/native_assets.py', 'native_assets.py'),
    ('tests/fixtures/native_trust.py', 'native_trust.py'),
    ('tests/integration/system_guest.py', 'system_guest.py'),
    ('tests/integration/product_logs.py', 'product_logs.py'),
    ('tests/integration/system_product_failures.py', 'system_product_failures.py'),
    ('tests/support/product_failure_journal.py', 'product_failure_journal.py'),
    ('tests/integration/guest_test_dependencies.py', 'guest_test_dependencies.py'),
    ('tests/integration/owned_commands.py', 'owned_commands.py'),
    ('tests/integration/guest/redact.py', 'guest/redact.py'),
    ('tests/system/pytest.ini', 'pytest.ini'),
    ('tools/regression_events.py', 'system_progress.py'),
)
KIOSK_ACTIVATION_CASE = 'test_kiosk_account_classification_survives_reboot'
KIOSK_AGENT_CASE = 'test_kiosk_agent_failure_recovery'
EXTENSION_MONITOR_CASE = 'test_child_extension_monitor_native_recovery'
EXTENSION_LOGIN_CASE = 'test_child_extension_login_unlock_recovery'
GRAPHICAL_EXPIRY_CASE = 'test_kiosk_expiry_graphical_runtime'
FOREGROUND_REVOKE_CASE = 'test_foreground_revocation'
PENDING_APPROVAL_CASE = 'test_expiry_during_pending_approval'
POLICY_ORDER_CASE = 'test_policy_changes_before_expiry'
SESSION_REPLACEMENT_CASE = 'test_session_replacement_before_expiry'
BROKER_CRASH_CASE = 'test_broker_crash_before_expiry'
BROKER_STOP_CASE = 'test_broker_stop_before_expiry'
BROKER_STALL_CASE = 'test_broker_stall_before_expiry'
TIMER_REPLACEMENT_CASE = 'test_timer_replacement_before_expiry'
LOCK_COMPLETION_CASE = 'test_secure_lock_completion'
LOCK_RETRY_CASE = 'test_transient_lock_recovery'
LOCK_OUTAGE_CASE = 'test_persistent_lock_outage'
PLASMA_POLICY_CASE = 'test_plasma_session_bus_policy'
PLASMA_EXPIRY_CASE = 'test_plasma_expiry_recovery'
PLASMA_BROKER_STOP_CASE = 'test_plasma_broker_stop'
PLASMA_CONFIRMATION_RETRY_CASE = 'test_plasma_confirmation_retry'
PLASMA_EXPIRY_FOCUSES = (PLASMA_BROKER_STOP_CASE, PLASMA_CONFIRMATION_RETRY_CASE)
PLASMA_EXPIRY_CASES = (PLASMA_EXPIRY_CASE, *PLASMA_EXPIRY_FOCUSES)
SDDM_STATION_CASE = 'test_sddm_station_recovery'
PLASMA_REPLACEMENT_CASE = 'test_plasma_replacement_timer_recovery'
PLASMA_PANEL_CASE = 'test_plasma_panel_activation_recovery'
PLASMA_SESSION_CASES = (PLASMA_POLICY_CASE, *PLASMA_EXPIRY_CASES, SDDM_STATION_CASE, PLASMA_REPLACEMENT_CASE,
                        PLASMA_PANEL_CASE)
PLASMA_SESSION_FAMILY = 'kubuntu26.04-x86_64'
# Fedora KDE runs these through Plasma Login Manager; the rest keep Kubuntu's SDDM bindings.
FEDORA_PLASMA_CASES = (PLASMA_POLICY_CASE, PLASMA_EXPIRY_CASE, SDDM_STATION_CASE, PLASMA_REPLACEMENT_CASE,
                       PLASMA_PANEL_CASE)
PLASMA_PROVIDERS = {b'sddm.service': 'sddm', b'plasmalogin.service': 'plasmalogin'}
PLASMA_ENTRY = 'guarded-plasma-desktop-entry'
GRAPHICAL_EXPIRY_CASES = (GRAPHICAL_EXPIRY_CASE, FOREGROUND_REVOKE_CASE, PENDING_APPROVAL_CASE,
                        POLICY_ORDER_CASE, SESSION_REPLACEMENT_CASE, BROKER_CRASH_CASE, BROKER_STOP_CASE,
                        BROKER_STALL_CASE, TIMER_REPLACEMENT_CASE, LOCK_COMPLETION_CASE, LOCK_RETRY_CASE,
                        LOCK_OUTAGE_CASE)
GRAPHICAL_EXPIRY_FAMILIES = (*GNOME_LOCK_FAMILIES, 'ubuntu26.10-x86_64')
PACKAGE_READINESS_CASES = ('test_installed_package',)
# Host entry/transport and the public observer's embedded source closure. Keep
# these identities separate from guest imports; no host module runs in the VM.
KIOSK_ACTIVATION_HOST_INPUTS = (
    'tests/integration/system_runner.py', 'tests/integration/system_case_ids.py',
    'tests/integration/system_snapshots.py',
    'tests/integration/vm_transport.py', 'tests/integration/watch_activity.py',
    'tools/watch_control.py',
    'tests/e2e/kiosk_entry.py', 'tests/e2e/ui_observations.py',
    'tests/e2e/private_artifacts.py',
    'tests/e2e/accessible_ui.py', 'tests/e2e/application_ui.py',
    'tests/e2e/session_control.py', 'tests/e2e/public_atspi.py',
    'tests/e2e/block_semantics.py', 'tests/e2e/feedback_formats.py',
    'tests/e2e/download_destination.py', 'tests/e2e/fixture_ui.py',
    'tests/support/application_ui.py',
    'common/oh_no_parent_control_ui/application_ui.py',
    'common/oh_no_parent_control_ui/application_ui_client.py', 'data/app.json',
    'tests/integration/test_account_password.py',
)
PHASE_DEPENDENCIES = {
    TRUSTED_FIXTURES_PHASE: (),
    'previous-policy': (),
    'installed': (),
    'rebooted': ('installed',),
    FIRST_CONFIGURE_PHASES[0]: (),
    FIRST_CONFIGURE_PHASES[1]: (FIRST_CONFIGURE_PHASES[0],),
    **{phase: history.phases[:index]
       for history in PAM_HISTORIES for index, phase in enumerate(history.phases)},
    **{phase: (*history.prerequisites, *history.phases[:index])
       for history in REMOVAL_HISTORIES
       for index, phase in enumerate(history.phases)},
    **{phase: history.prerequisites[:index] for history in REMOVAL_HISTORIES[1:]
       for index, phase in enumerate(history.prerequisites)},
    'authorization': (),
    'enforcement': (),
    ENTRY_RETRY_PHASE: (),
    'session': (),
    SAVED_TIME_LOCK_PHASE: (),
    SAVED_TIME_ORDINARY_PHASE: (SAVED_TIME_LOCK_PHASE,),
    'extension': (),
    'extension-login': (),
    USAGE_CHECKPOINT_PHASE: (),
    'startup': (),
    ENFORCEMENT_STARTUP_PHASE: (),
    BROKER_STARTUP_PHASE: (),
    PLASMA_REFRESH_PHASE: (),
}
PHASE_PREREQUISITES = {
    ENFORCEMENT_STARTUP_PHASE: ('retained-app-snapshot', 'owned-enforcement-readiness-fault'),
    BROKER_STARTUP_PHASE: ('retained-app-snapshot', 'owned-broker-policy-write-fault'),
    TRUSTED_FIXTURES_PHASE: ('genuine-earlier-package', 'previous-install-and-reboot',
                            'trusted-native-baseline-fixtures', 'fixture-passwords'),
    'previous-policy': ('genuine-earlier-package', 'previous-install-and-reboot',
                        'saved-child-policy-and-authenticated-grant', 'fixture-passwords'),
    'installed': ('accepted-baseline', 'exclusive-vm-lease', 'offline-bootstrap', 'package-install'),
    'rebooted': ('installed-phase', 'guest-reboot', 'boot-readiness'),
    FIRST_CONFIGURE_PHASES[0]: ('accepted-baseline', 'exclusive-vm-lease', 'offline-bootstrap',
                              'owned-configure-interruption-retry'),
    FIRST_CONFIGURE_PHASES[1]: ('first-configure-phase', 'guest-reboot', 'boot-readiness'),
    **{history.phases[0]: ('accepted-baseline', 'exclusive-vm-lease', 'offline-bootstrap',
                         'owned-pam-environment-installation') for history in PAM_HISTORIES},
    **{phase: (history.phases[index - 1] + '-phase', 'guest-reboot', 'boot-readiness')
       for history in PAM_HISTORIES for index, phase in enumerate(history.phases) if index},
    'removal': ('installed-phase', 'guest-reboot', 'native-enforcement-fixture'),
    'removed-rebooted': ('removal-phase', 'guest-reboot', 'desktop-health'),
    'reinstalled-rebooted': ('reinstall-phase', 'guest-reboot', 'boot-readiness'),
    'purged-rebooted': ('purge-phase', 'guest-reboot', 'desktop-health'),
    'purge-reinstalled-rebooted': ('purge-reinstall-phase', 'guest-reboot', 'boot-readiness'),
    **{history.prerequisites[0]:
       ('accepted-baseline', 'exclusive-vm-lease', 'offline-bootstrap', 'package-install')
       for history in REMOVAL_HISTORIES[1:]},
    **{history.prerequisites[1]: ('installed-phase', 'guest-reboot', 'boot-readiness')
       for history in REMOVAL_HISTORIES[1:]},
    **{history.phases[0]: ('installed-phase', 'guest-reboot', 'native-enforcement-fixture')
       for history in REMOVAL_HISTORIES[1:]},
    **{phase: (history.phases[index - 1] + '-phase',
               'guest-reboot', 'boot-readiness')
       for history in REMOVAL_HISTORIES[1:]
       for index, phase in enumerate(history.phases) if index},
    'authorization': ('retained-app-snapshot', 'authorization-accounts'),
    'enforcement': ('retained-app-snapshot', 'native-enforcement-fixture'),
    ENTRY_RETRY_PHASE: ('retained-app-snapshot', 'native-enforcement-fixture', 'fixture-passwords',
                        'fresh-child-login-and-retained-unlock'),
    'session': ('retained-app-snapshot',),
    SAVED_TIME_LOCK_PHASE: ('retained-app-snapshot', 'child-policy-fixture-and-second-reboot',
                            'guarded-child-desktop-entry'),
    SAVED_TIME_ORDINARY_PHASE: ('saved-time-lock-phase', 'guest-reboot', 'boot-readiness',
                                'guarded-child-desktop-entry'),
    'extension': ('retained-app-snapshot', 'gnome-monitor-fixture-and-second-reboot'),
    'extension-login': ('retained-app-snapshot', 'fresh-gdm-login-and-retained-unlock'),
    USAGE_CHECKPOINT_PHASE: ('retained-app-snapshot', 'gnome-monitor-fixture-and-second-reboot',
                             'owned-malcontent-checkpoint-gate'),
    'startup': ('retained-app-snapshot', 'offline-startup-fault-and-real-reboot'),
    PLASMA_REFRESH_PHASE: ('retained-app-snapshot', 'fixture-passwords', PLASMA_ENTRY),
}
require = baseline.require
Error = baseline.CaptureError

from owned_commands import (Commands, CommandError, cancellable, cancellation_requested,
                            cancellation_cleanup, check_cancellation, record_vm_cleanup, record_vm_failure,
                            CANCELLATION_CODES)


class EvidenceCommands(Commands):
    """Retain exact command provenance, excluding stdin and transport secrets."""

    def __init__(self, directory):
        super().__init__()
        self.evidence_path = Path(directory) / 'commands.json'
        self.records = []
        self._save()

    def _save(self):
        self.evidence_path.write_bytes(baseline.encode(self.records))

    def run(self, args, **kwargs):
        record = dict(sequence=len(self.records) + 1, argv=[str(item) for item in args],
                      timeout=kwargs.get('timeout', 120), check=kwargs.get('check', True),
                      exit_status=None)
        self.records.append(record)
        self._save()
        try:
            return super().run(args, **kwargs)
        finally:
            record['exit_status'] = self.last_returncode
            self._save()


watch_progress = None
selection_started_ns = None

from watch_activity import observed, operation


def log(stage):
    from watch_activity import event
    event(stage)
    print(f'check-system: [{stage}]', file=sys.stderr, flush=True)
    if watch_progress is not None:
        watch_progress.preparation_output(f'check-system: [{stage}]')


STAGE_NAMES = ('preparation', 'bootstrap', 'install', 'reboot', 'test',
               'collection', 'cleanup', 'finalization')
OUTCOME_NAMES = ('product', 'infrastructure', 'collection', 'cleanup')
HOST_EXECUTABLES = ('ssh', 'qemu-img', 'ssh-keygen', 'virt-customize',
                    'dpkg-deb', 'dpkg-query')

# These validators deliberately raise ValueError with fixed, nonsecret reasons.
# Preserve their actionable prerequisite failures without publishing arbitrary
# ValueError text from parsers, subprocess adapters or guest-controlled input.
PREREQUISITE_FAILURES = frozenset(
    'guest-tools:' + reason for reason in (
        'unsupported-os', 'unsupported-package-version', 'ambiguous-package-status',
        'missing-or-mismatched-package', 'package-not-configured')) | frozenset(
    'baseline:chinese-' + reason + '; run tools/prepare-vm' for reason in (
        'changed', 'locale-command', 'read-command', 'command-bound', 'locale-runtime',
        'parent', 'missing-file', 'file', 'release', 'selinux', 'package-status', 'missing-package',
        'font-table', 'font-format', 'font-faces', 'font-face', 'font-tables', 'font-cmap',
        'font-groups', 'font-group-order', 'font-coverage', 'unsupported-platform',
        'package-version', 'package-identity', 'package-bytes', 'locale',
        'catalogue-identity', 'translation-fallback', 'unowned-collision',
        'response-bound', 'response', 'receipt', 'receipt-platform', 'receipt-catalogue', 'receipt-files')) | {
    'guest-tools:missing-or-mismatched-package; run tools/prepare-vm on the host'}


def error_category(error):
    """Return only the runner's fixed public failure categories."""
    if isinstance(error, KeyboardInterrupt):
        return 'execution:interrupted'
    if isinstance(error, (Error, CommandError)):
        return str(error)
    evidence = sys.modules.get('private_artifacts')
    if evidence is not None and isinstance(error, evidence.EvidenceError):
        # This type's contract permits fixed codes only, never arbitrary text.
        return str(error)
    if isinstance(error, baseline.guest_contract.PreparationError):
        return error.category
    if type(error) is ValueError and str(error) in PREREQUISITE_FAILURES:
        return str(error)
    return 'unexpected-failure-or-interruption'


def package_format(guest):
    """Select from the verified baseline, never the VM's display name."""
    if guest.get('os_id') == 'ubuntu' or 'ubuntu_version' in guest:
        return 'deb'
    if guest.get('os_id') == 'fedora':
        return 'rpm'
    raise Error('guest:unsupported-package-platform')


def package_version(commands, package):
    argv = (['rpm', '-qp', '--queryformat', '%{VERSION}', str(package)]
            if package.suffix == '.rpm' else ['dpkg-deb', '-f', str(package), 'Version'])
    return commands.run(argv, merge_stderr=False).decode().strip()


def package_target(guest):
    """Bind the declared builder to the verified guest release before installation."""
    target = baseline.guest_contract.vm_config.selected().require_build_target()
    distribution = guest.get('os_id', 'ubuntu' if 'ubuntu_version' in guest else None)
    version = guest.get('version', guest.get('ubuntu_version'))
    require((distribution, version) == (target.distribution, target.version),
            'guest:configured-build-target-mismatch')
    return target


class RunLedger:
    """Accumulate monotonic stage timings and independent first-failure results."""

    def __init__(self, monotonic=time.monotonic):
        self.monotonic = monotonic
        self.durations = {name: 0.0 for name in STAGE_NAMES}
        self.outcomes = {name: {'outcome': 'not-run', 'category': None}
                         for name in OUTCOME_NAMES}
        self.first_failure_category = None
        self.recording_failure_reported = False
        self.non_cancellation_failure = False
        self.product_observations = []
        self.observation_blocked = None

    @contextmanager
    def measure(self, stage, *, operation=None):
        require(stage in self.durations, 'timing:unknown-stage')
        started = self.monotonic()
        detail = f' operation={operation}' if operation else ''
        log(f'timing:stage={stage}{detail} state=started')
        outcome = 'failed'
        try:
            yield
            outcome = 'finished'
        finally:
            duration = max(0.0, self.monotonic() - started)
            self.durations[stage] += duration
            log(f'timing:stage={stage}{detail} state={outcome} duration_seconds={duration:.3f}')

    def pass_outcome(self, name):
        require(name in self.outcomes, 'outcome:unknown-domain')
        if self.outcomes[name]['outcome'] != 'failed':
            self.outcomes[name] = {'outcome': 'passed', 'category': None}

    def fail_outcome(self, name, category):
        require(name in self.outcomes, 'outcome:unknown-domain')
        require(isinstance(category, str) and category, 'outcome:invalid-category')
        self.non_cancellation_failure |= name != 'infrastructure' or category not in CANCELLATION_CODES
        if name != 'infrastructure' or category not in CANCELLATION_CODES:
            record_vm_failure()
        # A later failure in the same domain must not replace its first failure.
        if self.outcomes[name]['outcome'] != 'failed':
            self.outcomes[name] = {'outcome': 'failed', 'category': category}
        if self.first_failure_category is None:
            self.first_failure_category = category
        if (not self.recording_failure_reported
                and (name != 'infrastructure' or category not in CANCELLATION_CODES)):
            self.recording_failure_reported = True
            from tools.vm_recording import report_failure
            report_failure()
        if name == 'cleanup':
            record_vm_cleanup(False)
        log(f'outcome:domain={name} outcome=failed category={category}')

    def data(self):
        return {
            'non_cancellation_failure': self.non_cancellation_failure,
            'stage_durations_seconds': {
                name: round(self.durations[name], 6) for name in STAGE_NAMES
            },
            'outcomes': {name: dict(self.outcomes[name]) for name in OUTCOME_NAMES},
        }

    def observation_is_sole_blocker(self):
        return (self.observation_blocked is not None and self.first_failure_category is None
                and self.outcomes['cleanup']['outcome'] == 'passed')


def record_caught_failure(ledger, error):
    """Classify a caught failure without losing an earlier domain diagnosis."""
    caught_category = error_category(error)
    if not any(ledger.outcomes[name]['outcome'] == 'failed'
               for name in ('product', 'collection', 'cleanup')):
        ledger.fail_outcome('infrastructure', caught_category)
    elif ledger.outcomes['infrastructure']['outcome'] == 'not-run':
        ledger.pass_outcome('infrastructure')
    return ledger.first_failure_category or caught_category


@dataclass(frozen=True)
class CaseExecution:
    phase: str
    area: str
    case_id: str
    prerequisite: bool


@dataclass(frozen=True)
class Selection:
    area: str | None
    test: str | None
    scope: str
    phases: tuple[str, ...]
    prerequisites: tuple[str, ...]
    executions: tuple[CaseExecution, ...]
    available: dict[str, tuple[str, ...]]
    qualification_failure: bool = False
    target_family: str | None = None

    def restrict(self, phases, executions, *, fresh_install):
        # A restored history needs only the prerequisites of its own cases.
        prerequisites = selection_prerequisites(phases, executions, self.target_family,
                                                 fresh_install=fresh_install)
        return replace(self, phases=phases, executions=executions, prerequisites=prerequisites)


def selection_prerequisites(phases, executions, target_family, *, fresh_install):
    prerequisites = ['accepted-baseline', 'exclusive-vm-lease', 'offline-bootstrap']
    for phase in phases:
        for item in PHASE_PREREQUISITES[phase]:
            if item not in prerequisites and not (fresh_install and item == 'retained-app-snapshot'):
                prerequisites.append(item)
    cases = {item.case_id for item in executions}
    if cases.intersection(GRAPHICAL_EXPIRY_CASES):
        prerequisites.append('one-shot-gdm-grant-fixture-and-second-reboot')
    plasma_family = (target_family == PLASMA_SESSION_FAMILY or
                     baseline.guest_contract.vm_config.is_fedora_kde_family(target_family))
    if cases.intersection(PLASMA_SESSION_CASES) or (
            plasma_family and cases.intersection((REMOVAL_HISTORIES[0].case_id, FIRST_CONFIGURE_CASE))):
        # These histories use guarded Plasma entry instead of GDM automatic sign-in.
        prerequisites.extend(('fixture-passwords', PLASMA_ENTRY))
    if any(item.area == 'authorization' and item.case_id != KIOSK_AGENT_CASE for item in executions):
        prerequisites.extend(('fixture-passwords', 'remote-ldap-nss-fixtures'))
    if KIOSK_AGENT_CASE in cases:
        prerequisites.extend(('fixture-passwords', 'actual-kiosk-agent-loss-and-recovery'))
    if FIREFOX_ENTRY_CASE in cases:
        prerequisites.extend(('fixture-passwords', 'preinstalled-firefox'))
    return tuple(dict.fromkeys(prerequisites))


def collect_area_cases(area, *, invoke=None):
    """Collect registered pytest IDs without running guest fixtures or VM code."""
    require(area in AREA_SOURCES, 'selection:unknown-area')
    source = AREA_SOURCES[area]
    command = [
        '/usr/bin/env',
        f'PYTHONPATH={ROOT / "tests/integration"}',
        'PYTEST_DISABLE_PLUGIN_AUTOLOAD=1',
        'PYTHONDONTWRITEBYTECODE=1',
        '/usr/bin/python3', '-m', 'pytest', '-c', str(ROOT / 'tests/system/pytest.ini'),
        '--noconftest', '--rootdir', str(ROOT / 'tests/system'), '--collect-only', '-q', str(source),
    ]
    try:
        output = (invoke or Commands().run)(command, timeout=60)
    except CommandError as error:
        raise Error(f'selection:collection-failed:{area}') from error
    prefix = source.name + '::'
    cases = tuple(line.removeprefix(prefix) for line in output.decode().splitlines()
                  if line.startswith(prefix))
    require(cases and len(cases) == len(set(cases)), f'selection:invalid-registry:{area}')
    try:
        validate_inventory({area: cases})
    except ValueError as error:
        raise Error('selection:unregistered-numeric-case-id') from error
    return cases


def case_phases(area, case_id):
    if area == 'enforcement' and case_id in ENTRY_PHASE_CASES:
        return (ENTRY_RETRY_PHASE,)
    if area == 'extension' and case_id == EXTENSION_LOGIN_CASE:
        return ('extension-login',)
    if area == 'extension' and case_id == USAGE_CHECKPOINT_CASE:
        return (USAGE_CHECKPOINT_PHASE,)
    if area == 'session' and case_id == SAVED_TIME_LOCK_CASE:
        return SAVED_TIME_LOCK_PHASES
    if area == 'removal':
        history = next((item for item in REMOVAL_HISTORIES if item.case_id == case_id), None)
        require(history is not None, 'selection:unregistered-removal-case')
        return history.phases
    if area in ('authorization', 'enforcement', 'session', 'extension', 'startup'):
        return (area,)
    package = {
        BROKER_STARTUP_CASE: (BROKER_STARTUP_PHASE,),
        ENFORCEMENT_STARTUP_CASE: (ENFORCEMENT_STARTUP_PHASE,),
        TRUSTED_FIXTURES_CASE: (TRUSTED_FIXTURES_PHASE,),
        PREVIOUS_POLICY_CASE: PREVIOUS_POLICY_PHASES,
        SAVED_GRANT_UPDATE_CASE: PREVIOUS_POLICY_PHASES,
        **{history.case_id: history.phases for history in PAM_HISTORIES},
        FIRST_CONFIGURE_CASE: FIRST_CONFIGURE_PHASES,
        PLASMA_REFRESH_CASE: (PLASMA_REFRESH_PHASE,),
        'test_installed_package': ('installed', 'rebooted'),
        'test_kiosk_account_classification_survives_reboot': ('installed', 'rebooted'),
    }
    require(case_id in package, 'selection:unregistered-package-case')
    return package[case_id]


def resolve_selection(area=None, test=None, *, inventories=None, qualification_failure=False,
                      fresh_install=False, target_package_format=None, recording_ids=None,
                      native_inputs=False, target_family=None):
    """Resolve an exact case or registered family and its phase prerequisites."""
    require(native_inputs is not True, 'selection:native-update-pending')
    require(test != NATIVE_UPDATE_CASE, 'selection:native-update-pending')
    require(recording_ids is None or area is test is None, 'selection:numeric-id-selector-conflict')
    require(area is None or area != '', 'selection:empty-area')
    require(test is None or test != '', 'selection:empty-test')
    require(area is None or area in AREA_SOURCES, 'selection:unknown-area')
    require(test is None or area is not None, 'selection:test-requires-area')
    try:
        identities = parse_recording_ids(recording_ids) if recording_ids is not None else ()
    except ValueError as error:
        raise Error(str(error)) from error
    require(not any(identity.numeric_id in UNBOUND_CASES for identity in identities),
            'selection:numeric-id-not-runnable')
    require(not qualification_failure or (area == 'authorization' and test == QUALIFICATION_CASE)
            or (len(identities) == 1 and identities[0].area == 'authorization'
                and identities[0].case_id == QUALIFICATION_CASE),
            'qualification:requires-allowlisted-case')
    if inventories is None:
        inventories = {name: collect_area_cases(name) for name in AREA_SOURCES}
    else:
        inventories = {name: tuple(cases) for name, cases in inventories.items()}
    require(set(inventories) == set(AREA_SOURCES), 'selection:incomplete-registry')
    # Focused histories stay out of ordinary system collection, which includes case 326.
    for focused in PLASMA_EXPIRY_FOCUSES:
        if (area, test) == ('session', focused) or any(identity.case_id == focused for identity in identities):
            inventories['session'] += (focused,)
    for name, cases in inventories.items():
        require(cases and len(cases) == len(set(cases)), f'selection:invalid-registry:{name}')
    require(all(identity.case_id in inventories.get(identity.area, ()) for identity in identities),
            'selection:numeric-id-not-runnable')

    require(target_package_format in (None, 'deb', 'rpm'), 'selection:invalid-package-format')
    incompatible_histories = {history.case_id for history in REMOVAL_HISTORIES
                             if target_package_format is not None and history.package_format
                             and history.package_format != target_package_format}
    if target_package_format == 'rpm':
        # This binding qualifies Ubuntu's ExecStartPost gate; Fedora's
        # independent oneshot remains outside its installed acceptance scope.
        incompatible_histories.add(ENFORCEMENT_STARTUP_CASE)
        incompatible_histories.add(BROKER_STARTUP_CASE)
        # Only the Ubuntu and Kubuntu images ship the Firefox Snap and
        # its enforcing per-command AppArmor profiles.
        incompatible_histories.add(FIREFOX_ENTRY_CASE)
    elif target_package_format == 'deb':
        incompatible_histories.add(PLASMA_REFRESH_CASE)  # Exercises RPM's file triggers.
    require(test not in incompatible_histories, 'selection:history-package-format-mismatch')
    require(not any(identity.case_id in incompatible_histories for identity in identities),
            'selection:history-package-format-mismatch')
    fedora_kde = baseline.guest_contract.vm_config.is_fedora_kde_family(target_family)
    if target_family is not None and target_family not in GRAPHICAL_EXPIRY_FAMILIES:
        require(test not in GRAPHICAL_EXPIRY_CASES and not any(
            identity.case_id in GRAPHICAL_EXPIRY_CASES for identity in identities),
            'selection:graphical-expiry-requires-gnome')
        incompatible_histories.update(GRAPHICAL_EXPIRY_CASES)
    if target_family is not None and target_family not in GNOME_LOCK_FAMILIES:
        # System 334 checks the stock policy of these GNOME releases.
        require(test != GNOME_LOCK_CASE and not any(
            identity.case_id == GNOME_LOCK_CASE for identity in identities),
            'selection:gnome-lock-requires-gnome')
        incompatible_histories.add(GNOME_LOCK_CASE)
    if target_family is not None and target_family != PLASMA_SESSION_FAMILY:
        restricted = tuple(case for case in (*PLASMA_SESSION_CASES, PLASMA_REFRESH_CASE)
                           if not (fedora_kde and case in (*FEDORA_PLASMA_CASES, PLASMA_REFRESH_CASE)))
        require(test not in restricted and not any(
            identity.case_id in restricted for identity in identities),
            'selection:plasma-session-requires-kubuntu')
        incompatible_histories.update(restricted)
    for name, cases in inventories.items():
        inventories[name] = tuple(case for case in cases if case not in incompatible_histories)

    family = REMOVAL_FAMILIES.get(test) if area == 'removal' else (
        tuple(history.case_id for history in PAM_HISTORIES)
        if area == 'package' and test == PAM_CASE else None)
    if family is not None:
        registered = tuple(case for case in inventories[area] if case.startswith(test + '['))
        require(family and set(registered) == set(family), 'selection:invalid-family-registry')
    elif test is not None and test not in inventories[area]:
        incompatible = any(test in cases for name, cases in inventories.items() if name != area)
        require(not incompatible, 'selection:incompatible-test')
        raise Error('selection:unknown-test')

    chosen_areas = tuple(AREA_SOURCES) if area is None else (area,)
    chosen = {name: inventories[name] for name in chosen_areas}
    if test is not None:
        chosen[area] = family if family is not None else (test,)
    if identities:
        selected = {(identity.area, identity.case_id) for identity in identities}
        chosen = {name: tuple(case for case in cases if (name, case) in selected)
                  for name, cases in chosen.items()}
        chosen = {name: cases for name, cases in chosen.items() if cases}
    if test is None and not identities and 'package' in chosen:
        # The system category schedules these separately with earlier-package
        # inputs. An explicit package pair adds only policy preservation here.
        upgrades = {BY_ID[identifier].case_id for identifier in UPGRADE_HISTORIES}
        if fresh_install:
            upgrades.remove(PREVIOUS_POLICY_CASE)
        chosen['package'] = tuple(case for case in chosen['package'] if case not in upgrades)
    trusted_fixtures = TRUSTED_FIXTURES_CASE in chosen.get('package', ())
    require(not trusted_fixtures or chosen == {'package': (TRUSTED_FIXTURES_CASE,)},
            'selection:trusted-fixtures-requires-isolated-history')
    require(SAVED_GRANT_UPDATE_CASE not in chosen.get('package', ()) or
            chosen == {'package': (SAVED_GRANT_UPDATE_CASE,)},
            'selection:saved-grant-update-requires-isolated-history')
    require(not fresh_install or not any(history.case_id in chosen.get('removal', ())
            for history in REMOVAL_HISTORIES[1:]), 'selection:recovery-requires-current-package')
    require(not fresh_install or FIRST_CONFIGURE_CASE not in chosen.get('package', ()),
            'selection:first-configure-requires-current-package')
    require(not fresh_install or ENFORCEMENT_STARTUP_CASE not in chosen.get('package', ()),
            'selection:enforcement-startup-requires-current-package')
    require(not fresh_install or BROKER_STARTUP_CASE not in chosen.get('package', ()),
            'selection:broker-startup-requires-current-package')
    require(not fresh_install or PLASMA_REFRESH_CASE not in chosen.get('package', ()),
            'selection:plasma-refresh-requires-current-package')
    require(not fresh_install or not any(history.case_id in chosen.get('package', ())
                                        for history in PAM_HISTORIES),
            'selection:pam-variants-require-current-package')

    terminal_phases = {phase for name, cases in chosen.items() for case in cases
                       for phase in case_phases(name, case)}
    dependencies = {phase for item in terminal_phases for phase in PHASE_DEPENDENCIES[item]}
    if fresh_install and not trusted_fixtures:
        dependencies.update(('installed', 'rebooted'))
    phases = tuple(phase for phase in PHASE_ORDER if phase in terminal_phases or
                   phase in dependencies)
    require(phases, 'selection:no-compatible-tests')

    executions = []
    for phase in phases:
        if phase in terminal_phases:
            for name, cases in chosen.items():
                for case in cases:
                    if phase in case_phases(name, case):
                        executions.append(CaseExecution(phase, name, case, False))
        readiness_owners = tuple(history for history in REMOVAL_HISTORIES
                                 if history.case_id in chosen.get('removal', ())
                                 and phase in history.prerequisites)
        if readiness_owners:
            # The history owns its fresh install/reboot witnesses and their
            # preparation time; retain prerequisite status and exact phases.
            executions.extend(CaseExecution(phase, 'removal', history.case_id, True)
                              for history in readiness_owners)
        elif phase not in terminal_phases:
            for case in inventories['package']:
                # Prerequisites establish package/reboot readiness. Full kiosk
                # migration and graphical entry belong to their selected history,
                # which already observes readiness without a duplicate ID 1.
                if case not in PACKAGE_READINESS_CASES:
                    continue
                if PHASE_SEMANTICS.get(phase, phase) in case_phases('package', case):
                    executions.append(CaseExecution(phase, 'package', case, True))

    available = {name: inventories[name] for name in chosen_areas}
    prerequisites = selection_prerequisites(phases, executions, target_family,
                                             fresh_install=fresh_install)
    return Selection(area, test, 'full' if area is None and recording_ids is None else 'partial', phases,
                     prerequisites, tuple(executions), available, qualification_failure, target_family)


def print_selection(selection, stream=None):
    """Print deterministic, host-safe scope information for operators."""
    if stream is None:
        stream = sys.stdout
    print('check-system selection:', file=stream)
    print('  mode: list-only (no root, artifacts, VM, or guest fixtures)', file=stream)
    print(f'  scope: {selection.scope}', file=stream)
    print('  purpose: ' + ('harness-qualification' if selection.qualification_failure
                          else 'product-tests'), file=stream)
    print('  area: ' + (selection.area or 'all'), file=stream)
    print('  test: ' + (selection.test or 'all'), file=stream)
    print('  vm-required-for-execution: yes', file=stream)
    print('  phases: ' + ','.join(selection.phases), file=stream)
    print('  prerequisites: ' + ','.join(selection.prerequisites), file=stream)
    for history in REMOVAL_HISTORIES:
        if history.package_format and any(item.case_id == history.case_id
                                          for item in selection.executions):
            print(f'  required-package-format: {history.case_id}={history.package_format}', file=stream)
    print(f'  expected-executions: {len(selection.executions)}', file=stream)
    for execution in selection.executions:
        kind = 'prerequisite' if execution.prerequisite else 'selected'
        identity = identity_for_case(execution.area, execution.case_id)
        suffix = f' [system-{identity.numeric_id}]' if identity else ''
        print(f'    {execution.phase}::{execution.case_id} [{kind}]{suffix}', file=stream)
    print('  unbound-identities (no executable binding):', file=stream)
    for numeric_id, (status, reason) in UNBOUND_CASES.items():
        print(f'    system-{numeric_id}: {status}; {reason}', file=stream)
    print('  available-selectors:', file=stream)
    for name, cases in selection.available.items():
        print(f'    {name}:', file=stream)
        for case in cases:
            identity = identity_for_case(name, case)
            suffix = f' [system-{identity.numeric_id}]' if identity else ''
            print(f'      {case}{suffix}', file=stream)


def resume_selection(selection, completed, *, fresh_install=False):
    """Omit completed independent cases; reconstruct lifecycle prerequisites."""
    identities = {item.phase + '::' + item.case_id for item in selection.executions}
    require(completed <= identities, 'selection:resume-inventory-changed')
    remaining = tuple(item for item in selection.executions
                      if item.phase + '::' + item.case_id not in completed)
    # A failed suite audit after the final case needs a real guarded attempt.
    remaining = remaining or selection.executions[-1:]
    dependencies = {phase for item in remaining for phase in PHASE_DEPENDENCIES[item.phase]}
    if fresh_install and any(item.area != 'package' for item in remaining):
        # Upgrade attempts reinstall from the baseline before dependent areas.
        dependencies.update(('installed', 'rebooted'))
    for item in remaining:
        if item.case_id in PREVIOUS_HISTORY_CASES:
            dependencies.update(PREVIOUS_POLICY_PHASES[:PREVIOUS_POLICY_PHASES.index(item.phase)])
    # A newly restored guest needs predecessors, never later lifecycle phases.
    # In particular, an installation case must not pull in removal histories
    # merely because they share that installation prerequisite.
    histories = {item.case_id for item in remaining}
    remaining = tuple(item for item in selection.executions
                      if item in remaining or (item.phase in dependencies and
                          ((item.prerequisite and (item.area != 'removal' or
                                                  item.case_id in histories)) or
                           item.case_id in histories or
                           (fresh_install and item.case_id in PACKAGE_READINESS_CASES))))
    phases = tuple(phase for phase in selection.phases if any(item.phase == phase for item in remaining))
    return selection.restrict(phases, remaining, fresh_install=fresh_install)


def announce_selection(selection):
    """Publish the resolved total before any VM work, including focused runs."""
    global selection_started_ns
    from tools.regression_events import emit
    selection_started_ns = time.monotonic_ns()
    emit('collection', total=len(selection.executions), nodeids=[
        item.phase + '::' + item.case_id for item in selection.executions])


def verify_history_target(selection, capture):
    """Check restricted histories against accepted guest provenance, not VM names."""
    if any(item.case_id in (ENFORCEMENT_STARTUP_CASE, BROKER_STARTUP_CASE)
           for item in selection.executions):
        require(package_format(capture.state['guest']) == 'deb',
                'selection:history-package-format-mismatch')
    for history in REMOVAL_HISTORIES:
        if history.package_format and any(item.case_id == history.case_id
                                          for item in selection.executions):
            require(package_format(capture.state['guest']) == history.package_format,
                    'selection:history-package-format-mismatch')


def isolated_xml(xml, expected_uuid, run, *, graphics_type='spice'):
    """Use the fixed guest disk and private test display and transport."""
    baseline.domain_layout(xml, expected_uuid)
    root = ET.fromstring(xml)
    require(not root.findall('{http://libvirt.org/schemas/domain/qemu/1.0}commandline'), 'guard:qemu-override')
    devices = root.find('devices')
    # Host filesystem backends are outside the guest disk/RAM snapshot boundary.
    # In particular, virtiofs backend state must not enter a reusable app snapshot.
    for name in ('filesystem', 'redirdev', 'channel', 'graphics', 'audio', 'sound', 'rng'):
        for node in devices.findall(name):
            devices.remove(node)
    require(graphics_type in ('spice', 'vnc'), 'guard:graphics-type')
    # Keep SPICE first for interactive viewers and their keyboard capture.
    # Automation uses a separate private VNC endpoint, selected by protocol.
    # SPICE uses host loopback for virt-manager's SSH tunnel; VNC has no listener.
    from baseline_guest import configure_clipboard
    configure_clipboard(root)
    if graphics_type == 'vnc':
        graphics = ET.SubElement(devices, 'graphics', type='vnc')
        ET.SubElement(graphics, 'listen', type='none')
    # Every lease has the same private output collector, including system and
    # maintenance work. Users receive copies, never this QEMU connection.
    from e2e_watch import display_endpoint
    display_endpoint(root)
    for name in ('serial', 'console'):
        require(all(node.get('type') == 'pty' for node in devices.findall(name)), 'guard:host-character-device')
    interfaces = devices.findall('interface')
    require(len(interfaces) == 1 and interfaces[0].get('type') == 'network' and
            interfaces[0].find('source').attrib == {'network': 'default'}, 'guard:network')
    for item in interfaces[0].findall('filterref'):
        interfaces[0].remove(item)
    for node in root.findall('description'):
        root.remove(node)
    ET.SubElement(root, 'description').text = TAG + run
    return ET.tostring(root, encoding='unicode')


def validate_private_vnc(root):
    """Keep VNC listener-free and SPICE restricted to host loopback."""
    displays = root.findall('devices/graphics')
    validate_observer(displays)
    # Retain legacy VNC-only layouts for recorded cleanup and recovery.
    if displays[0].get('type') == 'spice':
        validate_private_spice(displays[0])
        require(len(displays) == 3, 'guard:graphics-count')
        display = displays[1]
    else:
        display = displays[0]
    require(display.get('type') == 'vnc' and
            set(display.attrib) <= {'type', 'port', 'autoport'} and
            display.get('port', '-1') == '-1' and
            display.get('autoport', 'no') == 'no', 'guard:graphics-endpoint')
    require(len(display) == 1 and display[0].tag == 'listen' and
            display[0].attrib == {'type': 'none'} and len(display[0]) == 0,
            'guard:graphics-listener')


def validate_observer(displays):
    # Accept the previous VNC-only layout for durable interrupted-run recovery.
    require(len(displays) in (1, 2, 3), 'guard:graphics-count')
    if len(displays) == 3:
        require([display.get('type') for display in displays[:2]] == ['spice', 'vnc'],
                'guard:graphics-endpoint')
    if len(displays) >= 2:
        observer = displays[-1]
        require(observer.attrib == {'type': 'dbus', 'p2p': 'yes'} and
                len(observer) == 1 and observer[0].tag == 'gl' and
                observer[0].attrib == {'enable': 'no'} and len(observer[0]) == 0,
                'guard:graphics-observer-endpoint')


def validate_private_spice(display):
    """Require the clipboard-capable SPICE console on host loopback."""
    listener = display.find('listen')
    require(listener is not None and
            listener.attrib == {'type': 'address', 'address': '127.0.0.1'},
            'guard:graphics-listener')
    port = display.get('port', '-1')
    require(port == '-1' or (re.fullmatch(r'[0-9]{1,5}', port) is not None
                            and 1 <= int(port) <= 65535), 'guard:graphics-endpoint')
    require(display.get('type') == 'spice' and
            set(display.attrib) <= {'type', 'port', 'tlsPort', 'autoport', 'listen'} and
            display.get('listen', '127.0.0.1') == '127.0.0.1' and
            display.get('tlsPort', '-1') == '-1' and
            display.get('autoport') == 'yes', 'guard:graphics-endpoint')
    clipboard = display.find('clipboard')
    require(clipboard is not None and clipboard.attrib == {'copypaste': 'yes'},
            'guard:graphics-clipboard')
    require(len(display) == 3 and
            {child.tag: dict(child.attrib) for child in display} == {
                'listen': dict(listener.attrib), 'clipboard': dict(clipboard.attrib),
                'filetransfer': {'enable': 'no'}} and
            all(len(child) == 0 for child in display), 'guard:graphics-listener')


def validate_host_sharing(root, *, category='guard:host-sharing'):
    """Allow only the private display agent, including libvirt normalization.

    Channel-free layouts remain valid for recorded pre-change recovery.
    """
    require(not root.findall('devices/hostdev') and
            not root.findall('devices/redirdev'), category)
    channels = root.findall('devices/channel')
    require(len(channels) <= 1, category)
    if not channels:
        return
    channel = channels[0]
    require(channel.attrib == {'type': 'spicevmc'} and
            all(node.tag in ('target', 'alias', 'address') and len(node) == 0
                for node in channel) and
            len(channel.findall('target')) == 1 and
            len(channel.findall('alias')) <= 1 and
            len(channel.findall('address')) <= 1, category)
    target = channel.find('target')
    require(set(target.attrib) <= {'type', 'name', 'state'} and
            target.get('type') == 'virtio' and
            target.get('name') == 'com.redhat.spice.0' and
            target.get('state', 'disconnected') in ('connected', 'disconnected'), category)
    alias = channel.find('alias')
    require(alias is None or (set(alias.attrib) == {'name'} and
            re.fullmatch(r'channel[0-9]+', alias.get('name', '')) is not None), category)
    address = channel.find('address')
    require(address is None or (set(address.attrib) == {'type', 'controller', 'bus', 'port'} and
            address.get('type') == 'virtio-serial' and
            all(re.fullmatch(r'[0-9]+', address.get(key, '')) is not None
                for key in ('controller', 'bus', 'port'))), category)
    displays = root.findall('devices/graphics')
    require(bool(displays) and displays[0].get('type') == 'spice', category)
    validate_private_spice(displays[0])


class SourceView:
    """Retain disk checks and attest the owned running instance."""

    def __init__(self, source):
        self.source = source
        self.run = None
        self.domain_id = None
        self.graphics_type = 'spice'

    def snapshot(self):
        layout, off = self.source.snapshot()
        if self.run is not None:
            domain = self.source.connection.lookupByName(baseline.DOMAIN)
            root = ET.fromstring(domain.XMLDesc(0))
            require(len(root.findall('description')) == 1 and
                    root.findtext('description') == TAG + self.run, 'guard:run-identity')
            if self.graphics_type == 'vnc':
                validate_private_vnc(root)
            else:
                validate_observer(root.findall('devices/graphics'))
            validate_host_sharing(root)
            if not off:
                require(self.domain_id is not None and domain.ID() == self.domain_id, 'guard:domain-replaced')
        return layout, off

    def baseline(self):
        return self.source.baseline()


class Lease:
    """Serializes prepare-vm/system runners; durable state refuses interrupted ownership."""

    def __init__(self, source, commands, inspect, *, directory=None,
                 anchor=None, ledger=None, graphics_type='spice', finalize=None):
        self.source, self.commands, self.inspect = source, commands, inspect
        self.view = SourceView(source)
        self.view.graphics_type = graphics_type
        self.capture = baseline.Capture(self.view, commands, inspect, directory=directory, anchor=anchor)
        self.directory = self.capture.directory
        self.journal = self.directory / 'system-run.json'
        self.fd = None
        self.compatibility_fd = None
        self.state = None
        self.original_xml = None
        self.original_id = None
        self.mutated = False
        self.ledger = ledger
        # Trusted read/report callback, after the sole cleanup attempt and while
        # the lease is held. It must never restore or release this lease itself.
        self.finalize = finalize
        self.ownership_run = None
        self.watch = None
        self.watch_detached = False
        self.restored_by_callback = False
        self.shutdown_request = None
        self.product_log_capture = None
        self.live_probe = None
        self.repair_nodeid = None

    def set_probe_transport(self, transport):
        """Offer fixed diagnostics without granting a second VM checkout."""
        self.close_probe()
        try:
            from live_vm_probe import Server
            self.live_probe = Server(self, transport)
            # Register ownership before starting any worker. A cancelled start
            # leaves a closeable handle, including before Thread.start returns.
            self.live_probe.thread.start()
        except Exception:
            self.close_probe()
            log('vm-probe:unavailable')

    def close_probe(self):
        probe = self.live_probe
        if probe is not None:
            probe.close()
            self.live_probe = None

    @contextmanager
    def repair_failure(self, nodeid=''):
        from tools import repair_hold
        from owned_commands import cancellation_requested

        if os.environ.get(repair_hold.VARIABLE) != '1':
            yield
            return
        self.repair_nodeid = nodeid
        try:
            yield
        except Exception as error:
            if not isinstance(error, ProductObservationBlocked) and not cancellation_requested():
                from tools.regression_events import write_event
                try:
                    if self.state['phase'] == 'running' and not self.view.snapshot()[1]:
                        from live_vm_probe import held_commands
                        with held_commands(self) as poll:
                            write_event(sys.stdout, 'vm-repair-hold', nodeid=nodeid, active=True)
                            try:
                                while not cancellation_requested():
                                    poll()
                            finally:
                                write_event(sys.stdout, 'vm-repair-hold', nodeid=nodeid, active=False)
                except (Exception, KeyboardInterrupt):
                    pass  # Hold telemetry cannot replace the failed case.
            raise
        finally:
            self.repair_nodeid = None

    def save(self, phase):
        if self.capture.vm_ownership is not None:
            self.capture.vm_ownership.check_owner()
        self.state['phase'] = phase
        require(self.capture.private_directory() == self.capture.directory_identity, 'guard:directory-changed')
        fd, path = tempfile.mkstemp(prefix='.system-run-', dir=self.directory)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(baseline.encode(self.state))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(path, self.journal)
        baseline.sync_directory(self.directory)
        if phase == 'running':
            from standalone_product_failures import vm_started
            vm_started(self)
        log('stage:' + phase)

    @observed('Validating VM ownership and baseline')
    def __enter__(self):
        record_vm_cleanup(False)
        try:
            self.capture.directory_identity = self.capture.private_directory()
            self.compatibility_fd = baseline.compatibility_lock(self.directory)
            self.fd = baseline.open_controller_lock(self.capture.lock_path, vm_uuid=self.source.uuid)
            baseline.guest_contract.vm_config.require_online(baseline.guest_contract.vm_config.selected())
            baseline.identity(self.capture.lock_path, private=True, mode=0o600)
            baseline.bind_controller(self.commands, self.fd, self.compatibility_fd)
            from e2e_watch import begin
            begin(self)
            self.capture.state = self.capture.read_state()
            require(self.capture.state['phase'] == 'finalized', 'baseline:not-finalized')
            self.capture.require_idle_attempt()
            # A new preparation contract needs a deliberately accepted baseline.
            # Refuse before hashing, journal writes or snapshot mutation; cleanup
            # must not discover the incompatible marker only after restoration.
            require(self.capture.state['script_digest'] == self.capture.script_digest,
                    'baseline:preparation-outdated')
            require(not baseline.guest_contract.snap_enabled()
                    or self.capture.state['guest'].get('snap_prepared', True),
                    'baseline:snap-not-prepared; run tools/prepare-vm --mode auto')
            log('stage:baseline-verification')
            run = uuid.uuid4().hex
            self.ownership_run = run
            # Record metadata checks on refusal and interruption too, before
            # any VM mutation is permitted.
            with self.ledger.measure('preparation') if self.ledger else nullcontext():
                self.capture.begin_vm_ownership(self)
                require(self.capture.verify_snapshot(boundary='acquisition') ==
                        self.capture.state['proof'], 'baseline:changed')
            if self.journal.exists():
                baseline.identity(self.journal, private=True, mode=0o600)
                previous = baseline.parse_json(self.journal.read_bytes())
                require(previous.get('phase') == 'complete', 'state:interrupted-run; preserve state for recovery')
            self.original_xml = self.source.domain.XMLDesc(self.source.api.VIR_DOMAIN_XML_INACTIVE)
            self.original_id = self.source.domain.ID()
            require(not self.source.domain.autostart(), 'guard:autostart')
            # Validate isolation before creating state or shutting down a VM.
            self.test_xml = isolated_xml(self.original_xml, self.source.uuid, run,
                                         graphics_type=self.view.graphics_type)
            self.state = {'schema_version': 1, 'run': run, 'phase': 'validated',
                          'domain_uuid': self.source.uuid, 'domain_id': None,
                          'original_xml': self.original_xml,
                          'baseline_sha256': baseline.baseline_sha256(self.capture.state, self.directory)}
            self.save('validated')
            return self
        except BaseException:
            try:
                self.release()
            except BaseException:
                if self.ledger:
                    self.ledger.fail_outcome('cleanup', 'cleanup:lease-release-failed')
                log('cleanup:lease-release-failed')
            raise

    def guard(self, *, off=False):
        if self.capture.vm_ownership is not None:
            self.capture.vm_ownership.check_owner()
        self.capture.revalidate(off=off)
        require(self.source.baseline() == self.snapshot_xml, 'baseline:snapshot-metadata-changed')

    def verify_baseline(self):
        return self.capture.verify_snapshot()

    @property
    def attempt_released(self):
        return self.fd is None

    @observed('Preparing an isolated VM attempt')
    def prepare(self):
        self.snapshot_xml = self.source.baseline()
        # The initial shutdown is authorized for this identity-recorded source VM.
        self.save('shutdown-requested')
        self.source.shutdown(self.guard, requested=False)
        self.guard(off=True)
        self.save('restore-requested')
        self.mutated = True
        self.restore()
        check_cancellation()
        try:
            guest = self.inspect(Path(self.capture.state['source']['layout']['disk']),
                                 self.capture.state['script_digest'])
        except RuntimeError as error:
            # libguestfs can surface an interrupted inspection as a plain
            # RuntimeError. Keep typed guard and validation errors intact.
            if type(error) is RuntimeError:
                check_cancellation()
            raise
        require(guest == self.capture.state['guest'], 'baseline:guest-changed')
        check_cancellation()
        self.source.connection.defineXML(self.test_xml)
        self.view.run = self.state['run']
        self.guard(off=True)
        self.save('isolated')

    @contextmanager
    def snapshot_status(self, action, name):
        from tools.host_disk import operation as disk_operation
        progress = getattr(self, 'watch_progress', None) or watch_progress
        label = f'{action} snapshot "{name}"'
        with operation(label), progress.snapshot_operation(label) if progress is not None else nullcontext():
            # Metadata-only fingerprint publication also uses this footer,
            # before an isolated VM attempt exists. Its own capture guards
            # apply; only actual disk transitions need admission here.
            if action in ('Restoring', 'Taking', 'Deleting'):
                with disk_operation(label):
                    self.guard()
                    yield
            else:
                yield

    def restore(self):
        self.close_probe()
        # snapshot revert defaults to its saved shutoff state; never pass RUNNING.
        self.guard(off=True)
        snap = self.source.domain.snapshotLookupByName(self.capture.state['proof']['name'], 0)
        require(snap.getXMLDesc(0) == self.snapshot_xml, 'baseline:snapshot-metadata-changed')
        with self.snapshot_status('Restoring', self.capture.state['proof']['name']):
            self.guard(off=True)
            require(snap.getXMLDesc(0) == self.snapshot_xml, 'baseline:snapshot-metadata-changed')
            self.source.domain.revertToSnapshot(snap, 0)
        self.refresh_domain()
        self.view.run = None
        self.view.domain_id = None
        self.guard(off=True)
        self._recording_safe_after_shutdown()

    def _recording_safe_after_shutdown(self):
        """Caller has just proved this owned guest off; release its seals only."""
        from tools.vm_recording import capture_safe_after_shutdown
        capture_safe_after_shutdown(root=ROOT)

    def refresh_domain(self):
        # Revert changes the runtime instance without updating virDomain.ID().
        # Keep the journal's expected instance intact; refresh only the handle.
        domain = self.source.connection.lookupByUUIDString(self.source.uuid)
        require(domain.UUIDString() == self.source.uuid == self.state['domain_uuid'],
                'guard:domain-identity')
        self.source.domain = domain

    @observed('Starting the VM')
    def start(self):
        self.close_probe()
        self.shutdown_request = None
        self.product_log_capture = None
        if getattr(self, 'online_pending', False) is True:
            from online_snapshot import start
            require(self.online_bootstrap is not None, 'online-snapshot:bootstrap-required')
            self.online_pending = False
            return start(self)
        self.guard(off=True)
        # Retire the current ownership interval before the disk transition.
        # Metadata checks resume after the domain instance has been recorded.
        self.capture.retire_vm_ownership()
        self.save('start-requested')
        self.source.domain.create()
        self.view.domain_id = self.source.domain.ID()
        require(self.view.domain_id >= 0, 'start:identity-unavailable')
        self.state['domain_id'] = self.view.domain_id
        self.guard()
        if self.ownership_run is not None:
            self.capture.begin_vm_ownership(self)
        self.save('running')
        from e2e_watch import attach
        attach(self)

    @observed('Saving product logs before VM cleanup')
    @cancellation_cleanup()
    def collect_product_logs(self):
        """Consume the live transport once, before any destructive cleanup."""
        callback = self.product_log_capture
        self.product_log_capture = None
        if callback is None:
            return
        status = getattr(self.commands, 'last_returncode', None)
        try:
            self.guard()
            callback()
        except BaseException:
            # Evidence failure cannot prevent cleanup or replace the original
            # test failure. It remains a separate failed collection outcome.
            if self.ledger is not None:
                self.ledger.fail_outcome('collection', 'product-logs:capture-failed')
            log('product-logs:capture-failed')
        finally:
            self.commands.last_returncode = status

    @observed('Stopping the VM')
    def stop(self):
        """Stop the recorded instance without restoring between backend callbacks."""
        self.close_probe()
        self.guard()
        self.collect_product_logs()
        try:
            self.capture.retire_vm_ownership()
        except BaseException:
            # Metadata failure remains latched for final acceptance. Still
            # stop/restore our recorded guest if ownership is intact; a lost
            # VM lock instead makes the next guard refuse before any mutation.
            log('cleanup:metadata-check-failed')
        self.guard()
        if not self.view.snapshot()[1]:
            # Only the domain instance started and identity-recorded by this run.
            require(self.view.domain_id is not None, 'cleanup:unowned-domain')
            try:
                self.source.shutdown(self.guard, requested=False, request=self.shutdown_request)
            except Error as error:
                if str(error) != 'shutdown:timeout':
                    raise
                self.guard()
                self.source.domain.destroyFlags(0)
        self.guard(off=True)
        self._recording_safe_after_shutdown()

    @observed('Stopping the VM by restoring its baseline')
    def stop_by_restore(self):
        """Complete a graphical worker's off callback without an ACPI wait."""
        require(self.view.graphics_type == 'vnc', 'cleanup:graphics-required')
        self._restore_owned_instance()

    @observed('Restoring the recorded VM instance')
    def _restore_owned_instance(self):
        """Outer cleanup after proving the exact instance and baseline owner."""
        self.close_probe()
        self.guard()
        require(self.view.domain_id is not None and
                self.state['domain_id'] == self.view.domain_id,
                'cleanup:unowned-domain')
        self.collect_product_logs()
        from vm_internet import restore as restore_internet
        restore_internet(self)
        self.capture.retire_vm_ownership()
        self.guard()
        self.save('cleanup-requested')
        snap = self.source.domain.snapshotLookupByName(self.capture.state['proof']['name'], 0)
        require(snap.getXMLDesc(0) == self.snapshot_xml, 'baseline:snapshot-metadata-changed')
        with self.snapshot_status('Restoring', self.capture.state['proof']['name']):
            require(snap.getXMLDesc(0) == self.snapshot_xml, 'baseline:snapshot-metadata-changed')
            self.source.domain.revertToSnapshot(snap, self.source.api.VIR_DOMAIN_SNAPSHOT_REVERT_FORCE)
        self.refresh_domain()
        self.view.run = None
        self.view.domain_id = None
        self.guard(off=True)
        self._recording_safe_after_shutdown()
        self.restored_by_callback = True

    def close_watch(self):
        if self.watch is not None:
            observer = self.watch
            observer.close()
            self.watch = None

    @observed('Restoring the VM and verifying cleanup')
    def finish(self):
        self.close_probe()
        from vm_internet import restore as restore_internet
        restore_internet(self)
        if not self.mutated:
            self.save('complete')
            return
        if self.restored_by_callback:
            self.guard(off=True)
        else:
            self.save('cleanup-requested')
            self.stop()
            self.restore()
        self.delete_suite_snapshot()
        log('stage:restored-baseline-verification')
        if self.ownership_run is not None:
            self.capture.begin_vm_ownership(self)
        require(self.capture.verify_snapshot(boundary='restoration') ==
                self.capture.state['proof'], 'cleanup:baseline-changed')
        require(self.inspect(Path(self.capture.state['source']['layout']['disk']),
                             self.capture.state['script_digest']) == self.capture.state['guest'], 'cleanup:guest-changed')
        # Revert restores the snapshot's XML; restore the validated pre-run config.
        self.source.connection.defineXML(self.original_xml)
        self.capture.revalidate(off=True)
        self.save('complete')

    def delete_suite_snapshot(self):
        """Recovery may remove only the journaled E2E version, while off."""
        name = self.state.get('e2e_snapshot')
        if name is None:
            return
        require(isinstance(name, str) and
                re.fullmatch(r'onpc-(?:v[0-9]+(?:\.[0-9]+)*|[0-9][A-Za-z0-9.+:~\-]*)', name),
                'suite:invalid-snapshot-name')
        self.guard(off=True)
        if name in self.source.domain.snapshotListNames(0):
            with self.snapshot_status('Deleting', name):
                self.guard(off=True)
                self.source.domain.snapshotLookupByName(name, 0).delete(0)

    def release(self):
        self.close_probe()
        pending = None
        if self.capture.vm_ownership is not None:
            try:
                self.capture.vm_ownership.close()
            except BaseException as error:
                pending = error
        # A refused concurrent lease may share this command adapter. It must
        # not clear the active owner's inherited-lock reference.
        if self.fd is not None and self.commands.lock_fd == self.fd:
            baseline.bind_controller(self.commands, None, None)
        if self.fd is not None:
            try:
                baseline.close_controller_lock(self.fd)
            except BaseException as error:
                pending = pending if pending is not None else error
            finally:
                self.fd = None
        if self.compatibility_fd is not None:
            try:
                os.close(self.compatibility_fd)
            except BaseException as error:
                pending = pending if pending is not None else error
            finally:
                self.compatibility_fd = None
        try:
            if self.watch_detached and self.watch is not None:
                self.watch.detach()
                self.watch = None
            else:
                self.close_watch()
        except BaseException as error:
            pending = pending if pending is not None else error
        if pending is not None:
            raise pending
        if (self.state is not None and self.state.get('phase') == 'complete'
                and (self.ledger is None or self.ledger.outcomes['cleanup']['outcome'] != 'failed')):
            record_vm_cleanup(True)

    def recover_graphical_cleanup(self, *, recovery_instance=None):
        """Resume a recorded VNC cleanup, or verify an already restored off guest.

        No start, preparation or new baseline is allowed. An off guest either
        matches the restored original XML or the recorded pre-start isolation.
        """
        require(self.fd is None and self.view.graphics_type == 'vnc', 'recovery:invalid-lease')
        require(recovery_instance is None or
                (type(recovery_instance) is int and recovery_instance > 0),
                'recovery:invalid-instance')
        self._recover_recorded_cleanup(recovery_instance=recovery_instance)

    def recover_system_cleanup(self):
        """Resume recorded installed-system cleanup or verify its restored state."""
        require(self.fd is None and self.view.graphics_type == 'spice', 'recovery:invalid-lease')
        self._recover_recorded_cleanup()

    @observed('Validating and recovering the recorded VM attempt')
    def _recover_recorded_cleanup(self, *, recovery_instance=None):
        """Reacquire ownership and verify every saved identity before mutation."""
        try:
            self.capture.directory_identity = self.capture.private_directory()
            self.compatibility_fd = baseline.compatibility_lock(self.directory)
            self.fd = baseline.open_controller_lock(self.capture.lock_path, vm_uuid=self.source.uuid,
                                                    compute=False)
            baseline.identity(self.capture.lock_path, private=True, mode=0o600)
            baseline.bind_controller(self.commands, self.fd, self.compatibility_fd)
            self.capture.state = self.capture.read_state()
            require(self.capture.state['phase'] == 'finalized', 'baseline:not-finalized')
            baseline.identity(self.journal, private=True, mode=0o600)
            state = baseline.parse_json(self.journal.read_bytes())
            isolated = isinstance(state, dict) and (
                state.get('phase') == 'isolated' or
                (state.get('phase') == 'cleanup-requested' and state.get('domain_id') is None))
            require(isinstance(state, dict) and set(state) - {'e2e_snapshot', 'internet_isolation'} == {
                'schema_version', 'run', 'phase', 'domain_uuid', 'domain_id',
                'original_xml', 'baseline_sha256'} and state['schema_version'] == 1 and
                state['phase'] in (('start-requested', 'cleanup-requested')
                                  if recovery_instance is not None else
                                  ('running', 'cleanup-requested', 'isolated')) and
                isinstance(state['run'], str) and re.fullmatch(r'[0-9a-f]{32}', state['run']) and
                ((state['domain_id'] is None) if recovery_instance is not None else
                 ((isolated and state['domain_id'] is None) or
                  (not isolated and type(state['domain_id']) is int and state['domain_id'] >= 0))) and
                state['domain_uuid'] == self.source.uuid and
                state['baseline_sha256'] == baseline.baseline_sha256(self.capture.state, self.directory),
                'recovery:journal-identity')
            require('e2e_snapshot' not in state or (
                self.view.graphics_type == 'vnc' and isinstance(state['e2e_snapshot'], str) and
                re.fullmatch(r'onpc-(?:v[0-9]+(?:\.[0-9]+)*|[0-9][A-Za-z0-9.+:~\-]*)', state['e2e_snapshot'])),
                'recovery:snapshot-identity')
            maintenance = self.directory / 'vm-control.json'
            if os.path.lexists(maintenance):
                baseline.identity(maintenance, private=True, mode=0o600)
                owner = baseline.parse_json(maintenance.read_bytes())
                require(isinstance(owner, dict) and owner.get('run') != state['run'],
                        'recovery:maintenance-owned; use tools/test-vm stop')
            current_id = self.source.domain.ID()
            off = current_id == -1
            require(not self.source.domain.autostart() and
                    (current_id == recovery_instance if recovery_instance is not None else
                     off if isolated else (off or current_id == state['domain_id'])),
                    'recovery:domain-replaced-or-off')
            active_xml = self.source.domain.XMLDesc(0)
            restored_off = (off and state['phase'] != 'isolated' and
                            self.source.domain.XMLDesc(self.source.api.VIR_DOMAIN_XML_INACTIVE) ==
                            state['original_xml'])
            off_isolated = off and state['phase'] != 'isolated' and not restored_off
            if off_isolated:
                # The recorded guest is off but still has one isolated configuration.
                # Cleanup may already have been requested, or the attempt may still
                # be marked running because libvirtd or the host stopped first.
                # A split active/inactive configuration is not that guest.
                require(state['phase'] in ('running', 'cleanup-requested') and
                        self.source.domain.XMLDesc(self.source.api.VIR_DOMAIN_XML_INACTIVE) == active_xml,
                        'recovery:off-configuration-changed')
            if not restored_off:
                display_root = ET.fromstring(active_xml)
                displays = display_root.findall('devices/graphics')
                if self.view.graphics_type == 'vnc':
                    validate_private_vnc(display_root)
                else:
                    validate_observer(displays)
                    require(displays[0].get('type') == self.view.graphics_type,
                            'recovery:graphics-changed')
            self.original_xml = state['original_xml']
            require(baseline.domain_layout(self.original_xml, self.source.uuid) ==
                    baseline.recorded_layout(self.capture.state['source']['layout']), 'recovery:original-layout')
            isolated_xml(self.original_xml, self.source.uuid, state['run'],
                         graphics_type=self.view.graphics_type)
            self.state = state
            self.view.run = None if restored_off else state['run']
            self.view.domain_id = (None if off else recovery_instance
                                   if recovery_instance is not None else state['domain_id'])
            self.snapshot_xml = self.source.baseline()
            saved_memory_identity = (recovery_instance is not None or
                (self.view.graphics_type == 'vnc' and not off and
                 ET.fromstring(active_xml).findtext('description') != TAG + state['run']))
            if (saved_memory_identity or (off_isolated and state['domain_id'] is None and
                    ET.fromstring(active_xml).findtext('description') != TAG + state['run'])):
                # Interrupted online startup can restore the saved snapshot's
                # tag before recording the new attempt. The private snapshot
                # and isolation proof authorize the off guest's restoration.
                # A live guest also needs its recorded instance, or an
                # explicitly authorized observed ID.
                require(self.view.graphics_type == 'vnc' and
                        state['phase'] in ('running', 'start-requested', 'cleanup-requested'),
                        'guard:run-identity')
                from online_snapshot import recover_identity
                self.view.run = recover_identity(self)
            if off:
                self.guard(off=True)
            else:
                self.guard()
            require(self.capture.verify_snapshot(boundary='recovery') ==
                    self.capture.state['proof'], 'recovery:baseline-changed')
            from e2e_watch import begin, attach
            begin(self)
            if not off:
                attach(self)
            from vm_internet import restore as restore_internet
            restore_internet(self)
            if restored_off:
                # No domain mutation is authorized by the off-state branch.
                # Independently audit the restored guest and reconcile the
                # exact inactive configuration again before completing cleanup.
                require(self.inspect(Path(self.capture.state['source']['layout']['disk']),
                                     self.capture.state['script_digest']) ==
                        self.capture.state['guest'], 'recovery:guest-changed')
                self.guard(off=True)
                require(self.source.domain.ID() == -1 and
                        self.source.domain.XMLDesc(self.source.api.VIR_DOMAIN_XML_INACTIVE) ==
                        self.original_xml, 'recovery:off-configuration-changed')
                self.delete_suite_snapshot()
                self.save('complete')
                log('recovery:verified-restored-off')
                return
            if off_isolated:
                # The recorded instance is gone. Restore its outer baseline and
                # the original domain configuration. Never start or adopt it.
                self.restore()
                self.delete_suite_snapshot()
                require(self.capture.verify_snapshot(boundary='restoration') ==
                        self.capture.state['proof'], 'cleanup:baseline-changed')
                require(self.inspect(Path(self.capture.state['source']['layout']['disk']),
                                     self.capture.state['script_digest']) ==
                        self.capture.state['guest'], 'cleanup:guest-changed')
                self.source.connection.defineXML(self.original_xml)
                self.capture.revalidate(off=True)
                self.save('complete')
                log('recovery:restored-interrupted-off')
                return
            self.mutated = True
            if not off:
                # Recovery has no attempt-owned SSH transport, even when the
                # fresh run tag was recorded successfully. Use the shared
                # guarded outer restoration for this exact instance;
                # never send guest input or try to start it again.
                self.state['domain_id'] = self.view.domain_id
                self._restore_owned_instance()
            # An interrupted bootstrap may leave a never-started isolated
            # guest. The held lock, null instance ID, run-tagged configuration,
            # unchanged disk identities and full snapshot proof above authorize
            # only the existing outer restoration, never starting the guest.
            log('recovery:recorded-cleanup')
            self.finish()
        finally:
            self.release()

    @cancellation_cleanup()
    def __exit__(self, exc_type, exc_value, traceback):
        if (self.ledger and exc_type is not None
                and not isinstance(exc_value, ProductObservationBlocked) and
                all(self.ledger.outcomes[name]['outcome'] != 'failed'
                    for name in ('product', 'infrastructure', 'collection'))):
            self.ledger.fail_outcome('infrastructure', error_category(exc_value))
        pending = exc_value
        try:
            try:
                measurement = self.ledger.measure('cleanup') if self.ledger else nullcontext()
                with measurement:
                    self.finish()
                if self.ledger:
                    self.ledger.pass_outcome('cleanup')
            except BaseException as error:
                if self.ledger:
                    self.ledger.fail_outcome('cleanup', error_category(error))
                pending = pending if pending is not None else error
                log('cleanup:failed')
            # Also retain incomplete-cleanup evidence. Callback failure cannot
            # retry restoration, skip release, or replace an earlier failure.
            if self.finalize is not None:
                try:
                    with self.ledger.measure('finalization') if self.ledger else nullcontext():
                        self.finalize(self)
                except BaseException as error:
                    if self.ledger:
                        record_caught_failure(self.ledger, error)
                    pending = pending if pending is not None else error
                    log('finalization:failed')
        finally:
            try:
                self.release()
            except BaseException as error:
                if self.ledger:
                    self.ledger.fail_outcome('cleanup', 'cleanup:lease-release-failed')
                pending = pending if pending is not None else error
        if exc_type is None and pending is not None:
            raise pending


def check_tree(root):
    root = baseline.canonical(root)
    require(root.is_dir(), 'assets:directory')
    for path in root.rglob('*'):
        info = path.lstat()
        require(not path.is_symlink() and (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)),
                'assets:special-file')
    return root


def artifact_source(path):
    """Validate supplied inputs before creating run storage; never log paths."""
    require(path is not None, 'assets:directory-required')
    try:
        source = check_tree(path.resolve(strict=True))
    except FileNotFoundError as error:
        raise Error('assets:source-missing') from error
    except PermissionError as error:
        raise Error('assets:source-inaccessible') from error
    except OSError as error:
        raise Error('assets:source-unavailable') from error
    log('assets:source-validated')
    return source


def scenario_fixture_files(selection, *, target=None):
    """Finite comparison inputs still owned by installed engineering scenarios.

    PAM/enforcement/removal compare prepared mechanical bytes. Trusted histories
    additionally audit hard/soft and activity provenance, including its modules.
    Partial-termination checks use the trusted hard witness across all roles.
    These are scenario oracles, not the reusable fixture collection.
    """
    trusted = any(item.case_id in (TRUSTED_FIXTURES_CASE, PREVIOUS_POLICY_CASE)
                  for item in selection.executions)
    plasma_policy = any(item.case_id == PLASMA_POLICY_CASE for item in selection.executions)
    mechanical = trusted or plasma_policy or any(
        item.phase in PAM_PHASES or item.area in ('enforcement', 'removal')
        for item in selection.executions)
    files = ['fixtures/mechanical/onpc-test-application'] if mechanical else []
    if trusted:
        from tests.fixtures.native_assets import activity_sources
        files.extend(('fixtures/mechanical/identity-trusted-hard',
                      'fixtures/mechanical/identity-trusted-soft', *activity_sources()))
    elif plasma_policy:
        files.extend(('fixtures/mechanical/identity-trusted-hard',
                      'fixtures/mechanical/identity-trusted-soft'))
    elif any(item.case_id in ('test_partial_app_termination_retry', *ENTRY_PHASE_CASES)
             for item in selection.executions):
        files.append('fixtures/mechanical/identity-trusted-hard')
    elif target == 'fedora' and any(item.phase in PAM_PHASES or
                                    item.case_id in ('test_remove_reboot_reinstall',
                                                     'test_aborted_cleanup_rollback_retry',
                                                     'test_rpm_posterase_recovery',
                                                     'test_interrupted_finalization_retry[denial-publication]',
                                                     'test_interrupted_finalization_retry[account-finalization]',
                                                     *REMOVAL_FAMILIES['test_ownership_refusal_retry'],
                                                     *REMOVAL_FAMILIES['test_identity_filesystem_refusal_retry'])
                                    for item in selection.executions):
        files.append('fixtures/mechanical/identity-trusted-hard')
    return tuple(files)


def stage_asset_inventory(destination, manifest, *, package_only=False):
    if package_only:
        from build_test_artifacts import PACKAGE_INPUT_NAME, PACKAGE_INPUT_SCHEMA
        package = manifest['artifacts']['package']
        (destination / PACKAGE_INPUT_NAME).write_bytes(baseline.encode({
            'schema': PACKAGE_INPUT_SCHEMA, 'source': manifest['source'],
            **({'build_inputs': manifest['build_inputs']} if 'build_inputs' in manifest else {}),
            'artifacts': {'package': {'path': 'package' + Path(package['path']).suffix,
                                      'sha256': package['sha256']}},
            'installed_files_sha256': baseline.digest(destination / 'installed-files.json')}))
    inventory = {str(p.relative_to(destination)): baseline.digest(p)
                 for p in sorted(destination.rglob('*')) if p.is_file()
                 and p != destination / 'transfer-sha256.json'}
    (destination / 'transfer-sha256.json').write_bytes(baseline.encode(inventory))
    if package_only:
        # These are newly owned staging files. Privacy and upgrade admission
        # must not depend on the launcher's ambient umask.
        destination.chmod(0o700)
        for path in destination.rglob('*'):
            path.chmod(0o700 if path.is_dir() else 0o600)


def stage_assets(source, destination, commands, *, package_only=False, fixture_files=(),
                 catalogue_update=False):
    """Freeze user-built artifacts in root-private storage, then recheck all bytes."""
    sys.path.insert(0, str(ROOT / 'tools'))
    sys.path.insert(0, str(ROOT / 'tests/fixtures'))
    from build_test_artifacts import ArtifactError, verify, verify_package_target
    from build_test_applications import verify as verify_fixtures
    check_tree(source)
    require(type(catalogue_update) is bool and (not catalogue_update or package_only),
            'assets:catalogue-selection')
    if package_only:
        # Authenticate the original bundle, retaining package metadata and only
        # explicit scenario comparison inputs. Never retain the full collection.
        manifest = verify(source)
        fixtures = source / manifest['artifacts']['fixtures']['path']
        verify_fixtures(fixtures)
        package = source / manifest['artifacts']['package']['path']
        require(package.suffix in ('.deb', '.rpm'), 'assets:package-format')
        destination.mkdir(mode=0o700)
        shutil.copyfile(package, destination / ('package' + package.suffix))
        require(baseline.digest(destination / ('package' + package.suffix)) ==
                manifest['artifacts']['package']['sha256'], 'assets:package-changed')
        if catalogue_update:
            expected = json.loads((fixtures / 'SHA256SUMS.json').read_bytes())['files']
            for label in ('old', 'new'):
                relative = 'catalogue-packages/' + label + package.suffix
                require(relative in expected, 'assets:catalogue-input-required')
                target = destination / ('catalogue-' + label + package.suffix)
                shutil.copyfile(fixtures / relative, target)
                require(baseline.digest(target) == expected[relative], 'assets:fixture-changed')
        if fixture_files:
            fixture_inventory = json.loads((fixtures / 'SHA256SUMS.json').read_bytes())
            expected = fixture_inventory['files']
            require(fixture_inventory.get('algorithm') == 'sha256'
                    and isinstance(expected, dict)
                    and hashlib.sha256(json.dumps(expected, sort_keys=True,
                        separators=(',', ':')).encode('utf-8')).hexdigest() ==
                    manifest['artifacts']['fixtures']['sha256'],
                    'assets:fixture-inventory-changed')
            for relative in fixture_files:
                require(relative.startswith('fixtures/') and '..' not in Path(relative).parts,
                        'assets:fixture-selection')
                name = relative.removeprefix('fixtures/')
                require(name in expected, 'assets:fixture-selection')
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                shutil.copyfile(fixtures / name, target)
                require(baseline.digest(target) == expected[name], 'assets:fixture-changed')
    else:
        shutil.copytree(source, destination)
    check_tree(destination)
    if package_only:
        package = destination / ('package' + package.suffix)
    else:
        manifest = verify(destination)
        package = destination / manifest['artifacts']['package']['path']
        fixtures = destination / manifest['artifacts']['fixtures']['path']
        verify_fixtures(fixtures)
        require((fixtures / 'onpc-test-application.flatpak').is_file(), 'assets:fixture-bundle-missing')
        require(package.suffix in ('.deb', '.rpm'), 'assets:package-format')
        shutil.copyfile(package, destination / ('package' + package.suffix))
    target = baseline.guest_contract.vm_config.selected().require_build_target()
    try:
        verify_package_target(package, target, build_inputs=manifest.get('build_inputs'))
    except ArtifactError as error:
        raise Error('assets:package-build-target-mismatch:' + target.name) from error
    if package.suffix == '.rpm':
        raw = commands.run(['rpm', '-qp', '--queryformat',
            '[%{FILENAMES}\t%{FILEMODES}\t%{FILELINKTOS}\n]', str(package)], merge_stderr=False)
        entries = []
        for row in raw.decode().splitlines():
            path, mode, target = row.split('\t')
            require(path.startswith('/') and '..' not in Path(path).parts, 'assets:package-path')
            mode = int(mode)
            if stat.S_ISREG(mode) or stat.S_ISLNK(mode):
                entries.append({'path': path, 'kind': 'symlink' if stat.S_ISLNK(mode) else 'file',
                                'mode': stat.S_IMODE(mode), 'target': target})
            else:
                require(stat.S_ISDIR(mode), 'assets:package-special-file')
        require(entries, 'assets:empty-package')
        (destination / 'installed-files.json').write_bytes(baseline.encode(entries))
        stage_asset_inventory(destination, manifest, package_only=package_only)
        return manifest
    archive = commands.run(['dpkg-deb', '--fsys-tarfile', str(package)])
    import io
    entries = []
    with tarfile.open(fileobj=io.BytesIO(archive), mode='r:') as tar:
        for entry in tar:
            require(not Path(entry.name).is_absolute() and '..' not in Path(entry.name).parts, 'assets:package-path')
            if entry.isfile() or entry.issym():
                entries.append({'path': '/' + entry.name.removeprefix('./'),
                                'kind': 'file' if entry.isfile() else 'symlink',
                                'mode': entry.mode, 'target': entry.linkname})
            else:
                require(entry.isdir(), 'assets:package-special-file')
    (destination / 'installed-files.json').write_bytes(baseline.encode(entries))
    stage_asset_inventory(destination, manifest, package_only=package_only)
    return manifest


def stage_previous_assets(source, destination, commands, current, *, genuine=False,
                          package_only=False):
    """Bind an explicit prior package to the same platform as the current one."""
    options = {'package_only': True} if package_only else {}
    previous = stage_assets(source, destination, commands, **options)
    old_format = Path(previous['artifacts']['package']['path']).suffix
    new_format = Path(current['artifacts']['package']['path']).suffix
    require(old_format == new_format, 'assets:previous-package-format')
    require(previous['artifacts']['package']['sha256'] !=
            current['artifacts']['package']['sha256'], 'assets:identical-update-payload')
    upgrade_identity = None
    if genuine:
        from build_test_artifacts import verify_upgrade
        # Reuse the independently verified release/current pair validator after
        # freezing both inputs. No mutable input-parent layout is trusted.
        upgrade_identity = verify_upgrade(destination.parent, staged=True, repository=ROOT,
                                           **options)
    payload = destination.parent if genuine else destination.parent / 'input'
    shutil.copyfile(destination / ('package' + old_format),
                    payload / ('previous-package' + old_format))
    current['previous_package'] = {
        'sha256': previous['artifacts']['package']['sha256'], 'source': previous['source']}
    if upgrade_identity is not None:
        current['previous_package']['upgrade_identity'] = upgrade_identity
    (payload / 'previous-inputs.json').write_bytes(baseline.encode(current['previous_package']))
    if package_only:
        for name in ('previous-package' + old_format, 'previous-inputs.json'):
            (payload / name).chmod(0o600)


def stage_upgrade_assets(source, destination, commands, *, package_only=False):
    """Finite pinned-release/current binding; no arbitrary bundle interface."""
    from build_test_artifacts import verify_upgrade
    from provenance import snapshot
    before = snapshot(source)
    verify_upgrade(source, repository=ROOT)
    options = {'package_only': True} if package_only else {}
    manifest = stage_assets(source / 'current', destination, commands, **options)
    stage_assets(source / 'previous', destination / 'previous', commands, **options)
    require(snapshot(source) == before, 'assets:upgrade-source-changed')
    # These finite files are created by staging, rather than copied source
    # metadata. Make their privacy independent of the controller's umask.
    for root in (destination, destination / 'previous'):
        package = 'package' + Path(manifest['artifacts']['package']['path']).suffix
        for name in (package, 'installed-files.json', 'transfer-sha256.json'):
            (root / name).chmod(0o600)
    (destination / 'previous').chmod(0o700)
    inventory = {str(p.relative_to(destination)): baseline.digest(p)
                 for p in sorted(destination.rglob('*'))
                 if p.is_file() and p != destination / 'transfer-sha256.json'}
    (destination / 'transfer-sha256.json').write_bytes(baseline.encode(inventory))
    verify_upgrade(destination, staged=True, repository=ROOT, **options)
    return manifest


def stage_native_assets(source, destination, *, package_format,
                        baseline_provenance_sha256, selected_inputs_sha256):
    """Freeze the finite native pair inside an already owned attempt payload.

    This does not install a package or repair the baseline. The history owner
    must retain the returned binding and perform the separate guest preflight.
    """
    from tools.native_transaction_inputs import MANIFEST_NAME, stage
    from provenance import snapshot
    require(all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value)
                for value in (baseline_provenance_sha256, selected_inputs_sha256)),
            'assets:native-provenance-required')
    destination = Path(destination)
    snapshot(destination)
    require(baseline.digest(destination / 'selected-inputs.json') == selected_inputs_sha256,
            'assets:native-selection-mismatch')
    binding_path = destination / 'native-transaction-binding.json'
    intent_path = destination / '.native-transaction-binding-intent.json'
    source_snapshot = snapshot(Path(source))
    intent = {
        'schema_version': 1, 'package_format': package_format,
        'native_manifest_sha256': source_snapshot['files'].get(MANIFEST_NAME),
        'baseline_provenance_sha256': baseline_provenance_sha256,
        'selected_inputs_sha256': selected_inputs_sha256,
    }
    require(intent['native_manifest_sha256'] is not None, 'assets:native-manifest-required')
    from tools.native_transaction_inputs import publish_record
    if intent_path.exists():
        require(json.loads(intent_path.read_bytes()) == intent, 'assets:native-intent-mismatch')
    else:
        require(not binding_path.exists() and not (destination / 'native-transaction').exists(),
                'assets:native-unowned-staging')
        publish_record(intent_path, intent)
    # The staging owner rejects foreign partial trees and supports only its
    # identity-recorded interrupted copy. The attempt's normal cleanup owns it.
    native_directory = destination / 'native-transaction'
    if not native_directory.exists():
        native_directory.mkdir(mode=0o700)
    manifest = stage(Path(source), native_directory,
                     package_format=package_format)
    require(snapshot(Path(source)) == source_snapshot and
            baseline.digest(destination / 'native-transaction' / MANIFEST_NAME) ==
            intent['native_manifest_sha256'], 'assets:native-source-changed')
    if binding_path.exists():
        return verify_native_assets(destination, package_format=package_format,
            baseline_provenance_sha256=baseline_provenance_sha256,
            selected_inputs_sha256=selected_inputs_sha256)
    binding = {
        'schema_version': 1,
        'pair_id': manifest['pair_id'],
        'package_format': manifest['package_format'],
        'native_manifest_sha256': baseline.digest(
            destination / 'native-transaction' / MANIFEST_NAME),
        'baseline_provenance_sha256': baseline_provenance_sha256,
        'selected_inputs_sha256': selected_inputs_sha256,
    }
    # Atomic publication follows the same private bundle record owner.
    publish_record(binding_path, binding)
    return verify_native_assets(destination, package_format=package_format,
        baseline_provenance_sha256=baseline_provenance_sha256,
        selected_inputs_sha256=selected_inputs_sha256)


def verify_native_assets(destination, *, package_format,
                         baseline_provenance_sha256, selected_inputs_sha256):
    """Reverify frozen bytes and exact selection/baseline applicability, read-only."""
    from tools.native_transaction_inputs import MANIFEST_NAME, verify
    from provenance import snapshot
    require(all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value)
                for value in (baseline_provenance_sha256, selected_inputs_sha256)),
            'assets:native-provenance-required')
    destination = Path(destination)
    before = snapshot(destination)
    manifest = verify(destination / 'native-transaction', package_format=package_format)
    expected = {
        'schema_version': 1,
        'pair_id': manifest['pair_id'],
        'package_format': manifest['package_format'],
        'native_manifest_sha256': baseline.digest(
            destination / 'native-transaction' / MANIFEST_NAME),
        'baseline_provenance_sha256': baseline_provenance_sha256,
        'selected_inputs_sha256': selected_inputs_sha256,
    }
    require(baseline.digest(destination / 'selected-inputs.json') == selected_inputs_sha256,
            'assets:native-selection-mismatch')
    require(json.loads((destination / 'native-transaction-binding.json').read_bytes()) == expected,
            'assets:native-binding-mismatch')
    require(json.loads((destination / '.native-transaction-binding-intent.json').read_bytes()) ==
            {key: value for key, value in expected.items() if key != 'pair_id'},
            'assets:native-intent-mismatch')
    require(snapshot(destination) == before, 'assets:native-staged-inputs-changed')
    return expected


def stage_selected_inputs(selection, destination):
    """Freeze and identify only the test/helper files needed by this selection."""
    selected_areas = {execution.area for execution in selection.executions}
    inputs = [('Makefile', 'install-source/Makefile'), *COMMON_SELECTED_INPUTS]
    if selection.qualification_failure:
        inputs.append(('tests/integration/system_qualification.py', 'system_qualification.py'))
    if any(item.case_id in (EXTENSION_MONITOR_CASE, SAVED_TIME_LOCK_CASE,
                            FIREFOX_ENTRY_CASE, *ENTRY_PHASE_CASES, *PLASMA_SESSION_CASES)
           for item in selection.executions) or PLASMA_ENTRY in selection.prerequisites:
        # This stdlib-only command has its own guarded CLI. It does not import
        # its host observation adapter when run for one pinned desktop action.
        inputs.append(('tests/e2e/session_control.py', 'session-control'))
    if any(item.case_id == EXTENSION_MONITOR_CASE for item in selection.executions):
        inputs.append(('tests/support/application_ui.py', 'application_ui_support.py'))
    for area in AREA_SOURCES:
        if area not in selected_areas:
            continue
        inputs.append((str(AREA_SOURCES[area].relative_to(ROOT)), AREA_SOURCES[area].name))
    # Areas share transport/assertion helpers. Coalesce identical declarations
    # in stable order, but still refuse two different sources for one target.
    inputs = list(dict.fromkeys(inputs))
    require(len({target for _, target in inputs}) == len(inputs),
            'selection:duplicate-input-target')

    from guest_inputs import Bundle
    files = Bundle(ROOT, inputs).stage(destination)
    identity = {
        'schema_version': 1,
        'selection': {
            'scope': selection.scope,
            'area': selection.area,
            'test': selection.test,
            'qualification_failure': selection.qualification_failure,
            'phases': list(selection.phases),
            'executions': [
                {'phase': item.phase, 'area': item.area, 'case_id': item.case_id,
                 'prerequisite': item.prerequisite}
                for item in selection.executions
            ],
        },
        'files': files,
    }
    if USAGE_CHECKPOINT_PHASE in selection.phases:
        from guest_inputs import read

        source = 'tests/integration/usage_checkpoint_gate.c'
        code = read(ROOT, source)
        gate = destination / 'usage_checkpoint_gate.so'
        require(not gate.exists(), 'selection:duplicate-input-target')
        Commands().run(['/usr/bin/cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                        '-O2', '-fPIC', '-shared', '-x', 'c', '-', '-o', str(gate)],
                       input=code, timeout=60)
        identity['generated_files'] = {gate.name: {
            'sha256': baseline.digest(gate), 'sources': {source: hashlib.sha256(code).hexdigest()},
        }}
    if any(item.case_id in (EXTENSION_MONITOR_CASE, SAVED_TIME_LOCK_CASE,
                            *PLASMA_EXPIRY_CASES)
           for item in selection.executions):
        sys.path.insert(0, str(ROOT / 'tests/e2e'))
        from ui_observations import UI_PROGRAM_SOURCES, guest_ui_program
        # This is the shared observer's standalone embedded program, not a
        # second adapter. Bundle continues to own ordinary Python imports.
        adapter = destination / 'accessible_ui.py'
        require(not adapter.exists(), 'selection:duplicate-input-target')
        adapter.write_text(guest_ui_program())
        identity.setdefault('generated_files', {})['accessible_ui.py'] = {
            'sha256': baseline.digest(adapter),
            'sources': {path: baseline.digest(ROOT / path) for path in (
                'tests/e2e/accessible_ui.py', *UI_PROGRAM_SOURCES.values())},
        }
    if any(item.area == 'package' and item.case_id == KIOSK_ACTIVATION_CASE and not item.prerequisite
           for item in selection.executions):
        identity['host_files'] = kiosk_activation_host_inputs()
    if any(phase in selection.phases for phase in (ENFORCEMENT_STARTUP_PHASE, BROKER_STARTUP_PHASE)):
        identity.setdefault('host_files', {}).update({path: baseline.digest(ROOT / path) for path in (
            'tests/e2e/startup_observations.py', 'tests/e2e/private_artifacts.py')})
    if BROKER_STARTUP_PHASE in selection.phases:
        sys.path.insert(0, str(ROOT / 'tests/e2e'))
        from startup_observations import ENFORCEMENT
        adapter = destination / 'startup-enforcement.py'
        require(not adapter.exists(), 'selection:duplicate-input-target')
        adapter.write_text(ENFORCEMENT)
        identity.setdefault('generated_files', {})['startup-enforcement.py'] = {
            'sha256': baseline.digest(adapter),
            'sources': {'tests/e2e/startup_observations.py':
                        baseline.digest(ROOT / 'tests/e2e/startup_observations.py')}}
    if (any(phase in selection.phases for phase in ATTACHED_ENTRY_PHASES) or
            PLASMA_ENTRY in selection.prerequisites or
            any(item.case_id in (*GRAPHICAL_EXPIRY_CASES, SAVED_TIME_LOCK_CASE,
                                 KIOSK_AGENT_CASE, SAVED_GRANT_UPDATE_CASE, FIREFOX_ENTRY_CASE,
                                 *PLASMA_SESSION_CASES)
                for item in selection.executions)):
        # The graphical input manifest also validates its worker's deferred
        # imports, before the attached desktop observer is constructed.
        sys.path.insert(0, str(ROOT / 'tests/e2e'))
        from check_graphical_smoke import inputs as graphical_inputs
        identity['graphical_expiry_host_files'] = graphical_inputs()
    path = destination / 'selected-inputs.json'
    path.write_bytes(baseline.encode(identity))
    digest = baseline.digest(path)
    log(f'provenance:selected-inputs files={len(files)} sha256={digest}')
    return digest


def kiosk_activation_host_inputs():
    from guest_inputs import read
    return {source: hashlib.sha256(read(ROOT, source)).hexdigest()
            for source in KIOSK_ACTIVATION_HOST_INPUTS}


def observe_kiosk_activation(vm, lease, directory, selection, phase):
    """Extend only the declared continuous native activation history."""
    if not any(item.area == 'package' and item.case_id == KIOSK_ACTIVATION_CASE and not item.prerequisite
               for item in phase_executions(selection, phase)):
        return
    from kiosk_entry import observe_activation
    semantic = PHASE_SEMANTICS.get(phase, phase)
    inputs = json.loads((directory / 'input/selected-inputs.json').read_bytes())
    before = json.loads(vm.call(guest_command(lease.state['run'], 'activation-state', semantic)))
    if semantic == 'installed':
        vm.call(guest_command(lease.state['run'], 'prepare-activation-greeter'), timeout=150)
    lease.save('gdm-activation-' + phase)
    observed = observe_activation(vm, lease, semantic)
    after = json.loads(vm.call(guest_command(lease.state['run'], 'activation-state', semantic)))
    require(before == after and observed['boot_sha256'] == before['boot_sha256'],
            'kiosk-activation:boot-or-policy-changed')
    if semantic == 'rebooted':
        installed_phase = phase.removesuffix('rebooted') + 'installed'
        previous = json.loads((directory / ('guest-results/gdm-' + installed_phase + '.json')).read_bytes())
        require(previous['boot_sha256'] != observed['boot_sha256'],
                'kiosk-activation:boot-not-changed')
    observed['activation_state'] = after
    observed['host_files'] = inputs['host_files']
    output = directory / 'guest-results'
    output.mkdir(mode=0o700, exist_ok=True)
    (output / ('gdm-' + phase + '.json')).write_bytes(baseline.encode(observed))


def run_kiosk_activation(vm, lease, directory, selection, phase, ledger):
    """Keep assertion failures distinct from transport and input-safety failures."""
    from private_artifacts import EvidenceError
    try:
        observe_kiosk_activation(vm, lease, directory, selection, phase)
    except EvidenceError as error:
        # Recipient/boot/freshness refusals are harness safety failures. Public
        # product observations retain their own fixed actionable assertion code.
        domain = 'infrastructure' if str(error).startswith('kiosk-activation:') else 'product'
        ledger.fail_outcome(domain, error_category(error))
        raise
    except CommandError as error:
        domain = 'product' if vm.commands.last_returncode == 1 else 'infrastructure'
        ledger.fail_outcome(domain, 'kiosk-activation:guest-check-failed' if domain == 'product'
                            else error_category(error))
        raise
    except Error as error:
        domain = 'product' if str(error) == 'kiosk-activation:boot-or-policy-changed' else 'infrastructure'
        ledger.fail_outcome(domain, error_category(error))
        raise


@contextmanager
def mounted_guest(guestfs, lease, *, readonly=False, with_root=False):
    """Open the guarded offline disk; always close it before another writer."""
    lease.guard(off=True)
    disk = Path(lease.capture.state['source']['layout']['disk'])
    g = guestfs.GuestFS(python_return_dict=True)
    try:
        g.set_backend('direct')
        g.set_network(False)
        g.add_drive_opts(str(disk), format='qcow2', readonly=readonly)
        g.launch()
        roots = g.inspect_os()
        require(len(roots) == 1, 'bootstrap:guest-root')
        mounts = g.inspect_get_mountpoints(roots[0])
        for point in sorted(mounts, key=lambda v: (len(v), v)):
            (g.mount_ro if readonly else g.mount)(mounts[point], point)
        yield (g, roots[0]) if with_root else g
        if not readonly:
            g.sync()
    finally:
        g.close()
    lease.guard(off=True)


def retire_snapshot_payload(g, run):
    """Keep old fixture evidence outside the next attempt's executable input tree."""
    require(re.fullmatch(r'[0-9a-f]{32}', run or ''), 'bootstrap:payload-run')
    require(g.realpath('/var/tmp') == '/var/tmp' and not g.is_symlink(PAYLOAD),
            'bootstrap:payload-path')
    if not g.exists(PAYLOAD):
        return
    info = g.lstatns(PAYLOAD)
    require(stat.S_ISDIR(info['st_mode']) and info['st_uid'] == info['st_gid'] == 0
            and not stat.S_IMODE(info['st_mode']) & 0o022, 'bootstrap:payload-owner')
    # Snapshot creation and later cases can share one lease/run identity.
    previous = PAYLOAD + '-snapshot-' + run + '-' + uuid.uuid4().hex
    require(not g.exists(previous) and not g.is_symlink(previous),
            'bootstrap:payload-archive-exists')
    g.mv(PAYLOAD, previous)
    require(not g.exists(PAYLOAD) and g.exists(previous), 'bootstrap:payload-retirement')


@observed('Preparing the VM SSH transport and guest inputs')
def bootstrap(commands, lease, directory, guestfs, *, observation_only=False,
              snapshot_capture=False, environment_only=False, system_product_free=False,
              system_installed=False, e2e_installed=False, e2e_product_free=False):
    """Prepare SSH only on the reset, powered-off active disk via libguestfs."""
    require(type(snapshot_capture) is bool, 'fixtures:invalid-snapshot-capture')
    require(type(system_product_free) is bool, 'fixtures:invalid-system-product-free')
    require(type(system_installed) is bool, 'fixtures:invalid-system-installed')
    require(type(e2e_installed) is bool, 'fixtures:invalid-e2e-installed')
    require(type(e2e_product_free) is bool, 'fixtures:invalid-e2e-product-free')
    from system_fixture_preparation import qualified_guest, require_installed_restore, guest_target
    if e2e_product_free:
        require(observation_only and not any((system_installed, system_product_free,
                snapshot_capture, environment_only, e2e_installed))
                and guest_target(lease.capture.state['guest']) is not None
                and (getattr(lease, 'installed_name', None) is None or
                     getattr(lease, '_restored_name', None) == lease.capture.state['proof']['name'])
                and getattr(lease, 'online_pending', False) is False,
                'fixtures:e2e-product-free-target-not-qualified')
    if e2e_installed:
        require(not system_installed and not system_product_free and not snapshot_capture
                and not observation_only and not environment_only
                and guest_target(lease.capture.state['guest']) is not None
                and getattr(lease, 'installed_name', None) is not None
                and (getattr(lease, 'online_pending', False) is True
                     or getattr(lease, '_restored_name', None) == lease.installed_name),
                'fixtures:e2e-installed-target-not-qualified')
    require(not system_installed or (not system_product_free and not snapshot_capture
            and not observation_only and qualified_guest(lease.capture.state['guest'], installed=True)),
            'fixtures:system-installed-target-not-qualified')
    if system_installed:
        require_installed_restore(lease)
    require(not system_product_free or qualified_guest(lease.capture.state['guest']),
            'fixtures:system-product-free-target-not-qualified')
    require(type(environment_only) is bool and (not environment_only or observation_only),
            'fixtures:invalid-environment-observation')
    require(environment_only or snapshot_capture or system_product_free or system_installed or e2e_installed or e2e_product_free or
            lease.capture.state['guest'].get('fixture_boundary') != 'clean',
            'fixtures:runner-not-qualified-for-clean-snapshot')
    if getattr(lease, 'online_pending', False) is True:
        require(not observation_only, 'online-snapshot:installed-inputs-required')
        from online_snapshot import stage
        return stage(commands, lease, directory)
    lease.guard(off=True)
    key = directory / 'ssh-key'
    commands.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'onpc-system-test', '-f', str(key)])
    lease.save('ssh-bootstrap')
    with mounted_guest(guestfs, lease, with_root=True) as (g, root):
        os_id, version = baseline.guest_contract.inspected_release(g, root)
        require(not e2e_product_free or os_id == guest_target(lease.capture.state['guest']),
                'fixtures:e2e-product-free-target-not-qualified')
        require(not e2e_installed or os_id == guest_target(lease.capture.state['guest']),
                'fixtures:e2e-installed-target-not-qualified')
        require(not system_product_free or os_id == guest_target(lease.capture.state['guest']),
                'fixtures:system-product-free-target-not-qualified')
        require(not system_installed or os_id == guest_target(lease.capture.state['guest']),
                'fixtures:system-installed-target-not-qualified')
        package = directory / 'input' / ('package.rpm' if os_id == 'fedora' else 'package.deb')
        if not observation_only:
            require(package.is_file(), 'assets:package-platform-mismatch:' + os_id)
            target = package_target(lease.capture.state['guest'])
            require((os_id, version) == (target.distribution, target.version),
                    'guest:configured-build-target-mismatch')
        dependencies = baseline.guest_contract.guest_tools.versions(
            os_id, snap_prepared=baseline.guest_contract.snap_enabled(),
            fedora_kde=lease.capture.state['guest'].get('fedora_kde', False))
        if os_id in ('ubuntu', 'linuxmint'):
            baseline.guest_contract.guest_tools.verify_packages(g.read_file('/var/lib/dpkg/status').decode(),
                [name + '=' + version for name, version in dependencies.items()])
        if os_id == 'linuxmint':
            require(environment_only and observation_only, 'bootstrap:mint-maintenance-only')
        elif os_id == 'ubuntu':
            from chinese_language_assets import verify as verify_chinese
            verify_chinese(g)
            sources_path = '/etc/apt/sources.list.d/ubuntu.sources'
            sources = g.read_file(sources_path).decode()
            require(baseline.guest_contract.guest_tools.ubuntu_archive_sources(sources) == sources,
                    'bootstrap:archive-not-prepared')
            log('bootstrap:ubuntu-archive-https-ready')
        else:
            baseline.guest_contract.selinux_policy(g.read_file('/etc/selinux/config').decode())
            baseline.guest_contract.guest_tools.verify_fedora_packages(
                ((row['app2_name'], row['app2_version'])
                 for row in g.inspect_list_applications2(root)), expected=dependencies)
            from chinese_language_assets import verify as verify_chinese
            verify_chinese(g, os_id)
            log('bootstrap:fedora-tools-ready')
        marker = {'purpose': 'onpc-system-test', 'run': lease.state['run'],
                  'domain_uuid': lease.source.uuid,
                  'machine_id': g.read_file('/etc/machine-id').decode().strip(),
                  'host_machine_id': Path('/etc/machine-id').read_text().strip(),
                  'baseline_sha256': lease.state['baseline_sha256'],
                  'preparation_sha256': lease.capture.state['guest']['preparation_record_sha256'],
                  'selected_inputs_sha256': baseline.digest(
                      directory / 'input/selected-inputs.json')}
        if observation_only:
            marker['scope'] = 'graphical-observation-only'
        else:
            marker['package_sha256'] = baseline.digest(package)
            # A restored installation snapshot may contain helpers, bytecode
            # and assets removed from the new input manifest. Start fresh;
            # overwriting just the files still declared would retain them.
            retire_snapshot_payload(g, lease.state['run'])
        require(marker['machine_id'] != marker['host_machine_id'], 'bootstrap:host-identity')
        g.write('/etc/onpc-system-test.json', baseline.encode(marker))
        g.chown(0, 0, '/etc/onpc-system-test.json')
        g.chmod(0o600, '/etc/onpc-system-test.json')
        # OpenSSH is prepared in the clean baseline. Only this attempt's public
        # key is added, using the documented authorized_keys file interface.
        public_key = key.with_suffix('.pub').read_bytes()
        require(re.fullmatch(rb'ssh-ed25519 [A-Za-z0-9+/=]+(?: [^\r\n]*)?\n?', public_key),
                'bootstrap:public-key')
        root_accounts = [row.split(':') for row in g.read_file('/etc/passwd').decode().splitlines()
                         if row.startswith('root:')]
        require(len(root_accounts) == 1 and len(root_accounts[0]) == 7 and
                root_accounts[0][2:4] == ['0', '0'] and root_accounts[0][5] == '/root',
                'bootstrap:root-home')
        require(g.realpath('/root') == '/root', 'bootstrap:root-home')
        ssh_directory = '/root/.ssh'
        authorized = ssh_directory + '/authorized_keys'
        require(not g.is_symlink(ssh_directory) and not g.is_symlink(authorized),
                'bootstrap:ssh-path')
        if not g.exists(ssh_directory):
            g.mkdir(ssh_directory)
        ssh_info = g.lstatns(ssh_directory)
        require(stat.S_ISDIR(ssh_info['st_mode']) and ssh_info['st_uid'] == ssh_info['st_gid'] == 0,
                'bootstrap:ssh-directory')
        prior = b''
        if g.exists(authorized):
            info = g.lstatns(authorized)
            require(stat.S_ISREG(info['st_mode']) and info['st_uid'] == info['st_gid'] == 0
                    and info['st_nlink'] == 1 and g.filesize(authorized) <= 1024 * 1024,
                    'bootstrap:authorized-keys')
            prior = g.read_file(authorized)
        authorized_contents = prior.rstrip(b'\n') + (b'\n' if prior else b'') + public_key.rstrip(b'\n') + b'\n'
        g.chmod(0o700, ssh_directory)
        g.write(authorized, authorized_contents)
        g.chown(0, 0, authorized)
        g.chmod(0o600, authorized)
        if os_id == 'fedora':
            policy = baseline.guest_contract.selinux_policy(g.read_file('/etc/selinux/config').decode())
            paths = ['/etc/onpc-system-test.json', ssh_directory]
            # Match baseline preparation's supported mounted-guest setfiles
            # route when the host appliance lacks SELinux relabel support.
            if not g.feature_available(['selinuxrelabel']):
                require(g.is_file('/usr/sbin/setfiles'), 'bootstrap:selinux-setfiles-missing')
                g.command(['/usr/sbin/setfiles', '-m', policy, *paths])
            else:
                for path in paths:
                    g.selinux_relabel(policy, path)
    # Keep independent readback after sync/close; eliminate only the intervening
    # package-install appliance, not the post-write or host-key verification.
    with mounted_guest(guestfs, lease, readonly=True) as g:
        require(g.read_file('/etc/onpc-system-test.json') == baseline.encode(marker)
                and g.read_file(authorized) == authorized_contents, 'bootstrap:write-readback')
        for path, mode in ((authorized, 0o600), ('/etc/onpc-system-test.json', 0o600)):
            info = g.lstatns(path)
            require(stat.S_ISREG(info['st_mode']) and stat.S_IMODE(info['st_mode']) == mode
                    and info['st_uid'] == info['st_gid'] == 0, 'bootstrap:write-permissions')
        return baseline.read_ssh_host_public_key(g)


@observed('Waiting for the VM network address')
def address(source, timeout=300):
    """Wait on libvirt's DHCP lease list with a bounded event-loop timer."""
    deadline = time.monotonic() + timeout
    event = threading.Event()
    timer = source.api.virEventAddTimeout(500, lambda *_: event.set(), None)
    observed_count = 0
    try:
        while time.monotonic() < deadline:
            check_cancellation()
            interfaces = source.domain.interfaceAddresses(source.api.VIR_DOMAIN_INTERFACE_ADDRESSES_SRC_LEASE, 0)
            addresses = [a['addr'] for item in interfaces.values() for a in item.get('addrs', [])
                         if a['type'] == source.api.VIR_IP_ADDR_TYPE_IPV4]
            observed_count = len(addresses)
            if len(addresses) == 1:
                value = ipaddress.ip_address(addresses[0])
                require(value.is_private and not value.is_loopback, 'network:address')
                return str(value)
            event.wait(max(0, deadline - time.monotonic()))
            event.clear()
        check_cancellation()
        log(f'network:readiness-timeout ipv4-lease-count={observed_count}')
        raise Error('network:readiness-timeout')
    finally:
        source.api.virEventRemoveTimeout(timer)


def guest_command(run, *args):
    return ['env', f'ONPC_EXPECTED_RUN={run}', 'PYTHONDONTWRITEBYTECODE=1',
            '/usr/bin/python3', PAYLOAD + '/system_guest.py', *args]


def phase_executions(selection, phase):
    """Return the exact registered executions assigned to one guest phase."""
    require(phase in selection.phases, 'pytest:unselected-phase')
    executions = tuple(item for item in selection.executions if item.phase == phase)
    require(executions, 'pytest:empty-phase')
    return executions


def pytest_command(run, phase, selection, *, observe_faults=False):
    require(phase in PHASE_ORDER, 'pytest:phase')
    executions = phase_executions(selection, phase)
    selectors = [f'{PAYLOAD}/{AREA_SOURCES[item.area].name}::{item.case_id}' for item in executions]
    plasma_focuses = ','.join(item.case_id for item in executions if item.case_id in PLASMA_EXPIRY_FOCUSES)
    qualification = (['-p', 'system_qualification', '--onpc-qualification-failure']
                     if selection.qualification_failure and phase == 'authorization' else [])
    reveal_events = ['--capture=tee-sys'] if phase == SAVED_TIME_ORDINARY_PHASE else []
    return ['env', f'ONPC_EXPECTED_RUN={run}', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD=1',
            f'ONPC_SYSTEM_PHASE={PHASE_SEMANTICS.get(phase, phase)}',
            f'ONPC_SYSTEM_EXECUTION_PHASE={phase}',
            f'ONPC_PLASMA_EXPIRY_FOCUSES={plasma_focuses}',
            f'ONPC_PRODUCT_FAILURE_OBSERVATION={int(observe_faults)}',
            'ONPC_REGRESSION_EVENTS=1', f'ONPC_REGRESSION_PRIVATE={PAYLOAD}/results',
            f'PYTHONPATH={PAYLOAD}:/usr/lib/oh-no-parent-control/broker:/usr/lib/oh-no-parent-control',
            'PYTHONDONTWRITEBYTECODE=1', '/usr/bin/python3', '-m', 'pytest',
            '-c', PAYLOAD + '/pytest.ini', '--noconftest', '--rootdir', PAYLOAD,
            '--junitxml', f'{PAYLOAD}/results/{phase}.xml', '-q', '-x', '-p', 'system_progress',
            '-p', 'product_logs', '-p', 'system_product_failures',
            *qualification, *reveal_events, *selectors]


def junit_executions(path, phase):
    """Read exact registered execution identities from one pytest JUnit file."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError, ValueError) as error:
        raise Error(f'pytest:missing-or-invalid-junit:{phase}') from error
    sources = {path.stem: area for area, path in AREA_SOURCES.items()}
    executions = []
    for case in root.iter('testcase'):
        name = case.get('name')
        module = (case.get('classname') or '').rsplit('.', 1)[-1]
        require(module in sources and name, f'pytest:incorrect-test-identity:{phase}')
        executions.append((sources[module], name))
    require(executions, f'pytest:missing-tests:{phase}')
    return root, tuple(executions)


def reconcile_junit(directory, phase, selection):
    """Reject failed, skipped, missing, duplicate, or unexpected guest cases."""
    root, executed = junit_executions(directory / f'guest-results/{phase}.xml', phase)
    try:
        unhealthy = any(int(suite.get(key, '0')) != 0
                        for suite in root.iter('testsuite')
                        for key in ('errors', 'failures', 'skipped'))
    except ValueError as error:
        raise Error(f'pytest:missing-or-invalid-junit:{phase}') from error
    unhealthy = unhealthy or any(case.find(key) is not None
                                 for case in root.iter('testcase')
                                 for key in ('error', 'failure', 'skipped'))
    require(not unhealthy, f'pytest:failed-or-skipped-tests:{phase}')
    expected = tuple((item.area, item.case_id) for item in phase_executions(selection, phase))
    require(len(executed) == len(set(executed)) and set(executed) == set(expected),
            f'pytest:missing-extra-or-duplicate-tests:{phase}')
    return executed


def is_qualification_failure(directory, selection):
    """Recognize only the fixed fault with the complete, otherwise healthy scope."""
    if not selection.qualification_failure:
        return False
    try:
        for phase in selection.phases:
            if phase != 'authorization':
                reconcile_junit(directory, phase, selection)
        root, identities = junit_executions(directory / 'guest-results/authorization.xml',
                                           'authorization')
        if identities != (('authorization', QUALIFICATION_CASE),):
            return False
        failures = list(root.iter('failure'))
        return (len(failures) == 1 and
                failures[0].get('message') == 'Failed: ' + QUALIFICATION_FAILURE and
                next(root.iter('error'), None) is None and
                next(root.iter('skipped'), None) is None and
                all(int(suite.get('errors', '0')) == int(suite.get('skipped', '0')) == 0
                    and int(suite.get('failures', '0')) == 1
                    for suite in root.iter('testsuite')))
    except (Error, ValueError):
        return False


@observed('Capturing the VM screen after session diagnostics')
def capture_session_screen(lease, output):
    """Capture the already-owned VM after fixed session diagnostics complete.

    A fixed non-text modifier wakes the display after the foreground VT check.
    It cannot submit credentials or dismiss the lock. No caller-selected input
    is accepted; images remain in private test storage.
    """
    lease.guard()
    lease.source.domain.sendKey(lease.source.api.VIR_KEYCODE_SET_LINUX, 100, [42], 1, 0)
    lease.guard()
    time.sleep(1)
    lease.guard()
    output.mkdir(mode=0o700, exist_ok=True)
    stream = lease.source.connection.newStream(0)
    try:
        mime = lease.source.domain.screenshot(stream, 0, 0)
        require(mime in ('image/png', 'image/x-portable-pixmap'), 'session-capture:image-format')
        path = output / ('session-screen.png' if mime == 'image/png' else 'session-screen.ppm')
        size = 0
        with path.open('xb') as target:
            def receive(_stream, data, _opaque):
                nonlocal size
                size += len(data)
                require(size <= 32 * 1024 * 1024, 'session-capture:image-size')
                target.write(data)
                return 0
            stream.recvAll(receive, None)
        stream.finish()
        require(size > 0, 'session-capture:empty-image')
        lease.guard()
    except BaseException:
        stream.abort()
        raise


def run_pytest(vm, run, phase, selection, *, failures, on_output=None, observe_faults=False,
               hold=()):
    """Forward only registered test events; raw SSH output stays private."""
    from system_progress import Progress
    previous = getattr(vm.commands, 'progress', None)
    executions = phase_executions(selection, phase)
    progress = Progress(phase, executions, failures=failures, watch=watch_progress, hold=hold,
                        observation_sources={item.case_id: AREA_SOURCES[item.area].name
                                             for item in executions} if observe_faults else None)
    vm.commands.progress = progress
    # These histories invoke native package transactions inside pytest, beyond
    # the transport's explicit system_guest install/upgrade entry points. Keep
    # each finite invocation together; its guest threads share the admission.
    package_history = any(item.area == 'removal' or item.case_id in (FIRST_CONFIGURE_CASE, PLASMA_REFRESH_CASE)
                          or item.case_id.startswith(PAM_CASE + '[') for item in executions)
    timeout = {'session': 1800, 'extension': 1200, 'startup': 1200, ENTRY_RETRY_PHASE: 3000,
               ENFORCEMENT_STARTUP_PHASE: 1500, BROKER_STARTUP_PHASE: 900,
               PLASMA_REFRESH_PHASE: 3000}.get(phase, 900)
    if any(item.case_id == 'test_kiosk_execution_confinement' for item in executions):
        # The four installed PAM scopes include real expiry observations.
        timeout = 1800
    if any(item.case_id == FIREFOX_ENTRY_CASE for item in executions):
        timeout += 900  # Adds one real sign-in and cold browser starts.
    if (phase in (*FIRST_CONFIGURE_PHASES, *PAM_PHASES, 'previous-policy', TRUSTED_FIXTURES_PHASE)
            or any(phase in history.phases for history in REMOVAL_HISTORIES)):
        timeout = 2400
    from vm_transport import package_operation
    try:
        with package_operation(vm, 'Guest package lifecycle: ' + phase) if package_history else nullcontext():
            try:
                vm.call(pytest_command(run, phase, selection, observe_faults=observe_faults),
                        timeout=timeout, **({} if on_output is None else {'on_output': on_output}))
            except CommandError:
                # pytest stops after the blocked case. The exact observation
                # event distinguishes this from an unexpected interruption.
                if (progress.observations.get(progress.blocked) != 'blocked'
                        or vm.commands.last_returncode != 2):
                    raise
            if observe_faults and progress.blocked is None:
                progress.blocked = next((item.case_id for item in executions
                                         if item.case_id not in progress.completed
                                         or progress.observations.get(item.case_id) not in
                                            ('pass', 'fail')), None)
            return progress
    finally:
        vm.product_logs_per_case = (vm.commands.last_returncode in (0, 1)
                                    or progress.blocked is not None)
        vm.commands.progress.close()
        vm.commands.progress = previous


class ProductObservationBlocked(Error):
    """A case passed its assertions but could not establish fault coverage."""


class HistoryObservation:
    """Bind controller intervals to their real guest pytest executions."""

    def __init__(self, vm, ledger):
        self.vm = vm
        self.ledger = ledger
        self.active = None
        self.results = {}

    def start(self, execution, *, at_boot=False):
        if self.active is not None:
            if self.active[0] == execution:
                return
            self.close()
        from product_failure_observation import FailureObservation

        observer = FailureObservation(self.vm)
        self.active = execution, observer
        observer.start(at_boot=at_boot)

    def close(self):
        if self.active is None:
            return
        execution, observer = self.active
        self.active = None
        result = observer.finish()
        self.results.setdefault(execution, []).append(result)
        self.ledger.product_observations.append({
            'phase': execution.phase, 'case_id': execution.case_id, 'source': 'controller',
            'complete': result.complete, 'unexpected': len(result.unexpected),
            'spans': observer.observed_spans,
            'diagnostics': result.diagnostics,
        })
        for diagnostic in result.diagnostics:
            log(f'product-observation:{execution.phase}::{execution.case_id}: {diagnostic}')

    def verdict(self, phase, progress):
        blocked = None
        for execution, results in self.results.items():
            if execution.phase != phase:
                continue
            if any(result.unexpected for result in results):
                from system_case_ids import identity_for_event
                from tools.regression_events import write_event

                nodeid = phase + '::' + execution.case_id
                identity = identity_for_event(nodeid)
                self.ledger.fail_outcome('product', 'product-observation:unexpected-fault')
                write_event(sys.stdout, kind='failure', nodeid=nodeid,
                            case_id=identity.numeric_id, title=identity.title,
                            detail='Unexpected product fault during the system controller history.')
                raise Error('product-observation:unexpected-fault')
            if not all(result.complete for result in results):
                blocked = blocked or execution.case_id
        for case_id, outcome in progress.observations.items():
            self.ledger.product_observations.append({
                'phase': phase, 'case_id': case_id, 'source': 'pytest',
                'outcome': outcome or 'unavailable',
            })
        blocked = blocked or progress.blocked
        if blocked is not None:
            self.ledger.observation_blocked = phase + '::' + blocked
            log(f'product-observation:{self.ledger.observation_blocked}: required evidence unavailable')
            raise ProductObservationBlocked('product-observation:blocked')
        progress.release_finished()


def enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                          *, role='child', operation='fixture-desktop-entry', greeter='gdm', retained=False,
                          refused=None, station=None, plasma=None, actions=None, stop_before=None):
    """Enter a fixture desktop, or take one request-station or Plasma step, under the installed runner's live lease.

    `stop_before` ends the step when its plan reaches that stage, keeping the stages completed before it.
    """
    sys.path.insert(0, str(ROOT / 'tests/e2e'))
    from desktop_session import fixture_desktop_plan, fixture_plasma_plan, fixture_station_plan, run_attached
    from provenance import VerifiedInputs

    require(re.fullmatch(r'[a-z][a-z0-9-]*', operation) and fixture_context is not None
            and fixture_selection is not None and (station is None or not retained)
            and (station is None or plasma is None), 'fixture-desktop:attached-inputs')
    fixture_context['controller'].require_ready(fixture_context['receipt'])
    interrupted = refused == 'interrupted'
    plan = (fixture_station_plan(station, greeter) if station is not None
            else fixture_plasma_plan(plasma, greeter) if plasma is not None
            else fixture_desktop_plan(role, greeter, retained=retained,
                                      refused='refused' if interrupted else refused))
    if retained:
        from session_control import observe
        observe(vm, 'child-return-greeter' if greeter == 'gdm' else 'child-plasma-return-greeter')
    verified = VerifiedInputs(lease=lease, root=ROOT)
    output = directory / operation
    output.mkdir(mode=0o700)
    with ledger.measure('test', operation=operation):
        result = run_attached(output, lease, vm, ledger, plan,
            expected_inputs=verified.source_files, verified=verified, actions=actions,
            stop_before=plan.stages[-1] if interrupted else stop_before,
            progress=lambda stage, observed: log('stage:' + operation + '-' + stage))
    (output / 'result.json').write_bytes(baseline.encode(result))
    return result


def observe_graphical_expiry(vm, lease, directory, ledger, fixture_context, fixture_selection,
                             *, foreground_revoke=False, pending_approval=False, policy_order=False,
                             session_replacement=False, broker_crash=False, broker_stop=False, broker_stall=False,
                             timer_replacement=False, lock_completion=False, lock_retry=False,
                             lock_outage=False):
    """Extend system-282 under its existing lease, before PAM changes passwords."""
    sys.path.insert(0, str(ROOT / 'tests/e2e'))
    from types import SimpleNamespace
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    from natural_expiry import run_system_graphical_expiry
    from provenance import VerifiedInputs

    require(fixture_context is not None, 'expiry:fixture-context-required')
    fixture_context['controller'].require_ready(fixture_context['receipt'])
    verified = VerifiedInputs(lease=lease, root=ROOT)
    verified.fixture_selection = fixture_selection
    verified.fixture_prepared = {**fixture_context, 'subsets': ACTIVITY_SUBSETS,
                                 'caller': 'system-282'}
    context = SimpleNamespace(lease=lease, verified=verified,
        fixture_selection=fixture_selection, fixture_subsets=ACTIVITY_SUBSETS,
        fixture_caller='system-282')
    output = directory / 'graphical-expiry'
    output.mkdir(mode=0o700)
    def progress(stage, observed):
        log('stage:graphical-expiry-' + stage)
    result = run_system_graphical_expiry(output, lease, vm, ledger,
        expected_inputs=verified.source_files, progress=progress, context=context,
        foreground_revoke=foreground_revoke, pending_approval=pending_approval, policy_order=policy_order,
        session_replacement=session_replacement, broker_crash=broker_crash, broker_stop=broker_stop,
        broker_stall=broker_stall, timer_replacement=timer_replacement,
        lock_completion=lock_completion, lock_retry=lock_retry, lock_outage=lock_outage)
    (output / 'result.json').write_bytes(baseline.encode(result))


def observe_kiosk_agent(vm, lease, directory, ledger, fixture_context, fixture_selection):
    """Keep one actual station-agent fault and fresh approval in its system attempt."""
    sys.path.insert(0, str(ROOT / 'tests/e2e'))
    from types import SimpleNamespace
    from kiosk_agent_recovery import run
    from provenance import VerifiedInputs

    require(fixture_context is not None, 'kiosk-agent:fixture-context-required')
    fixture_context['controller'].require_ready(fixture_context['receipt'])
    manager = vm.call(['systemctl', 'show', '--property=Id', '--value',
                       'display-manager.service'], timeout=30).strip()
    require(manager in (*PLASMA_PROVIDERS, b'gdm.service', b'gdm3.service'),
            'kiosk-agent:unsupported-display-manager')
    provider = PLASMA_PROVIDERS.get(manager, 'gdm')
    verified = VerifiedInputs(lease=lease, root=ROOT)
    verified.fixture_selection = fixture_selection
    verified.fixture_prepared = fixture_context
    context = SimpleNamespace(lease=lease, verified=verified, fixture_selection=fixture_selection)
    output = directory / 'kiosk-agent'
    output.mkdir(mode=0o700)
    result = run(output, lease, vm, ledger, provider=provider, expected_inputs=verified.source_files,
        progress=lambda stage, observed: log('stage:kiosk-agent-' + stage), context=context)
    (output / 'result.json').write_bytes(baseline.encode(result))


def prepare_extension_parent(vm, lease, directory, ledger, fixture_context, fixture_selection):
    """Attach only long enough to enter the real parent desktop for pytest."""
    sys.path.insert(0, str(ROOT / 'tests/e2e'))
    from types import SimpleNamespace
    from extension_parent import prepare_parent_desktop
    from provenance import VerifiedInputs

    selected_inputs = json.loads((directory / 'input/selected-inputs.json').read_bytes())
    adapter = selected_inputs['generated_files']['accessible_ui.py']
    require(baseline.digest(directory / 'input/accessible_ui.py') == adapter['sha256'],
            'extension-parent:adapter-inputs-changed')
    require(fixture_context is not None, 'extension-parent:fixture-context-required')
    fixture_context['controller'].require_ready(fixture_context['receipt'])
    verified = VerifiedInputs(lease=lease, root=ROOT)
    verified.fixture_selection = fixture_selection
    verified.fixture_prepared = fixture_context
    context = SimpleNamespace(lease=lease, verified=verified)
    output = directory / 'extension-parent'
    output.mkdir(mode=0o700)
    def progress(stage, observed):
        log('stage:extension-parent-' + stage)
    result = prepare_parent_desktop(output, lease, vm, ledger,
        expected_inputs=verified.source_files, progress=progress, context=context)
    (output / 'result.json').write_bytes(baseline.encode(result))


def extension_monitor_preparation(vm, run, lease, directory, ledger,
                                  fixture_context, fixture_selection):
    """Admit the monitor histories' fresh child and deferred parent entries."""
    pending = b''
    requested = False

    def on_parent_request(data):
        nonlocal pending, requested
        pending += data
        while b'\n' in pending:
            line, pending = pending.split(b'\n', 1)
            if line != b'ONPC-EXTENSION-PARENT-PREPARE':
                continue
            require(not requested, 'extension-parent:duplicate-preparation-request')
            requested = True
            previous_progress = vm.commands.progress
            vm.commands.progress = None
            try:
                # Nested commands retain the same VM owner. Their output must
                # not enter the suspended pytest progress parser.
                from owned_commands import vm_operation
                with vm_operation():
                    prepare_extension_parent(vm, lease, directory, ledger,
                                             fixture_context, fixture_selection)
                    vm.call(['env', f'ONPC_EXPECTED_RUN={run}', 'PYTHONDONTWRITEBYTECODE=1',
                             '/usr/bin/python3', '-B', PAYLOAD + '/system_extension_monitor.py',
                             'parent-ready'], timeout=120)
            finally:
                vm.commands.progress = previous_progress
        require(len(pending) <= 1024 * 1024, 'extension-parent:preparation-output-bound')

    def enter_child(entry):
        enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                              operation=entry)

    return fixture_desktop_request(vm, run, enter_child,
        'extension-lifecycle-child-entry', 'extension-report-child-entry',
        'extension-source-restored-child-entry', 'extension-crash-child-entry',
        'extension-parent-stage-child-entry', then=on_parent_request)


def fixture_desktop_request(vm, run, enter_desktop, *operations, then=None, named=False):
    """Allow a selected pytest history to request its next guarded entry."""
    pending = b''
    remaining = iter(operations)
    allowed = {('ONPC-PLASMA-SESSION ' + action).encode(): action for action in operations} if named else {}
    prefix = b'ONPC-PLASMA-SESSION ' if named else b'ONPC-FIXTURE-DESKTOP-ENTRY'

    def on_output(data):
        nonlocal pending
        if then is not None:
            then(data)
        pending += data
        while b'\n' in pending:
            line, pending = pending.split(b'\n', 1)
            if not (line.startswith(prefix) if named else line == prefix):
                continue
            entry = allowed.pop(line, None) if named else next(remaining, None)
            require(entry is not None, 'fixture-desktop:unexpected-entry-request')
            previous_progress = vm.commands.progress
            vm.commands.progress = None
            try:
                from owned_commands import vm_operation
                with vm_operation():
                    enter_desktop(entry)
                    vm.call(['env', f'ONPC_EXPECTED_RUN={run}', 'PYTHONDONTWRITEBYTECODE=1',
                             '/usr/bin/python3', '-B', PAYLOAD + '/system_graphical_expiry.py',
                             'desktop-ready'], timeout=120)
            finally:
                vm.commands.progress = previous_progress
        require(len(pending) <= 1024 * 1024, 'fixture-desktop:request-output-bound')

    return on_output


def saved_time_lock_input(vm, lease):
    """Allow one curtain reveal and one focused Ignore input with fresh proofs."""
    pending = b''
    requested = set()
    prefix = b'ONPC-SAVED-TIME-IGNORE '

    def on_output(data):
        nonlocal pending
        pending += data
        while b'\n' in pending:
            line, pending = pending.split(b'\n', 1)
            if not line.startswith(prefix):
                continue
            binding = re.fullmatch(rb'(reveal|activate) ([0-9a-f]{64}) ([a-zA-Z0-9]{1,32}:[1-9][0-9]{0,9})',
                                   line[len(prefix):])
            require(binding is not None, 'saved-time-lock:invalid-input-request')
            intent, boot, desktop = (item.decode('ascii') for item in binding.groups())
            require(intent not in requested and (intent != 'reveal' or not requested),
                    'saved-time-lock:repeated-input-request')
            requested.add(intent)
            previous_progress = vm.commands.progress
            vm.commands.progress = None
            try:
                from owned_commands import vm_operation
                label = ('Revealing the locked child’s native time limit' if intent == 'reveal'
                         else 'Activating Ignore on the locked child’s desktop')
                with vm_operation(), operation(label):
                    lease.guard()
                    action = 'child-lock-native-ignore-ready'
                    proof = json.loads(vm.call(['/usr/bin/python3', '-I', PAYLOAD + '/accessible_ui.py',
                                               action, '', boot, desktop], timeout=25))
                    lock = proof.get('lock', {})
                    require(proof.get('operation') == action and proof.get('outcome') == 'passed',
                            'saved-time-lock:input-proof')
                    if intent == 'reveal':
                        require(lock.get('entry') in ('curtain', 'restriction'), 'saved-time-lock:reveal-proof')
                        key = 'up' if lock['entry'] == 'curtain' else None
                    else:
                        require(lock == {'entry': 'restriction', 'focused': True}, 'saved-time-lock:focus-proof')
                        key = 'return'
                    if key is not None:
                        from graphical_lease import send_vnc_key
                        send_vnc_key(lease, key)
            finally:
                vm.commands.progress = previous_progress
        require(len(pending) <= 1024 * 1024, 'saved-time-lock:input-output-bound')

    return on_output


def observe_extension_login(vm, lease, directory, ledger, fixture_context, fixture_selection):
    """Run one login/unlock history under the installed owner's live lease."""
    sys.path.insert(0, str(ROOT / 'tests/e2e'))
    from types import SimpleNamespace
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    from extension_login import run_login_recovery
    from provenance import VerifiedInputs

    require(fixture_context is not None, 'extension-login:fixture-context-required')
    fixture_context['controller'].require_ready(fixture_context['receipt'])
    verified = VerifiedInputs(lease=lease, root=ROOT)
    verified.fixture_selection = fixture_selection
    verified.fixture_prepared = {**fixture_context, 'subsets': ACTIVITY_SUBSETS, 'caller': 'system-301'}
    context = SimpleNamespace(lease=lease, verified=verified,
        fixture_selection=fixture_selection, fixture_subsets=ACTIVITY_SUBSETS, fixture_caller='system-301')
    output = directory / 'extension-login'
    output.mkdir(mode=0o700)
    def progress(stage, observed):
        log('stage:extension-login-' + stage)
    result = run_login_recovery(output, lease, vm, ledger,
        expected_inputs=verified.source_files, progress=progress, context=context)
    (output / 'result.json').write_bytes(baseline.encode(result))


def verify_enforcement_recovery(vm, directory):
    sys.path.insert(0, str(ROOT / 'tests/e2e'))
    from startup_observations import ENFORCEMENT, TRANSPORT_SECONDS, parse_enforcement

    observed = parse_enforcement(vm.call(['/usr/bin/python3', '-c', ENFORCEMENT], timeout=TRANSPORT_SECONDS))
    fault = json.loads(vm.call(['cat', PAYLOAD + '/results/enforcement-startup.json']))
    require(observed['boot_sha256'] == fault['boot_sha256'] and
            observed['policy_started_us'] > fault['refused_us'],
            'enforcement-startup:recovery-not-after-fault')
    (directory / 'enforcement-startup.json').write_bytes(baseline.encode({**fault, 'recovery': observed}))


def verify_broker_startup_recovery(vm, directory):
    sys.path.insert(0, str(ROOT / 'tests/e2e'))
    from startup_observations import BROKER, TRANSPORT_SECONDS, parse_broker, parse_enforcement

    fault = json.loads(vm.call(['cat', PAYLOAD + '/results/broker-startup.json']))
    gates = {key: parse_enforcement(fault[key].encode()) for key in ('before', 'during', 'after')}
    recovered = parse_broker(vm.call(['/usr/bin/python3', '-c', BROKER], timeout=TRANSPORT_SECONDS))
    require(gates['before'] == gates['during'] == gates['after'] and
            recovered['boot_sha256'] == gates['before']['boot_sha256'] and
            recovered['started_ns'] > fault['refused_ns'] and
            all(fault[key] is True for key in (
                'owned_fault_removed', 'accounts_unchanged', 'parent_query_recovered')),
            'broker-startup:recovery-or-independent-gate-unverified')
    (directory / 'broker-startup.json').write_bytes(
        baseline.encode({**fault, 'login_gate': gates, 'recovery': recovered}))


def installed_run(vm, lease, directory, selection, ledger=None, *, already_installed=False,
                  fixture_selection=None, preparation_only=False, preparation_observer=None,
                  snapshot_history=None):
    ledger = ledger or RunLedger()
    # Report product steps without replacing the lease's running lifecycle
    # state. Fixture readiness and interrupted-run recovery require that state;
    # only actual VM lifecycle transitions may change it through lease.save().
    # This engineering seam executes the real bootstrap boundary and returns
    # before payload upload, package input, phase execution or guest collection.
    # Its observer runs under the caller's live lease for independent audits.
    guest = lease.capture.state['guest']
    clean = isinstance(guest, dict) and guest.get('fixture_boundary') == 'clean'
    graphical_expiry = any(item.case_id in GRAPHICAL_EXPIRY_CASES
                           for item in selection.executions)
    plasma_cases = [item.case_id for item in selection.executions
                    if item.case_id in PLASMA_SESSION_CASES]
    # These histories have different entitlement/order witnesses. The public
    # attempt planner restores for each case; never credit one history to the other.
    require(sum(item.case_id in GRAPHICAL_EXPIRY_CASES
                for item in selection.executions) <= 1,
            'selection:separate-graphical-expiry-histories')
    require(not plasma_cases or len(phase_executions(selection, 'session')) == 1,
            'selection:separate-plasma-session-histories')
    fixture_context = None
    history = snapshot_history or HistoryObservation(vm, ledger)
    history.vm = vm
    previous = [directory / 'input' / ('previous-package.' + extension)
                for extension in ('deb', 'rpm')]
    has_previous = any(path.exists() for path in previous)
    saved_grant_desktop = False
    if has_previous and any(item.case_id == SAVED_GRANT_UPDATE_CASE for item in selection.executions):
        previous_source = json.loads((directory / 'input/previous-inputs.json').read_bytes())['source']
        saved_grant_desktop = previous_source.get('release_name') is None
    current_build = not has_previous
    original_debdb = (clean and not already_installed and not preparation_only and previous[0].is_file()
                      and json.loads((directory / 'input/previous-inputs.json').read_bytes())[
                          'source'].get('release_name') == 'v1.3')

    def phase_owner(phase, case_id=None):
        return next(item for item in phase_executions(selection, phase)
                    if case_id is None or item.case_id == case_id)

    def start_initial_history():
        if not preparation_only and current_build:
            history.start(phase_owner(selection.phases[0]), at_boot=already_installed)

    if clean or preparation_only:
        from system_fixture_preparation import (SUBSETS, prepare, selection_record, qualified_guest,
                                                require_installed_restore, installed_selection)
        require(qualified_guest(guest, installed=already_installed),
                'fixtures:system-' + ('installed' if already_installed else 'product-free')
                + '-target-not-qualified')
        if already_installed:
            require_installed_restore(lease)
        fixture_selection = (installed_selection(fixture_selection) if already_installed else
                             selection_record(fixture_selection))
        subsets = SUBSETS
        if any(item.case_id == KIOSK_AGENT_CASE for item in selection.executions):
            # Shared station/Parent operations verify their native fixture closure.
            subsets += ('native',)
        if (graphical_expiry or any(case in PLASMA_EXPIRY_CASES for case in plasma_cases)
                or 'extension-login' in selection.phases):
            from e2e_fixture_preparation import ACTIVITY_SUBSETS
            subsets += ACTIVITY_SUBSETS
        if PLASMA_POLICY_CASE in plasma_cases:
            subsets += ('trusted-soft', 'trusted-soft-launcher')
        if any(item.case_id in (PREVIOUS_POLICY_CASE, TRUSTED_FIXTURES_CASE)
               for item in selection.executions):
            # This history sets and observes distinct hard/soft policies.
            # Clean captures supply neither the soft witness nor its launchers.
            subsets += ('trusted-soft', 'trusted-hard-launcher', 'trusted-soft-launcher')
        if (not already_installed and fixture_selection['target'] == 'fedora'
                and any(item.phase in PAM_PHASES or
                        item.case_id in ('test_remove_reboot_reinstall',
                                         'test_aborted_cleanup_rollback_retry',
                                         'test_rpm_posterase_recovery',
                                         'test_interrupted_finalization_retry[denial-publication]',
                                         'test_interrupted_finalization_retry[account-finalization]',
                                         *REMOVAL_FAMILIES['test_ownership_refusal_retry'],
                                         *REMOVAL_FAMILIES['test_identity_filesystem_refusal_retry'])
                        for item in selection.executions)):
            subsets += ('trusted-hard-launcher',)
        if (not already_installed and any(
                item.phase in PAM_PHASES or
                (fixture_selection['target'] == 'ubuntu' and item.area == 'removal'
                 and item.case_id in ('test_remove_reboot_reinstall',
                                      'test_aborted_cleanup_rollback_retry',
                                      'test_interrupted_finalization_retry[denial-publication]',
                                      'test_interrupted_finalization_retry[account-finalization]',
                                      *REMOVAL_FAMILIES['test_ownership_refusal_retry'],
                                      *REMOVAL_FAMILIES['test_identity_filesystem_refusal_retry']))
                for item in selection.executions)):
            # PAM histories seed policy with this command on both targets;
            # The selected Ubuntu removal/recovery histories also observe
            # native enforcement with it, including the ownership-refusal retry.
            # Ubuntu uses the command itself as its native readiness witness.
            # An unused trusted-hard payload would force a full trust DB update.
            subsets = (('command',) if fixture_selection['target'] == 'ubuntu'
                       else (*subsets, 'command'))
        if any(item.area == 'enforcement'
               and item.case_id in ('test_broker_save_failure_recovery', *ENTRY_PHASE_CASES)
               for item in selection.executions) and 'command' not in subsets:
            subsets += ('command',)
        if any(item.case_id == ENTRY_ORDERING_CASE for item in selection.executions):
            subsets += ('retention',)
        if any(item.case_id in ('test_partial_app_termination_retry', *ENTRY_PHASE_CASES)
               for item in selection.executions):
            subsets += ('trusted-hard-launcher',)
        if any(item.area == 'enforcement'
               and item.case_id == 'test_kiosk_execution_confinement'
               for item in selection.executions):
            # The single enforcement case owns all live validations, including
            # focused runs. Supply each fixture's initial executable/launcher
            # closure; future versions and launcher removal remain case actions.
            subsets += tuple(subset for subset in (
                'command', 'catalogue', 'whitespace', 'pattern', 'retention')
                if subset not in subsets)
        with ledger.measure('bootstrap', operation='ssh-readiness'):
            try:
                vm.probe_ready()
            except KeyboardInterrupt:
                if clean and not already_installed:
                    # The product-free guest was interrupted before SSH readiness.
                    # There are no product logs to fetch during restoration.
                    lease.product_log_capture = None
                raise
        start_initial_history()
        def prepare_fixtures():
            if already_installed or original_debdb:
                with ledger.measure('bootstrap', operation='startup-readiness'):
                    vm.wait_boot_complete()
            with ledger.measure('bootstrap', operation='fixture-provisioning'):
                context = {'vm': vm, 'lease': lease, 'directory': directory}
                if preparation_observer is not None:
                    preparation_observer('before', context)
                context = prepare(vm, lease, directory, fixture_selection,
                                  subsets=subsets,
                                  **({'installed': True} if already_installed else {}))
                if preparation_observer is not None:
                    observed = preparation_observer('ready', context)
                else:
                    observed = None
                context['controller'].require_ready(context['receipt'])
                return context, observed

        try:
            # v1.3 enables the file backend from the original Debian config.
            # Install and boot it before admitting any attempt-owned file trust.
            if not original_debdb:
                fixture_context, observed = prepare_fixtures()
        except BaseException:
            try:
                with cancellation_cleanup():
                    history.close()
            except Exception:
                log('evidence:controller-fault-observation-unavailable')
            raise
        if preparation_only:
            return observed
    def require_fixture_ready():
        if fixture_context is not None:
            fixture_context['controller'].require_ready(fixture_context['receipt'])

    plasma_entry = PLASMA_ENTRY in selection.prerequisites

    def reboot():
        attached_login = saved_grant_desktop or plasma_entry or any(phase in selection.phases
                                                                    for phase in ATTACHED_ENTRY_PHASES)
        if already_installed or attached_login:
            require_fixture_ready()
        vm.reboot()
        if fixture_context is not None and (already_installed or attached_login):
            vm.wait_boot_complete()
            from system_fixture_preparation import renew_after_reboot
            renew_after_reboot(fixture_context)

    def activation_modal_reboot():
        """After reinstallation on Plasma the child restarts from the Child App's modal."""
        require_fixture_ready()
        with ExitStack() as kept:
            # A limited child's entry needs a greeter the broker observed and an
            # SSH session held from before it; the reboot then ends that session.
            kept.enter_context(vm.persistent_session())
            vm.call(guest_command(run, 'prepare-activation-greeter'), timeout=180)

            def end_ssh_session(journey, guard):
                guard()
                kept.close()
                guard()
                return {'persistent_ssh_session': False}

            enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                  operation='activation-modal', greeter=greeter, plasma='activation-modal',
                                  actions={'end-ssh-session': end_ssh_session})
        vm.wait_boot_complete()
        from system_fixture_preparation import renew_after_reboot
        renew_after_reboot(fixture_context)

    def saved_grant_entry(operation):
        def enter_desktop(entry):
            enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                  role='standard', operation=entry)

        return fixture_desktop_request(vm, run, enter_desktop, operation)

    held_entry_sessions = []

    def child_entry(operation):
        if operation in GNOME_LOCK_KEYS:
            from graphical_lease import send_vnc_key
            lease.guard()
            proof = vm.call(['env', f'ONPC_EXPECTED_RUN={run}', 'PYTHONDONTWRITEBYTECODE=1', '/usr/bin/python3',
                             '-B', PAYLOAD + '/system_gnome_lock.py', GNOME_LOCK_KEYS[operation]], timeout=60)
            require(proof.strip() == b'ready', 'gnome-lock:key-target-proof')
            # GNOME's own key for the overview, which only an open desktop answers.
            send_vnc_key(lease, 'super')
            return
        # A Plasma greeter refuses a limited child if a remote login that began
        # after it started has ended. Hold one SSH session open from before the
        # greeter restarts until the child's desktop is ready. A refused entry
        # keeps it, with the greeter on screen, for the next attempt there.
        with ExitStack() as session:
            same_greeter = bool(held_entry_sessions)
            if same_greeter:
                session.push(held_entry_sessions.pop())
            else:
                session.enter_context(vm.persistent_session())
            manager = vm.call(['systemctl', 'show', '--property=Id', '--value',
                               'display-manager.service'], timeout=30).strip()
            greeter = PLASMA_PROVIDERS.get(manager, 'gdm')
            fresh = operation in FRESH_ENTRIES
            if fresh:
                vm.call(guest_command(run, 'prepare-activation-greeter'), timeout=180)
            refused = REFUSED_ENTRIES.get(operation)
            enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                  operation=operation, greeter=greeter,
                                  retained=not fresh and not same_greeter, refused=refused)
            if refused is not None:
                held_entry_sessions.append(session.pop_all())

    def run_plasma_session(case):
        sys.path.insert(0, str(ROOT / 'tests/e2e'))
        from calendar_fixture import prepare_ordinary_clock

        policy = case == PLASMA_POLICY_CASE
        station = case == SDDM_STATION_CASE
        # System 330's request-station steps at the live greeter.
        stations = {
            'sddm-station-route-refused': 'refused',
            'sddm-station-confined-entry': 'entry',
            'sddm-station-exit': 'exit',
        } if station else {}
        entries = ({
            'plasma-policy-child-initial': ('child', None),
            'plasma-policy-peer-initial': ('standard', None),
            'plasma-policy-child-protected': ('child', None),
            'plasma-policy-child-grant': ('child', 'child'),
            'plasma-policy-child-after-soft-end': ('child', 'child'),
            'plasma-policy-child-last-minutes': ('child', 'child'),
            'plasma-policy-child-after-relock': ('child', 'child'),
        } if policy else {
            'sddm-station-child-initial': ('child', None),
            'sddm-station-child-next': ('child', None),
        } if station else {
            'plasma-expiry-child-initial': ('child', None),
            'plasma-expiry-peer-initial': ('standard', 'child'),
            'plasma-expiry-child-retained': ('child', 'standard'),
            'plasma-expiry-child-recovered': ('child', 'child'),
            # After the child's sign-out, SDDM returns the seat to the peer's
            # retained locked desktop rather than to a greeter.
            'plasma-expiry-peer-final': ('standard', 'child' if case in PLASMA_EXPIRY_FOCUSES else 'standard'),
            'plasma-expiry-reader-return': ('child', 'child'),
            'plasma-expiry-suspend-return': ('child', 'child'),
            'plasma-expiry-untrusted-report-return': ('child', 'child'),
            'plasma-expiry-confirmation-retry-return': ('child', 'child'),
            'plasma-expiry-compositor-restart-return': ('child', 'child'),
        })
        keys = ({
            'plasma-policy-baseline-key': 'child',
            'plasma-policy-live-key': 'child',
            'plasma-policy-peer-key': 'other',
            'plasma-policy-fresh-key': 'child',
            # One key after each lock that system 325's zero-time stage ends as root.
            **{f'plasma-policy-relock-{attempt}-key': 'child'
               for attempt in ('first', 'second', 'third', 'stale-report')},
        } if policy else {} if station else {
            'plasma-expiry-lock-outage': 'child',
            'plasma-expiry-lock-restarted': 'child',
            'plasma-expiry-reader-lock': 'child',
            'plasma-expiry-untrusted-report-lock': 'child',
            'plasma-expiry-confirmation-retry-lock': 'child',
            'plasma-expiry-compositor-restart-lock': 'child',
        })
        suspend = ('plasma-expiry-suspend',) if case == PLASMA_EXPIRY_CASE else ()
        # On Fedora KDE system 325 twice wakes the child's lock screen once it
        # is ready, stopping after the wake keys, and later answers another one.
        unlocks = {'plasma-policy-worker-wake': 'child-woken',
                   'plasma-policy-worker-debug-wake': 'child-woken',
                   'plasma-policy-worker-unlock': None} if policy else {}
        if case == PLASMA_REPLACEMENT_CASE:
            # System 331 opens no desktop; its root caller stands in for the login manager's helpers.
            entries, keys = {}, {}
        elif case == PLASMA_PANEL_CASE:
            # System 332 changes only the child's live panels after one fresh sign-in.
            entries, keys = {'plasma-panel-child-initial': ('child', None)}, {}

        def enter(operation):
            if operation in suspend:
                boot = vm.call(['/usr/bin/cat', '/proc/sys/kernel/random/boot_id'], timeout=15)
                vm.suspend_wake(hashlib.sha256(boot).hexdigest(), duration=45,
                                deadline=time.monotonic() + 240, guard=lease.guard)
                return
            if operation in keys:
                from graphical_lease import send_vnc_key
                lease.guard()
                script, args = ('system_plasma_session_policy.py', ['--locker-ready', keys[operation]]) if policy else (
                    'system_plasma_expiry.py', ['locked-input-ready'])
                response = vm.call(['env', f'ONPC_EXPECTED_RUN={run}', 'PYTHONDONTWRITEBYTECODE=1',
                                    '/usr/bin/python3', '-B', PAYLOAD + '/' + script, *args], timeout=25)
                if policy:
                    require(response.strip() == b'locker-ready', 'plasma-session:locker-proof')
                else:
                    proof = json.loads(response)
                    require(set(proof) == {'ready', 'boot_sha256', 'session_sha256'} and proof['ready'] is True
                            and all(isinstance(proof[key], str) and re.fullmatch('[a-f0-9]{64}', proof[key])
                                    for key in ('boot_sha256', 'session_sha256')),
                            'plasma-expiry:locked-input-proof')
                send_vnc_key(lease, 'shift')
                return
            if operation in unlocks:
                enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                      operation=operation, greeter=provider, plasma='unlock',
                                      stop_before=unlocks[operation])
                return
            if operation in stations:
                enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                      operation=operation, greeter=provider, station=stations[operation])
                return
            role, source = entries[operation]
            if source is not None:
                from session_control import observe
                observe(vm, source + '-plasma-return-greeter')
            enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                  role=role, operation=operation, greeter=provider)

        # The family's own Plasma login manager must be live before any input.
        manager = vm.call(['systemctl', 'show', '--property=Id', '--value',
                           'display-manager.service'], timeout=30).strip()
        provider = PLASMA_PROVIDERS.get(manager)
        require(provider == ('plasmalogin' if fedora_kde else 'sddm'), 'plasma-session:expected-manager')
        prepare_ordinary_clock(vm)
        # Keep one SSH session through Plasma entry and the expiry history's suspend.
        with vm.persistent_session(across_suspend=bool(suspend)):
            vm.call(guest_command(run, 'prepare-activation-greeter'), timeout=180)
            request = fixture_desktop_request(vm, run, enter, *entries, *keys, *suspend, *stations, *unlocks,
                                              named=True)
            run_phase('session', on_output=request)

    run = lease.state['run']
    qualification_pending = False
    pytest_failures = {}

    def capture_graphical_result():
        with ledger.measure('collection'):
            capture_session_screen(lease, directory / 'guest-results')

    def run_phase(phase, *, on_output=None, after=None, owner=None):
        nonlocal qualification_pending
        controller_cases = {execution.case_id for execution in history.results
                            if execution.phase == phase}
        if history.active is not None:
            execution, _ = history.active
            require(execution.phase == phase, 'product-observation:incorrect-system-owner')
            controller_cases.add(execution.case_id)
            history.close()
        if owner is not None:
            controller_cases.add(owner.case_id)
        try:
            progress = run_pytest(vm, run, phase, selection, failures=pytest_failures,
                                  on_output=on_output,
                                  observe_faults=current_build, hold=controller_cases)
        except CommandError as error:
            domain = ('product' if getattr(vm.commands, 'last_returncode', None) == 1
                      else 'infrastructure')
            qualification_pending = (selection.qualification_failure and
                                     phase == 'authorization' and domain == 'product')
            if not qualification_pending:
                ledger.fail_outcome(domain, 'pytest:failed:' + phase if domain == 'product'
                                    else error_category(error))
            if phase == 'session' and graphical_expiry:
                try:
                    capture_graphical_result()
                except Exception as capture_error:
                    ledger.fail_outcome('collection', error_category(capture_error))
            raise
        if after is not None:
            if current_build:
                history.start(owner)
            after()
            history.close()
        if not current_build:
            ledger.product_observations.extend({
                'phase': phase, 'case_id': item.case_id, 'source': 'pytest',
                'outcome': 'current-build-interval-not-started',
            } for item in phase_executions(selection, phase))
        history.verdict(phase, progress)

    def prepare_reboot(script, operation, *, timeout=300, ordinary_daytime=False, requires_gdm=False):
        # Each history keeps its own fixture and real reboot; share only the
        # command/readiness mechanics and their normal stage timing.
        if already_installed:
            require_fixture_ready()
        if requires_gdm and fedora_kde:
            # Select the installed GNOME pair before staging the offline fault.
            # The outer snapshot restoration restores the manager selection.
            sys.path.insert(0, str(ROOT / 'tests/e2e'))
            from sign_in_routes import observe

            log('stage:' + operation + '-select-gdm')
            with ledger.measure('test', operation=operation + '-select-gdm'):
                observe(vm, 'display-manager-gdm')
        log('stage:' + operation + '-fixture')
        with ledger.measure('test', operation=operation + '-fixture'):
            if ordinary_daytime:
                sys.path.insert(0, str(ROOT / 'tests/e2e'))
                from calendar_fixture import prepare_ordinary_clock

                log('stage:' + operation + '-daytime')
                daytime = prepare_ordinary_clock(vm)
            vm.call(['env', f'ONPC_EXPECTED_RUN={run}',
                     'PYTHONDONTWRITEBYTECODE=1', '/usr/bin/python3', '-B',
                     PAYLOAD + '/' + script, 'prepare'], timeout=timeout)
        log('stage:' + operation + '-reboot')
        with ledger.measure('reboot', operation=operation):
            reboot()
            if ordinary_daytime:
                noon = daytime['target_epoch_ns'] // 1_000_000_000
                epoch = int(vm.call(['date', '+%s']))
                require(noon <= epoch < noon + 3600, 'calendar-fixture:daytime-lost-after-reboot')

    def collect_guest(outcome, *, destination=None):
        destination = directory / 'guest-results' if destination is None else destination
        vm.call(guest_command(run, 'collect', outcome), timeout=180)
        vm.copy(True, PAYLOAD + '/results/', str(destination) + '/')

    outcome = 'failed'
    try:
        with ledger.measure('bootstrap', operation='input-transfer'):
            if not clean:
                vm.ready()
                start_initial_history()
            if already_installed:
                require_fixture_ready()
            vm.copy(False, str(directory / 'input') + '/', PAYLOAD + '/')
        require(sum(path.exists() for path in previous) <= 1, 'assets:ambiguous-previous-package')
        previous_policy = any(item.case_id in PREVIOUS_HISTORY_CASES for item in selection.executions)
        trusted_fixtures = any(item.case_id == TRUSTED_FIXTURES_CASE for item in selection.executions)
        require(not trusted_fixtures or (has_previous and not already_installed and
                selection.phases == (TRUSTED_FIXTURES_PHASE,) and
                selection.executions == (CaseExecution(TRUSTED_FIXTURES_PHASE, 'package',
                                                       TRUSTED_FIXTURES_CASE, False),)),
                'selection:trusted-fixtures-requires-isolated-old-package')
        require(not previous_policy or (has_previous and not already_installed and
                selection.phases == PREVIOUS_POLICY_PHASES[:len(selection.phases)]),
                'selection:previous-policy-requires-isolated-upgrade')
        first_configure = any(phase in FIRST_CONFIGURE_PHASES for phase in selection.phases)
        pam_history = next((history for history in PAM_HISTORIES
                            if any(phase in selection.phases for phase in history.phases)), None)
        install_phases = tuple(phase for phase in selection.phases
                               if PHASE_SEMANTICS.get(phase, phase) == 'installed')
        reboot_phases = tuple(phase for phase in selection.phases
                              if PHASE_SEMANTICS.get(phase, phase) == 'rebooted')
        configured = baseline.guest_contract.vm_config.selected(required=False)
        fedora_kde = configured is not None and configured.fedora_kde
        # The family's own Plasma greeter, for histories that enter Plasma.
        greeter = 'plasmalogin' if fedora_kde else 'sddm'
        package_cases = {item.case_id for item in selection.executions if item.area == 'package'}
        clean_kde_install = fedora_kde and not has_previous and bool(
            package_cases.intersection(PACKAGE_READINESS_CASES))
        kde_kiosk_install = fedora_kde and not has_previous and KIOSK_ACTIVATION_CASE in package_cases
        require(len(install_phases) <= 1 and len(reboot_phases) <= 1,
                'selection:multiple-installation-histories')
        require(not already_installed or (not has_previous and
                not install_phases and not reboot_phases and not first_configure and not pam_history),
                'selection:installation-requires-baseline')
        require(not first_configure or (not has_previous and not install_phases and
                not reboot_phases and selection.phases == FIRST_CONFIGURE_PHASES[:len(selection.phases)]),
                'selection:first-configure-requires-isolated-baseline')
        require(pam_history is None or (not has_previous and not install_phases and
                not reboot_phases and selection.phases == pam_history.phases[:len(selection.phases)]),
                'selection:pam-variants-require-isolated-baseline')
        if already_installed:
            log('stage:snapshot-readiness')
            with ledger.measure('bootstrap', operation='installed-verification'):
                require_fixture_ready()
                vm.call(guest_command(run, 'verify-installed'), timeout=660)
        elif has_previous:
            log('stage:package-install')
            with ledger.measure('install', operation='previous-package'):
                install_options = ('--original-debdb',) if original_debdb else ()
                vm.call(guest_command(run, 'install-previous', *install_options), timeout=2400)
            if trusted_fixtures:
                # Preserve the verified old installation before its required
                # boot can lose transport. Qualification still runs only after
                # that boot, with the same installation and baseline attempt.
                with ledger.measure('collection'):
                    collect_guest('installed')
            log('stage:previous-package-reboot')
            with ledger.measure('reboot', operation='previous-package'):
                if saved_grant_desktop:
                    reboot()
                else:
                    vm.reboot()
            if original_debdb:
                fixture_context, _ = prepare_fixtures()
            if previous_policy:
                log('stage:pytest-previous-policy')
                with ledger.measure('test', operation='pytest-previous-policy'):
                    run_phase('previous-policy', on_output=saved_grant_entry('legacy-grant-desktop')
                              if saved_grant_desktop else None)
                with ledger.measure('collection'):
                    collect_guest('installed')
        if (not already_installed and not first_configure and pam_history is None and not trusted_fixtures
                and (not previous_policy or install_phases)):
            plasma_removal = not has_previous and plasma_entry and 'removal' in selection.phases
            if plasma_removal:
                # Like a computer in use, the greeter remembers an ordinary Plasma sign-in.
                enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                      operation='pre-install-child-entry', greeter=greeter)
                from session_control import observe
                observe(vm, 'child-plasma-logout')
            log('stage:package-install')
            with ledger.measure('install', operation='upgrade' if has_previous else 'install'):
                # Kubuntu's removal history keeps the session menu of a normal install.
                # Fedora KDE's kiosk and removal histories may start with GNOME
                # installed. The transaction still has to preserve that package set.
                upgrade_options = (('--match-activation',) if previous_policy else
                                   ('--clean-fedora-kde',) if clean_kde_install else
                                   ('--fedora-kde',) if kde_kiosk_install or (plasma_removal and fedora_kde) else
                                   ('--kiosk-examples',) if plasma_removal
                                   else ())
                vm.call(guest_command(run, 'upgrade' if has_previous else 'install', *upgrade_options),
                        timeout=2400)
        if install_phases:
            phase = install_phases[0]
            # Observe fresh installation before deliberate account metadata
            # changes establish their retained reboot oracle.
            if not fedora_kde:
                with ledger.measure('test', operation='kiosk-activation-' + phase):
                    run_kiosk_activation(vm, lease, directory, selection, phase, ledger)
            log('stage:pytest-' + phase)
            with ledger.measure('test', operation='pytest-' + phase):
                run_phase(phase)
            # Preserve the successful first phase if a required reboot loses transport.
            with ledger.measure('collection'):
                collect_guest('installed')
            ledger.pass_outcome('collection')
        if reboot_phases:
            phase = reboot_phases[0]
            observe_package_boot = any(item.area == 'package' and item.case_id in
                                       (*PACKAGE_READINESS_CASES, KIOSK_ACTIVATION_CASE)
                                       for item in phase_executions(selection, phase))
            owner = phase_owner(phase, KIOSK_ACTIVATION_CASE) if any(
                item.case_id == KIOSK_ACTIVATION_CASE for item in phase_executions(selection, phase)
            ) else phase_owner(phase)
            log('stage:reboot-requested')
            with ledger.measure('reboot', operation=phase):
                if observe_package_boot:
                    vm.call(guest_command(run, 'hold-baseline-display-gate'), timeout=180)
                if current_build:
                    history.start(owner)
                if saved_grant_desktop or plasma_entry:
                    reboot()
                else:
                    vm.reboot()
                if has_previous:
                    # Package payload verification preceded the reboot. Its
                    # new boot is the first interval with current code only.
                    current_build = True
                    history.start(owner, at_boot=True)

            def after_rebooted():
                if owner.case_id == KIOSK_ACTIVATION_CASE and not fedora_kde:
                    with ledger.measure('test', operation='kiosk-activation-' + phase):
                        run_kiosk_activation(vm, lease, directory, selection, phase, ledger)
                vm.call(guest_command(run, 'restore-baseline-display-gate'), timeout=180)

            log('stage:pytest-' + phase)
            with ledger.measure('test', operation='pytest-' + phase):
                if observe_package_boot:
                    run_phase(phase, after=after_rebooted, owner=owner)
                else:
                    run_phase(phase, on_output=saved_grant_entry('merged-grant-desktop')
                              if saved_grant_desktop else None)
        recovery_phases = tuple(phase for history in REMOVAL_HISTORIES
                                for phase in history.phases)
        rebooted_recovery_phases = tuple(phase for phase in recovery_phases
                                         if phase.endswith('-rebooted'))
        for phase in (TRUSTED_FIXTURES_PHASE, *FIRST_CONFIGURE_PHASES, *PAM_PHASES,
                      *recovery_phases, 'authorization', 'enforcement', ENTRY_RETRY_PHASE,
                      'session', *SAVED_TIME_LOCK_PHASES,
                      'extension', 'extension-login', USAGE_CHECKPOINT_PHASE, 'startup',
                      ENFORCEMENT_STARTUP_PHASE, BROKER_STARTUP_PHASE, PLASMA_REFRESH_PHASE):
            if phase not in selection.phases:
                continue
            if phase in (*rebooted_recovery_phases, FIRST_CONFIGURE_PHASES[1],
                         SAVED_TIME_ORDINARY_PHASE,
                         *(item for history in PAM_HISTORIES for item in history.phases[1:])):
                # Keep removal, the health boot and reinstallation in one
                # attempt. Restoration is cleanup, never a lifecycle step.
                if phase in PAM_PHASES:
                    # Save the prior phase before a real reboot can lose the
                    # transport. Every variant remains one owned history.
                    with ledger.measure('collection'):
                        prior = pam_history.phases[pam_history.phases.index(phase) - 1]
                        retained = directory / 'phase-results' / prior
                        retained.mkdir(parents=True, mode=0o700)
                        # Capture the exact pre-reboot tree once, then merge
                        # those bytes into the cumulative suite results locally.
                        collect_guest('installed', destination=retained)
                        shutil.copytree(retained, directory / 'guest-results', dirs_exist_ok=True)
                log('stage:reboot-' + phase)
                with ledger.measure('reboot', operation=phase):
                    if current_build:
                        history.start(phase_owner(phase))
                    if phase == 'reinstalled-rebooted' and plasma_entry:
                        activation_modal_reboot()
                    elif phase == SAVED_TIME_ORDINARY_PHASE or plasma_entry:
                        reboot()  # Renew the installed fixture receipt for this boot.
                    else:
                        vm.reboot()
            if phase == 'authorization' and any(item.case_id == KIOSK_AGENT_CASE
                                               for item in selection.executions):
                require_fixture_ready()
                if current_build:
                    history.start(phase_owner(phase, KIOSK_AGENT_CASE))
                log('stage:kiosk-agent')
                with ledger.measure('test', operation='kiosk-agent'):
                    observe_kiosk_agent(vm, lease, directory, ledger,
                                        fixture_context, fixture_selection)
            if phase == SAVED_TIME_LOCK_PHASE:
                if current_build:
                    history.start(phase_owner(phase))
                prepare_reboot('system_saved_time_lock.py', phase, ordinary_daytime=True)
            if phase in SAVED_TIME_LOCK_PHASES:
                enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                      operation=phase + '-entry')
            if phase == 'session' and graphical_expiry:
                owner = next(item for item in phase_executions(selection, phase)
                             if item.case_id in GRAPHICAL_EXPIRY_CASES)
                policy_order = owner.case_id == POLICY_ORDER_CASE
                if current_build:
                    history.start(owner)
                prepare_reboot('system_graphical_expiry.py', 'graphical-expiry',
                               ordinary_daytime=owner.case_id in (
                                   GRAPHICAL_EXPIRY_CASE, FOREGROUND_REVOKE_CASE, POLICY_ORDER_CASE))
                enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                      operation='graphical-expiry-entry')
                with ledger.measure('test', operation='graphical-expiry'):
                    observe_graphical_expiry(vm, lease, directory, ledger,
                                             fixture_context, fixture_selection,
                        foreground_revoke=any(item.case_id == FOREGROUND_REVOKE_CASE
                                              for item in selection.executions),
                        pending_approval=any(item.case_id == PENDING_APPROVAL_CASE
                                             for item in selection.executions),
                        policy_order=policy_order,
                        session_replacement=any(item.case_id == SESSION_REPLACEMENT_CASE
                                                for item in selection.executions),
                        broker_crash=any(item.case_id == BROKER_CRASH_CASE
                                                for item in selection.executions),
                        broker_stop=any(item.case_id == BROKER_STOP_CASE
                                                for item in selection.executions),
                        broker_stall=any(item.case_id == BROKER_STALL_CASE
                                                for item in selection.executions),
                        timer_replacement=any(item.case_id == TIMER_REPLACEMENT_CASE
                                                for item in selection.executions),
                        lock_completion=any(item.case_id == LOCK_COMPLETION_CASE
                                                for item in selection.executions),
                        lock_retry=any(item.case_id == LOCK_RETRY_CASE
                                                for item in selection.executions),
                        lock_outage=any(item.case_id == LOCK_OUTAGE_CASE
                                                for item in selection.executions))
            if phase in ('extension', USAGE_CHECKPOINT_PHASE):
                if current_build:
                    history.start(phase_owner(phase))
                operation = 'extension-monitor' if phase == 'extension' else phase
                requires_gdm = any(item.case_id in (EXTENSION_MONITOR_CASE, USAGE_CHECKPOINT_CASE)
                                   for item in phase_executions(selection, phase))
                prepare_reboot('system_extension_monitor.py', operation, requires_gdm=requires_gdm)
                enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                      operation=operation + '-child-entry')
            if phase == 'extension-login':
                if current_build:
                    history.start(phase_owner(phase, EXTENSION_LOGIN_CASE))
                if not already_installed and not reboot_phases:
                    # Its isolated fresh-install attempt has no package test
                    # phases; finish the product's initial reboot before using
                    # broker controls to prepare the fresh-login fixture.
                    log('stage:extension-login-installed-reboot')
                    with ledger.measure('reboot', operation='extension-login-installed'):
                        reboot()
                prepare_reboot('system_extension_login.py', 'extension-login', ordinary_daytime=True,
                               requires_gdm=True)
                with ledger.measure('test', operation='extension-login'):
                    observe_extension_login(vm, lease, directory, ledger,
                                            fixture_context, fixture_selection)
            if phase == 'startup':
                if current_build:
                    history.start(phase_owner(phase))
                prepare_reboot('system_extension_startup.py', 'extension-startup', timeout=720,
                               requires_gdm=True)
                enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                      operation='extension-startup-child-entry')
            log('stage:pytest-' + phase)
            with ledger.measure('test', operation='pytest-' + phase):
                if already_installed:
                    require_fixture_ready()
                if phase == 'session' and plasma_cases:
                    run_plasma_session(plasma_cases[0])
                    continue
                guest_request = (extension_monitor_preparation(
                    vm, run, lease, directory, ledger, fixture_context, fixture_selection)
                    if phase == 'extension' and any(
                        item.case_id == EXTENSION_MONITOR_CASE
                        for item in selection.executions) else None)
                if phase == SAVED_TIME_ORDINARY_PHASE:
                    guest_request = saved_time_lock_input(vm, lease)
                # Guarded Plasma steps: an account's entry, one on its desktop or greeter,
                # or a request-station step.
                plasma_steps = {
                    'removal': {'removal-station-removed': {'plasma': 'station-removed'}},
                    'removed-rebooted': {'removal-station-gone': {'plasma': 'station-gone'},
                                         'removal-child-entry': {}, 'removal-child-unlock': {'plasma': 'unlock'},
                                         'removal-parent-entry': {'role': 'parent'},
                                         'removal-parent-return': {'role': 'parent'},
                                         'reinstall-parent-launcher': {'plasma': 'launcher'}},
                    'reinstalled-rebooted': {
                        'reinstall-child-entry': {}, 'reinstall-locker-parent-entry': {'role': 'parent'},
                        'reinstall-child-unlock': {'plasma': 'locker'},
                        'reinstall-parent-entry': {'plasma': 'parent-notice'},
                        'reinstall-station-entry': {'station': 'entry'},
                        'reinstall-station-fresh-entry': {'station': 'entry'},
                        'reinstall-station-exit': {'station': 'exit'},
                        'purge-station-removed': {'plasma': 'station-removed'}},
                    'purged-rebooted': {'purge-station-gone': {'plasma': 'station-gone'}, 'purge-child-entry': {},
                                        'purge-child-unlock': {'plasma': 'unlock'}},
                    FIRST_CONFIGURE_PHASES[1]: {'first-configure-station-entry': {'station': 'entry'},
                                                'first-configure-station-exit': {'station': 'exit'}},
                    # The locked child returns to a new greeter for each refusal there.
                    PLASMA_REFRESH_PHASE: {
                        'refresh-child': {}, 'refresh-unlock': {'plasma': 'unlock'},
                        'refresh-replaced': {'plasma': 'unlock'},
                        'refresh-closed': {'retained': True, 'refused': 'refused'}, 'refresh-reopened': {},
                        'refresh-interrupted': {'retained': True, 'refused': 'refused'}, 'refresh-recovered': {},
                        'setup-closed': {'refused': 'refused'}, 'setup-recovered': {}},
                }.get(phase) if plasma_entry else None
                if plasma_steps:
                    def plasma_step(operation):
                        enter_fixture_desktop(vm, lease, directory, ledger, fixture_context, fixture_selection,
                                              operation=operation, greeter=greeter, **plasma_steps[operation])

                    guest_request = fixture_desktop_request(vm, run, plasma_step, *plasma_steps, named=True)
                if phase == 'enforcement' and any(item.case_id == FIREFOX_ENTRY_CASE
                                                  for item in selection.executions):
                    guest_request = fixture_desktop_request(vm, run, child_entry, 'firefox-child-entry')
                if phase in (ENTRY_RETRY_PHASE, PLASMA_REFRESH_PHASE):
                    sys.path.insert(0, str(ROOT / 'tests/e2e'))
                    from calendar_fixture import prepare_ordinary_clock
                    prepare_ordinary_clock(vm)
                if phase == ENTRY_RETRY_PHASE:
                    guest_request = fixture_desktop_request(
                        vm, run, child_entry, *(operation for item in selection.executions
                                                for operation in ENTRY_PHASE_CASES.get(item.case_id, ())),
                        named=True)
                after = {ENFORCEMENT_STARTUP_PHASE: lambda: verify_enforcement_recovery(vm, directory),
                         BROKER_STARTUP_PHASE: lambda: verify_broker_startup_recovery(vm, directory),
                         'session': capture_graphical_result if graphical_expiry else None}.get(phase)
                try:
                    with ExitStack() as entry_session:
                        if plasma_steps:
                            # As for the Plasma cases: one SSH session through greeter
                            # entry. A limited child's entry also needs a greeter
                            # that the installed broker observed.
                            entry_session.enter_context(vm.persistent_session())
                            if phase in ('reinstalled-rebooted', PLASMA_REFRESH_PHASE):
                                vm.call(guest_command(run, 'prepare-activation-greeter'), timeout=180)
                        run_phase(phase, on_output=guest_request, after=after,
                                  owner=None if after is None else phase_owner(phase))
                finally:
                    while held_entry_sessions:
                        held_entry_sessions.pop().close()
        outcome = 'passed'
    except ProductObservationBlocked:
        raise
    except BaseException as error:
        if not qualification_pending and all(ledger.outcomes[name]['outcome'] != 'failed'
                                             for name in ('product', 'infrastructure')):
            ledger.fail_outcome('infrastructure', error_category(error))
        raise
    finally:
        original_failure = sys.exc_info()[0] is not None
        interrupted = isinstance(sys.exception(), KeyboardInterrupt)
        collection_error = None
        try:
            if not interrupted:
                with cancellation_cleanup(), ledger.measure('collection'):
                    lease.guard()
                    history.close()
                    collect_guest(outcome)
                ledger.pass_outcome('collection')
            elif pytest_failures:
                # Pytest flushes its traceback before reporting a failure. Save it
                # before restoration even if cancellation cut short pytest teardown.
                with cancellation_cleanup(), ledger.measure('collection'):
                    lease.guard()
                    traceback = 'regression-failures.jsonl'
                    vm.copy(True, f'{PAYLOAD}/results/{traceback}',
                            str(directory / 'guest-results' / traceback), timeout=30)
        except BaseException as error:
            collection_error = error
        # pytest already stops at the first failure. Publish after collection
        # so the outer fail-fast stop cannot cut off this guest's traceback.
        if pytest_failures:
            from tools.regression_events import write_event

            for event in pytest_failures.values():
                write_event(sys.stdout, **event)
        if qualification_pending:
            if collection_error is None and is_qualification_failure(directory, selection):
                ledger.fail_outcome('infrastructure', QUALIFICATION_FAILURE)
            else:
                ledger.fail_outcome('product', 'pytest:failed:authorization')
        if collection_error is not None:
            ledger.fail_outcome('collection', error_category(collection_error))
            if not original_failure:
                raise collection_error
            # Retain the original failure even if the guest cannot return logs.
            log('evidence:guest-collection-failed')
    try:
        result = {phase: reconcile_junit(directory, phase, selection)
                  for phase in selection.phases}
    except Error as error:
        ledger.fail_outcome('product', error_category(error))
        raise
    if selection.qualification_failure:
        ledger.fail_outcome('infrastructure', 'harness:qualification-fault-missing')
        raise Error('harness:qualification-fault-missing')
    ledger.pass_outcome('product')
    return result


def host_fingerprint(commands):
    """Detect product or login-integration changes on the development host."""
    paths = ('/etc/pam.d/common-auth', '/etc/pam.d/common-account', '/etc/pam.d/common-session',
             '/etc/fapolicyd/fapolicyd.conf',
             '/etc/oh-no-parent-control/config.json',
             '/usr/lib/systemd/system/oh-no-parent-control-broker.service',
             '/etc/fapolicyd/rules.d/01-oh-no-parent-control-deny.rules',
             '/etc/fapolicyd/rules.d/89-oh-no-parent-control.rules')
    result = {path: baseline.digest(Path(path)) if Path(path).is_file() else None for path in paths}
    result['package-status'] = hashlib.sha256(commands.run(
        ['dpkg-query', '-W', '-f=${Status} ${Version}', 'oh-no-parent-control'], check=False)).hexdigest()
    return result


def selection_evidence(directory, selection):
    """Describe planned and observed identities without weakening a run failure."""
    expected = [{'phase': item.phase, 'area': item.area, 'case_id': item.case_id,
                 'prerequisite': item.prerequisite} for item in selection.executions]
    executed = []
    junit = {}
    for phase in selection.phases:
        try:
            reports = sorted((directory / 'guest-results').glob(f'attempt-*/{phase}.xml'))
            for report in reports or [directory / f'guest-results/{phase}.xml']:
                _, identities = junit_executions(report, phase)
                executed.extend({'phase': phase, 'area': area, 'case_id': case_id}
                                for area, case_id in identities)
            junit[phase] = 'collected'
        except Error as error:
            junit[phase] = str(error)
    return {
        'scope': selection.scope,
        'area': selection.area,
        'test': selection.test,
        'purpose': ('harness-qualification' if selection.qualification_failure else 'product-tests'),
        'qualification_failure': selection.qualification_failure,
        'phases': list(selection.phases),
        'expected_executions': expected,
        'executed_cases': executed,
        'junit_collection': junit,
    }


def evidence(directory, manifest, lease, passed, category, selection,
             selected_inputs_sha256, ledger):
    output = directory / 'evidence'
    output.mkdir(exist_ok=True)
    collected = directory / 'guest-results'
    if collected.is_dir():
        try:
            check_tree(collected)
            shutil.copytree(collected, output / 'guest', dirs_exist_ok=True)
        except Exception:
            collection_category = 'collection:unsafe-or-unavailable-evidence'
            ledger.fail_outcome('collection', collection_category)
            if passed:
                category = collection_category
            passed = False
    # Collection can fail without raising so that owned cleanup still finishes.
    # Its latched failure governs every result format and the caller's exit code.
    if ledger.first_failure_category is not None:
        passed = False
        category = ledger.first_failure_category
    blocked = ledger.observation_is_sole_blocker()
    artifacts = manifest.get('artifacts', {}) if manifest else {}
    state = lease.state if lease is not None and lease.state else {}
    data = {'schema_version': 1, 'test': 'install-smoke',
            'outcome': 'passed' if passed else 'observation-blocked' if blocked else 'failed',
            'category': category, 'package_sha256': artifacts.get('package', {}).get('sha256'),
            'fixture_sha256': artifacts.get('fixtures', {}).get('sha256'),
            'selected_inputs_sha256': selected_inputs_sha256,
            'baseline_provenance_sha256': state.get('baseline_sha256'),
            'source': manifest.get('source') if manifest else None,
            'cleanup_phase': state.get('phase'),
            'previous_package': manifest.get('previous_package') if manifest else None,
            'transport': 'guarded-ssh-pytest', 'virtualization': 'libvirt-qemu-snapshot',
            'baseline_verification': dict(lease.capture.verification_totals) if lease else {},
            'product_observations': ledger.product_observations,
            'observation_blocked_case': ledger.observation_blocked,
            'selection': selection_evidence(directory, selection), **ledger.data()}
    (output / 'result.json').write_bytes(baseline.encode(data))
    suite = ET.Element('testsuite', name='onpc-system', tests='1',
                       failures='0' if passed or blocked else '1', skipped='1' if blocked else '0')
    case = ET.SubElement(suite, 'testcase', name='install-smoke')
    if blocked:
        ET.SubElement(case, 'skipped', message=category)
    elif not passed:
        ET.SubElement(case, 'failure', message=category)
    ET.ElementTree(suite).write(output / 'results.xml', encoding='utf-8', xml_declaration=True)
    tap = ('Bail out! Required product fault observation unavailable\n' if blocked else
           ('ok' if passed else 'not ok') + ' 1 - install-smoke\n')
    (output / 'results.tap').write_text('TAP version 13\n1..1\n' + tap)
    for path in output.rglob('*'):
        path.chmod(0o755 if path.is_dir() else 0o644)
    output.chmod(0o755)
    # Keep the registered allocation private. The installed artifact reader
    # provides access without invalidating retention's ownership/mode proof.
    return passed, category


@cancellable
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    argv, configured = baseline.guest_contract.vm_config.extract(argv, required='--list' not in argv)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vm', help='required configured VM name or ID; optional for --list')
    baseline.guest_contract.vm_config.add_host_argument(parser)
    parser.add_argument('--artifacts', type=Path, help='Verified package and fixture artifact directory')
    parser.add_argument('--previous-artifacts', type=Path,
                        help='verified prior package to install and reboot before upgrade or fixture qualification')
    parser.add_argument('--native-artifacts', type=Path,
                        help='reserved native input interface; dependency-update case 289 is pending')
    parser.add_argument('--fixture-selection', help='immutable execution-owned fixture handoff')
    parser.add_argument('--area')
    parser.add_argument('--test')
    parser.add_argument('--id', help='comma-separated persistent numeric system case IDs')
    parser.add_argument('--completed-cases')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--skip-backing-verification', action='store_true',
                        help='compatibility option; VM verification is always metadata-only')
    parser.add_argument('--qualification-failure', action='store_true',
                        help='inject the fixed harness fault after the allowlisted case succeeds')
    parser.add_argument('--check-tools', action='store_true')
    args = parser.parse_args(argv)
    if not args.list:
        baseline.guest_contract.vm_config.selected()
    source = None
    lease = None
    suite = None
    directory = None
    manifest = None
    passed = False
    host_before = None
    category = 'runner-failed'
    selection = None
    selected_inputs_sha256 = None
    retention_owner = ExitStack()
    ledger = RunLedger()
    interrupted = False
    try:
        require(sum(argument == '--id' or argument.startswith('--id=')
                    for argument in argv) <= 1, 'selection:repeated-numeric-id-option')
        if args.list:
            selection = resolve_selection(args.area, args.test,
                                          native_inputs=True if args.native_artifacts else None,
                                          recording_ids=args.id,
                                          qualification_failure=args.qualification_failure,
                                          fresh_install=args.previous_artifacts is not None,
                                          target_family=configured.family if configured is not None else None,
                                          target_package_format=(configured.require_package_format()
                                                                 if configured is not None else None))
            print_selection(selection)
            return 0
        if not args.check_tools:
            require(os.geteuid() == os.getegid() == 0,
                    'guard:root; run from a root shell on the VM host')
        selection = resolve_selection(args.area, args.test,
                                      native_inputs=args.native_artifacts is not None,
                                      recording_ids=args.id,
                                      qualification_failure=args.qualification_failure,
                                      fresh_install=args.previous_artifacts is not None,
                                      target_family=configured.family,
                                      target_package_format=configured.require_package_format())
        require(not any(item.case_id in PREVIOUS_HISTORY_CASES for item in selection.executions)
                or args.previous_artifacts is not None,
                'selection:previous-policy-requires-previous-artifacts')
        require(not any(item.case_id == TRUSTED_FIXTURES_CASE for item in selection.executions)
                or args.previous_artifacts is not None,
                'selection:trusted-fixtures-requires-previous-artifacts')
        require(Path.cwd() == ROOT == baseline.guest_contract.CHECKOUT, 'guard:checkout')
        if args.completed_cases is not None:
            from tools.test_checkpoint import completed_cases
            selection = resume_selection(selection, completed_cases(args.completed_cases),
                                         fresh_install=args.previous_artifacts is not None)
        log(f'selection:scope={selection.scope} phases={len(selection.phases)} '
            f'executions={len(selection.executions)}')
        for name in HOST_EXECUTABLES:
            require(shutil.which(name) is not None,
                    f'tools:missing:{name}; run ./setup.sh')
        api, guestfs = importlib.import_module('libvirt'), importlib.import_module('guestfs')
        if args.check_tools:
            log('tools:available')
            return 0
        announce_selection(selection)
        with ledger.measure('preparation'):
            assets = artifact_source(args.artifacts)
            previous_assets = artifact_source(args.previous_artifacts) if args.previous_artifacts else None
        os.umask(0o077)
        from qualification_storage import session as qualification_session
        retention_owner.enter_context(qualification_session(
            run=os.environ.get('ONPC_QUALIFICATION_RETENTION_RUN'), require_owner=True))
        from tools.test_retention import allocate
        directory = Path(allocate(tempfile.mkdtemp, prefix='onpc-system-'))
        private = directory / 'private'
        private.mkdir(mode=0o700)
        commands = EvidenceCommands(directory)
        commands.directory = private
        with ledger.measure('preparation'):
            minimal = args.fixture_selection is not None
            fixture_input = json.loads(args.fixture_selection) if minimal else None
            options = ({'package_only': True, 'fixture_files': scenario_fixture_files(
                           selection, target=fixture_input['target'])}
                       if minimal else {})
            manifest = stage_assets(assets, directory / 'input', commands, **options)
            if minimal and 'fixtures/mechanical/onpc-test-application' in options['fixture_files']:
                from system_fixture_preparation import stage_mechanical_comparison
                stage_mechanical_comparison(fixture_input,
                    directory / 'input/fixtures/mechanical/onpc-test-application')
                for identity in ('trusted-hard', 'trusted-soft'):
                    if 'fixtures/mechanical/identity-' + identity in options['fixture_files']:
                        stage_mechanical_comparison(fixture_input,
                            directory / ('input/fixtures/mechanical/identity-' + identity),
                            identity=identity)
            if previous_assets is not None:
                genuine = any(item.case_id in (PREVIOUS_POLICY_CASE, TRUSTED_FIXTURES_CASE)
                              for item in selection.executions)
                stage_previous_assets(previous_assets,
                    directory / 'input/previous' if genuine else directory / 'previous',
                    commands, manifest, genuine=genuine,
                    **({'package_only': True} if minimal else {}))
            host_before = host_fingerprint(commands)
            selected_inputs_sha256 = stage_selected_inputs(selection, directory / 'input')
            from guest_inputs import Bundle
            Bundle.from_staged(ROOT, directory / 'input')
            # Include the exact test/helper bytes as well as package and fixtures.
            inventory = {str(p.relative_to(directory / 'input')): baseline.digest(p)
                         for p in sorted((directory / 'input').rglob('*'))
                         if p.is_file() and p.name != 'transfer-sha256.json'}
            (directory / 'input/transfer-sha256.json').write_bytes(baseline.encode(inventory))
        api.virEventRegisterDefaultImpl()
        def events():
            while True:
                api.virEventRunDefaultImpl()
        threading.Thread(target=events, daemon=True, name='libvirt-events').start()
        source = baseline.LibvirtSource(api)
        from system_snapshots import create_suite, run_attempts
        suite = create_suite(source, guestfs, commands)
        _, _, lease = suite.acquire(ledger)
        run_attempts(suite, directory, selection, manifest, selected_inputs_sha256, ledger,
                     fresh_install=args.previous_artifacts is not None,
                     fixture_selection=(json.loads(args.fixture_selection)
                                        if args.fixture_selection is not None else None))
        ledger.pass_outcome('infrastructure')
        passed = True
        category = 'all-checks-passed'
    except ProductObservationBlocked as error:
        category = str(error)
    except (Exception, KeyboardInterrupt) as error:
        interrupted = isinstance(error, KeyboardInterrupt)
        # A remote pytest exits through ssh's generic CommandError boundary.
        # Retain the first classified runner failure instead of replacing it
        # with that transport wrapper in the aggregate result.
        category = record_caught_failure(ledger, error)
        # Keep unexpected host failures diagnosable without exposing exception
        # text, paths, command output, credentials, or other user data.
        if category == 'unexpected-failure-or-interruption':
            log(f'exception-type={type(error).__name__}')
        log(category)
    finally:
        if suite is not None:
            try:
                with ledger.measure('cleanup'):
                    suite.close()
            except (Exception, KeyboardInterrupt) as error:
                cleanup_category = error_category(error)
                ledger.fail_outcome('cleanup', cleanup_category)
                if passed:
                    category = cleanup_category
                passed = False
            finally:
                if suite.source is not None:
                    source = None  # Suite.close owns closure, including failed audits.
        if host_before is not None:
            try:
                with ledger.measure('cleanup'):
                    require(host_fingerprint(commands) == host_before, 'host:product-state-changed')
            except Exception:
                cleanup_category = 'host:product-state-changed-or-unverifiable'
                ledger.fail_outcome('cleanup', cleanup_category)
                if passed:
                    category = cleanup_category
                passed = False
        if source:
            try:
                with ledger.measure('cleanup'):
                    source.close()
            except Exception as error:
                cleanup_category = error_category(error)
                ledger.fail_outcome('cleanup', cleanup_category)
                if passed:
                    category = cleanup_category
                passed = False
        if directory:
            # No suite/source means staging failed before acquiring a VM. Its
            # cleanup has no resources; all other paths retain the outer audit.
            if suite is None and source is None and host_before is None:
                ledger.pass_outcome('cleanup')
            try:
                passed, category = evidence(
                    directory, manifest, lease, passed, category, selection,
                    selected_inputs_sha256, ledger)
                log('evidence:' + str(directory / 'evidence'))
            except (Exception, KeyboardInterrupt) as error:
                # Current results must remain available, including failed cleanup.
                record_caught_failure(ledger, error)
                interrupted = False
                passed = False
                log('evidence:finalization-failed')
        try:
            retention_owner.close()
        except (Exception, KeyboardInterrupt) as error:
            record_caught_failure(ledger, error)
            interrupted = False
            passed = False
            log('evidence:owner-finalization-failed')
        if passed and suite is not None:
            progress = getattr(suite, 'system_progress', None)
            if progress is not None:
                progress.complete_attempt()
    from tools.regression_events import write_event
    write_event(sys.stdout, 'vm-cleanup', passed=ledger.outcomes['cleanup']['outcome'] == 'passed',
                interrupted=(interrupted or passed and cancellation_requested())
                and not ledger.non_cancellation_failure)
    if ledger.observation_is_sole_blocker():
        from tools.test_results import OBSERVATION_BLOCKED_STATUS
        phase, _, case_id = ledger.observation_blocked.partition('::')
        diagnostics = [message for item in ledger.product_observations
                       if (item['phase'], item['case_id']) == (phase, case_id)
                       for message in item.get('diagnostics', ())]
        write_event(sys.stdout, 'product-failure-observation', nodeid=ledger.observation_blocked,
                    outcome='blocked', diagnostics=diagnostics)
        return OBSERVATION_BLOCKED_STATUS
    return 0 if passed else 1


if __name__ == '__main__':
    # Shared snapshot helpers import this controller by its module name.
    sys.modules['system_runner'] = sys.modules[__name__]
    raise SystemExit(main())
