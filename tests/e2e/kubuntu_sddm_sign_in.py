"""Installed qualification of the stock SDDM password route."""

from contextlib import ExitStack

from installed_journey import JourneyPlan
from journey_blocks import parent_management, sddm_sign_in
from journey_checks import AllowanceJourney
from parent_setup_qualification import ParentJourneyQualification
from ui_observations import SettingsObservation


SCREENS = {
    **sddm_sign_in('parent'),
    'parent-desktop': 'system:parent-plasma-desktop',
    **{**parent_management(), 'parent-command': 'ui:plasma-parent-command-launch'},
    'allowance-configured': 'ui:time-explanation-setup-thirty-read',
    'saved-settings': 'ui:parent-selected',
    'parent-logout': 'system:parent-plasma-logout',
    **sddm_sign_in('child'),
    'child-desktop': 'system:child-plasma-desktop',
}
PLAN = JourneyPlan(
    prefix='sddm-sign-in',
    worker_mode='sddm_sign_in',
    greeter_provider='sddm',
    screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup', 'parent-greeter': 'start',
            **{stage: 'step-1' for stage in SCREENS if stage != 'parent-greeter'}},
    invocations=(*sddm_sign_in('parent'), *sddm_sign_in('child')),
    stage_actions={'parent-desktop': 'keep-ssh-session'},
    challenges={f'{role}-login': (role, f'{role}-recipient', f'{role}-recipient-rechecked')
                for role in ('parent', 'child')},
    ordinary_daytime=True,
    settings_checks={'parent-selected': SettingsObservation('fixture-child', False, ('0 minutes',)),
                     'saved-settings': SettingsObservation('fixture-child', True, ('30 minutes',))},
    balance_checks={'allowance-configured': 1800},
)


class SddmSignInQualification(ParentJourneyQualification):
    package_only = True
    system_product_free = True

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
            # snapshot and the child's entry, including all observer reads.
            self.ssh_session.enter_context(journey.transport.persistent_session())
            guard()
            return {'persistent_ssh_session': True}

        return AllowanceJourney(context, progress, PLAN,
                                actions={'keep-ssh-session': keep_ssh_session})
