"""E2E-078 and E2E-079 on Kubuntu: Riley's limits work without the countdown widget.

The countdown is optional (ONPC-CORE-TIME-003): screen limits, app limits,
requests and saved time never depend on it. Riley (`child`) is the limited
child, Jamie (`parent`) the parent and Jordan (`other-child`) an account
without limits. Each leave locks a desktop and shows SDDM's account list.
A removed widget is cases 287 and 289; here it is uninstalled or crashed.

- `kubuntu-limits-without-widget` hides only the installed applet files while
  everyone is signed out. Its absence is read on Riley's live shell before each
  check. Limits off, Riley opens S; Jamie turns limits on with an hour and saves
  H Hard and S Soft. S closes, both stay refused, while Riley's work opens and
  Jordan's S stays usable. Riley opens the request window by command; Jamie
  approves ten minutes with soft apps in KDE's prompt. When game time ends with
  daily time left the desktop locks; back from SDDM, S is closed and refused
  again. Pause timer signs Riley out with daily time ticking; the station reads
  the saved time twice, unchanged, and the next sign-in starts it once.
- `kubuntu-limits-after-widget-crash` starts from a working countdown, a
  twenty-minute station grant and no daily time. Plasma's automatic restart is
  held and only Riley's recorded shell is killed: KWin, the session and the work
  stay. Without the shell the work takes input, S is refused and the desktop
  locks itself at the grant's end; its lock screen refuses Riley's password at
  zero. After Jordan's work and Jamie's zero reading, the station's approval
  returns Riley to the same desktop, still without a shell. Releasing the hold
  restarts it: one working countdown agrees with Parent without another save or
  approval.

`plasma_widget_fault.py` owns the guest-side faults, their absence reads and
broker diagnostics; `onpc_plasma_widget_absence::run` performs the same stages.
"""

import json

from countdown import CountdownObservation, check_countdown_balance
from greeter_entry_cases import history, run
from journey_blocks import (native_activity_entry, native_activity_resume, native_usable_app, overlay_entry,
                            parent_management, plasma_leave, plasma_locker_unlock, prefixed_stages, sddm_desktop,
                            sddm_entries, sddm_sign_in, sddm_station_entry)
from kubuntu_sddm_sign_in import APP_RULES, LOCKER_CHOICES, LOCKER_REQUEST, limits, station_grant
from plasma_expiry_station import PlasmaExpiryStationJourney
from plasma_panel_toggle import HOLD_SECONDS, REQUEST, REQUEST_CHOICES, SETTINGS, PlasmaPanelJourney
from private_artifacts import require
from real_interval import interval_action
from request_flow import overlay_authentication, prepared_request
import system_runner as system


# Guest fixture actions behind the plans' `system:plasma-widget-*` stages.
FIXTURE = {'plasma-widget-' + action: action for action in (
    'isolate', 'widget-absent', 'widget-warning', 'restore', 'hold', 'crash', 'shell-absent', 'release',
    'shell-signals')}
# Riley's desktop is unlocked when game time has at most this long left.
WAIT_MARGIN_SECONDS = 90


def parent_visit(name):
    """Jamie signs in beside the locked desktops and selects Riley in a new Parent window."""
    return {**sddm_desktop('parent', name, 'fresh'),
            **prefixed_stages(name, {**parent_management(), 'parent-command': 'ui:plasma-parent-command-launch'})}


def refused(name):
    """H and S are both refused on Riley's desktop."""
    return {f'{name}-hard-refused': 'ui:overlay-native-hard-command-blocked',
            f'{name}-soft-refused': 'ui:overlay-native-soft-command-blocked'}


def riley_s(name):
    return prefixed_stages(name, native_usable_app('command', child='child', role='S', desktop_observation=False))


# --- Uninstalled applet ---

# Riley's first sign-in turns on Qt accessibility for the next one, so KDE's
# prompt is public. Everyone is signed out at SDDM while the applet's files are
# hidden.
ISOLATE = {
    **sddm_desktop('child', 'child', 'fresh'),
    'accessibility': 'system:child-plasma-accessibility',
    'child-logout': 'system:child-plasma-logout',
    'signed-out': 'system:child-entry-fresh',
    'isolate': 'system:plasma-widget-isolate',
}
# Limits off, S opens on Riley's widgetless desktop. Jamie turns on Riley's
# limit with an hour and saves H Hard and S Soft; the broker reports the missing
# widget. S closes and both stay refused; Riley's work opens. Jordan's S opens.
LIMITS = {
    **sddm_desktop('child', 'off', 'fresh'),
    'off-absent': 'system:plasma-widget-widget-absent',
    **riley_s('soft-app'),
    **plasma_leave('child', 'off-leave'),
    **parent_visit('enable'),
    'enable-toggle': 'ui:parent-toggle-enabled',
    'enable-saved': 'ui:parent-save-enabled',
    'enable-allowance': 'ui:allowance-60-select',
    'enable-allowance-read': 'ui:allowance-60-read',
    'enable-settings': 'ui:parent-selected',
    'enable-time': 'ui:time-explanation-reach-read',
    **APP_RULES,
    **plasma_leave('parent', 'enable-leave', logout=True),
    **sddm_desktop('child', 'on', 'retained'),
    'on-absent': 'system:plasma-widget-widget-absent',
    'enable-warning': 'system:plasma-widget-widget-warning',
    'soft-app-closed': 'ui:overlay-native-soft-closed',
    **refused('on'),
    **native_activity_entry('work', child='child', desktop_observation=False),
    **plasma_leave('child', 'on-leave'),
    **sddm_desktop('other-child', 'peer', 'fresh'),
    **prefixed_stages('peer-app', native_usable_app('command', child='other-child', role='S',
                                                    desktop_observation=False)),
    **plasma_leave('other-child', 'peer-leave', logout=True),
}
# The request window opens by command; Jamie approves ten minutes with soft apps
# in KDE's prompt. H stays refused, S opens. When game time ends with daily
# time left the desktop locks; back from SDDM, S is closed and refused again.
REQUEST_WINDOW = {
    **sddm_desktop('child', 'request', 'retained'),
    'request-absent': 'system:plasma-widget-widget-absent',
    **overlay_entry('request', 'command', form_operation='request-overlay-riley-ready'),
    **prepared_request(prefix='new', entry='open', initial='observed', surface='overlay', **REQUEST_CHOICES),
    **overlay_authentication(result='approval', prefix='approval'),
    'request-closed': 'ui:overlay-desktop',
    # H and S share one fixture slot: H is refused before S opens in it.
    'approved-hard-refused': 'ui:overlay-native-hard-command-blocked',
    **riley_s('soft-use'),
    'soft-end-wait': 'system:child-entry-same',
    'soft-end-lock': 'system:child-plasma-expiry-lock',
    'soft-end-return': 'system:child-plasma-return-greeter',
    **sddm_desktop('child', 'back', 'retained'),
    'back-absent': 'system:plasma-widget-widget-absent',
    'back-soft-closed': 'ui:overlay-native-soft-closed',
    **refused('back'),
}
# With daily time ticking Riley opens Approved time by command, reads it twice
# and confirms Pause timer, which signs out to SDDM. The station reads the saved
# time twice, unchanged. Riley signs in again: the time starts once, both apps
# stay refused and the applet stays uninstalled.
PAUSE = {
    **overlay_entry('pause', 'command', form_operation='request-overlay-riley-ready'),
    'pause-tab': 'ui:overlay-saved-tab-approved',
    'pause-read': 'ui:overlay-saved-read',
    'pause-reread': 'ui:overlay-saved-read',
    'pause-warning': 'ui:overlay-allowance-pause',
    'pause-confirm': 'ui:overlay-allowance-logout-confirm',
    **prefixed_stages('saved', sddm_station_entry()),
    'saved-child': 'ui:kiosk-request-child',
    'saved-tab': 'ui:kiosk-saved-tab-approved',
    'saved-read': 'ui:kiosk-saved-read',
    'saved-reread': 'ui:kiosk-saved-read',
    'saved-cancel': 'ui:kiosk-request-cancel',
    'saved-returned': 'ui:sddm-station-returned',
    **sddm_desktop('child', 'resumed', 'fresh'),
    'resumed-absent': 'system:plasma-widget-widget-absent',
    **overlay_entry('resumed-overlay', 'command', form_operation='request-overlay-riley-ready'),
    'resumed-tab': 'ui:overlay-saved-tab-approved',
    'resumed-read': 'ui:overlay-saved-read',
    'resumed-cancel': 'ui:overlay-request-cancel',
    'resumed-closed': 'ui:overlay-desktop',
    **refused('resumed'),
    'restore': 'system:plasma-widget-restore',
}
UNINSTALLED_STEPS = (ISOLATE, LIMITS, REQUEST_WINDOW, PAUSE)
UNINSTALLED_SCREENS = {stage: tag for step in UNINSTALLED_STEPS for stage, tag in step.items()}
require(len(UNINSTALLED_SCREENS) == sum(len(step) for step in UNINSTALLED_STEPS), 'widget-absence:stage-names')
UNINSTALLED_PLAN = history(
    'kubuntu-limits-without-widget', 'kubuntu_limits_without_widget', UNINSTALLED_STEPS,
    entries=sddm_entries(UNINSTALLED_SCREENS), greeter_provider='sddm',
    settings_checks={stage: SETTINGS[stage] for stage in ('enable-parent-selected', 'enable-settings')},
    balance_checks={'enable-time': 3600},
    kiosk_request=REQUEST, overlay_request=REQUEST,
    stage_actions={'child-desktop': 'keep-ssh-session', 'soft-end-wait': 'soft-end',
                   'pause-read': 'real-interval', 'saved-read': 'real-interval'},
    assertions_after={'enable-warning': 'widget-unavailable-reported', 'peer-app-submitted': 'peer-soft-app-usable',
                      'resumed-soft-refused': 'visible-result'},
    evidence_kinds={'isolate': 'intervention', 'restore': 'intervention', 'enable-warning': 'backend',
                    'peer-app-submitted': 'other-user'})


# --- Crashed shell ---

# Riley's first sign-in turns on Qt accessibility for the next one. Jordan's
# work waits behind a lock. Jamie gives Riley no daily time, H Hard and S Soft.
SETUP = {
    **sddm_desktop('child', 'child', 'fresh'),
    'accessibility': 'system:child-plasma-accessibility',
    'child-logout': 'system:child-plasma-logout',
    **sddm_desktop('other-child', 'peer', 'fresh'),
    **native_activity_entry('peer-work', child='other-child', desktop_observation=False),
    **plasma_leave('other-child', 'peer-leave'),
    **limits(sddm_sign_in('parent'), minutes=0),
    **APP_RULES,
    **plasma_leave('parent', 'setup-leave'),
}
# A real 20-minute station grant; Jamie reads its end and signs out. Riley's
# fresh desktop shows one working countdown; the work opens and H is refused.
WORKING = {
    **prefixed_stages('limit', station_grant(LOCKER_CHOICES)),
    **sddm_desktop('parent', 'deadline', 'retained'),
    'granted-balance': 'ui:revoke-balances',
    **plasma_leave('parent', 'deadline-leave', logout=True),
    **sddm_desktop('child', 'working', 'fresh'),
    'working-panel': 'system:child-plasma-panel-countdown',
    'working-countdown': 'ui:child-countdown-present',
    **native_activity_entry('work', child='child', desktop_observation=False),
    'working-hard-refused': 'ui:overlay-native-hard-command-blocked',
}
# Plasma's restart is held and only Riley's shell is killed. The same work takes
# input and S is refused; left alone, the desktop locks at the grant's end, where
# Riley's password is refused at zero. The shell stays gone.
CRASH = {
    'restart-hold': 'system:plasma-widget-hold',
    'shell-crash': 'system:plasma-widget-crash',
    **native_activity_resume('crashed-work', child='child'),
    'crashed-soft-refused': 'ui:overlay-native-soft-command-blocked',
    'expiry-wait': 'system:child-entry-same',
    'expiry-lock': 'system:child-plasma-expiry-lock',
    **plasma_locker_unlock('expired', 'time-denied'),
    'expired-absent': 'system:plasma-widget-shell-absent',
    'expired-return': 'system:child-plasma-return-greeter',
}
# Jordan continues the same work. Jamie reads Riley's time at zero; the
# station's estimate starts from that reading. Its approval returns Riley to the
# same desktop and work, still without a shell. Releasing the hold restarts it
# with one countdown agreeing with Parent's reading.
RECOVERY = {
    **sddm_desktop('other-child', 'peer-return', 'retained'),
    **native_activity_resume('peer-resume', child='other-child'),
    **plasma_leave('other-child', 'peer-final', logout=True),
    **parent_visit('ended'),
    'ended-balance': 'ui:time-explanation-refresh-read',
    **plasma_leave('parent', 'ended-leave'),
    **station_grant(LOCKER_CHOICES),
    **sddm_desktop('parent', 'running', 'retained'),
    'running-balance': 'ui:revoke-balances',
    **plasma_leave('parent', 'running-leave', logout=True),
    **sddm_desktop('child', 'returned', 'retained'),
    'returned-absent': 'system:plasma-widget-shell-absent',
    **native_activity_resume('returned-work', child='child'),
    'returned-soft-refused': 'ui:overlay-native-soft-command-blocked',
    'restart-release': 'system:plasma-widget-release',
    'released-panel': 'system:child-plasma-panel-countdown',
    'released-countdown': 'ui:child-countdown-present',
    'released-signals': 'system:plasma-widget-shell-signals',
    **plasma_leave('child', 'released-leave'),
}
CRASH_STEPS = (SETUP, WORKING, CRASH, RECOVERY)
CRASH_SCREENS = {stage: tag for step in CRASH_STEPS for stage, tag in step.items()}
require(len(CRASH_SCREENS) == sum(len(step) for step in CRASH_STEPS), 'widget-crash:stage-names')
CRASH_PLAN = history(
    'kubuntu-limits-after-widget-crash', 'kubuntu_limits_after_widget_crash', CRASH_STEPS,
    entries=sddm_entries(CRASH_SCREENS), minutes=0, greeter_provider='sddm',
    balance_checks={'ended-balance': 0}, kiosk_request=LOCKER_REQUEST,
    activity_checks={'crashed-work-opened': ('work-capture', 'same'),
                     'peer-resume-opened': ('peer-work-capture', 'same'),
                     'returned-work-opened': ('work-capture', 'same')},
    stage_actions={'child-desktop': 'keep-ssh-session', 'expiry-wait': 'real-interval'},
    assertions_after={'peer-resume-submitted': 'peer-work-continues', 'released-countdown': 'visible-result',
                      'released-signals': 'shell-loss-reported'},
    evidence_kinds={'restart-hold': 'intervention', 'shell-crash': 'intervention',
                    'restart-release': 'intervention', 'released-signals': 'backend',
                    'peer-resume-submitted': 'other-user'})


class WidgetFault:
    """Routes the plans' `system:plasma-widget-*` stages to the attempt-owned guest fixture."""

    def observe_system_stage(self, binding, reply):
        if binding not in FIXTURE:
            return super().observe_system_stage(binding, reply)
        self.context.lease.guard()
        result = json.loads(self.transport.call(
            ['env', 'ONPC_EXPECTED_RUN=' + self.context.lease.state['run'], 'PYTHONDONTWRITEBYTECODE=1',
             '/usr/bin/python3', '-B', system.PAYLOAD + '/plasma_widget_fault.py', FIXTURE[binding]],
            timeout=300))
        require(type(result) is dict and all(value is True for value in result.values()), 'widget-fault:result')
        return {'operation': binding, 'outcome': 'passed', **result}


class WidgetAbsenceJourney(WidgetFault, PlasmaPanelJourney):
    """Approved time as in case 289; game time ends from KDE's approval."""

    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions)
        self.session = self.wait_target = None

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'new-estimate':
            request = observed['ui']['valid_choice']['request']
            require(request['child'] == 'fixture-child' and request['approver'] == 'fixture-parent'
                    and request['duration_seconds'] == REQUEST[2] and request['allow_soft'] is REQUEST[3],
                    'widget-absence:request-choices')
        elif stage == 'approval-open':
            self.game = observed['ui']['approval']['soft_app_seconds']
            require(self.game == REQUEST[2], 'widget-absence:game-time')
        elif stage == 'soft-end-wait':
            # Game time runs from the approval, issued before the success read.
            self.session = observed['system']['session_sha256']
            self.wait_target = (self.marks['approval-success'] / 1e9 + self.game - WAIT_MARGIN_SECONDS)
            require(self.wait_target - self.marks[stage] / 1e9 >= 30, 'widget-absence:late-wait')
        elif stage == 'soft-end-lock':
            # Unlocked when the observer started, shortly before game time's end.
            lock = observed['system']
            require(lock['session_sha256'] == self.session and lock['armed_ns'] is not None,
                    'widget-absence:game-time-lock')
        elif stage == 'resumed-read':
            # The fresh sign-in starts the saved time once: at most the time since the station's read is gone.
            observed['comparison'] = self.check_approved_time(stage, observed['ui'], redeemed=True)


class WidgetCrashJourney(WidgetFault, PlasmaExpiryStationJourney):
    """Case 287's deadline, lock and grant readings; the restarted countdown against Parent."""

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'limit-new-estimate':
            value = observed['ui']['valid_choice']
            require({key: value['request'][key] for key in LOCKER_CHOICES} == LOCKER_CHOICES
                    and value['estimate'] == {**value['estimate'], 'kind': 'fixed',
                                              'seconds': LOCKER_CHOICES['duration_seconds']},
                    'widget-crash:request')
        elif stage == 'granted-balance':
            current = self.reading(stage, observed, 0)
            self.issued(current, 'limit-', LOCKER_CHOICES['duration_seconds'])
            # Riley still signs in, works and loses the shell before the observer arms.
            require(current['grant'] >= 600, 'widget-crash:grant-headroom')
            self.deadline = self.end(current, current['grant'])
        elif stage == 'released-countdown':
            # One clock counts the approval: Parent's reading less the real time since.
            current = self.readings['running-balance']
            observed['comparison'] = check_countdown_balance(
                CountdownObservation.from_value(observed['ui']['countdown'], present=True),
                seconds=current['total'], precision_seconds=current['precision'],
                observed_monotonic_ns=current['guest'][1], max_elapsed_seconds=None)


def uninstalled(recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-078/kubuntu-limits-without-widget'
    run(recorder, context, UNINSTALLED_PLAN, WidgetAbsenceJourney, 9000,
        {'soft-end': PlasmaExpiryStationJourney.wait, 'real-interval': interval_action(HOLD_SECONDS)})


def crashed(recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-079/kubuntu-limits-after-widget-crash'
    run(recorder, context, CRASH_PLAN, WidgetCrashJourney, 9000,
        {'real-interval': PlasmaExpiryStationJourney.wait})


E2E_CASES = {'kubuntu-limits-without-widget': uninstalled, 'kubuntu-limits-after-widget-crash': crashed}
