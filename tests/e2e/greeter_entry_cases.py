"""Tasks 012 and 013: where a limited child signs in and unlocks at the greeter,
and how the station opens there.

Each history composes the qualified Plasma greeter, lock-screen, fixture app,
station and FEED08 blocks of `kubuntu_sddm_sign_in`, and on Ubuntu and Fedora
Workstation the GDM desktop routes of case 278. `onpc_sddm::run_*` performs the same entries.
A `*_plan` runs at Kubuntu's SDDM and Fedora KDE's Plasma Login Manager.
Riley (`child`) is the limited child, Jamie (`parent`) the parent and Jordan
(`other-child`) an account without limits. Riley's app checks use the shared
Ubuntu fixtures: the activity fixture holds the work, H is Hard and S Soft.
"""

from contextlib import ExitStack

from attachment_composition import DiagnosticExportJourney
from desktop_choice_case import DesktopAttemptJourney, desktop_attempt, visit_login
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (limit_visit, parent_management, plasma_locker_unlock, prefixed_stages,
                            sddm_challenges, sddm_sign_in, sddm_station_entry, sddm_station_x11_refusal,
                            station_entry, station_tile_choice)
from kubuntu_sddm_sign_in import (APP_RULES, CHILD_DESKTOP, CHILD_WORK, LOCKER_CHOICES, LOCKER_REQUEST,
                                  PARENT_COMMANDS, REPORT_ACTIONS, SAVE_REQUEST, ZERO_LIMIT_CHECKS,
                                  PlasmaLockerJourney, SavedTimeJourney, SddmExportJourney, StationApprovalJourney,
                                  cancelled_then_approved, export_sign_in_results, first_limits, invoked, limits,
                                  locked_resume, report, retained_work, saved_time, sddm_actions, station_balance,
                                  station_grant, station_left, visit, zero_limit)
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


def setup(minutes, provider='sddm'):
    """Jamie turns on Riley's limit with the declared minutes, Hard H and Soft S."""
    return {**limits(sddm_sign_in('parent', provider=provider), minutes, provider), **APP_RULES,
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

# Fedora KDE's Plasma Login Manager must explain the refusal at zero. It
# remembers a desktop for each account: with time left GNOME and Xfce (X11) are
# refused on the password form without changing Riley's, and Plasma chosen on
# that same screen opens.
FEDORA = 'plasmalogin'
FEDORA_FRESH_PLAN = history('fedora-fresh-sign-in', 'fedora_fresh_sign_in', (
    setup(0, FEDORA),
    {**sddm_sign_in('child', 'child-zero', result='time-denied', provider=FEDORA),
     **station_grant(provider=FEDORA)},
    {**sddm_sign_in('child', session='plasma', provider=FEDORA),
     'child-desktop': 'system:child-plasma-desktop',
     **CHILD_WORK,
     'child-logout': 'system:child-plasma-logout'},
    {**sddm_sign_in('child', 'child-gnome', session='gnome', result='refused', provider=FEDORA),
     **sddm_sign_in('child', 'child-xfce', session='xfce', result='refused', provider=FEDORA),
     **sddm_sign_in('child', 'child-plasma', session='plasma', provider=FEDORA),
     'child-plasma-desktop': 'system:child-plasma-desktop'},
), entries=(('parent', 'parent'), ('child', 'child-zero'), ('child', 'child'), ('child', 'child-gnome'),
            ('child', 'child-xfce'), ('child', 'child-plasma')), minutes=0, greeter_provider=FEDORA,
   kiosk_request=LOCKER_REQUEST, stage_actions={'parent-desktop': 'keep-ssh-session'})

THIRTY_MINUTES = SettingsObservation('fixture-child', True, ('30 minutes',))


def direct_plan(family, provider):
    """The greeter's results and the lock screen at one Plasma login manager; `onpc_sddm::run_direct_unlock`.

    Riley at zero: the right password is refused at the greeter. With 30
    minutes a wrong password fails, then Riley opens work, locks and leaves for
    the greeter; Jamie takes the time away. The lock screen at zero explains
    and stays locked. After a real grant the same password box stays open for
    over five minutes before one unlock to the same work. Jamie exports
    diagnostics last.
    """
    entry = dict(provider=provider)
    return history(family + '-direct-unlock', family + '_direct_unlock', (
        setup(0, provider),
        {**sddm_sign_in('child', 'child-zero', result='time-denied', **entry),
         **visit('daily', 'ui:time-explanation-enabled-thirty-read', **entry),
         'daily-logout': 'system:parent-plasma-logout',
         **sddm_sign_in('child', 'child-wrong', result='wrong', **entry),
         **sddm_sign_in('child', **entry), **CHILD_DESKTOP, **CHILD_WORK,
         'child-lock': 'system:child-plasma-lock',
         'child-return': 'system:child-plasma-return-greeter'},
        {**zero_limit('limit', **entry),
         **plasma_locker_unlock('zero', 'time-denied'),
         'zero-return': 'system:child-plasma-return-greeter'},
        {**station_grant(**entry), **locked_resume(**entry),
         **plasma_locker_unlock('late', 'unlocked'),
         **retained_work('late'),
         'final-lock': 'system:child-plasma-lock',
         'final-return': 'system:child-plasma-return-greeter'},
        report(**entry),
    ), entries=(('parent', 'parent'), ('child', 'child-zero'), ('parent', 'daily'), ('child', 'child-wrong'),
                ('child', 'child'), ('parent', 'limit'), ('child', 'zero'), ('parent', 'resume'), ('child', 'late'),
                ('parent', 'report')),
       minutes=0, greeter_provider=provider,
       settings_checks={'daily-parent-selected': 'saved-settings', 'daily-saved-settings': THIRTY_MINUTES,
                        'limit-parent-selected': 'daily-saved-settings', **ZERO_LIMIT_CHECKS,
                        'report-parent-selected': 'limit-saved-settings'},
       balance_checks={'daily-allowance-configured': 30 * 60, 'limit-allowance-configured': 0},
       # The work window after the unlock is the one opened before it.
       activity_checks={'late-work-opened': ('work-capture', 'same')},
       kiosk_request=LOCKER_REQUEST,
       stage_actions={'parent-desktop': 'keep-ssh-session', **REPORT_ACTIONS})


def retained_plan(family, provider):
    """Returning to a locked desktop through one Plasma greeter; `onpc_sddm::run_retained_return`.

    Riley opens work with 30 minutes, locks and leaves for the greeter; Jamie
    takes the time away. Riley's return is refused there and the desktop stays
    locked. Jamie gives the minutes back and saves 15 more for later. Jamie's
    failed entry then leaves the greeter's stale launch command, which refuses
    Riley without a second desktop or spending the saved minutes. Jamie signs
    in, locks and chooses Switch User; from that fresh greeter Riley returns
    to the same work and the saved minutes start.
    """
    entry = dict(provider=provider)
    return history(family + '-retained-return', family + '_retained_return', (
        setup(30, provider),
        {**sddm_sign_in('child', **entry), **CHILD_DESKTOP, **CHILD_WORK,
         'child-lock': 'system:child-plasma-lock',
         'child-return': 'system:child-plasma-return-greeter'},
        {**zero_limit('limit', **entry),
         'limit-return': 'system:child-plasma-return-greeter',
         **sddm_sign_in('child', 'retained-zero', result='time-denied', **entry),
         'retained-zero-locked': 'system:child-retained-locked'},
        {**visit('daily', 'ui:time-explanation-enabled-thirty-read', **entry),
         'daily-logout': 'system:parent-plasma-logout-retained',
         **saved_time(provider), **station_left('saved', provider)},
        {**sddm_sign_in('parent', 'other-wrong', result='wrong', **entry),
         **sddm_sign_in('child', 'stale', result='refused', **entry),
         'stale-locked': 'system:child-retained-locked',
         **station_balance('kept', provider)},
        {**sddm_sign_in('parent', 'ordinary', **entry),
         'ordinary-desktop': 'system:parent-plasma-desktop',
         'ordinary-lock': 'system:parent-plasma-lock',
         'ordinary-switch': 'system:parent-plasma-return-greeter',
         **sddm_sign_in('child', 'return', **entry),
         'return-desktop': 'system:child-plasma-retained-desktop',
         **retained_work('return'),
         'return-lock': 'system:child-plasma-lock',
         'return-switch': 'system:child-plasma-return-greeter',
         **station_balance('started', provider)},
    ), entries=(('parent', 'parent'), ('child', 'child'), ('parent', 'limit'), ('child', 'retained-zero'),
                ('parent', 'daily'), ('parent', 'other-wrong'), ('child', 'stale'), ('parent', 'ordinary'),
                ('child', 'return')),
       minutes=30, greeter_provider=provider,
       settings_checks={'limit-parent-selected': 'saved-settings', **ZERO_LIMIT_CHECKS,
                        'daily-parent-selected': 'limit-saved-settings', 'daily-saved-settings': THIRTY_MINUTES},
       # Riley already used part of today's minutes, so the restored daily
       # balance is checked through its saved setting only.
       balance_checks={'limit-allowance-configured': 0},
       activity_checks={'return-work-opened': ('work-capture', 'same')},
       kiosk_request=SAVE_REQUEST,
       stage_actions={'parent-desktop': 'keep-ssh-session'})


# Parent tells which desktop a limited child may use; Plasma Login Manager, which
# remembers another desktop, needs one more sentence.
PLASMA_NOTICES = {'sddm': 'ui:parent-plasma-only-notice', 'plasmalogin': 'ui:parent-plasmalogin-only-notice'}


def greeter_plan(family, provider):
    """Which sign-ins one Plasma greeter admits, and what they cost; `onpc_sddm::run_greeter_sign_in`.

    Jamie gives Riley 30 minutes, reads that Riley can sign in only to KDE
    Plasma and saves 15 more minutes for later. Automatic sign-in for Riley
    returns to the account list, even with time left. Jordan, without limits,
    signs in. A wrong password, another desktop and a cancelled entry leave
    Riley's saved minutes alone; Riley's Plasma sign-in starts them.
    """
    entry = dict(provider=provider)
    return history(family + '-greeter-sign-in', family + '_greeter_sign_in', (
        {**limits(sddm_sign_in('parent', **entry), 30, provider),
         'notice': PLASMA_NOTICES[provider],
         'parent-logout': 'system:parent-plasma-logout',
         **saved_time(provider), **station_left('saved', provider)},
        {'autologin-enable': 'system:autologin-child-enable',
         'autologin-list': f'ui:{provider}-child-refused',
         'autologin-refused': 'system:autologin-child-refused',
         'autologin-restore': 'system:autologin-restore'},
        # After the reboot Jordan's sign-out gives the next entries a fresh greeter.
        {**sddm_sign_in('other-child', 'jordan', **entry),
         'jordan-desktop': 'system:standard-plasma-desktop',
         'jordan-logout': 'system:standard-plasma-logout',
         **sddm_sign_in('child', 'child-wrong', result='wrong', **entry),
         **sddm_sign_in('child', 'child-gnome', session='gnome', result='refused', **entry),
         **sddm_sign_in('child', 'child-cancel', session='plasma', result='cancel', **entry),
         **station_balance('kept', provider),
         **sddm_sign_in('child', session='plasma', **entry),
         'child-desktop': 'system:child-plasma-desktop',
         'child-lock': 'system:child-plasma-lock',
         'child-return': 'system:child-plasma-return-greeter',
         **station_balance('started', provider)},
    ), entries=(('parent', 'parent'), ('other-child', 'jordan'), ('child', 'child-wrong'), ('child', 'child-gnome'),
                ('child', 'child')),
       minutes=30, greeter_provider=provider, child_bindings={'notice': 'child'}, kiosk_request=SAVE_REQUEST,
       reboot_transition=('autologin-enable', 'autologin-list'),
       # A reboot ends the guest's SSH server; close the connection first.
       stage_actions={'parent-desktop': 'keep-ssh-session', 'saved-returned': 'end-ssh-session',
                      'autologin-restore': 'keep-ssh-session'})


def added_manager_plan(family, provider):
    """A Plasma login manager added beside the product and GDM, on Ubuntu or Fedora Workstation.

    `onpc_sddm::run_added_manager_sign_in` performs the same entries. The
    installed manager changes nothing while GDM stays selected: Riley, still
    without limits, keeps Plasma chosen. Jamie gives Riley 30 minutes and reads
    that Riley can sign in only to GNOME; GDM resets the choice, Riley signs in
    to GNOME and Plasma is refused; Jordan keeps Plasma. GDM refuses Riley's
    automatic sign-in after a restart. With the added manager selected Jamie
    reads the Plasma notices and takes the time away; Riley's right password is
    refused. With 30 minutes again a wrong password is refused and Riley enters
    the Plasma choice Jamie's visit left, while GNOME and Xfce are refused. Jamie
    exports diagnostics and signs out. With GDM restored and the manager still
    installed, Riley enters GNOME without choosing a desktop.
    """
    entry = dict(provider=provider)
    thirty = SettingsObservation('fixture-child', True, ('30 minutes',))
    return history(family + '-greeter-sign-in', family + '_greeter_sign_in', (
        {'install-manager': f'system:display-manager-{provider}-install',
         'riley-plasma': 'system:desktop-child-plasma-runs',
         'riley-saved-plasma': 'system:desktop-child-saved-plasma',
         **limit_visit('enable', {'enable-limit': 'ui:time-explanation-setup-thirty-read',
                                  'enable-notice': 'ui:parent-gnome-only-notice',
                                  'enable-platform': 'ui:parent-platform-notice'},
                       selected='ui:parent-selected', child='child'),
         'riley-saved-default': 'system:desktop-child-saved-default',
         'riley-gnome': 'system:desktop-child-default-runs',
         'riley-plasma-refused': 'system:desktop-child-plasma-refused',
         'jordan-plasma': 'system:desktop-standard-plasma-runs'},
        {'autologin-enable': 'system:autologin-child-enable',
         'autologin-refused': 'system:autologin-child-refused',
         'autologin-restore': 'system:autologin-restore'},
        {'select-manager': f'system:display-manager-{provider}',
         **visit('zero', 'ui:time-explanation-zero-read', session='plasma', **entry),
         'zero-notice': PLASMA_NOTICES[provider],
         'zero-platform': 'ui:parent-platform-notice',
         'zero-logout': 'system:parent-plasma-logout',
         **sddm_sign_in('child', 'child-zero', result='time-denied', **entry),
         **visit('daily', 'ui:time-explanation-enabled-thirty-read', **entry),
         'daily-logout': 'system:parent-plasma-logout',
         **sddm_sign_in('child', 'child-wrong', result='wrong', **entry),
         **sddm_sign_in('child', **entry),
         'child-desktop': 'system:child-plasma-desktop',
         'child-logout': 'system:child-plasma-logout',
         **sddm_sign_in('child', 'child-gnome', session='gnome', result='refused', **entry),
         **sddm_sign_in('child', 'child-xfce', session='xfce', result='refused', **entry),
         **report(session='plasma', **entry),
         'report-logout': 'system:parent-plasma-logout',
         'restore-gdm': 'system:display-manager-restore',
         'gdm-greeter': 'ui:gdm-list',
         'riley-gnome-restored': 'system:desktop-child-default-runs'},
    ), entries=(('parent', 'zero'), ('child', 'child-zero'), ('parent', 'daily'), ('child', 'child-wrong'),
                ('child', 'child'), ('child', 'child-gnome'), ('child', 'child-xfce'), ('parent', 'report')),
       visits=('enable',), greeter_provider=provider,
       child_bindings=dict.fromkeys(('enable-notice', 'zero-notice'), 'child'),
       settings_checks={'enable-parent-selected': SettingsObservation('fixture-child', False, ('0 minutes',)),
                        'zero-parent-selected': thirty,
                        'zero-saved-settings': SettingsObservation('fixture-child', True, ('0 minutes',)),
                        'daily-parent-selected': 'zero-saved-settings',
                        'daily-saved-settings': thirty,
                        'report-parent-selected': 'daily-saved-settings'},
       # Riley's GNOME visit already used part of today's 30 minutes, so the
       # restored daily balance is checked through its saved setting only.
       balance_checks={'enable-limit': 30 * 60, 'zero-allowance-configured': 0},
       reboot_transition=('autologin-enable', 'autologin-refused'),
       additional_reboot_transitions=(('select-manager', 'zero-greeter'), ('restore-gdm', 'gdm-greeter')),
       stage_actions={'zero-desktop': 'keep-ssh-session', 'report-logout': 'end-ssh-session', **REPORT_ACTIONS})


def cancelled_station(name, provider):
    """The opened station shows only its form, with Riley remembered and Riley's layout; cancel back to the list."""
    return {f'{name}-branch': 'ui:station-default-entry',
            f'{name}-display': 'ui:station-display-entry',
            **station_left(name, provider)}


def station_steps(provider, *, minutes, typed, final):
    """The station's tile, keys and Riley's screen layout at one Plasma greeter; `onpc_sddm::_station_steps`.

    Riley saves a Plasma layout with another resolution and scale; Jamie turns
    Riley's limit on. Opened by a click, the station shows Riley's layout once
    on selection. Jordan, without limits or a saved layout, and Riley again
    leave the screen as it is. The remembered or highlighted tile hides the
    password row, starts nothing and keeps focus through Escape; Jordan's tile
    shows the password box. After Jamie's Plasma visit, Enter and, with GNOME
    chosen, Space open only the kiosk, still with Riley's layout. With Xfce
    chosen the station is refused before any session opens. The desktop menu
    excludes the station and Jamie can still choose Plasma and sign in.
    `typed` follows Jamie's visit and `final` Jamie's last sign-in.
    """
    entry = dict(provider=provider)
    return (
        {**sddm_sign_in('child', **entry),
         'child-desktop': 'system:child-plasma-desktop',
         'layout-saved': 'system:child-plasma-display-layout',
         'child-logout': 'system:child-plasma-logout',
         **limits(sddm_sign_in('parent', **entry), minutes, provider),
         'parent-logout': 'system:parent-plasma-logout'},
        {**sddm_station_entry(**entry),
         'riley-display': 'ui:station-display-select-riley',
         'jordan-display': 'ui:station-display-select-jordan',
         'reselect-display': 'ui:station-display-reselect-riley',
         **station_left('station', provider)},
        # Keys follow: Shift, Escape, then away from the station and back.
        {'tile-greeter': f'ui:{provider}-greeter-ready',
         'tile-remembered': f'ui:{provider}-station-current',
         'tile-escaped': f'ui:{provider}-station-current',
         'tile-away': f'ui:{provider}-station-away',
         'tile-highlighted': f'ui:{provider}-station-current'},
        {**sddm_sign_in('parent', 'ordinary', **entry),
         'ordinary-desktop': 'system:parent-plasma-desktop',
         'ordinary-logout': 'system:parent-plasma-logout',
         **typed},
        {**station_tile_choice('enter', **entry), **cancelled_station('enter', provider)},
        {**station_tile_choice('space', 'gnome', **entry), **cancelled_station('space', provider)},
        sddm_station_x11_refusal(provider),
        {**sddm_sign_in('parent', 'plasma-choice', session='plasma', **entry),
         'plasma-choice-desktop': 'system:parent-plasma-desktop',
         **final})


LAYOUT_ENTRIES = (('child', 'child'), ('parent', 'parent'), ('parent', 'ordinary'), ('parent', 'plasma-choice'))
LAYOUT_PLAN = history('kubuntu-station-entry-and-layout', 'kubuntu_station_entry_layout', station_steps(
    'sddm', minutes=30, typed={}, final={'plasma-choice-logout': 'system:parent-plasma-logout'}),
    entries=LAYOUT_ENTRIES, minutes=30, greeter_provider='sddm',
    stage_actions={'child-desktop': 'keep-ssh-session'})

# Fedora KDE's Plasma Login Manager: after the ordinary visit the station's
# account name typed through Other…, with Plasma read on that form and no
# password, opens the same form. Riley has no daily time. Last, with Jamie's
# desktop locked behind the station, a cancelled approval adds nothing and a
# real 20-minute grant returns to the account list, from which Jamie resumes
# that desktop and reads Riley's balance.
FEDORA_STATION_PLAN = history('fedora-station-entry', 'fedora_station_entry', station_steps(
    'plasmalogin', minutes=0,
    typed={'typed-greeter': 'ui:plasmalogin-greeter-ready',
           'typed-username': 'ui:plasmalogin-station-manual-username',
           'typed-session': 'ui:plasmalogin-session-plasma',
           'typed-username-set': 'ui:plasmalogin-station-username-set',
           **cancelled_station('typed', 'plasmalogin')},
    final={**prefixed_stages('plasma-choice', {**parent_management(),
                                               'parent-command': PARENT_COMMANDS['plasmalogin']}),
           'plasma-choice-balance': 'ui:time-explanation-refresh-read',
           'plasma-choice-lock': 'system:parent-plasma-lock',
           'plasma-choice-switch': 'system:parent-plasma-return-greeter',
           **prefixed_stages('approve', sddm_station_entry(provider='plasmalogin')),
           'approve-child': 'ui:kiosk-request-child',
           **cancelled_then_approved(LOCKER_CHOICES, 'plasmalogin'),
           **sddm_sign_in('parent', 'return', provider='plasmalogin'),
           'return-desktop': 'system:parent-plasma-retained-desktop',
           'approved-balance': 'ui:time-explanation-refresh-read',
           'return-parent-selected': 'ui:parent-selected'}),
    entries=(*LAYOUT_ENTRIES, ('parent', 'return')), minutes=0, greeter_provider='plasmalogin',
    settings_checks={'plasma-choice-parent-selected': 'saved-settings', 'return-parent-selected': 'saved-settings'},
    balance_checks={'plasma-choice-balance': 0}, kiosk_request=LOCKER_REQUEST,
    stage_actions={'child-desktop': 'keep-ssh-session'})


def without_layout(name):
    """`cancelled_station` for a history that saves no Plasma screen layout.

    Selecting Riley and the request tab answers each child's first-use Preferences."""
    return {f'{name}-branch': 'ui:station-default-entry', f'{name}-child': 'ui:kiosk-request-child',
            f'{name}-request-tab': 'ui:kiosk-saved-tab-request', **station_left(name, FEDORA)}


# Fedora KDE with GNOME, Xfce and GDM installed; `onpc_sddm::run_fedora_mixed_desktop_sign_in`.
# Riley, still without limits, leaves GNOME open. Jamie gives Riley 30 minutes
# and reads the Plasma Login Manager guidance; Riley's open GNOME stays until
# Riley signs out of it. With time left the remembered GNOME, Sway, installed
# later, and Xfce (X11) are refused, GNOME stays remembered and Plasma opens.
# With GNOME chosen and then remembered, the station's tile opens only its form.
# After GDM is selected GNOME is the admitted desktop, Plasma is refused with
# GNOME saved, Parent says so, and the station is one desktop choice for an
# ordinary account and a form for its own. With Plasma Login Manager restored
# its guidance, station tile and choices hold again.
FEDORA_MIXED_PLAN = history('fedora-mixed-desktop-sign-in', 'fedora_mixed_desktop_sign_in', (
    {**sddm_sign_in('child', 'open', session='gnome', provider=FEDORA),
     'open-desktop': 'system:desktop-child-gnome-plasmalogin-opened',
     # The form keeps Riley's GNOME for an account with no remembered desktop.
     **limits(sddm_sign_in('parent', session='plasma', provider=FEDORA), 30, FEDORA),
     'notice': PLASMA_NOTICES[FEDORA],
     'platform': 'ui:parent-platform-notice',
     'open-left': 'system:desktop-child-gnome-plasmalogin-left',
     'parent-logout': 'system:parent-plasma-logout'},
    {**sddm_sign_in('child', 'child-gnome', session='gnome', result='refused', provider=FEDORA),
     **sddm_sign_in('child', 'child-sway', session='sway', result='refused', provider=FEDORA),
     **sddm_sign_in('child', 'child-xfce', session='xfce', result='refused', provider=FEDORA),
     'child-remembered': 'system:desktop-child-gnome-plasmalogin-saved',
     **sddm_sign_in('child', session='plasma', provider=FEDORA),
     'child-desktop': 'system:child-plasma-desktop',
     'child-logout': 'system:child-plasma-logout'},
    {**station_tile_choice('chosen', 'gnome', FEDORA), **without_layout('chosen'),
     **station_tile_choice('remembered', provider=FEDORA),
     'remembered-session': 'ui:plasmalogin-session-gnome', **without_layout('remembered')},
    {'select-gdm': 'system:display-manager-gdm',
     'gdm-greeter': 'ui:gdm-list',
     'gdm-exemptions': 'system:display-manager-gnome-exemptions',
     'riley-plasma-refused': 'system:desktop-child-plasma-refused',
     'riley-saved-default': 'system:desktop-child-saved-default',
     'riley-gnome': 'system:desktop-child-default-runs'},
    {**limit_visit('gdm', {'gdm-platform': 'ui:parent-platform-notice', 'gdm-notice': 'ui:parent-gnome-only-notice'},
                   selected='ui:parent-selected', child='child'),
     'jordan-list': 'ui:gdm-standard-list',
     'jordan-focused': 'ui:gdm-standard-focused',
     'jordan-chooser': 'ui:gdm-standard-session-open',
     'jordan-offered': 'ui:gdm-standard-session-open',
     'jordan-cancel': 'ui:gdm-standard-session-cancel',
     'jordan-returned': 'ui:gdm-returned',
     'jordan-plasma': 'system:desktop-standard-plasma-runs',
     **station_entry(),
     'station-cancel': 'ui:kiosk-request-cancel',
     'station-returned': 'ui:gdm-station-returned'},
    {'restore-plasmalogin': 'system:display-manager-restore',
     **sddm_sign_in('parent', 'final', provider=FEDORA),
     'final-desktop': 'system:parent-plasma-desktop',
     **prefixed_stages('final', {**parent_management(), 'parent-command': PARENT_COMMANDS[FEDORA]}),
     'final-notice': PLASMA_NOTICES[FEDORA],
     'final-platform': 'ui:parent-platform-notice',
     'final-logout': 'system:parent-plasma-logout',
     **station_tile_choice('tile', provider=FEDORA), **without_layout('tile'),
     **sddm_sign_in('child', 'final-gnome', session='gnome', result='refused', provider=FEDORA),
     **sddm_sign_in('child', 'final-plasma', session='plasma', provider=FEDORA),
     'final-plasma-desktop': 'system:child-plasma-desktop'},
), entries=(('child', 'open'), ('parent', 'parent'), ('child', 'child-gnome'), ('child', 'child-sway'),
            ('child', 'child-xfce'), ('child', 'child'), ('parent', 'final'), ('child', 'final-gnome'),
            ('child', 'final-plasma')), greeter_provider=FEDORA, visits=('gdm',), kiosk_request=LOCKER_REQUEST,
   child_bindings=dict.fromkeys(('notice', 'gdm-notice', 'final-notice'), 'child'),
   # Riley's open GNOME already uses today's 30 minutes, so the daily balance
   # is checked through its saved setting only.
   settings_checks={**first_limits(30)[0],
                    **dict.fromkeys(('gdm-parent-selected', 'final-parent-selected'), 'saved-settings')},
   reboot_transition=('select-gdm', 'gdm-greeter'),
   additional_reboot_transitions=(('restore-plasmalogin', 'final-greeter'),),
   stage_actions={'open-desktop': 'keep-ssh-session', 'saved-settings': 'install-sway',
                  'remembered-returned': 'end-ssh-session', 'final-desktop': 'keep-ssh-session'})


class MixedDesktopJourney(DesktopAttemptJourney):
    """GDM's own menu offers an ordinary account the station once; the reader refuses a repeated choice."""

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'jordan-offered':
            choice = observed['ui']['session_choice']
            require(choice['disposition'] == 'chooser-opened' and 'station' in choice['offered'],
                    'mixed-desktop:station-choice')


class DirectUnlockJourney(PlasmaLockerJourney, DiagnosticExportJourney):
    """The export names the login manager for each greeter entry and Plasma for each unlock."""

    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions)
        self.sign_in_results = {**export_sign_in_results(plan.greeter_provider),
                                'zero': ('kde', 'child', 'unlock', 'denied-no-time'),
                                'late': ('kde', 'child', 'unlock', 'accepted')}


class RetainedReturnJourney(SavedTimeJourney):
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


class AddedManagerJourney(DesktopAttemptJourney, SddmExportJourney):
    """GDM desktop attempts, then the added manager's results in the export."""


class StationLayoutJourney(StationApprovalJourney):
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


def fedora_selected(context):
    return context.verified.environment == 'fedora-kde'


def plasma_plans(plan):
    """One history at Kubuntu's SDDM and at Fedora KDE's Plasma Login Manager."""
    return plan('kubuntu', 'sddm'), plan('fedora', 'plasmalogin')


def plasma_plan(context, plans):
    kubuntu, fedora = plans
    return fedora if fedora_selected(context) else kubuntu


def fixture_case(caller, plans, journey_type, timeout, waits=None):
    """With Riley's fixtures, on Kubuntu and Fedora KDE, the families the scenario's environment schedules."""
    def execute(recorder, context):
        from e2e_fixture_preparation import ACTIVITY_SUBSETS
        context.fixture_subsets = ACTIVITY_SUBSETS
        context.fixture_caller = caller
        run(recorder, context, plasma_plan(context, plans), journey_type, timeout, waits)
    return execute


def kubuntu_selected():
    """Whether the selected VM is a Kubuntu family, whose E2E cases run on Plasma at SDDM."""
    import vm_config
    from inventory import family_environment
    return family_environment(vm_config.selected().family) == 'kubuntu'


def plasma_selected(context):
    """Whether the case runs on Plasma at its family's own greeter."""
    return fedora_selected(context) or kubuntu_selected()


GREETER_PLANS = plasma_plans(greeter_plan)
# By scenario environment, for the families whose own login manager is GDM.
ADDED_MANAGER_PLANS = {'ubuntu': added_manager_plan('ubuntu', 'sddm'),
                       'fedora': added_manager_plan('workstation', FEDORA)}


def greeter_sign_in(recorder, context):
    if plasma_selected(context):
        run(recorder, context, plasma_plan(context, GREETER_PLANS), SavedTimeJourney, 5400)
    else:
        run(recorder, context, ADDED_MANAGER_PLANS[context.verified.environment], AddedManagerJourney, 5400)


def station_entry_layout(recorder, context):
    run(recorder, context, plasma_plan(context, (LAYOUT_PLAN, FEDORA_STATION_PLAN)), StationLayoutJourney, 3600)


def mixed_desktops(recorder, context):
    run(recorder, context, FEDORA_MIXED_PLAN, MixedDesktopJourney, 5400)


E2E_CASES = {
    'kubuntu-fresh-child-sign-in': fixture_case('E2E-071/kubuntu-fresh-child-sign-in',
                                                (FRESH_PLAN, FEDORA_FRESH_PLAN), PlasmaLockerJourney, 3600),
    'limited-child-signs-in-at-greeter': greeter_sign_in,
    'kubuntu-direct-child-unlock': fixture_case('E2E-073/kubuntu-direct-child-unlock',
                                                plasma_plans(direct_plan), DirectUnlockJourney, 5400),
    'kubuntu-retained-greeter-return': fixture_case('E2E-074/kubuntu-retained-greeter-return',
                                                    plasma_plans(retained_plan), RetainedReturnJourney, 5400),
    'kubuntu-station-entry-and-layout': station_entry_layout,
    'fedora-mixed-desktop-sign-in': mixed_desktops,
}
