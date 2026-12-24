"""Tasks 012 and 013: where a limited child signs in and unlocks at the greeter,
and how the station opens there.

Each history composes the qualified SDDM, Plasma lock-screen, fixture app,
station and FEED08 blocks of `kubuntu_sddm_sign_in`, and on Ubuntu the GDM
desktop routes of case 278. `onpc_sddm::run_*` performs the same entries.
Riley (`child`) is the limited child, Jamie (`parent`) the parent and Jordan
(`other-child`) an account without limits. Riley's app checks use the shared
Ubuntu fixtures: the activity fixture holds the work, H is Hard and S Soft.
"""

from contextlib import ExitStack

from attachment_composition import DiagnosticExportJourney
from desktop_choice_case import DesktopAttemptJourney, desktop_attempt, visit_login
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (limit_visit, plasma_locker_unlock, sddm_challenges, sddm_sign_in,
                            sddm_station_entry, sddm_station_x11_refusal)
from journey_checks import AllowanceJourney
from kubuntu_sddm_sign_in import (APP_RULES, CHILD_DESKTOP, CHILD_WORK, EXPORT_SIGN_IN_RESULTS, LOCKER_REQUEST,
                                  REPORT_ACTIONS, ZERO_LIMIT_CHECKS, PlasmaLockerJourney, SddmExportJourney,
                                  first_limits, invoked, limits, locked_resume, report, retained_work,
                                  sddm_actions,
                                  station_grant, visit, zero_limit)
from private_artifacts import require
from ui_observations import SettingsObservation


def history(prefix, worker_mode, steps, *, entries, minutes=None, visits=(), settings_checks=None,
            balance_checks=None, **options):
    """Steps in order; SDDM, lock-screen, app and GDM entry stages are invoked, all others observed.

    `minutes` adds the checks of an initial `limits` block; `visits` names
    `limit_visit` GDM entries.
    """
    screens, phases, gdm, challenges = {}, {}, set(), sddm_challenges(entries)
    for index, stages in enumerate(steps, 1):
        for stage, tag in stages.items():
            entry, entered, challenge = desktop_attempt(stage, tag)
            gdm |= entered
            challenges.update(challenge)
            screens.update(entry)
            phases.update(dict.fromkeys(entry, f'step-{index}'))
    for name in visits:
        entered, challenge = visit_login(name)
        gdm |= entered
        challenges.update(challenge)
    settings, balances = first_limits(minutes) if minutes is not None else ({}, {})
    sddm = set(invoked(screens))
    return JourneyPlan(
        prefix=prefix, worker_mode=worker_mode, screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup', **phases, next(iter(screens)): 'start'},
        invocations=tuple(stage for stage in screens if stage in gdm | sddm),
        challenges=challenges, ordinary_daytime=True,
        settings_checks={**settings, **(settings_checks or {})},
        balance_checks={**balances, **(balance_checks or {})},
        **options)


def setup(minutes):
    """Jamie turns on Riley's limit with the declared minutes, Hard H and Soft S."""
    return {**limits(sddm_sign_in('parent'), minutes=minutes), **APP_RULES,
            'parent-logout': 'system:parent-plasma-logout'}



# Riley at zero: the right password leaves the account list. After a real
# 20-minute grant without soft apps Riley enters Plasma Wayland, where the
# work fixture opens and H and S are refused. With time left GNOME, Xfce
# (X11) and Sway, installed after the limit was turned on, are each refused.
FRESH_PLAN = history('kubuntu-fresh-sign-in', 'kubuntu_fresh_sign_in', (
    setup(0),
    {**sddm_sign_in('child', 'child-zero', result='time-denied'),
     **station_grant()},
    {**sddm_sign_in('child', session='plasma'),
     'child-desktop': 'system:child-plasma-desktop',
     **CHILD_WORK,
     'child-logout': 'system:child-plasma-logout'},
    {**sddm_sign_in('child', 'child-gnome', session='gnome', result='refused'),
     **sddm_sign_in('child', 'child-xfce', session='xfce', result='refused'),
     **sddm_sign_in('child', 'child-sway', session='sway', result='refused')},
), entries=(('parent', 'parent'), ('child', 'child-zero'), ('child', 'child'), ('child', 'child-gnome'),
            ('child', 'child-xfce'), ('child', 'child-sway')), minutes=0, greeter_provider='sddm',
   kiosk_request=LOCKER_REQUEST,
   stage_actions={'parent-desktop': 'keep-ssh-session', 'saved-settings': 'install-sway'})

# Riley at zero: a wrong password, then the right one refused at SDDM. With 30
# minutes Riley opens work, locks and leaves for SDDM; Jamie takes the time
# away. The lock screen at zero explains and stays locked.
# After a real grant the same password box stays open for over five minutes
# before one unlock to the same work. Jamie exports diagnostics last.
DIRECT_SIGN_IN_RESULTS = {**EXPORT_SIGN_IN_RESULTS, 'zero': ('kde', 'child', 'unlock', 'denied-no-time'),
                          'late': ('kde', 'child', 'unlock', 'accepted')}
DIRECT_PLAN = history('kubuntu-direct-unlock', 'kubuntu_direct_unlock', (
    setup(0),
    {**sddm_sign_in('child', 'child-wrong', result='wrong'),
     **sddm_sign_in('child', 'child-zero', result='time-denied'),
     **visit('daily', 'ui:time-explanation-enabled-thirty-read'),
     'daily-logout': 'system:parent-plasma-logout',
     **sddm_sign_in('child'), **CHILD_DESKTOP, **CHILD_WORK,
     'child-lock': 'system:child-plasma-lock',
     'child-return': 'system:child-plasma-return-greeter'},
    {**zero_limit('limit'),
     **plasma_locker_unlock('zero', 'time-denied'),
     'zero-return': 'system:child-plasma-return-greeter'},
    {**station_grant(), **locked_resume(),
     **plasma_locker_unlock('late', 'unlocked'),
     **retained_work('late'),
     'final-lock': 'system:child-plasma-lock',
     'final-return': 'system:child-plasma-return-greeter'},
    report(),
), entries=(('parent', 'parent'), ('child', 'child-wrong'), ('child', 'child-zero'), ('parent', 'daily'),
            ('child', 'child'), ('parent', 'limit'), ('child', 'zero'), ('parent', 'resume'), ('child', 'late'),
            ('parent', 'report')),
   minutes=0, greeter_provider='sddm',
   settings_checks={'daily-parent-selected': 'saved-settings',
                    'daily-saved-settings': SettingsObservation('fixture-child', True, ('30 minutes',)),
                    'limit-parent-selected': 'daily-saved-settings', **ZERO_LIMIT_CHECKS,
                    'report-parent-selected': 'limit-saved-settings'},
   balance_checks={'daily-allowance-configured': 30 * 60, 'limit-allowance-configured': 0},
   # The work window after the unlock is the one opened before it.
   activity_checks={'late-work-opened': ('work-capture', 'same')},
   kiosk_request=LOCKER_REQUEST,
   stage_actions={'parent-desktop': 'keep-ssh-session', **REPORT_ACTIONS})

# Riley opens work with 30 minutes, locks and leaves for SDDM; Jamie takes the
# time away. From SDDM Riley's return is refused and the
# desktop stays locked. After a real grant Jamie's failed entry leaves SDDM's
# stale launch command, which refuses Riley without a second desktop. Jamie
# signs in, locks and chooses Switch User; from that fresh greeter Riley
# returns to the same work.
RETAINED_PLAN = history('kubuntu-retained-return', 'kubuntu_retained_return', (
    setup(30),
    {**sddm_sign_in('child'), **CHILD_DESKTOP, **CHILD_WORK,
     'child-lock': 'system:child-plasma-lock',
     'child-return': 'system:child-plasma-return-greeter'},
    {**zero_limit('limit'),
     'limit-return': 'system:child-plasma-return-greeter',
     **sddm_sign_in('child', 'retained-zero', result='time-denied'),
     'retained-zero-locked': 'system:child-retained-locked'},
    station_grant(),
    {**sddm_sign_in('parent', 'other-wrong', result='wrong'),
     **sddm_sign_in('child', 'stale', result='time-denied'),
     'stale-locked': 'system:child-retained-locked'},
    {**sddm_sign_in('parent', 'ordinary'),
     'ordinary-desktop': 'system:parent-plasma-desktop',
     'ordinary-lock': 'system:parent-plasma-lock',
     'ordinary-switch': 'system:parent-plasma-return-greeter',
     **sddm_sign_in('child', 'return'),
     'return-desktop': 'system:child-plasma-retained-desktop',
     **retained_work('return')},
), entries=(('parent', 'parent'), ('child', 'child'), ('parent', 'limit'), ('child', 'retained-zero'),
            ('parent', 'other-wrong'), ('child', 'stale'), ('parent', 'ordinary'), ('child', 'return')),
   minutes=30, greeter_provider='sddm',
   settings_checks={'limit-parent-selected': 'saved-settings', **ZERO_LIMIT_CHECKS},
   balance_checks={'limit-allowance-configured': 0},
   activity_checks={'return-work-opened': ('work-capture', 'same')},
   kiosk_request=LOCKER_REQUEST,
   stage_actions={'parent-desktop': 'keep-ssh-session'})

# Kubuntu: Jamie gives Riley 30 minutes and reads that Riley can sign in only
# to KDE Plasma. Automatic sign-in for Riley returns to SDDM's account list.
# Jamie, Riley with a password and Jordan, without limits, sign in.
KUBUNTU_GREETER_PLAN = history('kubuntu-greeter-sign-in', 'kubuntu_greeter_sign_in', (
    {**limits(sddm_sign_in('parent')),
     'notice': 'ui:parent-plasma-only-notice',
     'parent-logout': 'system:parent-plasma-logout'},
    {'autologin-enable': 'system:autologin-child-enable',
     'autologin-list': 'ui:sddm-child-refused',
     'autologin-refused': 'system:autologin-child-refused',
     'autologin-restore': 'system:autologin-restore'},
    # After the reboot Jamie's sign-out gives the next entries a fresh greeter.
    {**sddm_sign_in('parent', 'return'),
     'return-desktop': 'system:parent-plasma-desktop',
     'return-logout': 'system:parent-plasma-logout',
     **sddm_sign_in('child', session='plasma'),
     'child-desktop': 'system:child-plasma-desktop',
     'child-logout': 'system:child-plasma-logout',
     **sddm_sign_in('other-child', 'jordan'),
     'jordan-desktop': 'system:standard-plasma-desktop',
     'jordan-logout': 'system:standard-plasma-logout'},
), entries=(('parent', 'parent'), ('parent', 'return'), ('child', 'child'), ('other-child', 'jordan')),
   minutes=30, greeter_provider='sddm', child_bindings={'notice': 'child'},
   reboot_transition=('autologin-enable', 'autologin-list'),
   # A reboot ends the guest's SSH server; close the connection first.
   stage_actions={'parent-desktop': 'keep-ssh-session', 'parent-logout': 'end-ssh-session',
                  'autologin-restore': 'keep-ssh-session'})

# Ubuntu: Riley, still without limits, keeps Plasma chosen at GDM. Jamie gives
# Riley 30 minutes and reads that Riley can sign in only to GNOME; GDM resets
# the choice, Riley signs in to GNOME and Plasma is refused; Jordan keeps
# Plasma. GDM refuses Riley's automatic sign-in. With SDDM selected Jamie takes
# the time away in Plasma; Riley's wrong and zero-time passwords are refused.
# With 30 minutes again Riley enters SDDM's retained Plasma choice, while GNOME
# and Xfce are refused. Jamie exports diagnostics and signs out. With GDM
# restored and SDDM still installed, Riley enters GNOME without choosing a desktop.
# Both targets share the scenario's three steps.
UBUNTU_GREETER_PLAN = history('ubuntu-greeter-sign-in', 'ubuntu_greeter_sign_in', (
    {'riley-plasma': 'system:desktop-child-plasma-runs',
     'riley-saved-plasma': 'system:desktop-child-saved-plasma',
     **limit_visit('enable', {'enable-limit': 'ui:time-explanation-setup-thirty-read',
                              'enable-notice': 'ui:parent-gnome-only-notice'},
                   selected='ui:parent-selected', child='child'),
     'riley-saved-default': 'system:desktop-child-saved-default',
     'riley-gnome': 'system:desktop-child-default-runs',
     'riley-plasma-refused': 'system:desktop-child-plasma-refused',
     'jordan-plasma': 'system:desktop-standard-plasma-runs'},
    {'autologin-enable': 'system:autologin-child-enable',
     'autologin-refused': 'system:autologin-child-refused',
     'autologin-restore': 'system:autologin-restore'},
    {'select-sddm': 'system:display-manager-sddm',
     **visit('zero', 'ui:time-explanation-zero-read', session='plasma'),
     'zero-logout': 'system:parent-plasma-logout',
     **sddm_sign_in('child', 'child-wrong', result='wrong'),
     **sddm_sign_in('child', 'child-zero', result='time-denied'),
     **visit('daily', 'ui:time-explanation-enabled-thirty-read'),
     'daily-logout': 'system:parent-plasma-logout',
     **sddm_sign_in('child'),
     'child-desktop': 'system:child-plasma-desktop',
     'child-logout': 'system:child-plasma-logout',
     **sddm_sign_in('child', 'child-gnome', session='gnome', result='refused'),
     **sddm_sign_in('child', 'child-xfce', session='xfce', result='refused'),
     **report(session='plasma'),
     'report-logout': 'system:parent-plasma-logout',
     'restore-gdm': 'system:display-manager-restore',
     'gdm-greeter': 'ui:gdm-list',
     'riley-gnome-restored': 'system:desktop-child-default-runs'},
), entries=(('parent', 'zero'), ('child', 'child-wrong'), ('child', 'child-zero'), ('parent', 'daily'),
            ('child', 'child'), ('child', 'child-gnome'), ('child', 'child-xfce'), ('parent', 'report')),
   visits=('enable',), child_bindings={'enable-notice': 'child'},
   settings_checks={'enable-parent-selected': SettingsObservation('fixture-child', False, ('0 minutes',)),
                    'zero-parent-selected': SettingsObservation('fixture-child', True, ('30 minutes',)),
                    'zero-saved-settings': SettingsObservation('fixture-child', True, ('0 minutes',)),
                    'daily-parent-selected': 'zero-saved-settings',
                    'daily-saved-settings': SettingsObservation('fixture-child', True, ('30 minutes',)),
                    'report-parent-selected': 'daily-saved-settings'},
   # Riley's GNOME visit already used part of today's 30 minutes, so the
   # restored daily balance is checked through its saved setting only.
   balance_checks={'enable-limit': 30 * 60, 'zero-allowance-configured': 0},
   reboot_transition=('autologin-enable', 'autologin-refused'),
   additional_reboot_transitions=(('select-sddm', 'zero-greeter'), ('restore-gdm', 'gdm-greeter')),
   stage_actions={'zero-desktop': 'keep-ssh-session', 'report-logout': 'end-ssh-session', **REPORT_ACTIONS})


def keyed_station(name, session=None):
    """Press Jordan's tile, Left to the station, then its key opens the station; cancel back to SDDM.

    `session` is chosen in SDDM's menu first. The station opens with Riley
    remembered and Riley's layout, without a refresh. `onpc_sddm` sends Enter
    or Space after `{name}-current`.
    """
    stages = {f'{name}-greeter': 'ui:sddm-greeter-ready'}
    if session is not None:
        stages.update({f'{name}-session-focus': 'ui:sddm-session-focus',
                       f'{name}-session': f'ui:sddm-session-{session}'})
    return {**stages,
            f'{name}-neighbor': 'ui:sddm-station-neighbor',
            f'{name}-current': 'ui:sddm-station-current',
            f'{name}-branch': 'ui:station-default-entry',
            f'{name}-display': 'ui:station-display-entry',
            f'{name}-cancel': 'ui:kiosk-request-cancel',
            f'{name}-returned': 'ui:sddm-station-returned'}


# Kubuntu, fresh station: Riley saves a Plasma layout with another resolution
# and scale; Jamie turns Riley's limit on. Opened by a click, the station shows
# Riley's layout once on selection. Jordan, without limits or a saved layout,
# and Riley again leave the screen as it is. The remembered or highlighted
# tile hides the password row, starts nothing and keeps focus through Escape;
# Jordan's tile shows the password box. After Jamie's Plasma visit, Enter and,
# with GNOME chosen, Space open only the kiosk, still with Riley's layout. With
# Xfce chosen the station is refused before any session opens. The session
# menu excludes the station and Jamie can still choose Plasma and sign in.
LAYOUT_PLAN = history('kubuntu-station-entry-and-layout', 'kubuntu_station_entry_layout', (
    {**sddm_sign_in('child'),
     'child-desktop': 'system:child-plasma-desktop',
     'layout-saved': 'system:child-plasma-display-layout',
     'child-logout': 'system:child-plasma-logout',
     **limits(sddm_sign_in('parent')),
     'parent-logout': 'system:parent-plasma-logout'},
    {**sddm_station_entry(),
     'riley-display': 'ui:station-display-select-riley',
     'jordan-display': 'ui:station-display-select-jordan',
     'reselect-display': 'ui:station-display-reselect-riley',
     'station-cancel': 'ui:kiosk-request-cancel',
     'station-returned': 'ui:sddm-station-returned'},
    # Keys follow: Shift, Escape, Right, Left.
    {'tile-greeter': 'ui:sddm-greeter-ready',
     'tile-remembered': 'ui:sddm-station-current',
     'tile-escaped': 'ui:sddm-station-current',
     'tile-away': 'ui:sddm-station-away',
     'tile-highlighted': 'ui:sddm-station-current'},
    {**sddm_sign_in('parent', 'ordinary'),
     'ordinary-desktop': 'system:parent-plasma-desktop',
     'ordinary-logout': 'system:parent-plasma-logout'},
    keyed_station('enter'),
    keyed_station('space', 'gnome'),
    sddm_station_x11_refusal(),
    {**sddm_sign_in('parent', 'plasma-choice', session='plasma'),
     'plasma-choice-desktop': 'system:parent-plasma-desktop',
     'plasma-choice-logout': 'system:parent-plasma-logout'},
), entries=(('child', 'child'), ('parent', 'parent'), ('parent', 'ordinary'),
            ('parent', 'plasma-choice')), minutes=30,
   greeter_provider='sddm', stage_actions={'child-desktop': 'keep-ssh-session'})


class DirectUnlockJourney(PlasmaLockerJourney, DiagnosticExportJourney):
    sign_in_results = DIRECT_SIGN_IN_RESULTS


class RetainedReturnJourney(PlasmaLockerJourney):
    """The stale-command refusal leaves the same locked desktop the zero-time refusal did."""

    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions)
        self.locked_session = None

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'retained-zero-locked':
            self.locked_session = observed['system']['session_sha256']
        elif stage == 'stale-locked':
            require(self.locked_session is not None
                    and observed['system']['session_sha256'] == self.locked_session,
                    'retained-return:locked-session-replaced')


class UbuntuGreeterJourney(DesktopAttemptJourney, SddmExportJourney):
    sign_in_results = EXPORT_SIGN_IN_RESULTS


class StationLayoutJourney(AllowanceJourney):
    """The station first shows another resolution and scale, then Riley's saved layout throughout.

    Jordan's and Riley's later selections start from the previous reading,
    and the observer heard no screen change announcement during them.
    """

    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.layout = self.display = None

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'layout-saved':
            self.layout = observed['system']['layout']
            return
        display = observed.get('ui', {}).get('station_display')
        if display is None:
            return
        before, after = display['before'], display['after']
        saved = tuple(self.layout[key] for key in ('width', 'height', 'scale'))
        require(tuple(after[key] for key in ('width', 'height', 'scale')) == saved,
                'station-layout:saved-layout')
        if stage == 'riley-display':
            require((before['width'], before['height']) != saved[:2] and before['scale'] != saved[2],
                    'station-layout:same-start')
        elif stage in ('jordan-display', 'reselect-display'):
            require(before == self.display, 'station-layout:refreshed')
        self.display = after
        observed.setdefault('comparison', {})['station_layout'] = 'changed' if stage == 'riley-display' else 'kept'


def run(recorder, context, plan, journey_type, timeout, waits=None):
    """`waits` adds the case's long waits to the SDDM stage actions (`sddm_actions`)."""
    # The kept SSH connection, if any, closes with the attempt.
    with ExitStack() as ssh_session:
        record_installed_journey(recorder, context, plan, timeout=timeout, journey_type=journey_type,
                                 actions=sddm_actions(plan, ssh_session, waits))


def kubuntu_case(caller, plan, journey_type, timeout):
    """Scheduled only on Kubuntu families by the scenario's environment, with Riley's fixtures."""
    def execute(recorder, context):
        from e2e_fixture_preparation import ACTIVITY_SUBSETS
        context.fixture_subsets = ACTIVITY_SUBSETS
        context.fixture_caller = caller
        run(recorder, context, plan, journey_type, timeout)
    return execute


def kubuntu_selected():
    """Whether the selected VM is a Kubuntu family, whose E2E cases run on Plasma at SDDM."""
    import vm_config
    from inventory import family_environment
    return family_environment(vm_config.selected().family) == 'kubuntu'


def greeter_sign_in(recorder, context):
    if kubuntu_selected():
        run(recorder, context, KUBUNTU_GREETER_PLAN, AllowanceJourney, 3600)
    else:
        run(recorder, context, UBUNTU_GREETER_PLAN, UbuntuGreeterJourney, 5400)


E2E_CASES = {
    'kubuntu-fresh-child-sign-in': kubuntu_case('E2E-071/kubuntu-fresh-child-sign-in', FRESH_PLAN,
                                                PlasmaLockerJourney, 3600),
    'limited-child-signs-in-at-greeter': greeter_sign_in,
    'kubuntu-direct-child-unlock': kubuntu_case('E2E-073/kubuntu-direct-child-unlock', DIRECT_PLAN,
                                                DirectUnlockJourney, 5400),
    'kubuntu-retained-greeter-return': kubuntu_case('E2E-074/kubuntu-retained-greeter-return', RETAINED_PLAN,
                                                    RetainedReturnJourney, 3600),
    'kubuntu-station-entry-and-layout': lambda recorder, context: run(
        recorder, context, LAYOUT_PLAN, StationLayoutJourney, 3600),
}
