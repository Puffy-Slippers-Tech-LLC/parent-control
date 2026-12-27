"""E2E-078 and E2E-079: Riley's limits work without the countdown widget.

The countdown is optional (ONPC-CORE-TIME-003): screen limits, app limits,
requests and saved time never depend on it. Riley (`child`) is the limited
child, Jamie (`parent`) the parent and Jordan (`other-child`) an account
without limits. Each leave locks a desktop and shows the greeter's account
list: SDDM's on Kubuntu, Plasma Login Manager's on Fedora KDE. A removed widget is cases 287 and 289; here it is uninstalled or crashed.

- `kubuntu-limits-without-widget` hides only the installed applet files while
  everyone is signed out. Its absence is read on Riley's live shell before each
  check. Limits off, Riley opens S; Jamie turns limits on with an hour and saves
  H Hard and S Soft. S closes, both stay refused, while Riley's work opens and
  Jordan's S stays usable. Riley opens the request window by command; Jamie
  approves ten minutes with soft apps in KDE's prompt. When game time ends with
  daily time left the desktop locks; back from the greeter, S is closed and refused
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
broker diagnostics; `onpc_plasma_widget_absence::run_*` perform the same stages.
"""

import json

from countdown import CountdownObservation, check_countdown_balance
from greeter_entry_cases import fixture_case, history, plasma_plans
from journey_blocks import (native_activity_entry, native_activity_resume, native_usable_app, overlay_entry,
                            plasma_leave, plasma_locker_unlock, prefixed_stages, sddm_desktop, sddm_entries,
                            sddm_sign_in, sddm_station_entry)
from kubuntu_sddm_sign_in import APP_RULES, LOCKER_CHOICES, LOCKER_REQUEST, limits, station_grant
from plasma_expiry_station import PlasmaExpiryStationJourney
from plasma_panel_toggle import (HOLD_SECONDS, REQUEST, REQUEST_CHOICES, SETTINGS, PlasmaPanelJourney, parent_visit)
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


def refused(name):
    """H and S are both refused on Riley's desktop."""
    return {f'{name}-hard-refused': 'ui:overlay-native-hard-command-blocked',
            f'{name}-soft-refused': 'ui:overlay-native-soft-command-blocked'}


def riley_s(name):
    return prefixed_stages(name, native_usable_app('command', child='child', role='S', desktop_observation=False))


def uninstalled_plan(family, provider):
    """Riley's limits, request and saved time with the applet's files hidden."""
    entry = dict(provider=provider)
    # KDE's prompt needs Qt accessibility in Riley's second session: Kubuntu keeps
    # the choice made in the first, Fedora takes it in the running one. Everyone
    # is signed out at the greeter while the applet's files are hidden.
    isolate = {
        **sddm_desktop('child', 'child', 'fresh', **entry),
        'accessibility': 'system:child-plasma-accessibility',
        'child-logout': 'system:child-plasma-logout',
        'signed-out': 'system:child-entry-fresh',
        'isolate': 'system:plasma-widget-isolate',
    }
    # Limits off, S opens on Riley's widgetless desktop. Jamie turns on Riley's
    # limit with an hour and saves H Hard and S Soft; the broker reports the
    # missing widget. S closes and both stay refused; Riley's work opens.
    # Jordan's S opens.
    limited = {
        **sddm_desktop('child', 'off', 'fresh', **entry),
        'off-absent': 'system:plasma-widget-widget-absent',
        'off-accessibility': 'system:child-plasma-accessibility',
        **riley_s('soft-app'),
        **plasma_leave('child', 'off-leave'),
        **parent_visit('enable', provider),
        'enable-toggle': 'ui:parent-toggle-enabled',
        'enable-saved': 'ui:parent-save-enabled',
        'enable-allowance': 'ui:allowance-60-select',
        'enable-allowance-read': 'ui:allowance-60-read',
        'enable-settings': 'ui:parent-selected',
        'enable-time': 'ui:time-explanation-reach-read',
        **APP_RULES,
        **plasma_leave('parent', 'enable-leave', logout=True),
        **sddm_desktop('child', 'on', 'retained', **entry),
        'on-absent': 'system:plasma-widget-widget-absent',
        'enable-warning': 'system:plasma-widget-widget-warning',
        'soft-app-closed': 'ui:overlay-native-soft-closed',
        **refused('on'),
        **native_activity_entry('work', child='child', desktop_observation=False),
        **plasma_leave('child', 'on-leave'),
        **sddm_desktop('other-child', 'peer', 'fresh', **entry),
        **prefixed_stages('peer-app', native_usable_app('command', child='other-child', role='S',
                                                        desktop_observation=False)),
        **plasma_leave('other-child', 'peer-leave', logout=True),
    }
    # The request window opens by command; Jamie approves ten minutes with soft
    # apps in KDE's prompt. H stays refused, S opens. When game time ends with
    # daily time left the desktop locks; back from the greeter, S is closed and
    # refused again.
    request_window = {
        **sddm_desktop('child', 'request', 'retained', **entry),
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
        **sddm_desktop('child', 'back', 'retained', **entry),
        'back-absent': 'system:plasma-widget-widget-absent',
        'back-soft-closed': 'ui:overlay-native-soft-closed',
        **refused('back'),
    }
    # With daily time ticking Riley opens Approved time by command, reads it
    # twice and confirms Pause timer, which signs out to the greeter. The station
    # reads the saved time twice, unchanged. Riley signs in again: the time starts
    # once, both apps stay refused and the applet stays uninstalled.
    pause = {
        **overlay_entry('pause', 'command', form_operation='request-overlay-riley-ready'),
        'pause-tab': 'ui:overlay-saved-tab-approved',
        'pause-read': 'ui:overlay-saved-read',
        'pause-reread': 'ui:overlay-saved-read',
        'pause-warning': 'ui:overlay-allowance-pause',
        'pause-confirm': 'ui:overlay-allowance-logout-confirm',
        **prefixed_stages('saved', sddm_station_entry(**entry)),
        'saved-child': 'ui:kiosk-request-child',
        'saved-tab': 'ui:kiosk-saved-tab-approved',
        'saved-read': 'ui:kiosk-saved-read',
        'saved-reread': 'ui:kiosk-saved-read',
        'saved-cancel': 'ui:kiosk-request-cancel',
        'saved-returned': f'ui:{provider}-station-returned',
        **sddm_desktop('child', 'resumed', 'fresh', **entry),
        'resumed-absent': 'system:plasma-widget-widget-absent',
        **overlay_entry('resumed-overlay', 'command', form_operation='request-overlay-riley-ready'),
        'resumed-tab': 'ui:overlay-saved-tab-approved',
        'resumed-read': 'ui:overlay-saved-read',
        'resumed-cancel': 'ui:overlay-request-cancel',
        'resumed-closed': 'ui:overlay-desktop',
        **refused('resumed'),
        'restore': 'system:plasma-widget-restore',
    }
    steps = (isolate, limited, request_window, pause)
    screens = {stage: tag for step in steps for stage, tag in step.items()}
    require(len(screens) == sum(len(step) for step in steps), 'widget-absence:stage-names')
    return history(
        family + '-limits-without-widget', family + '_limits_without_widget', steps,
        entries=sddm_entries(screens), greeter_provider=provider,
        settings_checks={stage: SETTINGS[stage] for stage in ('enable-parent-selected', 'enable-settings')},
        balance_checks={'enable-time': 3600},
        kiosk_request=REQUEST, overlay_request=REQUEST,
        stage_actions={'child-desktop': 'keep-ssh-session', 'soft-end-wait': 'soft-end',
                       'pause-read': 'real-interval', 'saved-read': 'real-interval'},
        assertions_after={'enable-warning': 'widget-unavailable-reported',
                          'peer-app-submitted': 'peer-soft-app-usable', 'resumed-soft-refused': 'visible-result'},
        evidence_kinds={'isolate': 'intervention', 'restore': 'intervention', 'enable-warning': 'backend',
                        'peer-app-submitted': 'other-user'})


def crash_plan(family, provider):
    """Riley's limits while the shell behind the countdown is crashed, and its return."""
    entry = dict(provider=provider)
    # Riley's first sign-in turns on Qt accessibility for the next one. Jordan's
    # work waits behind a lock. Jamie gives Riley no daily time, H Hard and S Soft.
    setup = {
        **sddm_desktop('child', 'child', 'fresh', **entry),
        'accessibility': 'system:child-plasma-accessibility',
        'child-logout': 'system:child-plasma-logout',
        **sddm_desktop('other-child', 'peer', 'fresh', **entry),
        **native_activity_entry('peer-work', child='other-child', desktop_observation=False),
        **plasma_leave('other-child', 'peer-leave'),
        **limits(sddm_sign_in('parent', **entry), 0, provider),
        **APP_RULES,
        **plasma_leave('parent', 'setup-leave'),
    }
    # A real 20-minute station grant; Jamie reads its end and signs out. Riley's
    # fresh desktop shows one working countdown; the work opens and H is refused.
    working = {
        **prefixed_stages('limit', station_grant(LOCKER_CHOICES, provider)),
        **sddm_desktop('parent', 'deadline', 'retained', **entry),
        'granted-balance': 'ui:revoke-balances',
        **plasma_leave('parent', 'deadline-leave', logout=True),
        **sddm_desktop('child', 'working', 'fresh', **entry),
        'working-panel': 'system:child-plasma-panel-countdown',
        'working-countdown': 'ui:child-countdown-present',
        **native_activity_entry('work', child='child', desktop_observation=False),
        'working-hard-refused': 'ui:overlay-native-hard-command-blocked',
    }
    # Plasma's restart is held and only Riley's shell is killed. The same work
    # takes input and S is refused; left alone, the desktop locks at the grant's
    # end, where Riley's password is refused at zero. The shell stays gone.
    crash = {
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
    # station's estimate starts from that reading. Its approval returns Riley to
    # the same desktop and work, still without a shell. Releasing the hold
    # restarts it with one countdown agreeing with Parent's reading.
    recovery = {
        **sddm_desktop('other-child', 'peer-return', 'retained', **entry),
        **native_activity_resume('peer-resume', child='other-child'),
        **plasma_leave('other-child', 'peer-final', logout=True),
        **parent_visit('ended', provider),
        'ended-balance': 'ui:time-explanation-refresh-read',
        **plasma_leave('parent', 'ended-leave'),
        **station_grant(LOCKER_CHOICES, provider),
        **sddm_desktop('parent', 'running', 'retained', **entry),
        'running-balance': 'ui:revoke-balances',
        **plasma_leave('parent', 'running-leave', logout=True),
        **sddm_desktop('child', 'returned', 'retained', **entry),
        'returned-absent': 'system:plasma-widget-shell-absent',
        **native_activity_resume('returned-work', child='child'),
        'returned-soft-refused': 'ui:overlay-native-soft-command-blocked',
        'restart-release': 'system:plasma-widget-release',
        'released-panel': 'system:child-plasma-panel-countdown',
        'released-countdown': 'ui:child-countdown-present',
        'released-signals': 'system:plasma-widget-shell-signals',
        **plasma_leave('child', 'released-leave'),
    }
    steps = (setup, working, crash, recovery)
    screens = {stage: tag for step in steps for stage, tag in step.items()}
    require(len(screens) == sum(len(step) for step in steps), 'widget-crash:stage-names')
    return history(
        family + '-limits-after-widget-crash', family + '_limits_after_widget_crash', steps,
        entries=sddm_entries(screens), minutes=0, greeter_provider=provider,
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


E2E_CASES = {
    'kubuntu-limits-without-widget': fixture_case(
        'E2E-078/kubuntu-limits-without-widget', plasma_plans(uninstalled_plan), WidgetAbsenceJourney, 9000,
        {'soft-end': PlasmaExpiryStationJourney.wait, 'real-interval': interval_action(HOLD_SECONDS)}),
    'kubuntu-limits-after-widget-crash': fixture_case(
        'E2E-079/kubuntu-limits-after-widget-crash', plasma_plans(crash_plan), WidgetCrashJourney, 9000,
        {'real-interval': PlasmaExpiryStationJourney.wait}),
}
