"""Installed qualification of the stock SDDM sign-in operations.

Kubuntu: desktop choice in SDDM's menu (including Sway, installed after limits
were turned on), wrong password, cancel, a retained return and automatic sign-in.
Ubuntu: SDDM selected temporarily for one Plasma Wayland entry, then GDM
restored and its automatic sign-in refused for the limited child.
Kubuntu station: a real approval from the station opened at SDDM.
Kubuntu lock screen: zero-time refusal and a late unlock after a real grant,
with the child's KDE apps, unsaved Kate work and removed panels.
Kubuntu diagnostics: Parent's FEED08 export on Plasma records the child's
earlier SDDM wrong password, zero-time refusal and accepted entry.
"""

from contextlib import ExitStack

from accessible_ui import PLASMA_POLICY_APPS
from attachment_composition import DiagnosticExportJourney, diagnostic_export
from desktop_choice_case import install_sway
from feedback_composition import text_fragment
from installed_journey import JourneyPlan
from journey_blocks import (parent_management, plasma_locker_unlock, prefixed_stages, sddm_challenges,
                            sddm_sign_in, sddm_station_entry)
from journey_checks import AllowanceJourney
from kiosk_approval import KioskApprovalJourney
from kiosk_approved_flow import approved_request
from parent_setup_qualification import ParentJourneyQualification
from private_artifacts import require
from request_flow import prepared_request
from synthetic_files import diagnostic_export_actions
from ui_observations import SettingsObservation


# Parent signs in and gives the child the declared daily minutes.
def limits(entry, minutes=30):
    return {
        **entry,
        'parent-desktop': 'system:parent-plasma-desktop',
        **{**parent_management(), 'parent-command': 'ui:plasma-parent-command-launch'},
        'allowance-configured': {30: 'ui:time-explanation-setup-thirty-read',
                                 0: 'ui:time-explanation-setup-zero-read'}[minutes],
        'saved-settings': 'ui:parent-selected',
    }


def plan(prefix, worker_mode, screens, *, entries, minutes=30, settings_checks=None, balance_checks=None,
         **options):
    """SDDM and Plasma lock screen and app stages are invoked; every other stage is observed in order."""
    return JourneyPlan(
        prefix=prefix, worker_mode=worker_mode, greeter_provider='sddm', screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(screens, 'step-1'),
                next(iter(screens)): 'start'},
        # The shared kiosk approval observes the station's return.
        invocations=tuple(stage for stage, tag in screens.items()
                          if tag.startswith(('ui:sddm-', 'ui:plasma-locker-', 'ui:plasma-app-'))
                          and tag != 'ui:sddm-station-returned'),
        challenges=sddm_challenges(entries),
        ordinary_daytime=True,
        settings_checks={'parent-selected': SettingsObservation('fixture-child', False, ('0 minutes',)),
                         'saved-settings': SettingsObservation('fixture-child', True, (f'{minutes} minutes',)),
                         **(settings_checks or {})},
        balance_checks={'allowance-configured': minutes * 60, **(balance_checks or {})},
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
    'select-sddm': 'system:display-manager-sddm',
    **limits(sddm_sign_in('parent', session='plasma')),
    'restore-gdm': 'system:display-manager-restore',
    'gdm-greeter': 'ui:gdm-list',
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


# Riley gets 30 daily minutes, KCharSelect Hard and Gwenview Soft. On Riley's
# desktop the panels go, KCalc and an unsaved Kate draft open, and both blocked
# apps are refused. With Riley locked, Jamie takes the daily time away and
# blocks KCalc. Jamie's sign-out returns to Riley's lock screen, which at zero
# explains and stays locked. After a real 20-minute grant from the station,
# Jamie signs in through the list and signs out to Riley's original lock
# screen, so Riley's first unlock after approval still exercises the locker. The password
# box stays open for over five minutes before one unlock. The draft takes more input, KCalc is closed,
# KCharSelect is still refused and the panels stay away.
LOCKER_CHOICES = dict(child='fixture-child', approver='fixture-parent', duration_seconds=1200, allow_soft=False)
LOCKER_ACCESS = {'kcharselect-hard-row': ('kcharselect', 'permanent'),
                 'gwenview-soft-row': ('gwenview', 'conditional'), 'kcalc-hard-row': ('kcalc', 'permanent')}
LOCKER_PLAN = plan('kubuntu-plasma-locker', 'kubuntu_plasma_locker', {
    **limits(sddm_sign_in('parent')),
    'apps-page': 'ui:parent-apps-page',
    'kcharselect-hard': 'ui:access-kcharselect-permanent',
    'kcharselect-hard-row': 'ui:access-kcharselect-row',
    'gwenview-soft': 'ui:access-gwenview-conditional',
    'gwenview-soft-row': 'ui:access-gwenview-row',
    'parent-logout': 'system:parent-plasma-logout',
    **sddm_sign_in('child'),
    'child-desktop': 'system:child-plasma-desktop',
    'panels-removed': 'system:child-plasma-panels-remove',
    'kcalc-opened': 'ui:plasma-app-kcalc-opened',
    'kate-opened': 'ui:plasma-app-kate-opened',
    'kate-draft-ready': 'ui:plasma-app-kate-draft-ready',
    'kate-draft': 'ui:plasma-app-kate-draft-typed',
    'kcharselect-refused': 'ui:plasma-app-kcharselect-refused',
    'gwenview-refused': 'ui:plasma-app-gwenview-refused',
    'child-lock': 'system:child-plasma-lock',
    'child-return': 'system:child-plasma-return-greeter',
    **sddm_sign_in('parent', 'limit'),
    'limit-desktop': 'system:parent-plasma-desktop',
    **prefixed_stages('limit', {**parent_management(), 'parent-command': 'ui:plasma-parent-command-launch'}),
    'limit-allowance-configured': 'ui:time-explanation-zero-read',
    'limit-saved-settings': 'ui:parent-selected',
    'limit-apps-page': 'ui:parent-apps-page',
    'kcalc-hard': 'ui:access-kcalc-permanent',
    'kcalc-hard-row': 'ui:access-kcalc-row',
    'limit-logout': 'system:parent-plasma-logout-locked',
    **plasma_locker_unlock('zero', 'time-denied'),
    'zero-return': 'system:child-plasma-return-greeter',
    **sddm_station_entry(),
    **prepared_request(prefix='new', entry='open', initial='observed', **LOCKER_CHOICES),
    **approved_request(exit='automatic', explicit=True, **LOCKER_CHOICES),
    'new-returned': 'ui:sddm-station-returned',
    **sddm_sign_in('parent', 'resume'),
    'resume-desktop': 'system:parent-plasma-desktop',
    'resume-logout': 'system:parent-plasma-logout-locked',
    **plasma_locker_unlock('grant', 'unlocked'),
    'grant-panels': 'system:child-plasma-panels-absent',
    'kcalc-closed': 'ui:plasma-app-kcalc-closed',
    'kate-retained': 'ui:plasma-app-kate-draft-retained',
    'kate-edited': 'ui:plasma-app-kate-draft-edited',
    'kcharselect-still-refused': 'ui:plasma-app-kcharselect-refused',
}, entries=(('parent', 'parent'), ('child', 'child'), ('parent', 'limit'), ('child', 'zero'),
            ('parent', 'resume'), ('child', 'grant')),
   settings_checks={'limit-parent-selected': 'saved-settings',
                    'limit-saved-settings': SettingsObservation('fixture-child', True, ('0 minutes',))},
   balance_checks={'limit-allowance-configured': 0},
   kiosk_request=('child', 'parent', 1200, False),
   stage_actions={'parent-desktop': 'keep-ssh-session'})


# Riley starts at zero: a wrong password, then the right one refused. Jamie
# gives 30 minutes; Riley signs in, locks and returns to SDDM. Jamie then
# exports diagnostics once through FEED08 (`diagnostic_export.SCREENS` without
# case 155's refusals); the archive records each of Riley's attempts.
EXPORT_SIGN_IN_RESULTS = {'child-wrong': ('sddm', 'child', 'password', 'wrong-credential'),
                          'child-zero': ('sddm', 'child', 'authentication', 'denied-no-time'),
                          'child': ('sddm', 'child', 'entry', 'accepted')}
EXPORT_PLAN = plan('kubuntu-diagnostic-export', 'kubuntu_diagnostic_export', {
    **limits(sddm_sign_in('parent'), minutes=0),
    'parent-logout': 'system:parent-plasma-logout',
    **sddm_sign_in('child', 'child-wrong', result='wrong'),
    **sddm_sign_in('child', 'child-zero', result='time-denied'),
    **sddm_sign_in('parent', 'grant'),
    'grant-desktop': 'system:parent-plasma-desktop',
    **prefixed_stages('grant', {**parent_management(), 'parent-command': 'ui:plasma-parent-command-launch'}),
    'grant-allowance-configured': 'ui:time-explanation-enabled-thirty-read',
    'grant-saved-settings': 'ui:parent-selected',
    'grant-logout': 'system:parent-plasma-logout',
    **sddm_sign_in('child'),
    'child-desktop': 'system:child-plasma-desktop',
    'child-lock': 'system:child-plasma-lock',
    'child-return': 'system:child-plasma-return-greeter',
    **sddm_sign_in('parent', 'report'),
    'report-desktop': 'system:parent-plasma-desktop',
    **prefixed_stages('report', {**parent_management(), 'parent-command': 'ui:plasma-parent-command-launch'}),
    'export-feedback': 'ui:feedback-open',
    'export-collection': 'ui:feedback-collection-ready',
    **text_fragment('body-first', prefix='export-text-body-first'),
    **text_fragment('reply-first', prefix='export-text-reply-first'),
    'export-capture': 'ui:switch-draft-before',
    **diagnostic_export('export'),
    'export-feedback-draft-reread': 'ui:feedback-draft-reread',
    'export-feedback-draft-closed': 'ui:feedback-draft-closed',
}, entries=(('parent', 'parent'), ('child', 'child-wrong'), ('child', 'child-zero'), ('parent', 'grant'),
            ('child', 'child'), ('parent', 'report')), minutes=0,
   settings_checks={'grant-parent-selected': 'saved-settings',
                    'grant-saved-settings': SettingsObservation('fixture-child', True, ('30 minutes',)),
                    'report-parent-selected': 'grant-saved-settings'},
   balance_checks={'grant-allowance-configured': 30 * 60},
   stage_actions={'parent-desktop': 'keep-ssh-session', 'export-capture': 'save-prepare',
                  'export-result': 'save-read', 'export-inspect': 'diagnostic-inspect',
                  'export-feedback-draft-closed': 'save-cleanup'})


class StationApprovalJourney(KioskApprovalJourney):
    """Parent reads a positive grant, bounded by the time since the estimate, and no daily time."""

    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions, daily_seconds=0)


class PlasmaLockerJourney(StationApprovalJourney):
    """Each saved KDE app rule reads back as its declared access."""

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage in LOCKER_ACCESS:
            app, choice = LOCKER_ACCESS[stage]
            require(observed['ui'].get('access') == {'app': PLASMA_POLICY_APPS[app], 'choice': choice},
                    'plasma-locker:access')
            observed['comparison'] = {'exact_access_choice': True}


class SddmExportJourney(AllowanceJourney, DiagnosticExportJourney):
    sign_in_results = EXPORT_SIGN_IN_RESULTS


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
        def keep_ssh_session(journey, guard):
            guard()
            # The next greeter takes its own logind snapshot after Parent
            # signs out. Keep the existing test caller alive through that
            # snapshot and the later entries, including all observer reads.
            self.ssh_session.enter_context(journey.transport.persistent_session())
            guard()
            return {'persistent_ssh_session': True}

        def end_ssh_session(journey, guard):
            guard()
            self.ssh_session.close()
            guard()
            return {'persistent_ssh_session': False}

        actions = {'keep-ssh-session': keep_ssh_session, 'end-ssh-session': end_ssh_session,
                   'install-sway': install_sway, **diagnostic_export_actions()}
        used = set(self.plan.stage_actions.values())
        return self.journey_type(context, progress, self.plan,
                                 actions={name: action for name, action in actions.items() if name in used})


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
