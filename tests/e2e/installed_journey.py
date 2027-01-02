"""Installed customer journeys: setup, durable input gates and screen evidence.

Scenario plans own the ordered visible expectations and recorder phases. This
module owns transport/setup mechanics and boot continuity, never product probes.
"""

from dataclasses import dataclass, field
import json
import math
import os
import re
import sys
import time

import accessible_ui
from check_graphical_smoke import module_result
import command_documentation
import session_control
import sign_in_routes
from tools.vm_recording import protect_capture
from installed_setup import timed_stage
from observation_transport import ReadOnlyObservations
from private_artifacts import require
import system_runner as system
import vm_config
from vm_transport import Transport
from ui_observations import (
    AppActivityObservation, RequestObservation, SettingsObservation, UiObservations,
    compare_app_activity, compare_settings,
)

GDM_DENIAL_TAG = 'system:' + session_control.GDM_DENIAL_OPERATION
# Owned sign-in setup that takes effect at the next boot.
REBOOT_SETUP_TAGS = ('system:autologin-child-enable', 'system:display-manager-sddm',
                     'system:display-manager-plasmalogin', 'system:display-manager-gdm',
                     'system:display-manager-restore')


# Declaration validation and runtime capture must recognize the same endpoints.
# Cases retain their capture order and expected same/separate/closed result.
ACTIVITY_BINDINGS = {
    **{'work-' + who + '-activity': ('work-' + who, False) for who in ('jordan', 'riley')},
    'game-activity': ('game-primary', False),
    'game-fullscreen-activity': ('game-primary', False),
    'game-resumed-activity': ('game-primary', False),
    'game-policy-activity': ('game-primary', False),
    'game-policy-closed': ('game-primary', True),
    **{operation: ('native-' + instance, False)
       for operation, (instance, action) in accessible_ui.NATIVE_WINDOW_BINDINGS.items()
       if action == 'activity'},
    **{operation: ('native-primary', False) for operation in (
        'native-activity', 'overlay-native-activity', 'parent-native-activity',
        'native-policy-activity', 'native-files-allowed-activity')},
    'native-files-soft-activity': ('native-soft', False),
    'native-files-soft-policy-activity': ('native-soft', False),
    'native-files-soft-policy-closed': ('native-soft', True),
    **{operation: ('native-secondary', False) for operation in (
        'native-unmatched-soft-activity', 'native-policy-soft-activity',
        'overlay-native-policy-soft-activity')},
    'native-policy-closed': ('native-primary', True),
    'native-policy-soft-closed': ('native-secondary', True),
    'overlay-native-policy-soft-closed': ('native-secondary', True),
    **{operation: (('flatpak-' if operation in accessible_ui.FLATPAK_APP_BINDINGS else 'snap-')
                   + instance, action == 'policy-closed')
       for operation, (_role, instance, action) in accessible_ui.PACKAGED_APP_BINDINGS.items()
       if action in ('activity', 'policy-activity', 'policy-closed')},
}


REQUEST_BACKDROP = '''import os,pathlib,sys
flag=pathlib.Path('/etc/onpc-static-request-backdrop')
assert not os.path.lexists(flag)
if sys.argv[1]=='static':
    with flag.open('xb') as stream:
        os.fchmod(stream.fileno(),0o644)
        stream.write(b'1\\n')
    assert flag.read_bytes()==b'1\\n'
'''


def prepare_request_backdrop(transport, *, animated=False):
    """Apply the E2E rendering preference before the worker releases desktop input."""
    static = vm_config.read_document(validate_agent=False).get('e2e_static_request_backdrop', False)
    require(type(static) is bool, 'e2e:invalid-request-backdrop-setting')
    mode = 'static' if static and not animated else 'animated'
    # The setup write can wait on guest filesystem I/O even after SSH is ready.
    with timed_stage('setup-request-backdrop'):
        transport.call(['/usr/bin/python3', '-I', '-c', REQUEST_BACKDROP, mode])
    print(f'e2e:request-backdrop={mode}', file=sys.stderr, flush=True)


def validate_boundary(journey, directory, boundary):
    """Retain only a complete verified prefix, never a failed or advanced scene."""
    system.require(not journey.failed and [s['stage'] for s in journey.steps]
                   == list(journey.plan.stages[:journey.plan.stages.index(boundary)]),
                   'diagnosis:incomplete-history')
    request = directory / (boundary + '.request.json')
    system.require(not request.is_symlink() and request.stat().st_size <= 1024
        and json.loads(request.read_bytes()) ==
        {'stage': boundary, 'screenshot': None}, 'diagnosis:boundary-request')


def kiosk_journal_command(uid):
    """Bound service, manager, daemon and coredump evidence to one account."""
    require(type(uid) is str and re.fullmatch(r'[1-9][0-9]*', uid) is not None,
            'diagnostics:invalid-uid')
    units = ('oh-no-parent-control-polkit-agent.service',
             'oh-no-parent-control-app.service',
             'oh-no-parent-control-notifications.service',
             'oh-no-parent-control-wellbeing.service',
             'gnome-session-manager@oh-no-parent-control.service',
             'gnome-session-monitor.service',
             'gnome-session-signal-init.service',
             'gnome-session-restart-dbus.service',
             'org.gnome.Kiosk@wayland.service')
    branches = (
        [f'_UID={uid}', *['_SYSTEMD_USER_UNIT=' + unit for unit in units]],
        [f'_UID={uid}', *['USER_UNIT=' + unit for unit in units]],
        ['_UID=0', f'OBJECT_UID={uid}',
         *['OBJECT_SYSTEMD_USER_UNIT=' + unit for unit in units]],
        [f'COREDUMP_UID={uid}', *['COREDUMP_USER_UNIT=' + unit for unit in units]],
        # GDM starts the native session leader in its session scope before the
        # user manager's services exist. Keep that early startup stderr too.
        [f'_UID={uid}', '_COMM=gnome-session'],
    )
    command = ['journalctl', '-b', '--no-pager', '-n', '300']
    for index, branch in enumerate(branches):
        if index:
            command.append('+')
        command.extend(branch)
    return command


@dataclass(frozen=True)
class JourneyPlan:
    """Trusted scenario declaration; screen_tags insertion order is execution order.

    advance_after opens a recorder phase before the current acknowledgement
    permits its first action, e.g. before closing a license viewer to return.
    """

    prefix: str
    worker_mode: str
    screen_tags: dict
    phases: dict
    advance_after: dict = field(default_factory=dict)
    stage_actions: dict = field(default_factory=dict)
    review_mode: str | None = None
    settings_checks: dict = field(default_factory=dict)
    invocations: tuple = ()
    assertions_after: dict = field(default_factory=dict)
    # Non-customer families: a stage's observation recorded as intervention,
    # backend or other-user evidence (and used by its assertion) instead of screen.
    evidence_kinds: dict = field(default_factory=dict)
    challenges: dict = field(default_factory=dict)
    greeter_provider: str = 'gdm'
    reboot_transition: tuple = ()
    additional_reboot_transitions: tuple = ()
    modal_reboots: dict = field(default_factory=dict)
    trace_bindings: dict = field(default_factory=dict)
    trace_terminals: dict = field(default_factory=dict)
    accessibility_inputs: dict = field(default_factory=dict)
    custom_inputs: dict = field(default_factory=dict)
    child_bindings: dict = field(default_factory=dict)
    parent_bindings: dict = field(default_factory=dict)
    request_checks: dict = field(default_factory=dict)
    request_transfer_checks: dict = field(default_factory=dict)
    balance_checks: dict = field(default_factory=dict)
    countdown_checks: dict = field(default_factory=dict)
    catalogue_checks: dict = field(default_factory=dict)
    match_checks: dict = field(default_factory=dict)
    access_checks: dict = field(default_factory=dict)
    activity_checks: dict = field(default_factory=dict)
    activity_entries: dict = field(default_factory=dict)
    work_texts: dict = field(default_factory=dict)
    overlay_request: tuple | None = None
    overlay_requests: dict = field(default_factory=dict)
    kiosk_request: tuple | None = None
    kiosk_requests: dict = field(default_factory=dict)
    ordinary_daytime: bool = False
    animated_backdrop: bool = False

    def __post_init__(self):
        require(self.greeter_provider in ('gdm', 'sddm', 'plasmalogin'), self.prefix + ':greeter-provider')
        require(type(self.work_texts) is dict and all(
            stage in self.screen_tags and self.screen_tags[stage].removeprefix('ui:') in accessible_ui.WORK_OPERATIONS
            and type(state) is tuple and len(state) == 2
            and state[0] in accessible_ui.work_saved_texts(self.screen_tags[stage].split('-')[1])
            and state[1] in ('No submitted draft',
                *accessible_ui.work_saved_texts(self.screen_tags[stage].split('-')[1]))
            for stage, state in self.work_texts.items()), self.prefix + ':work-texts')
        if self.kiosk_request is not None:
            accessible_ui.validate_kiosk_request(self.kiosk_request)
        require(type(self.kiosk_requests) is dict and all(
                    stage in self.screen_tags
                    and self.screen_tags[stage].removeprefix('ui:') in accessible_ui.KIOSK_BOUND_OPERATIONS
                    and self.kiosk_request is not None
                    and accessible_ui.validate_kiosk_request(binding)
                    for stage, binding in self.kiosk_requests.items()),
                self.prefix + ':kiosk-stage-bindings')
        require(self.kiosk_request is None or self.overlay_request is None
                or tuple(self.kiosk_request) == tuple(self.overlay_request),
                self.prefix + ':request-surface-binding')
        require(not any(type(tag) is str and tag.removeprefix('ui:') in accessible_ui.KIOSK_BOUND_OPERATIONS -
                        {'child-countdown-present'} for tag in self.screen_tags.values())
                or self.kiosk_request is not None, self.prefix + ':kiosk-request-required')
        if self.overlay_request is not None:
            accessible_ui.validate_overlay_request(self.overlay_request)
        require(type(self.overlay_requests) is dict and all(
                    stage in self.screen_tags
                    and self.screen_tags[stage].removeprefix('ui:') in accessible_ui.OVERLAY_BOUND_OPERATIONS
                    and self.overlay_request is not None
                    and accessible_ui.validate_overlay_request(binding)
                    for stage, binding in self.overlay_requests.items()),
                self.prefix + ':overlay-stage-bindings')
        require(not any(tag in ('ui:overlay-request-select', 'ui:overlay-request-estimate')
                        for tag in self.screen_tags.values()) or self.overlay_request is not None,
                self.prefix + ':overlay-request-required')
        # Invocation IDs are filenames and immutable observation identities,
        # independent of the public operation (which may occur many times).
        require(all(type(stage) is str and re.fullmatch(r'[a-z][a-z0-9-]*', stage)
                    and stage not in ('ready', 'setup-detached')
                    for stage in self.screen_tags), self.prefix + ':stage-plan')
        require(all(type(tag) is str and re.fullmatch(
                    r'(?:ui|command|system):[a-z][a-z0-9-]*', tag)
                    for tag in self.screen_tags.values()), self.prefix + ':semantic-plan')
        require(type(self.invocations) is tuple
                and len(set(self.invocations)) == len(self.invocations)
                and list(self.invocations) == [stage for stage in self.screen_tags
                                               if stage in self.invocations]
                and all((self.screen_tags[stage].startswith('ui:')
                         or self.screen_tags[stage] in (GDM_DENIAL_TAG, 'system:child-desktop-identity',
                                                       'system:standard-desktop-identity'))
                        for stage in self.invocations), self.prefix + ':invocation-plan')
        require(set(self.assertions_after) <= set(self.screen_tags)
                and all(type(value) is str and re.fullmatch(r'[a-z][a-z0-9-]*', value)
                        for value in self.assertions_after.values())
                and len(set(self.assertions_after.values())) == len(self.assertions_after),
                self.prefix + ':assertion-plan')
        require(set(self.evidence_kinds) <= set(self.screen_tags)
                and set(self.evidence_kinds.values()) <= {'intervention', 'backend', 'other-user'},
                self.prefix + ':evidence-plan')
        used = set()
        stages = list(self.screen_tags)
        activity_tags = {'ui:' + operation for operation, (_binding, closed)
                         in ACTIVITY_BINDINGS.items() if not closed}
        activity_closures = {
            'ui:game-policy-closed': 'ui:game-policy-activity',
            'ui:native-policy-closed': 'ui:native-policy-activity',
            'ui:native-policy-soft-closed': 'ui:native-policy-soft-activity',
            'ui:native-files-soft-policy-closed': 'ui:native-files-soft-policy-activity',
            'ui:overlay-native-policy-soft-closed': 'ui:overlay-native-policy-soft-activity',
            'ui:flatpak-hard-policy-closed': 'ui:flatpak-hard-policy-activity',
            'ui:flatpak-soft-policy-closed': 'ui:flatpak-soft-policy-activity',
        }
        require(all(stage in stages
                    and type(binding) is tuple and len(binding) == 2
                    and binding[0] in stages and stages.index(binding[0]) < stages.index(stage)
                    and self.screen_tags[binding[0]] in activity_tags
                    and ((binding[1] in ('same', 'replaced')
                          and self.screen_tags[binding[0]] == self.screen_tags[stage])
                         or binding[1] == 'separate' and self.screen_tags[stage] in activity_tags
                         or binding[1] == 'closed'
                         and activity_closures.get(self.screen_tags[stage]) == self.screen_tags[binding[0]])
                    for stage, binding in self.activity_checks.items()),
                self.prefix + ':activity-plan')
        require(all(stage in self.activity_checks for stage, tag in self.screen_tags.items()
                    if tag in activity_closures),
                self.prefix + ':activity-closure-plan')
        require(all(stage in stages and capture in stages and stages.index(capture) < stages.index(stage)
                    and self.screen_tags[capture] in ('ui:native-activity', 'ui:overlay-native-activity',
                                                       'ui:parent-native-activity', 'ui:native-policy-activity',
                                                       'ui:native-unmatched-soft-activity',
                                                       'ui:native-policy-soft-activity',
                                                       'ui:overlay-native-policy-soft-activity',
                                                       'ui:flatpak-allowed-policy-activity',
                                                       'ui:flatpak-hard-policy-activity',
                                                       'ui:flatpak-soft-policy-activity', 'ui:game-activity',
                                                       'ui:game-policy-activity',
                                                       'ui:game-resumed-activity', 'ui:work-jordan-activity',
                                                       'ui:work-riley-activity')
                    for stage, capture in self.activity_entries.items()), self.prefix + ':activity-entry-plan')
        require(all(stage in stages and type(seconds) is int and seconds >= 0
                    for stage, seconds in self.balance_checks.items()),
                self.prefix + ':balance-plan')
        require(all(stage in stages and self.screen_tags[stage] == 'ui:child-countdown-present'
                    and type(binding) is tuple and len(binding) == 4
                    and binding[0] in stages and stages.index(binding[0]) < stages.index(stage)
                    and self.screen_tags[binding[0]] in (
                        'ui:kiosk-valid-fraction-soft-read', 'ui:overlay-valid-fraction-soft-read',
                        'ui:overlay-hebrew-fraction-soft-read',
                        'ui:kiosk-long-request-soft-read', 'ui:kiosk-request-1200-soft-read',
                        'ui:overlay-fraction-estimate-refresh',
                        'ui:overlay-request-estimate', 'ui:kiosk-request-estimate')
                    and (type(binding[1]) is int and 0 < binding[1] < 86400
                         or binding[1] == 'estimate'
                         and self.screen_tags[binding[0]] in (
                             'ui:overlay-valid-fraction-soft-read', 'ui:overlay-fraction-estimate-refresh',
                             'ui:overlay-hebrew-fraction-soft-read', 'ui:overlay-request-estimate',
                             'ui:kiosk-request-estimate'))
                    and type(binding[2]) is int and 1 <= binding[2] <= 60
                    and (binding[3] is None or type(binding[3]) is int and 0 < binding[3] <= 300)
                    for stage, binding in self.countdown_checks.items()),
                self.prefix + ':countdown-plan')
        require(all(stage in stages and type(binding) is tuple and len(binding) == 3
                    and binding[0] in stages and stages.index(binding[0]) < stages.index(stage)
                    and all(type(value) is str and value for value in binding)
                    for stage, binding in self.request_checks.items()),
                self.prefix + ':request-plan')
        from accessible_ui import TRANSFER_REQUESTS, KIOSK_VALID_REQUESTS, OVERLAY_VALID_REQUESTS
        transfer_reads = {**TRANSFER_REQUESTS, **KIOSK_VALID_REQUESTS, **OVERLAY_VALID_REQUESTS}
        require(all(stage in stages and before in stages and stages.index(before) < stages.index(stage)
                    and self.screen_tags[stage][3:] in transfer_reads
                    and self.screen_tags[before][3:] in transfer_reads
                    for stage, before in self.request_transfer_checks.items()), self.prefix + ':transfer-plan')
        from accessible_ui import NAMED_CUSTOM_CHILDREN, NAMED_CHILD_OPERATIONS
        require(all(stage in self.screen_tags and parent in accessible_ui.MANAGEMENT_PARENTS
                    and self.screen_tags[stage].removeprefix('ui:') in accessible_ui.MANAGEMENT_OPERATIONS
                    for stage, parent in self.parent_bindings.items()),
                self.prefix + ':management-parent-plan')
        require(all(stage in self.screen_tags and child in NAMED_CUSTOM_CHILDREN and
                    (self.screen_tags[stage][3:] in NAMED_CHILD_OPERATIONS or
                     self.screen_tags[stage] == 'ui:parent-custom-save-trace')
                    for stage, child in self.child_bindings.items()),
                self.prefix + ':custom-child-plan')
        require(set(self.accessibility_inputs) == {stage for stage, tag in self.screen_tags.items()
                    if tag in ('ui:accessibility-input-trace', 'ui:parent-save-trace',
                               'ui:parent-custom-save-trace')} and
                all(binding == ('parent-toggle-enabled', True) if
                    self.screen_tags[stage] == 'ui:accessibility-input-trace' else
                    binding == (('parent-custom-trace-focus', 6, 'custom-save') if
                        self.screen_tags[stage] == 'ui:parent-custom-save-trace' else
                        ('parent-toggle-enabled', True, 'save'))
                    for stage, binding in self.accessibility_inputs.items()) and
                not set(self.accessibility_inputs) & set(self.stage_actions),
                self.prefix + ':accessibility-input-plan')
        require(set(self.custom_inputs) == {stage for stage, tag in self.screen_tags.items()
                    if tag == 'ui:parent-custom-save-trace'} and
                all(values == (5, 6) for values in self.custom_inputs.values()),
                self.prefix + ':custom-input-plan')
        require(all(stage in stages and self.screen_tags[stage] == 'ui:feedback-trace-start'
                    and binding in ('body-first', 'body-clear')
                    for stage, binding in self.trace_bindings.items()),
                self.prefix + ':trace-plan')
        trace_ends = set()
        require(set(self.trace_terminals) <= set(stages), self.prefix + ':trace-plan')
        for index, stage in enumerate(stages):
            tag = self.screen_tags[stage]
            if tag == 'ui:feedback-trace-start':
                inputs = (['ui:text-' + self.trace_bindings[stage] + '-' + suffix
                           for suffix in ('focus', 'selected', 'read')]
                          if stage in self.trace_bindings else [])
                end = index + len(inputs) + 1
                require(end < len(stages)
                        and [self.screen_tags[s] for s in stages[index + 1:end]] == inputs
                        and self.screen_tags[stages[end]] == 'ui:feedback-trace-finish'
                        and not set(stages[index:end + 1]) & set(self.stage_actions),
                        self.prefix + ':trace-plan')
                trace_ends.add(stages[end])
                if self.trace_bindings.get(stage) == 'body-clear':
                    from ui_observations import FeedbackStateObservation
                    require(self.trace_terminals.get(stages[end]) ==
                            FeedbackStateObservation('initial-empty', 'none', True),
                            self.prefix + ':trace-plan')
            elif tag == 'ui:feedback-trace-finish':
                require(stage in trace_ends,
                        self.prefix + ':trace-plan')
        require(type(self.reboot_transition) is tuple and
                type(self.additional_reboot_transitions) is tuple and
                len(self.additional_reboot_transitions) <= 4 and
                (self.reboot_transition or not self.additional_reboot_transitions),
                self.prefix + ':reboot-plan')
        prior = -1
        require(type(self.modal_reboots) is dict and set(self.modal_reboots) <=
                {pair[0] for pair in self.reboot_transitions} and
                all(surface in ('parent', 'overlay', 'kiosk')
                    for surface in self.modal_reboots.values()), self.prefix + ':reboot-plan')
        for transition in self.reboot_transitions:
            require(type(transition) is tuple and len(transition) == 2 and
                    all(stage in stages for stage in transition) and
                    stages.index(transition[0]) > prior and
                    stages.index(transition[1]) == stages.index(transition[0]) + 1 and
                    self.screen_tags[transition[0]] in (
                        ('ui:restart-' + self.modal_reboots[transition[0]] + '-read',)
                        if transition[0] in self.modal_reboots else
                        ('system:parent-command-context', 'system:parent-desktop-identity',
                         'system:standard-desktop-identity', *REBOOT_SETUP_TAGS)) and
                    self.screen_tags[transition[1]] in ('ui:gdm-list', 'ui:gdm-product-free-list',
                                                        'ui:sddm-greeter-ready', 'ui:sddm-child-refused',
                                                        'ui:plasmalogin-greeter-ready',
                                                        'ui:plasmalogin-child-refused',
                                                        # GDM shows no greeter after this refusal.
                                                        'system:autologin-child-refused') and
                    transition[0] not in self.stage_actions, self.prefix + ':reboot-plan')
            prior = stages.index(transition[1])
        for identity, binding in self.challenges.items():
            require(type(identity) is str and re.fullmatch(r'[a-z][a-z0-9-]*', identity)
                    and type(binding) is tuple and len(binding) == 3,
                    self.prefix + ':challenge-plan')
            role, first, second = binding
            require(role in ('parent', 'second-parent', 'other-child', 'child') and first in self.invocations
                    and second in self.invocations and not {first, second} & used
                    and stages.index(second) == stages.index(first) + 1,
                    self.prefix + ':challenge-plan')
            surface = self.challenge_surface(first)
            recipient = accessible_ui.greeter_recipient_operation(surface, role)
            focus = ((f'{surface}-{role}-username-set',) if surface in ('sddm', 'plasmalogin') else
                     ('plasma-locker-child-woken', 'plasma-locker-child-held') if surface == 'plasma-locker' else
                     ('gdm-focused', 'gdm-product-free-focused') if role == 'parent' else
                     ('gdm-second-parent-focused',) if role == 'second-parent' else
                     ('gdm-child-focused', 'gdm-product-free-child-focused') if role == 'child' else
                     ('gdm-standard-focused', 'gdm-product-free-standard-focused',
                      'gdm-standard-session-select-full'))
            require(stages.index(first) > 0
                    and self.screen_tags[stages[stages.index(first) - 1]] in
                        tuple('ui:' + operation for operation in focus)
                    and self.screen_tags[first] == 'ui:' + recipient
                    and self.screen_tags[second] == 'ui:' + recipient + '-rechecked',
                    self.prefix + ':challenge-plan')
            used.update((first, second))
        for preparation, result in self.gdm_denials.items():
            challenge = self.challenge_at(preparation)
            require(challenge is not None and challenge['check'] == 'rechecked'
                    and challenge['role'] in ('child', 'other-child') and result in self.invocations,
                    self.prefix + ':gdm-denial-plan')
        require(sum(tag == GDM_DENIAL_TAG for tag in self.screen_tags.values()) == len(self.gdm_denials),
                self.prefix + ':gdm-denial-plan')

    @property
    def gdm_denials(self):
        return {before: after for before, after in zip(self.stages[2:], self.stages[3:])
                if self.screen_tags[after] == GDM_DENIAL_TAG}

    def challenge_surface(self, first):
        """A history may switch display managers or unlock Plasma; each recipient names its own."""
        tag = self.screen_tags[first]
        return ('sddm' if tag.startswith('ui:sddm-') else
                'plasmalogin' if tag.startswith('ui:plasmalogin-') else
                'plasma-locker' if tag.startswith('ui:plasma-locker-') else 'gdm')

    def challenge_at(self, stage):
        for identity, (role, first, second) in self.challenges.items():
            if stage in (first, second):
                return {'id': identity, 'role': role, 'surface': self.challenge_surface(first),
                        'check': 'qualified' if stage == first else 'rechecked'}
        return None

    @property
    def reboot_transitions(self):
        return ((self.reboot_transition,) if self.reboot_transition else ()) + self.additional_reboot_transitions

    @property
    def stages(self):
        return ('ready', 'setup-detached', *self.screen_tags)

    @property
    def worker_invocations(self):
        reply = {}
        if self.invocations:
            reply['invocations'] = list(self.invocations)
        if self.challenges:
            reply['challenge_bindings'] = {key: list(value) for key, value in self.challenges.items()}
        return reply

    @property
    def needs_daytime_preset(self):
        """Keep ordinary daily access independent of the guest's calendar."""
        if self.stage_actions.get('setup-detached') in (
                'calendar-window', 'daytime-clock', 'daytime-window'):
            return False  # These journeys already own their clock preparation.
        controls = accessible_ui.TIME_CONTROL_CONFIGURATIONS
        return (self.ordinary_daytime
                or any(seconds > 0 for seconds in self.balance_checks.values())
                or any(isinstance(expected, SettingsObservation) and expected.limit_enabled
                       and any(float(duration.split()[0]) > 0 for duration in expected.allowance)
                       for expected in self.settings_checks.values())
                or any(minutes > 0 and enabled and 'ui:' + operation in self.screen_tags.values()
                       for operation, (_, minutes, enabled) in controls.items()))


def system_operation(transport, binding):
    """Route a system: tag to the shared command block that registers it."""
    if binding in sign_in_routes.BINDINGS:
        return sign_in_routes.observe(transport, binding)
    return session_control.observe(transport, binding)


def matched_screens(directory, plan, observations=()):
    """Reconcile ordered public UI/command/system results without image matching.

    ui: operations use fresh, durable accessibility results, not image scores.
    A worker marker alone, or a prior observation, cannot satisfy a stage.
    """
    module_result(directory)
    details = json.loads((directory / 'testresults/result-smoke.json').read_bytes())['details']
    stages, screens = [], []
    marker = plan.prefix + '-'
    for index, detail in enumerate(details):
        title = detail.get('title', '')
        if not title.startswith(marker):
            continue
        stage = title.removeprefix(marker)
        require(stage in plan.screen_tags and stage not in stages and detail.get('result') == 'ok',
                plan.prefix + ':screen-order')
        stages.append(stage)
        tag = plan.screen_tags[stage]
        if tag.startswith('ui:'):
            matches = [item for item in observations if item['stage'] == stage]
            require(len(matches) == 1 and matches[0].get('ui', {}).get('operation') == tag[3:]
                    and matches[0]['ui'].get('outcome') == 'passed', plan.prefix + ':ui-evidence')
            if plan.challenge_at(stage):
                require(matches[0].get('challenge') == plan.challenge_at(stage),
                        plan.prefix + ':challenge-evidence')
            screens.append({'stage': stage, 'detail_index': index, 'ui': matches[0]['ui']})
            continue
        if tag.startswith('command:'):
            matches = [item for item in observations if item['stage'] == stage]
            require(len(matches) == 1 and matches[0].get('command', {}).get('operation') == tag[8:]
                    and matches[0]['command'].get('outcome') == 'passed',
                    plan.prefix + ':command-evidence')
            screens.append({'stage': stage, 'detail_index': index,
                            'command': matches[0]['command']})
            continue
        if tag.startswith('system:'):
            matches = [item for item in observations if item['stage'] == stage]
            require(len(matches) == 1 and matches[0].get('system', {}).get('operation') == tag[7:]
                    and matches[0]['system'].get('outcome') == 'passed',
                    plan.prefix + ':system-evidence')
            screens.append({'stage': stage, 'detail_index': index,
                            'system': matches[0]['system']})
            continue
        require(False, plan.prefix + ':semantic-plan')
    require(stages == list(plan.screen_tags), plan.prefix + ':missing-screens')
    return screens


def prepare_installed_setup(context, transport, guard, *, observer=None):
    """Shared setup boundary, before a worker receives setup_complete."""
    from installed_setup import InstalledSetup
    clean = context.lease.capture.state['guest'].get('fixture_boundary') == 'clean'
    options = {}
    if clean:
        from e2e_fixture_preparation import SUBSETS, qualified_subsets
        subsets = qualified_subsets(getattr(context, 'fixture_subsets', SUBSETS),
            caller=getattr(context, 'fixture_caller', None),
            product_free=getattr(context, 'product_free', False))
        require(getattr(context, 'fixture_selection', None) is not None,
                'fixtures:execution-selection-required')
        options = {'fixture_selection': context.fixture_selection}
        if subsets != SUBSETS:
            options.update(fixture_subsets=subsets, fixture_caller=context.fixture_caller)
        if observer is not None:
            options['observer'] = observer
    with timed_stage('setup-helper-validation-and-provisioning'):
        prepared = InstalledSetup(context.directory, context.verified, transport).provision(guard, **options)
    if clean and 'baseline-child' in subsets:
        from native_fixtures import NativeFixtures
        guard()
        with timed_stage('setup-child-fixture-verification'):
            prepared['child_fixture'] = NativeFixtures(
                transport, context.verified, profile='baseline-child').verify()
        guard()
        if 'activity' in subsets:
            with timed_stage('setup-activity-fixture-verification'):
                prepared['activity_fixture'] = NativeFixtures(
                    transport, context.verified, profile='activity').verify()
            guard()
    if getattr(context, 'asset_transfer', None) is not None:
        context.asset_transfer.provision_installed(context.lease, transport)
    if clean:
        with timed_stage('setup-final-readiness'):
            prepared['controller'].require_ready(prepared['receipt'])
    return prepared if clean else None


def prepare_product_free_setup(context, transport, guard, *, observer=None):
    """Prepare the empty baseline before any customer package or desktop input."""
    from e2e_fixture_preparation import (SUBSETS, prepare, qualified_subsets,
                                         require_product_free_restore, validate_input)
    require_product_free_restore(context.lease)
    transfer = getattr(context, 'asset_transfer', None)
    selection = getattr(context, 'fixture_selection', None)
    if transfer is None:
        require(selection is None, 'fixtures:e2e-product-free-empty-selection')
    else:
        from e2e_fixture_preparation import guest_target
        selection = validate_input(selection,
            target=guest_target(context.lease.capture.state['guest']), product_free=True)
    guard()
    preparation_context = {'vm': transport, 'lease': context.lease,
                           'directory': context.directory}
    if observer is not None:
        observer('before', preparation_context)
    if transfer is None:
        # Greeter qualifications without movable inputs use only the clean baseline.
        if observer is not None:
            observer('empty', preparation_context)
        guard()
        return None
    subsets = qualified_subsets(getattr(context, 'fixture_subsets', SUBSETS),
        caller=getattr(context, 'fixture_caller', None), product_free=True)
    prepared = prepare(transport, context.lease, context.directory, selection,
                       product_free=True, subsets=subsets,
                       caller=getattr(context, 'fixture_caller', None))
    context.verified.fixture_selection = selection
    context.verified.fixture_prepared = prepared
    from installed_setup import InstalledSetup
    InstalledSetup(context.directory, context.verified, transport).provision(guard)
    assets = transfer.provision_product_free(context.lease, transport)
    if getattr(context, 'after_asset_transfer', None) is not None:
        context.after_asset_transfer(transport, assets)
    prepared['controller'].require_ready(prepared['receipt'])
    if observer is not None:
        observer('ready', prepared)
    guard()
    prepared['controller'].require_ready(prepared['receipt'])
    return prepared


class InstalledJourney:
    """One guarded stage rendezvous, with durable observations before replies."""

    def __init__(self, context, progress, plan, *, review=False, actions=None, transport=None):
        require(type(review) is bool and (not review or plan.review_mode is not None),
                plan.prefix + ':review-mode')
        if transport is not None:
            require(not review and isinstance(transport, Transport)
                    and transport.lease is context.lease
                    and context.lease.fd is not None
                    and context.lease.state['phase'] == 'running'
                    and context.lease.state['domain_id'] is not None
                    and transport.config['run'] == context.lease.state['run']
                    and transport.config['domain_uuid'] == context.lease.source.uuid
                    and transport.config['domain_id'] == context.lease.state['domain_id'],
                    plan.prefix + ':attached-transport')
            context.lease.guard()
        self.context, self.progress, self.plan = context, progress, plan
        self.attached_transport = transport
        self.watch_progress = getattr(getattr(context, 'recorder', None), 'progress', None)
        self.review = review
        self.actions = actions or {}
        if getattr(context, 'fixture_selection', None) is not None:
            from e2e_fixture_preparation import (ACTIVITY_CALLERS, ACTIVITY_SUBSETS,
                                                  GAME_CALLERS, GAME_SUBSETS,
                                                  RILEY_GAME_CALLERS, RILEY_GAME_SUBSETS,
                                                  REMINDER_CALLERS, REMINDER_SUBSETS,
                                                  SUBSETS, qualified_subsets)
            reminders = (getattr(context, 'fixture_subsets', SUBSETS) == REMINDER_SUBSETS
                and getattr(context, 'fixture_caller', None) in REMINDER_CALLERS
                and not getattr(context, 'product_free', False))
            activity = (getattr(context, 'fixture_subsets', SUBSETS) == ACTIVITY_SUBSETS
                and getattr(context, 'fixture_caller', None) in ACTIVITY_CALLERS
                and not getattr(context, 'product_free', False)) or reminders
            riley_game = (getattr(context, 'fixture_subsets', SUBSETS) == RILEY_GAME_SUBSETS
                and getattr(context, 'fixture_caller', None) in RILEY_GAME_CALLERS
                and not getattr(context, 'product_free', False))
            game = (getattr(context, 'fixture_subsets', SUBSETS) == GAME_SUBSETS
                and getattr(context, 'fixture_caller', None) in GAME_CALLERS
                and not getattr(context, 'product_free', False)) or reminders or riley_game
            qualified_subsets(getattr(context, 'fixture_subsets', SUBSETS),
                caller=getattr(context, 'fixture_caller', None),
                product_free=getattr(context, 'product_free', False))
            require(all(getattr(action, 'fixture_profile', 'native') in
                        (('native', 'chinese') + (('activity',) if activity else ())
                         + (('game',) if game else ()))
                        for action in self.actions.values())
                    and (activity or not any(tag.endswith('native-activity-launch')
                                            for tag in plan.screen_tags.values())),
                    'fixtures:e2e-profile-not-qualified')
        require(set(self.actions) == set(plan.stage_actions.values())
                and set(plan.stage_actions) <= set(plan.stages), plan.prefix + ':stage-actions')
        self.steps = []
        self.vm = None
        self.transport = None
        self.ui = None
        self.gdm_denials = plan.gdm_denials
        self.gdm_denial_attempt = None
        self.capture_protection = None
        self.trace_token = None
        self.boot = None
        self.classic = getattr(context, 'desktop_session', None) == 'gnome-classic'
        self.classic_child_session = None
        self.reboot_submitted = False
        self.reboot_observed = False
        self.suspend_submitted = False
        self.additional_reboots_submitted = set()
        self.additional_reboots_observed = set()
        self.failed = False
        self.failure_collected = False
        self.prompt_counts = {}
        self.settings_observations = {}
        self.request_observations = {}
        self.activity_observations = {}
        for stage, expected in plan.settings_checks.items():
            require(stage in plan.screen_tags and
                    (type(expected) is SettingsObservation or
                     type(expected) is str and expected in plan.screen_tags and
                     list(plan.screen_tags).index(expected) < list(plan.screen_tags).index(stage)),
                    plan.prefix + ':settings-plan')

    def collect_failure(self):
        """Retain bounded engineering logs before the owned guest is restored.

        All installed qualifications share this transport contract. Raw output
        stays in its private transcript, outside public workflow observations.
        """
        if self.transport is None or getattr(self, 'failure_collected', False):
            return
        self.failure_collected = True
        for command in (
            ['journalctl', '-b', '--no-pager', '-n', '600',
             '--unit=gdm.service', '--unit=sddm.service', '--unit=plasmalogin.service', '--unit=display-manager.service',
             '--unit=systemd-logind.service'],
            ['journalctl', '-b', '--no-pager', '-n', '600',
             '--grep=avc:|apparmor=|onpc_kiosk|onpc-kiosk|oh-no-parent-control'],
            ['loginctl', 'list-sessions', '--no-legend'],
        ):
            self.context.lease.guard()
            self.transport.call(command, timeout=20)
        # This transport runs as root. journalctl --user-unit would therefore
        # select UID 0, silently omitting the kiosk's service output. Resolve
        # the named account afresh and scope each journal branch explicitly.
        self.context.lease.guard()
        account = self.transport.call(
            ['getent', 'passwd', 'oh-no-parent-control'], timeout=20).decode('utf-8')
        fields = account.strip().split(':')
        require(len(fields) == 7 and fields[0] == 'oh-no-parent-control'
                and re.fullmatch(r'[1-9][0-9]*', fields[2]) is not None
                and fields[5] == '/home/oh-no-parent-control',
                self.plan.prefix + ':diagnostic-account')
        self.context.lease.guard()
        self.transport.call(kiosk_journal_command(fields[2]), timeout=20)

    def observe_system_stage(self, binding, reply):
        return system_operation(self.transport, binding)

    def check_settings(self, stage, observed):
        """Compare recipe-supplied values before fixture actions or durable reply."""
        if not self.plan.settings_checks:
            return
        settings = observed.get('ui', {}).get('settings')
        if settings is not None:
            require(stage not in self.settings_observations, 'ui:selection-replay')
            current = SettingsObservation.from_settings(settings)
            expected = self.plan.settings_checks.get(stage)
            if type(expected) is str:
                require(expected in self.settings_observations, 'ui:missing-settings-observation')
                expected = self.settings_observations[expected]
            if expected is not None:
                observed['comparison'] = compare_settings(current, expected)
            self.settings_observations[stage] = current
        else:
            require(stage not in self.plan.settings_checks, 'ui:missing-settings-observation')

    def check_request(self, stage, observed):
        value = observed.get('ui', {}).get('request')
        if value is None:
            return
        require(stage not in self.request_observations, 'ui:request-replay')
        self.request_observations[stage] = RequestObservation.from_request(
            value, operation=observed.get('ui', {}).get('operation', 'kiosk-request-form'),
            binding=(self.plan.kiosk_requests.get(stage, self.plan.kiosk_request)
                     if self.plan.screen_tags[stage] == 'ui:kiosk-request-read' else
                     self.plan.overlay_requests.get(stage, self.plan.overlay_request)))

    def check_activity(self, stage, observed):
        """Capture/compare before the worker can receive a durable reply."""
        operation = self.plan.screen_tags.get(stage, '')[3:]
        activity = ACTIVITY_BINDINGS.get(operation)
        if activity is None:
            return
        endpoint, closed = activity
        require(stage not in self.activity_observations, 'ui:app-activity-replay')
        current = AppActivityObservation.from_value(observed.get('ui', {}).get('activity'),
            closed=closed, binding=endpoint,
            work_text=self.plan.work_texts.get(stage, (None,))[0],
            moves=2 if operation == 'game-resumed-activity' else 1)
        binding = self.plan.activity_checks.get(stage)
        if binding is not None:
            earlier, result = binding
            require(earlier in self.activity_observations, 'ui:missing-app-activity')
            observed['comparison'] = compare_app_activity(
                current, self.activity_observations[earlier], result=result)
        self.activity_observations[stage] = current

    def dismiss_system_prompt(self, stage, point, guard):
        """Retired coordinate rendezvous; the guest adapter owns semantic Cancel."""
        require(False, 'ui:prompt-coordinate-route-refused')

    def step(self, guard):
        require(not self.failed, self.plan.prefix + ':previous-failure')
        try:
            self._step(guard)
        except BaseException:
            self.failed = True
            # Collect while this attempt still owns its live guest. Normal
            # failures need the service/MAC evidence before outer restoration;
            # cancellation must proceed directly to owned cleanup.
            if isinstance(sys.exc_info()[1], Exception):
                try:
                    self.collect_failure()
                except Exception:
                    pass  # Preserve the original workflow failure.
            raise

    def retain_trace_sample(self, token, index, sample):
        """Exclusive immutable evidence in the attempt's owned allocation."""
        require(type(token) is str and re.fullmatch(r'[0-9a-f]{32}', token)
                and type(index) is int and 0 <= index < 256, 'ui:trace-evidence')
        path = self.context.directory / f'trace-{token}-{index:03d}.json'
        with path.open('x') as stream:
            json.dump(sample, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())

    def publish_trace_input(self, stage, token, source):
        """Release external authentication input while its owned observer runs."""
        shell = self.plan.screen_tags.get(stage, '').removeprefix('ui:') in accessible_ui.SHELL_SUCCESS_OPERATIONS
        require(shell
                and re.fullmatch(r'[0-9a-f]{32}', token)
                and re.fullmatch(r'[0-9a-f]{64}', source), 'ui:trace-input-plan')
        pending = self.context.directory / (stage + '.input.tmp')
        destination = self.context.directory / (stage + '.input.json')
        require(not os.path.lexists(destination), 'ui:trace-input-replay')
        with pending.open('x') as stream:
            json.dump({'stage': stage, 'token': token, 'source': source,
                       'child': (self.plan.overlay_requests.get(stage, self.plan.overlay_request)[0]
                                 if self.plan.overlay_request is not None
                                 else self.plan.child_bindings.get(stage, 'child')),
                       'binding': 'overlay-approve', 'values': ['ret']}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        pending.rename(destination)

    def verify_trace_input(self, stage, token):
        path = self.context.directory / (stage + '.input-done.json')
        require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 1024,
                'ui:trace-input-incomplete')
        require(json.loads(path.read_bytes()) == {'stage': stage, 'token': token},
                'ui:trace-input-incomplete')

    def wait_trace_input(self, stage, token, guard):
        """Wait for the owned worker's batch receipt before observing its result."""
        deadline = time.monotonic() + 60
        path = self.context.directory / (stage + '.input-done.json')
        while not os.path.lexists(path):
            guard()
            require(time.monotonic() < deadline, 'ui:trace-input-incomplete')
            time.sleep(0.01)
        guard()
        require(time.monotonic() < deadline, 'ui:trace-input-incomplete')
        self.verify_trace_input(stage, token)

    def submit_reboot(self, guard):
        """Only the declared input stage may consume this attempt's reboot."""
        stage = self.plan.stages[len(self.steps)] if len(self.steps) < len(self.plan.stages) else None
        transitions = self.plan.reboot_transitions
        matches = [index for index, pair in enumerate(transitions) if pair[0] == stage]
        require(not self.failed and len(matches) == 1, self.plan.prefix + ':reboot-entry')
        index = matches[0]
        submitted = self.reboot_submitted if index == 0 else index in self.additional_reboots_submitted
        prior_observed = index == 0 or (self.reboot_observed and
            all(previous in self.additional_reboots_observed for previous in range(1, index)))
        require(not submitted and prior_observed and self.boot is not None,
                self.plan.prefix + ':reboot-replay')
        guard()
        require(self.vm.read('boot')['boot_sha256'] == self.boot,
                self.plan.prefix + ':boot-changed')
        # Record intent before any input; an uncertain command is never replayed.
        if index == 0:
            self.reboot_submitted = True
        else:
            self.additional_reboots_submitted.add(index)
        name = 'customer-reboot-intent.json' if index == 0 else f'customer-reboot-{index + 1}-intent.json'
        surface = self.plan.modal_reboots.get(stage)
        with (self.context.directory / name).open('x') as stream:
            json.dump({'stage': stage,
                       'previous_boot_sha256': self.boot,
                       **({'route': 'ApplicationUI', 'surface': surface} if surface else {})}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        guard()
        if surface is None:
            self.transport.request_customer_reboot(self.boot)
            submission = {}
        else:
            require(self.ui is not None and self.ui.boot_proof == self.boot,
                    self.plan.prefix + ':reboot-modal-proof')
            failures = getattr(self.transport, 'product_failures', None)
            if failures is not None:
                failures.before_reboot()
            submission = self.ui.submit_restart(surface)
        guard()
        return {'submitted': True, 'previous_boot_sha256': self.boot, **submission}

    def submit_suspend(self, guard, *, duration, deadline):
        """One declared LIFE03 action, bound to this attempt and original boot."""
        stage = self.plan.stages[len(self.steps)] if len(self.steps) < len(self.plan.stages) else None
        require(not self.failed and self.plan.stage_actions.get(stage) == 'suspend-wake'
                and not self.suspend_submitted and self.boot is not None,
                self.plan.prefix + ':suspend-entry')
        lease = self.context.lease
        require(self.transport is not None and self.transport.lease is lease
                and lease.fd is not None
                and self.transport.config['run'] == lease.state['run']
                and self.transport.config['domain_uuid'] == lease.source.uuid
                and self.transport.config['domain_id'] == lease.state['domain_id'],
                self.plan.prefix + ':suspend-owner')
        require(type(deadline) in (int, float) and math.isfinite(deadline)
                and type(duration) in (int, float) and math.isfinite(duration)
                and 0 < duration <= 300 and time.monotonic() + duration + 30 < deadline,
                self.plan.prefix + ':suspend-deadline')
        guard()
        require(self.vm.read('boot')['boot_sha256'] == self.boot,
                self.plan.prefix + ':boot-changed')
        self.suspend_submitted = True
        with (self.context.directory / 'customer-suspend-intent.json').open('x') as stream:
            json.dump({'stage': stage, 'boot_sha256': self.boot,
                       'wake_deadline_monotonic': deadline, 'duration_seconds': duration}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        result = self.transport.suspend_wake(self.boot, duration=duration,
                                            deadline=deadline, guard=guard)
        require(self.vm.read('boot')['boot_sha256'] == self.boot,
                self.plan.prefix + ':suspend-boot-changed')
        guard()
        return result

    def _step(self, guard):
        plan, context = self.plan, self.context
        if self.trace_token is not None and plan.trace_bindings:
            guard()
            self.ui.poll_trace()
            guard()
        if len(self.steps) == len(plan.stages):
            return
        stage = plan.stages[len(self.steps)]
        path = context.directory / (stage + '.request.json')
        if not path.exists():
            return
        require(not path.is_symlink() and path.stat().st_size <= 1024, plan.prefix + ':request-file')
        request = json.loads(path.read_bytes())
        require(request == {'stage': stage, 'screenshot': None}, plan.prefix + ':request-schema')
        pending = context.directory / (stage + '.reply.tmp')
        destination = context.directory / (stage + '.reply.json')
        require(not os.path.lexists(pending) and not os.path.lexists(destination),
                plan.prefix + ':reply-replay')
        stage_started = time.monotonic()
        print(f'e2e-timing: journey={plan.prefix} stage={stage} state=started',
              file=sys.stderr, flush=True)
        guard()
        if stage in plan.activity_entries:
            require(plan.activity_entries[stage] in self.activity_observations, 'ui:missing-app-activity')
        observed = {'stage': stage, 'outcome': 'observed' if self.review else 'passed'}
        if stage == 'ready':
            reply = {plan.worker_mode: True, **plan.worker_invocations}
            if plan.overlay_request is not None:
                reply['overlay_request'] = list(plan.overlay_request)
            if plan.kiosk_request is not None:
                reply['kiosk_request'] = list(plan.kiosk_request)
            if self.review:
                reply[plan.review_mode] = True
        elif stage == 'setup-detached' and self.attached_transport is not None:
            # The installed owner already prepared this running guest and its
            # guarded connection. Attachment must not reinstall or repair it.
            context.lease.guard()
            require(self.attached_transport.lease is context.lease
                    and context.lease.fd is not None
                    and context.lease.state['phase'] == 'running'
                    and self.attached_transport.config['run'] == context.lease.state['run']
                    and self.attached_transport.config['domain_uuid'] == context.lease.source.uuid
                    and self.attached_transport.config['domain_id'] == context.lease.state['domain_id'],
                    plan.prefix + ':attached-transport')
            self.transport = self.attached_transport
            self.vm = ReadOnlyObservations(self.transport)
            observed['setup'] = {'attached_running_guest': True}
            reply = {'setup_complete': True}
        elif stage == 'setup-detached':
            install_current = getattr(context, 'install_current_package', False)
            product_free = getattr(context, 'product_free', False)
            require(type(product_free) is bool and type(install_current) is bool
                    and not (product_free and (install_current or
                             getattr(context, 'installed_snapshot', None))) and
                    (install_current is True or product_free
                     or getattr(context, 'installed_snapshot', None)),
                    plan.prefix + ':installed-snapshot-required')
            require(not install_current or
                    context.lease.capture.state['guest'].get('fixture_boundary') != 'clean'
                    or (plan.greeter_provider == 'sddm' and context.verified.package_only
                        and getattr(context, 'fixture_selection', None) is None),
                    'fixtures:e2e-install-current-not-qualified')
            if self.watch_progress is not None:
                self.watch_progress.operation('Preparing the application connection')
            with timed_stage('setup-address-discovery'):
                hostname = system.address(context.lease.source, timeout=90)
            (context.directory / 'known-hosts').write_text(f'{hostname} {context.host_key}\n')
            config = {'directory': str(context.directory), 'hostname': hostname,
                'domain_uuid': context.lease.source.uuid, 'domain_id': context.lease.view.domain_id,
                'run': context.lease.state['run']}
            transport = Transport(config, context.commands, guard=lambda _: context.lease.guard(),
                                  lease=context.lease)
            with timed_stage('setup-ssh-readiness'):
                transport.probe_ready(timeout=180)
            observation = getattr(context, 'failure_observation', None)
            if observation is not None:
                resumed = context.resumed_snapshot
                boundary = ('product-free-start' if product_free or install_current else
                            'restored-current-snapshot' if resumed else 'current-build-startup')
                observation.start(transport, boundary, at_boot=not resumed)
            prepare_request_backdrop(transport, animated=plan.animated_backdrop)
            # The snapshot's installed app persists, but its helper payload
            # belongs to the snapshot-creation run. Bootstrap has already bound
            # the guard marker to this attempt's package and selected inputs.
            if product_free:
                prepare_product_free_setup(context, transport, guard)
                observed['setup'] = {'product_free_baseline': True}
            else:
                if install_current:
                    from installed_setup import InstalledSetup
                    sddm = plan.greeter_provider == 'sddm'
                    observed['setup'] = InstalledSetup(
                        context.directory, context.verified, transport).run(
                            guard, verify=sddm, kiosk_examples=sddm)
                else:
                    prepared = prepare_installed_setup(context, transport, guard,
                        observer=getattr(context, 'fixture_observer', None))
                    observed['setup'] = {'installed_snapshot': context.installed_snapshot}
                    if prepared is not None and 'activity_fixture' in prepared:
                        observed['setup']['activity_fixture'] = prepared['activity_fixture']
                        observed['setup']['child_fixture'] = prepared['child_fixture']
            self.vm = ReadOnlyObservations(transport)
            self.transport = transport
            if ('activity_fixture' not in observed['setup'] and
                    any(tag.endswith('native-activity-launch') for tag in plan.screen_tags.values())):
                from native_fixtures import NativeFixtures
                guard()
                observed['setup']['activity_fixture'] = NativeFixtures(
                    transport, context.verified, profile='activity').verify()
                guard()
            if getattr(context, 'asset_transfer', None) is not None:
                observed['setup']['assets'] = context.asset_transfer.observe(self.vm)
            reply = {'setup_complete': True}
        else:
            reply = {'observed': stage}
            # Harness boot identity is continuity metadata, never a product
            # policy/session probe or customer assertion.
            reboot_results = [index for index, pair in enumerate(plan.reboot_transitions) if stage == pair[1]]
            if reboot_results:
                index = reboot_results[0]
                submitted = self.reboot_submitted if index == 0 else index in self.additional_reboots_submitted
                completed = self.reboot_observed if index == 0 else index in self.additional_reboots_observed
                require(submitted and not completed,
                        plan.prefix + ':unplanned-reboot')
                transition = self.vm.wait_boot_change(self.boot)
                require(transition['previous_boot_sha256'] == self.boot and
                        transition['boot_changed'] is True and
                        transition['boot_sha256'] != self.boot,
                        plan.prefix + ':reboot-result')
                self.boot = transition['boot_sha256']
                if index == 0:
                    self.reboot_observed = True
                else:
                    self.additional_reboots_observed.add(index)
                self.ui = None  # Never carry a pre-reboot recipient or UI cache.
                observed['boot_transition'] = transition
            tag = plan.screen_tags[stage]
            if tag.startswith('ui:'):
                if self.ui is None:
                    self.ui = UiObservations(self.transport, progress=self.watch_progress)
                    self.ui.trace_sink = self.retain_trace_sample
                # Check the boot before UI input on the same guarded SSH call;
                # a separate observer process added a round trip to every step.
                self.ui.boot_guard = self.boot or ''
                self.ui.overlay_request = plan.overlay_requests.get(stage, plan.overlay_request)
                self.ui.kiosk_request = plan.kiosk_requests.get(stage, plan.kiosk_request)
                if tag[3:] in accessible_ui.WORK_OPERATIONS:
                    who = tag.split('-')[1]
                    files = self.work_files[who]
                    require(not files.failed, 'work:uncertain-files')
                    self.ui.work_document_receipt = files.previous
                    self.ui.work_document_state = plan.work_texts.get(stage)
                challenge = plan.challenge_at(stage)
                if stage in self.gdm_denials:
                    require(self.gdm_denial_attempt is None, plan.prefix + ':gdm-denial-order')
                    role = 'standard' if challenge['role'] == 'other-child' else 'child'
                    attempt = session_control.observe_gdm_denial(self.transport, role, self.boot)
                    self.gdm_denial_attempt = (self.gdm_denials[stage], role, attempt)
                if tag.removeprefix('ui:') in accessible_ui.SHELL_SUCCESS_OPERATIONS:
                    def worker_input(token, source):
                        guard()
                        self.publish_trace_input(stage, token, source)
                    observed['ui'] = self.ui.observe_shell_success(worker_input, operation=tag[3:])
                    self.verify_trace_input(stage, self.ui.shell_approval_identity[:32])
                elif tag == 'ui:parent-custom-save-trace':
                    observed['ui'] = self.ui.observe_accessibility_input(
                        *plan.accessibility_inputs[stage],
                        child=plan.child_bindings.get(stage))
                elif tag in ('ui:accessibility-input-trace', 'ui:parent-save-trace'):
                    observed['ui'] = self.ui.observe_accessibility_input(
                        *plan.accessibility_inputs[stage])
                elif tag == 'ui:feedback-trace-start':
                    require(self.trace_token is None, 'ui:trace-duplicate')
                    observed['ui'] = (self.ui.start_trace(plan.trace_bindings[stage])
                                      if stage in plan.trace_bindings else self.ui.start_trace())
                    self.trace_token = observed['ui']['token']
                elif tag == 'ui:feedback-trace-finish':
                    observed['ui'] = (self.ui.finish_trace(
                        self.trace_token, terminal=plan.trace_terminals[stage])
                        if stage in plan.trace_terminals else self.ui.finish_trace(self.trace_token))
                    self.trace_token = None
                else:
                    observed['ui'] = (self.ui.observe_challenge(tag[3:], challenge)
                                      if challenge else self.ui.observe(tag[3:], **(
                                          {'child': plan.child_bindings[stage]}
                                          if stage in plan.child_bindings else {}), **(
                                          {'parent': plan.parent_bindings[stage]}
                                          if stage in plan.parent_bindings else {})))
                current = self.ui.boot_proof
                if challenge:
                    observed['challenge'] = challenge
            elif tag == GDM_DENIAL_TAG:
                require(self.gdm_denial_attempt is not None and self.gdm_denial_attempt[0] == stage,
                        plan.prefix + ':gdm-denial-order')
                _, role, attempt = self.gdm_denial_attempt
                self.gdm_denial_attempt = None
                observed['system'] = session_control.observe_gdm_denial(
                    self.transport, role, self.boot, attempt)
                self.ui.record_gdm_denial(role)
                current = self.boot
            else:
                current = self.vm.read('boot')['boot_sha256']
                require(self.boot is None or self.boot == current, plan.prefix + ':boot-changed')
                if tag.startswith('command:'):
                    observed['command'] = command_documentation.observe(self.transport, tag[8:])
                elif tag.startswith('system:'):
                    observed['system'] = self.observe_system_stage(tag[7:], reply)
            require(type(current) is str and re.fullmatch(r'[0-9a-f]{64}', current)
                    and (self.boot is None or self.boot == current), plan.prefix + ':boot-changed')
            self.boot = current
            observed['boot_sha256'] = current
            if self.classic and tag in ('system:child-entry-fresh', 'ui:fresh-child-desktop'):
                guard()
                if tag == 'system:child-entry-fresh':
                    observed['desktop_profile'] = session_control.observe(self.transport, 'child-select-classic')
                else:
                    desktop = session_control.observe(self.transport, 'child-verify-classic')
                    identity = desktop['session_sha256']
                    require(self.classic_child_session in (None, identity), 'journey:classic-session-replaced')
                    self.classic_child_session = identity
                    self.context.observed_desktop_session = desktop['desktop_session']
                    observed['desktop_profile'] = desktop
            # Accessibility input does not reset GNOME's hardware idle timer.
            # Desktop preparation belongs to the envelope, including fresh,
            # reopened and post-reboot Parent entry, never to a case recipe.
            # Child desktops retain their idle/expiry policy.
            if tag in ('ui:desktop', 'ui:fresh-parent-desktop'):
                observed['desktop_preparation'] = session_control.observe(
                    self.transport, 'parent-continuous-activity')
            if 'vt_recipient' in observed.get('system', {}):
                reply['vt_recipient'] = observed['system']['vt_recipient']
            # The worker types a text-console password after this reply. Recordings
            # stay opaque until the sign-in result; a failure keeps them opaque
            # until owned shutdown.
            if reply.get('vt_recipient', {}).get('prompt') == 'password':
                require(self.capture_protection is None, plan.prefix + ':capture-protection')
                self.capture_protection = protect_capture()
                self.capture_protection.__enter__()
            elif tag.startswith('system:console-vt-') and self.capture_protection is not None:
                self.capture_protection.__exit__(None, None, None)
                self.capture_protection = None
            if 'grid_outcome' in observed.get('ui', {}):
                reply['grid_outcome'] = observed['ui']['grid_outcome']
            for key in ('entry_focus', 'menu_position'):
                if key in observed.get('ui', {}):
                    reply[key] = observed['ui'][key]
            if 'shortcut' in observed.get('ui', {}):
                reply['shortcut_outcome'] = observed['ui']['shortcut']['outcome']
            if tag in ('ui:gdm-child-denied-return-ready', 'ui:gdm-child-denied-return-state'):
                reply['gdm_return_state'] = observed['ui']['return_state']
            if tag[3:] in accessible_ui.LOCK_RECIPIENT_OPERATIONS and tag.startswith('ui:'):
                reply['lock_recipient'] = {'surface': 'lock', 'role': tag[3:].split('-', 1)[0],
                    'challenge_id': observed['ui']['lock']['challenge_id']}
            if plan.challenge_at(stage):
                reply['challenge'] = observed['challenge']
            if tag == 'ui:station-entry-branch':
                reply['station_destination'] = observed['ui']['branch']['destination']
            if tag == 'ui:station-default-entry':
                reply['station_destination'] = observed['ui']['entry']['destination']
            if tag == 'ui:station-initial-entry':
                reply['station_destination'] = observed['ui']['entry']['destination']
            if observed.get('ui', {}).get('focused') is True:
                reply['ui_focused'] = True
        self.check_settings(stage, observed)
        self.check_request(stage, observed)
        self.check_activity(stage, observed)
        if stage == 'setup-detached' and plan.needs_daytime_preset:
            from calendar_fixture import prepare_ordinary_clock

            guard()
            observed['setup']['daytime'] = prepare_ordinary_clock(self.transport)
            guard()
        if any(stage == pair[0] for pair in plan.reboot_transitions):
            observed['reboot'] = self.submit_reboot(guard)
            # Guest monotonic times order balance reads only within one boot.
            self.earlier_time_observation = None
        if stage in plan.assertions_after:
            require(not self.review, plan.prefix + ':assertion-review')
            observed['assertion'] = {'id': plan.assertions_after[stage],
                                     'phase': plan.phases[stage]}
        if stage in plan.stage_actions:
            if self.watch_progress is not None:
                self.watch_progress.operation(
                    'Preparing the login-keyring prompt'
                    if plan.stage_actions[stage] == 'prepare-keyring'
                    else 'Keeping the test connection open through sign-in'
                    if plan.stage_actions[stage] == 'keep-ssh-session'
                    else 'Closing the kept test connection before the reboot'
                    if plan.stage_actions[stage] == 'end-ssh-session'
                    else 'Checking command refusal outside the fixture desktop'
                    if plan.stage_actions[stage] == 'refuse-command'
                    else 'Qualifying bounded synthetic fixture files'
                    if plan.stage_actions[stage] == 'synthetic-files'
                    else 'Inspecting the declared text artifact'
                    if plan.stage_actions[stage] == 'document-open'
                    else 'Inspecting declared ZIP entries and contents'
                    if plan.stage_actions[stage] == 'archive-open'
                    else 'Changing the declared synthetic attachment source'
                    if plan.stage_actions[stage] == 'source-change'
                    else 'Waiting the declared real interval under the attempt guard'
                    if plan.stage_actions[stage] == 'real-interval'
                    else 'Suspending and waking the child computer'
                    if plan.stage_actions[stage] == 'suspend-wake'
                    else 'Awaiting displayed minute countdown progression'
                    if plan.stage_actions[stage] == 'minute-progress'
                    else 'Awaiting displayed final-second countdown progression'
                    if plan.stage_actions[stage] in ('final-transition', 'second-progress')
                    else 'Waiting for natural lock after the child’s submitted work'
                    if plan.stage_actions[stage] == 'natural-expiry'
                    else 'Preparing declared native application fixtures'
                    if plan.stage_actions[stage] in ('native-refuse', 'native-verify')
                    else 'Installing a downloaded desktop from local packages'
                    if plan.stage_actions[stage] == 'install-sway'
                    else 'Preparing the declared child-account fixture')
            action = self.actions[plan.stage_actions[stage]]
            observed['fixture'] = action(self, guard)
        guard()
        self.steps.append(observed)
        self.progress(stage, observed)
        print(plan.prefix + ':stage-observed=' + stage, file=sys.stderr, flush=True)
        guard()
        if stage == 'setup-detached':
            prepared = getattr(getattr(context, 'verified', None), 'fixture_prepared', None)
            if prepared is not None:
                with timed_stage('setup-reply-readiness'):
                    prepared['controller'].require_ready(prepared['receipt'])
        # Qualified graphical recipients already require a masked password
        # field. Keep their watch recording visible, including failed results;
        # credential delivery and durable recipient acknowledgements stay gated.
        with pending.open('x') as stream:
            json.dump(reply, stream)
        pending.rename(destination)
        elapsed = time.monotonic() - stage_started
        print(f'e2e-timing: journey={plan.prefix} stage={stage} state=finished '
              f'duration_seconds={elapsed:.3f}', file=sys.stderr, flush=True)

    def validate(self):
        require(not self.failed, self.plan.prefix + ':previous-failure')
        require(self.trace_token is None, 'ui:trace-uncollected')
        require(not self.classic or self.classic_child_session is not None, 'journey:classic-session-unverified')
        require([s['stage'] for s in self.steps] == list(self.plan.stages),
                self.plan.prefix + ':missing-stages')
        return matched_screens(self.context.directory, self.plan, self.steps)


def record_installed_journey(recorder, context, plan, *, timeout=1800, actions=None,
                             journey_type=InstalledJourney):
    """Run a strict customer plan through the existing recorder and worker gate.

    Phases describe when each observation belongs; advance_after describes when
    the *next input* starts a new phase. All storage completes before that input.
    """
    require(set(plan.phases) == set(plan.stages)
            and set(plan.advance_after) <= set(plan.screen_tags), plan.prefix + ':phase-plan')

    def artifact(name, kind, value):
        return recorder.json_artifact(plan.prefix + '-' + name, kind, value, reviewed=True)

    active = None
    phase = None
    boot = None

    def enter(next_phase):
        nonlocal active, phase
        if next_phase == phase:
            return
        if active is not None:
            closing, active = active, None
            closing.__exit__(None, None, None)
        opening = recorder.step(next_phase)
        opening.__enter__()
        active, phase = opening, next_phase

    def progress(stage, observed):
        nonlocal boot
        if 'boot_sha256' in observed:
            boot = observed['boot_sha256']
        enter(plan.phases[stage])
        if boot is not None:
            recorder.continuity(boot=boot)
        artifact(stage, 'action-trace', observed)
        recorder.checkpoint('observation')
        if stage in plan.assertions_after or stage in plan.evidence_kinds:
            ref = artifact(stage + '-result', plan.evidence_kinds.get(stage, 'screen'), observed)
            if stage in plan.assertions_after:
                recorder.assertion(plan.assertions_after[stage], artifact_ids=[ref])
        if stage in plan.advance_after:
            enter(plan.advance_after[stage])
            recorder.continuity(boot=boot)

    try:
        enter('setup')
        recorder.progress.operation('Provisioning the declared fixture accounts')
        context.credentials.provision(context.lease, context.verified, context.directory,
                                      context.guestfs, context.commands)
        artifact('inputs', 'input-provenance', context.verified.inputs)
        journey = journey_type(context, progress, plan, actions=actions)
        worker = context.run_worker(observe=lambda: None, guarded_observe=journey.step,
                                    validate=journey.validate, authenticate=True, timeout=timeout)
        require(worker['shutdown_verified'] is True, plan.prefix + ':shutdown-unverified')
        ref = artifact('matched-screens', 'screen', journey.validate())
        if not plan.assertions_after:
            recorder.assertion('visible-result', artifact_ids=[ref])
        enter('end')
        recorder.continuity(boot=boot)
        artifact('continuity', 'continuity', {'boot_sha256': boot, 'stages': list(journey.plan.stages)})
        artifact('outcome', 'outcomes', {'outcome': worker['outcome']})
        artifact('worker-cleanup', 'cleanup', {name: worker[name] for name in
            ('worker_stopped', 'callback_closed', 'shutdown_verified')})
    finally:
        if active is not None:
            active.__exit__(*sys.exc_info())
