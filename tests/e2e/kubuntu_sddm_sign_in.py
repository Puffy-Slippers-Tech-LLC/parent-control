"""Installed qualification of the stock SDDM sign-in operations.

Kubuntu: desktop choice in SDDM's menu (including Sway, installed after limits
were turned on), wrong password, cancel, a retained return and automatic sign-in.
Ubuntu: SDDM selected temporarily for one Plasma Wayland entry, then GDM
restored and its automatic sign-in refused for the limited child.
"""

from contextlib import ExitStack

from desktop_choice_case import install_sway
from installed_journey import JourneyPlan
from journey_blocks import parent_management, sddm_challenges, sddm_sign_in
from journey_checks import AllowanceJourney
from parent_setup_qualification import ParentJourneyQualification
from ui_observations import SettingsObservation


# Parent signs in and gives the child 30 daily minutes.
def limits(entry):
    return {
        **entry,
        'parent-desktop': 'system:parent-plasma-desktop',
        **{**parent_management(), 'parent-command': 'ui:plasma-parent-command-launch'},
        'allowance-configured': 'ui:time-explanation-setup-thirty-read',
        'saved-settings': 'ui:parent-selected',
    }


def plan(prefix, worker_mode, screens, *, entries, **options):
    """SDDM stages are invoked; every other stage is observed in order."""
    return JourneyPlan(
        prefix=prefix, worker_mode=worker_mode, greeter_provider='sddm', screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(screens, 'step-1'),
                next(iter(screens)): 'start'},
        invocations=tuple(stage for stage, tag in screens.items() if tag.startswith('ui:sddm-')),
        challenges=sddm_challenges(entries),
        ordinary_daytime=True,
        settings_checks={'parent-selected': SettingsObservation('fixture-child', False, ('0 minutes',)),
                         'saved-settings': SettingsObservation('fixture-child', True, ('30 minutes',))},
        balance_checks={'allowance-configured': 1800},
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


class SddmSignInQualification(ParentJourneyQualification):
    package_only = True
    system_product_free = True
    worker_timeout = 3600
    plan = PLAN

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
        return AllowanceJourney(context, progress, self.plan,
                                actions={name: action for name, action in actions.items() if name in used})


class UbuntuSddmQualification(SddmSignInQualification):
    plan = UBUNTU_PLAN
