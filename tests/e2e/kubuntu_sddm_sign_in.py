"""Installed qualification of the stock SDDM sign-in operations.

Kubuntu: desktop choice in SDDM's menu (including Sway, installed after limits
were turned on), wrong password, cancel, a retained return and automatic sign-in.
Ubuntu: SDDM selected temporarily for one Plasma Wayland entry, then GDM
restored with native GNOME entries and its automatic sign-in refused for the limited child.
Kubuntu station: a real approval from the station opened at SDDM.
Kubuntu lock screen: zero-time refusal and a late unlock after a real grant,
with removed panels. E2E histories add the shared fixture apps' rules, work
and refusals (`APP_RULES`, `CHILD_WORK`, `retained_work`).
Kubuntu diagnostics: Parent's FEED08 export on Plasma records the child's
earlier SDDM wrong password, zero-time refusal and accepted entry.
"""

from contextlib import ExitStack

from accessible_ui import MATCH_APPS
from attachment_composition import DiagnosticExportJourney, diagnostic_export
from desktop_choice_case import install_sway
from feedback_composition import text_fragment
from installed_journey import JourneyPlan
from journey_blocks import (native_activity_entry, native_activity_resume, parent_management,
                            plasma_locker_unlock, prefixed_stages, sddm_challenges, sddm_sign_in,
                            sddm_station_entry)
from journey_checks import AllowanceJourney
from kiosk_approval import KioskApprovalJourney
from kiosk_approved_flow import approved_request
from parent_setup_qualification import ParentJourneyQualification
from private_artifacts import require
from request_flow import prepared_request
from saved_time_away_daily import ACTIONS
from saved_time_fresh_login import deferred_approval
from saved_time_kiosk_pause_reuse import SavedTimeKioskPauseReuseJourney
from saved_time_retained_unlock import SECONDS_MARGIN, check_game_time
from synthetic_files import diagnostic_export_actions
from ui_observations import SettingsObservation


# Each greeter's Plasma session opens Parent under its own login service.
PARENT_COMMANDS = {'sddm': 'ui:plasma-parent-command-launch', 'plasmalogin': 'ui:plasmalogin-parent-command-launch'}


# Parent signs in and gives the child the declared daily minutes.
def limits(entry, minutes=30, provider='sddm'):
    return {
        **entry,
        'parent-desktop': 'system:parent-plasma-desktop',
        **{**parent_management(), 'parent-command': PARENT_COMMANDS[provider]},
        'allowance-configured': {30: 'ui:time-explanation-setup-thirty-read',
                                 0: 'ui:time-explanation-setup-zero-read'}[minutes],
        'saved-settings': 'ui:parent-selected',
    }


def parent_window(child='child', provider='sddm'):
    """Parent's first entry to Plasma, with a new Parent window on the declared child.

    `onpc_plasma_lifecycle::parent_window` performs the same entry."""
    return {**sddm_sign_in('parent', provider=provider), 'parent-desktop': 'system:parent-plasma-desktop',
            **parent_management(child=child), 'parent-command': PARENT_COMMANDS[provider]}


def visit(name, allowance, session=None, provider='sddm'):
    """Parent signs in again at the greeter, selects the child and sets the declared daily time."""
    return {
        **sddm_sign_in('parent', name, session=session, provider=provider),
        f'{name}-desktop': 'system:parent-plasma-desktop',
        **prefixed_stages(name, {**parent_management(), 'parent-command': PARENT_COMMANDS[provider]}),
        f'{name}-allowance-configured': allowance,
        f'{name}-saved-settings': 'ui:parent-selected',
    }


def invoked(stage_tags):
    """Greeter, Plasma lock screen and keyboard draft stages; the shared kiosk approval observes the station's return."""
    return tuple(stage for stage, tag in stage_tags.items()
                 if tag.startswith(('ui:sddm-', 'ui:plasmalogin-', 'ui:plasma-locker-', 'ui:native-draft-'))
                 and not tag.endswith('-station-returned') and tag != PARENT_COMMANDS['plasmalogin'])


def first_limits(minutes):
    """Initial settings and balance checks of `limits`."""
    return ({'parent-selected': SettingsObservation('fixture-child', False, ('0 minutes',)),
             'saved-settings': SettingsObservation('fixture-child', True, (f'{minutes} minutes',))},
            {'allowance-configured': minutes * 60})


def plan(prefix, worker_mode, screens, *, entries, minutes=30, settings_checks=None, balance_checks=None,
         **options):
    """SDDM and Plasma lock screen and app stages are invoked; every other stage is observed in order."""
    settings, balances = first_limits(minutes)
    return JourneyPlan(
        prefix=prefix, worker_mode=worker_mode, greeter_provider='sddm', screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(screens, 'step-1'),
                next(iter(screens)): 'start'},
        invocations=invoked(screens),
        challenges=sddm_challenges(entries),
        ordinary_daytime=True,
        settings_checks={**settings, **(settings_checks or {})},
        balance_checks={**balances, **(balance_checks or {})},
        **options)


PLAN = plan('sddm-sign-in', 'sddm_sign_in', {
    **limits(sddm_sign_in('parent')),
    'parent-logout': 'system:parent-plasma-logout',
    **sddm_sign_in('parent', 'parent-gnome', session='gnome'),
    'parent-gnome-desktop': 'system:desktop-parent-gnome-sddm-runs',
    **sddm_sign_in('parent', 'parent-xfce', session='xfce'),
    'parent-xfce-desktop': 'system:desktop-parent-xfce-sddm-runs',
    **sddm_sign_in('child', 'child-sway', session='sway', result='refused'),
    **sddm_sign_in('child', 'child-wrong', result='wrong'),
    **sddm_sign_in('child', 'child-cancel', result='cancel'),
    **sddm_sign_in('child', session='plasma'),
    'child-desktop': 'system:child-plasma-desktop',
    'child-lock': 'system:child-plasma-lock',
    'child-return': 'system:child-plasma-return-greeter',
    **sddm_sign_in('child', 'child-retained-wrong', result='wrong'),
    **sddm_sign_in('child', 'child-retained'),
    'child-retained-desktop': 'system:child-plasma-retained-desktop',
    'autologin-enable': 'system:autologin-child-enable',
    'autologin-list': 'ui:sddm-child-refused',
    'autologin-refused': 'system:autologin-child-refused',
    'autologin-restore': 'system:autologin-restore',
}, entries=(('parent', 'parent'), ('parent', 'parent-gnome'), ('parent', 'parent-xfce'),
            ('child', 'child-sway'), ('child', 'child-wrong'), ('child', 'child'),
            ('child', 'child-retained-wrong'), ('child', 'child-retained')),
   stage_actions={'parent-desktop': 'keep-ssh-session', 'saved-settings': 'install-sway',
                  # A reboot ends the guest's SSH server; close the connection first.
                  'child-retained-desktop': 'end-ssh-session'},
   reboot_transition=('autologin-enable', 'autologin-list'))

# The reboot after restoring GDM ends Parent's Plasma session.
UBUNTU_PLAN = plan('ubuntu-sddm-sign-in', 'ubuntu_sddm_sign_in', {
    'install-sddm': 'system:display-manager-sddm-install',
    'select-sddm': 'system:display-manager-sddm',
    **limits(sddm_sign_in('parent', session='plasma')),
    'restore-gdm': 'system:display-manager-restore',
    'gdm-greeter': 'ui:gdm-list',
    'gdm-exemptions': 'system:display-manager-gnome-exemptions',
    # GDM shows no greeter after refusing automatic sign-in, even without the
    # product, so only the refusal is checked.
    'autologin-enable': 'system:autologin-child-enable',
    'autologin-refused': 'system:autologin-child-refused',
    'autologin-restore': 'system:autologin-restore',
}, entries=(('parent', 'parent'),),
   reboot_transition=('select-sddm', 'parent-greeter'),
   additional_reboot_transitions=(('restore-gdm', 'gdm-greeter'), ('autologin-enable', 'autologin-refused')))

# Keep Jamie's desktop locked for both exits. SDDM must show the list
# before Jamie resumes that desktop, even when there's only one to resume.
STATION_CHOICES = dict(child='fixture-child', approver='fixture-parent', duration_seconds=75, allow_soft=True)
STATION_PLAN = plan('kubuntu-station-approval', 'kubuntu_station_approval', {
    **limits(sddm_sign_in('parent'), minutes=0),
    'parent-lock': 'system:parent-plasma-lock',
    'parent-switch': 'system:parent-plasma-return-greeter',
    **sddm_station_entry(),
    **prepared_request(prefix='new', entry='open', initial='observed', **STATION_CHOICES),
    **approved_request(exit='automatic', explicit=True, **STATION_CHOICES),
    'new-returned': 'ui:sddm-station-returned',
    **sddm_sign_in('parent', 'return'),
    'return-desktop': 'system:parent-plasma-retained-desktop',
    'approved-balance': 'ui:time-explanation-refresh-read',
    'return-parent-selected': 'ui:parent-selected',
    'cancel-lock': 'system:parent-plasma-lock',
    'cancel-switch': 'system:parent-plasma-return-greeter',
    **prefixed_stages('cancel', sddm_station_entry()),
    'cancel-child': 'ui:kiosk-request-child',
    'cancel-request-tab': 'ui:kiosk-saved-tab-request',
    'cancel-action': 'ui:kiosk-request-cancel',
    'cancel-returned': 'ui:sddm-station-returned',
    **sddm_sign_in('parent', 'resume'),
    'resume-desktop': 'system:parent-plasma-retained-desktop',
}, entries=(('parent', 'parent'), ('parent', 'return'), ('parent', 'resume')), minutes=0,
   settings_checks={'return-parent-selected': 'saved-settings'},
   kiosk_request=('child', 'parent', 75, True),
   stage_actions={'parent-desktop': 'keep-ssh-session'})


# Riley gets 30 daily minutes. On Riley's desktop the panels go. With Riley
# locked, Jamie takes the daily time away. Jamie's sign-out returns to Riley's
# lock screen, which at zero explains and stays locked. After a real 20-minute
# grant from the station, whose exit shows the account list, Jamie signs in and
# signs out to Riley's original lock screen. The same password box stays open
# for over five minutes before one unlock, and the panels stay away.
LOCKER_CHOICES = dict(child='fixture-child', approver='fixture-parent', duration_seconds=1200, allow_soft=False)
LOCKER_REQUEST = ('child', 'parent', 1200, False)
# Parent's Hard and Soft rules for the shared H and S fixtures, each read back.
APP_RULES = {
    'apps-page': 'ui:parent-apps-page',
    'hard': 'ui:access-hard-permanent',
    'hard-row': 'ui:access-hard-row',
    'soft': 'ui:access-soft-conditional',
    'soft-row': 'ui:access-soft-row',
}
APP_ACCESS = {'hard-row': (MATCH_APPS['H'], 'permanent'), 'soft-row': (MATCH_APPS['S'], 'conditional')}
# On the child's desktop the shared activity fixture opens and its draft is
# submitted; the Hard and Soft fixtures are refused.
CHILD_WORK = {
    **native_activity_entry('work', child='child', desktop_observation=False),
    'hard-refused': 'ui:overlay-native-hard-command-blocked',
    'soft-refused': 'ui:overlay-native-soft-command-blocked',
}
CHILD_DESKTOP = {'child-desktop': 'system:child-plasma-desktop',
                 'panels-removed': 'system:child-plasma-panels-remove'}
ZERO_LIMIT_CHECKS = {'limit-saved-settings': SettingsObservation('fixture-child', True, ('0 minutes',))}


def zero_limit(name, provider='sddm'):
    """With the child locked, Parent takes the daily time away and signs out to the lock screen."""
    return {**visit(name, 'ui:time-explanation-zero-read', provider=provider),
            f'{name}-logout': 'system:parent-plasma-logout-locked'}


def station_grant(choices=LOCKER_CHOICES, provider='sddm'):
    """A real grant from the station opened at the greeter, by default 20 minutes; its exit shows the account list.

    `onpc_sddm::station_grant` performs the same request; the plan binds its
    choices through `kiosk_request` or `kiosk_requests`."""
    return {**sddm_station_entry(provider=provider),
            **prepared_request(prefix='new', entry='open', initial='observed', **choices),
            **approved_request(exit='automatic', explicit=True, **choices),
            'new-returned': f'ui:{provider}-station-returned'}


# Fifteen minutes with soft apps, saved at the station for later.
SAVED_SECONDS = 900
SAVE_REQUEST = ('child', 'parent', SAVED_SECONDS, True)
# Riley's daily time waits while Riley is away; one read can straddle a tick.
HELD_SLACK_SECONDS = 2


def saved_time(provider='sddm'):
    """At the station, while the child's daily time waits, Request & Use Later saves `SAVE_REQUEST`.

    The form stays open. `onpc_sddm::save_time` performs the same request and
    `SavedTimeJourney` checks it."""
    return {**prefixed_stages('save', sddm_station_entry(provider=provider)),
            'save-child': 'ui:kiosk-request-child',
            'save-tab': 'ui:kiosk-saved-tab-approved',
            'save-read': 'ui:kiosk-saved-read',
            'save-request-tab': 'ui:kiosk-saved-tab-request',
            **deferred_approval('save'),
            'saved-read': 'ui:kiosk-saved-read'}


def station_left(name, provider='sddm'):
    """Cancel the station's open form back to the account list."""
    return {f'{name}-cancel': 'ui:kiosk-request-cancel', f'{name}-returned': f'ui:{provider}-station-returned'}


def station_balance(name, provider='sddm'):
    """Open the station, read the child's Approved time and cancel; `onpc_sddm::_station_balance`."""
    return {**prefixed_stages(name, sddm_station_entry(provider=provider)),
            f'{name}-child': 'ui:kiosk-request-child',
            f'{name}-tab': 'ui:kiosk-saved-tab-approved',
            f'{name}-read': 'ui:kiosk-saved-read',
            **station_left(name, provider)}


def cancelled_then_approved(choices, provider='sddm'):
    """At the station's form for the selected child: a cancelled approval adds nothing, then a real grant exits.

    `onpc_sddm::cancelled_then_approved` performs the same requests; `kiosk_request` binds both."""
    return {'cancelled-request-tab': 'ui:kiosk-saved-tab-request',
            **prefixed_stages('cancelled', prepared_request(prefix='new', entry='open', initial='observed',
                                                            **choices)),
            'cancelled-prompt': 'ui:kiosk-mate-bound-cancel',
            'cancelled-tab': 'ui:kiosk-saved-tab-approved',
            'cancelled-read': 'ui:kiosk-saved-read',
            'request-tab': 'ui:kiosk-saved-tab-request',
            **prepared_request(prefix='new', entry='open', initial='observed', **choices),
            **approved_request(exit='automatic', explicit=True, **choices),
            'new-returned': f'ui:{provider}-station-returned'}


def locked_resume(provider='sddm'):
    """From the account list Parent signs in and out, bringing the child's lock screen forward."""
    return {**sddm_sign_in('parent', 'resume', provider=provider),
            'resume-desktop': 'system:parent-plasma-desktop',
            'resume-logout': 'system:parent-plasma-logout-locked'}


def retained_work(name):
    """Back on the same desktop: panels still gone, the same work window takes a fresh submit, Hard refused.

    The caller checks `{name}-work-opened` against `work-capture` as the same window."""
    return {f'{name}-panels': 'system:child-plasma-panels-absent',
            **native_activity_resume(f'{name}-work', child='child'),
            f'{name}-hard-refused': 'ui:overlay-native-hard-command-blocked'}


LOCKER_PLAN = plan('kubuntu-plasma-locker', 'kubuntu_plasma_locker', {
    **limits(sddm_sign_in('parent')),
    'parent-logout': 'system:parent-plasma-logout',
    **sddm_sign_in('child'),
    **CHILD_DESKTOP,
    'child-lock': 'system:child-plasma-lock',
    'child-return': 'system:child-plasma-return-greeter',
    **zero_limit('limit'),
    **plasma_locker_unlock('zero', 'time-denied'),
    'zero-return': 'system:child-plasma-return-greeter',
    **station_grant(),
    **locked_resume(),
    **plasma_locker_unlock('grant', 'unlocked'),
    'grant-panels': 'system:child-plasma-panels-absent',
}, entries=(('parent', 'parent'), ('child', 'child'), ('parent', 'limit'), ('child', 'zero'),
            ('parent', 'resume'), ('child', 'grant')),
   settings_checks={'limit-parent-selected': 'saved-settings', **ZERO_LIMIT_CHECKS},
   balance_checks={'limit-allowance-configured': 0},
   kiosk_request=LOCKER_REQUEST,
   stage_actions={'parent-desktop': 'keep-ssh-session'})


# Riley starts at zero: a wrong password, then the right one refused. Jamie
# gives 30 minutes; Riley signs in, locks and returns to SDDM. Jamie then
# exports diagnostics once through FEED08 (`diagnostic_export.SCREENS` without
# case 155's refusals); the archive records each of Riley's attempts.
def export_sign_in_results(service):
    return {'child-wrong': (service, 'child', 'password', 'wrong-credential'),
            'child-zero': (service, 'child', 'authentication', 'denied-no-time'),
            'child': (service, 'child', 'entry', 'accepted')}


def report(session=None, provider='sddm'):
    """Parent signs in, selects the child and exports diagnostics once with its draft (FEED08)."""
    return {
        **sddm_sign_in('parent', 'report', session=session, provider=provider),
        'report-desktop': 'system:parent-plasma-desktop',
        **prefixed_stages('report', {**parent_management(), 'parent-command': PARENT_COMMANDS[provider]}),
        'export-feedback': 'ui:feedback-open',
        'export-collection': 'ui:feedback-collection-ready',
        **text_fragment('body-first', prefix='export-text-body-first'),
        **text_fragment('reply-first', prefix='export-text-reply-first'),
        'export-capture': 'ui:switch-draft-before',
        **diagnostic_export('export'),
        'export-feedback-draft-reread': 'ui:feedback-draft-reread',
        'export-feedback-draft-closed': 'ui:feedback-draft-closed',
    }


REPORT_ACTIONS = {'export-capture': 'save-prepare', 'export-result': 'save-read',
                  'export-inspect': 'diagnostic-inspect', 'export-feedback-draft-closed': 'save-cleanup'}
EXPORT_PLAN = plan('kubuntu-diagnostic-export', 'kubuntu_diagnostic_export', {
    **limits(sddm_sign_in('parent'), minutes=0),
    'parent-logout': 'system:parent-plasma-logout',
    **sddm_sign_in('child', 'child-wrong', result='wrong'),
    **sddm_sign_in('child', 'child-zero', result='time-denied'),
    **visit('grant', 'ui:time-explanation-enabled-thirty-read'),
    'grant-logout': 'system:parent-plasma-logout',
    **sddm_sign_in('child'),
    'child-desktop': 'system:child-plasma-desktop',
    'child-lock': 'system:child-plasma-lock',
    'child-return': 'system:child-plasma-return-greeter',
    **report(),
}, entries=(('parent', 'parent'), ('child', 'child-wrong'), ('child', 'child-zero'), ('parent', 'grant'),
            ('child', 'child'), ('parent', 'report')), minutes=0,
   settings_checks={'grant-parent-selected': 'saved-settings',
                    'grant-saved-settings': SettingsObservation('fixture-child', True, ('30 minutes',)),
                    'report-parent-selected': 'grant-saved-settings'},
   balance_checks={'grant-allowance-configured': 30 * 60},
   stage_actions={'parent-desktop': 'keep-ssh-session', **REPORT_ACTIONS})


def sddm_actions(plan, ssh_session, waits=None):
    """The plan's stage actions; the caller's ExitStack `ssh_session` owns any kept SSH connection.

    `waits` are the case's long waits, such as a real interval or a suspend.
    The kept connection closes for each and is kept again after it: an idle
    kept connection ends on its own."""
    kept = []

    def keep_ssh_session(journey, guard):
        guard()
        # The next greeter takes its own logind snapshot after Parent
        # signs out. Keep the existing test caller alive through that
        # snapshot and the later entries, including all observer reads.
        ssh_session.enter_context(journey.transport.persistent_session())
        kept[:] = [True]
        guard()
        return {'persistent_ssh_session': True}

    def end_ssh_session(journey, guard):
        guard()
        ssh_session.close()
        kept.clear()
        guard()
        return {'persistent_ssh_session': False}

    def released(wait):
        def action(journey, guard):
            if not kept:
                return wait(journey, guard)
            end_ssh_session(journey, guard)
            result = wait(journey, guard)
            keep_ssh_session(journey, guard)
            return result
        return action

    actions = {'keep-ssh-session': keep_ssh_session, 'end-ssh-session': end_ssh_session,
               'install-sway': install_sway, **diagnostic_export_actions(),
               **{name: released(wait) for name, wait in (waits or {}).items()}}
    used = set(plan.stage_actions.values())
    return {name: action for name, action in actions.items() if name in used}


class StationApprovalJourney(KioskApprovalJourney):
    """Parent reads a positive grant, bounded by the time since the estimate, and no daily time."""

    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions, daily_seconds=0)

    def check_settings(self, stage, observed):
        """`cancelled_then_approved`'s cancelled approval leaves the child without time."""
        super().check_settings(stage, observed)
        if stage == 'cancelled-prompt':
            mate = observed['ui']['mate']
            require(mate['cancelled'] is True and mate['duration_seconds'] == self.plan.kiosk_request[2],
                    'station-approval:cancelled-approval')
        elif stage == 'cancelled-read':
            SavedTimeKioskPauseReuseJourney.check_balance(observed['ui']['saved_time'], 'none', 0)


def check_app_access(stage, observed):
    app, choice = APP_ACCESS[stage]
    require(observed['ui'].get('access') == {'app': app, 'choice': choice}, 'fixture-apps:access')
    observed['comparison'] = {'exact_access_choice': True}


class PlasmaLockerJourney(StationApprovalJourney):
    """Each saved fixture app rule reads back as its declared access."""

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage in APP_ACCESS:
            check_app_access(stage, observed)


class SavedTimeJourney(AllowanceJourney):
    """Riley's saved minutes beside the waiting daily time, read at the station.

    `saved_time` declares the save. A `kept-read` finds it untouched after refused
    or unfinished sign-ins, a `started-read` finds it running once after an entry.
    The caption and the one offered action prove each state.
    """

    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions)
        self.daily = self.saved = self.saved_bounds = None

    def card(self, value, timer):
        """Riley's daily and approved seconds in the declared timer state, offering only its one action."""
        require(value['child'] == 'fixture-child' and value['state'] == 'ready' and value['timer_state'] == timer
                and [name for name, offered in value['actions'].items() if offered] == [ACTIONS[timer]],
                'saved-time:approved-time-state')
        return value['remaining_seconds'] - value['grant_seconds'], value['grant_seconds']

    def check_saved(self, observed, value):
        """The saved minutes with soft apps, unchanged, beside the waiting daily time."""
        daily, grant = self.card(value, 'saved')
        soft = check_game_time(value, control='saved', wording='screen-lock')
        # Riley is away: daily time waits at its first reading.
        require(abs(daily - self.daily) <= HELD_SLACK_SECONDS and grant == soft == SAVED_SECONDS,
                'saved-time:saved-balance')
        self.saved, self.saved_bounds = value['remaining_seconds'], tuple(self.ui.read_bounds)
        observed['comparison'] = {'daily_seconds': daily, 'saved_seconds': grant, 'saved_soft_seconds': soft}

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        value = observed.get('ui', {}).get('saved_time')
        if stage in APP_ACCESS:
            check_app_access(stage, observed)
        elif stage == 'save-new-estimate':
            request = observed['ui']['valid_choice']['request']
            require(request['child'] == 'fixture-child' and request['approver'] == 'fixture-parent'
                    and request['duration_seconds'] == SAVED_SECONDS and request['allow_soft'] is True,
                    'saved-time:request')
        elif stage == 'save-read':
            # Daily time waits while Riley is away; SIGN IN NOW is its only action.
            self.daily = value['remaining_seconds']
            self.card(value, 'allowance-paused')
            require(0 < self.daily <= 30 * 60 and value['soft_apps'] == {'seconds': 0, 'allowed': False},
                    'saved-time:daily-waiting')
            observed['comparison'] = {'daily_seconds': self.daily, 'daily_pause_offered': False}
        elif stage in ('saved-read', 'kept-read'):
            self.check_saved(observed, value)
        elif stage == 'started-read':
            # One timer holds the daily and the saved minutes, started once since the last saved reading.
            self.card(value, 'fixed')
            check_game_time(value, control='pause', wording='screen-lock')
            decrease = self.saved - value['remaining_seconds']
            elapsed = (self.ui.read_bounds[1] - self.saved_bounds[0]) / 1e9
            require(0 < decrease <= elapsed + SECONDS_MARGIN, 'saved-time:started-balance')
            observed['comparison'] = {'decrease_seconds': decrease, 'at_most_seconds': round(elapsed, 3)}


class SddmExportJourney(AllowanceJourney, DiagnosticExportJourney):
    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions)
        self.sign_in_results = export_sign_in_results(plan.greeter_provider)


class SddmSignInQualification(ParentJourneyQualification):
    package_only = True
    system_product_free = True
    worker_timeout = 3600
    plan = PLAN
    journey_type = AllowanceJourney

    def prepare_context(self, context):
        context.install_current_package = True

    def execute(self, lease, guestfs):
        with ExitStack() as self.ssh_session:
            super().execute(lease, guestfs)

    def journey(self, context, progress):
        return self.journey_type(context, progress, self.plan, actions=sddm_actions(self.plan, self.ssh_session))


class UbuntuSddmQualification(SddmSignInQualification):
    plan = UBUNTU_PLAN


class StationApprovalQualification(SddmSignInQualification):
    plan = STATION_PLAN
    journey_type = StationApprovalJourney


class PlasmaLockerQualification(SddmSignInQualification):
    plan = LOCKER_PLAN
    journey_type = PlasmaLockerJourney


class DiagnosticExportQualification(SddmSignInQualification):
    plan = EXPORT_PLAN
    journey_type = SddmExportJourney
