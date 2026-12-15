"""Installed qualification of the stock SDDM sign-in operations.

Kubuntu: desktop choice in SDDM's menu (including Sway, installed after limits
were turned on), wrong password, cancel, a retained return and automatic sign-in.
Ubuntu: SDDM selected temporarily for one Plasma Wayland entry, then GDM
restored and its automatic sign-in refused for the limited child.
Kubuntu station: a real approval from the station opened at SDDM.
"""

from contextlib import ExitStack

from desktop_choice_case import install_sway
from installed_journey import JourneyPlan
from journey_blocks import (parent_management, prefixed_stages, sddm_challenges, sddm_sign_in,
                            sddm_station_entry)
from journey_checks import AllowanceJourney
from kiosk_approval import KioskApprovalJourney
from kiosk_approved_flow import approved_request
from parent_setup_qualification import ParentJourneyQualification
from request_flow import prepared_request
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


def plan(prefix, worker_mode, screens, *, entries, minutes=30, settings_checks=None, **options):
    """SDDM stages are invoked; every other stage is observed in order."""
    return JourneyPlan(
        prefix=prefix, worker_mode=worker_mode, greeter_provider='sddm', screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(screens, 'step-1'),
                next(iter(screens)): 'start'},
        # The shared kiosk approval observes the station's return.
        invocations=tuple(stage for stage, tag in screens.items()
                          if tag.startswith('ui:sddm-') and tag != 'ui:sddm-station-returned'),
        challenges=sddm_challenges(entries),
        ordinary_daytime=True,
        settings_checks={'parent-selected': SettingsObservation('fixture-child', False, ('0 minutes',)),
                         'saved-settings': SettingsObservation('fixture-child', True, (f'{minutes} minutes',)),
                         **(settings_checks or {})},
        balance_checks={'allowance-configured': minutes * 60},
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

# Riley has no daily time. Riley asks for 75 seconds with soft apps from the
# station; Jamie approves in MATE's prompt. Jamie signs in again and reads the grant.
STATION_CHOICES = dict(child='fixture-child', approver='fixture-parent', duration_seconds=75, allow_soft=True)
STATION_PLAN = plan('kubuntu-station-approval', 'kubuntu_station_approval', {
    **limits(sddm_sign_in('parent'), minutes=0),
    'parent-logout': 'system:parent-plasma-logout',
    **sddm_station_entry(),
    **prepared_request(prefix='new', entry='open', initial='observed', **STATION_CHOICES),
    **approved_request(exit='automatic', explicit=True, **STATION_CHOICES),
    'new-returned': 'ui:sddm-station-returned',
    **sddm_sign_in('parent', 'return'),
    'return-desktop': 'system:parent-plasma-desktop',
    **prefixed_stages('return', {**parent_management(), 'parent-command': 'ui:plasma-parent-command-launch'}),
    'approved-balance': 'ui:time-explanation-refresh-read',
}, entries=(('parent', 'parent'), ('parent', 'return')), minutes=0,
   settings_checks={'return-parent-selected': 'saved-settings'},
   kiosk_request=('child', 'parent', 75, True),
   stage_actions={'parent-desktop': 'keep-ssh-session'})


class StationApprovalJourney(KioskApprovalJourney):
    """Parent reads a positive grant, bounded by the time since the estimate, and no daily time."""

    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions, daily_seconds=0)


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
                   'install-sway': install_sway}
        used = set(self.plan.stage_actions.values())
        return self.journey_type(context, progress, self.plan,
                                 actions={name: action for name, action in actions.items() if name in used})


class UbuntuSddmQualification(SddmSignInQualification):
    plan = UBUNTU_PLAN


class StationApprovalQualification(SddmSignInQualification):
    plan = STATION_PLAN
    journey_type = StationApprovalJourney
