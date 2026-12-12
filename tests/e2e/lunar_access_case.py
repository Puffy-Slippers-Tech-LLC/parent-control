"""Case 253: Jordan's launcher access follows Jamie's approvals across reboot."""
from collections import Counter
from copy import deepcopy
from dataclasses import replace
import time

from accessible_ui import (LUNAR_POLICY_APP, MINECRAFT_POLICY_APP,
                           NAMED_CHILD_OPERATIONS, OVERLAY_BOUND_OPERATIONS)
from calendar_fixture import preset_ordinary_daytime
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (allowance_selection, desktop_entry, desktop_return, fresh_desktop,
                            overlay_entry, parent_management, prefixed_stages, retained_parent_entry)
from lunar_profile import LunarProfile
from minecraft_access import MinecraftAccessJourney, allowed_work, launcher
from native_fixtures import fixture_actions
from private_artifacts import require
from request_flow import overlay_approved_request, prepared_request
from ui_observations import SettingsObservation


ENTRIES = {}
REQUESTS = {}


def enter(prefix, account, entry):
    stages = desktop_entry(account, source='gdm', entry=entry)
    ENTRIES[prefix] = (account, stages)
    return prefixed_stages(prefix, stages)


def launchers(prefix):
    return {
        **prefixed_stages(prefix + '-lunar', {
            'launch': 'ui:lunar-launch', 'opened': 'ui:lunar-opened',
            'quit': 'ui:lunar-quit', 'closed': 'ui:lunar-closed'}),
        **launcher(prefix + '-minecraft'),
    }


def lunar_autostart(prefix):
    return prefixed_stages(prefix, {
        'observer-ready': 'ui:lunar-observer-ready', 'present': 'ui:lunar-snapshot',
        'quit': 'ui:lunar-quit', 'closed': 'ui:lunar-closed',
    })


def denied(prefix):
    return prefixed_stages(prefix, {
        'observer-ready': 'ui:lunar-observer-ready',
        'lunar-before': 'ui:lunar-closed',
        'lunar-denied': 'ui:lunar-command-blocked', 'lunar-absent': 'ui:lunar-closed',
        'minecraft-denied': 'ui:minecraft-command-blocked',
        'minecraft-absent': 'ui:minecraft-closed',
        **allowed_work('work'),
    })


def approval(prefix, soft):
    choices = dict(child='existing-fixture-child', approver='fixture-parent',
                   duration_seconds=900, allow_soft=soft)
    stages = prefixed_stages(prefix, {
        **overlay_entry('request', 'command', form_operation='request-overlay-jordan-ready'),
        **prepared_request(prefix='new', entry='open', initial='observed',
                           surface='overlay', **choices),
        **overlay_approved_request(exit='automatic', **choices),
    })
    REQUESTS.update({stage: ('other-child', 'parent', 900, soft)
                     for stage, tag in stages.items()
                     if tag.removeprefix('ui:') in OVERLAY_BOUND_OPERATIONS})
    return stages


def parent_visit(prefix, entry):
    return {
        **desktop_return(prefix + '-child-leave', account='other-child'),
        **enter(prefix + '-parent', 'parent', entry),
        **prefixed_stages(prefix + '-view', parent_management(child='existing')
                         if entry == 'fresh' else
                         retained_parent_entry(source='same-user', desktop_observation=False)),
    }


def child_return(prefix):
    return {**desktop_return(prefix + '-parent-leave', account='parent'),
            **enter(prefix + '-child', 'other-child', 'retained')}


def reboot(prefix):
    return {prefix + '-reboot': 'system:standard-desktop-identity',
            prefix + '-greeter': 'ui:gdm-list',
            **enter(prefix + '-login', 'other-child', 'fresh')}


def policy_choices(prefix, choice):
    return {stage: tag for app in ('lunar', 'minecraft') for stage, tag in {
        **{f'{prefix}-{app}-search-{action}': f'ui:text-catalogue-{app}-{action}'
           for action in ('focus', 'selected', 'read')},
        f'{prefix}-{app}-save': f'ui:access-{app}-{choice}',
    }.items()} | {f'{prefix}-clear-{action}': f'ui:text-catalogue-clear-{action}'
                 for action in ('focus', 'selected', 'read')}


PARTS = {
    'step-1': {
        **fresh_desktop('parent'), **parent_management(child='existing'),
        'parent-selected': 'ui:existing-returned',
        'daily-enable': 'ui:parent-toggle-enabled',
        **allowance_selection('daily', (120,)),
        'daily-settings': 'ui:existing-returned',
        'allowed-apps': 'ui:existing-apps',
        **policy_choices('allowed', 'allowed'),
        'allowed-policy': 'ui:revoke-saved-balances',
        **desktop_return('allowed-parent-leave', account='parent'),
        **enter('initial-child', 'other-child', 'fresh'),
        **lunar_autostart('initial-hidden'),
        'minecraft-observer': 'ui:minecraft-observer-ready',
        **launchers('allowed'),
    },
    'step-2': {
        **parent_visit('soft', 'retained'),
        'soft-apps': 'ui:existing-apps', **policy_choices('soft', 'conditional'),
        'soft-policy': 'ui:revoke-saved-balances',
        **child_return('soft'), **denied('ungranted'),
    },
    'step-3': {
        **approval('time-only', False),
        **parent_visit('time-only-before', 'retained'),
        'time-only-before-balance': 'ui:revoke-balances',
        **child_return('time-only-before'), **reboot('time-only'),
        **denied('time-only'),
        **parent_visit('time-only-after', 'fresh'),
        'time-only-after-policy': 'ui:revoke-saved-balances',
        **child_return('time-only-after'),
    },
    'step-4': {**approval('included', True), **launchers('included')},
    'step-5': {
        **approval('replacement', False),
        **parent_visit('replacement-before', 'retained'),
        'replacement-before-balance': 'ui:revoke-balances',
        **child_return('replacement-before'), **reboot('replacement'),
        **lunar_autostart('replacement-autostart'),
        'replacement-minecraft-observer': 'ui:minecraft-observer-ready',
        **launchers('replacement'),
        **parent_visit('replacement-after', 'fresh'),
        'replacement-after-policy': 'ui:revoke-saved-balances',
        **child_return('replacement-after'),
        'child-logout': 'system:standard-logout',
    },
}
SCREENS = {stage: tag for part in PARTS.values() for stage, tag in part.items()}
LOGIN_STAGES = {prefix + '-' + stage for prefix, (_account, stages) in ENTRIES.items()
                for stage, tag in stages.items() if tag.startswith('ui:')}
PLAN = JourneyPlan(
    prefix='lunar-access', worker_mode='lunar_access', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: phase for phase, part in PARTS.items() for stage in part},
            'installed-greeter': 'start'},
    advance_after={list(PARTS['step-' + str(index)])[-1]: 'step-' + str(index + 1)
                   for index in range(1, 5)},
    stage_actions={'setup-detached': 'daytime-window', 'desktop': 'native-verify'},
    child_bindings={stage: 'existing' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    settings_checks={
        'parent-selected': SettingsObservation('existing-fixture-child', False, ('0 minutes',)),
        'daily-settings': SettingsObservation('existing-fixture-child', True, ('2 hours',))},
    overlay_request=('other-child', 'parent', 900, False), overlay_requests=REQUESTS,
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES or
                      stage in {prefix + '-request-' + leaf
                                for prefix in ('time-only', 'included', 'replacement')
                                for leaf in ('launch', 'form')}),
    challenges={prefix: (account, prefix + '-' + role + 'recipient-qualified',
                         prefix + '-' + role + 'recipient-rechecked')
                for prefix, (account, _stages) in ENTRIES.items()
                for role in ('standard-' if account == 'other-child' else '',)},
    reboot_transition=('time-only-reboot', 'time-only-greeter'),
    additional_reboot_transitions=(('replacement-reboot', 'replacement-greeter'),),
    assertions_after={'allowed-minecraft-minecraft-closed': 'allowed-route-control',
                      'ungranted-work-closed': 'ungranted-soft-denial',
                      'time-only-after-child-desktop': 'time-only-boot-denial',
                      'included-minecraft-minecraft-closed': 'explicit-soft-approval',
                      'replacement-after-child-desktop': 'retained-soft-boot-access'},
)


class LunarAccessJourney(MinecraftAccessJourney):
    def __init__(self, context, progress, plan, *, actions=None):
        from e2e_fixture_preparation import guest_target
        if guest_target(context.lease.capture.state['guest']) == 'fedora':
            plan = replace(plan,
                screen_tags={stage: tag.replace('ui:text-catalogue-lunar-',
                                                'ui:text-catalogue-lunar-flatpak-')
                                      .replace('ui:access-lunar-', 'ui:access-lunar-flatpak-')
                             for stage, tag in plan.screen_tags.items()})
        super().__init__(context, progress, plan, actions=actions)
        self.profile = None
        self.saved_policy = None
        self.grants = {}

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage.endswith(('-policy', '-balance')):
            policy = observed['ui']['revoke_cancel']
            require(policy['settings'] == {'child': 'existing-fixture-child',
                    'limit_enabled': True, 'allowance': ['2 hours']}, 'lunar-access:settings')
            if stage.endswith('-policy'):
                self.check_app_policy(stage, policy)
            balances = policy['balances']
            require(balances['daily']['seconds'] > 600, 'lunar-access:daily-margin')
            if stage in ('allowed-policy', 'soft-policy'):
                require(balances['one_time']['seconds'] == 0, 'lunar-access:unexpected-grant')
            else:
                name, when, _read = stage.rsplit('-', 2)
                bounds = tuple(self.ui.read_bounds)
                grant = balances['one_time']
                require(grant['seconds'] > (600 if when == 'before' else 0),
                        'lunar-access:active-grant')
                if when == 'before':
                    require(name not in self.grants, 'lunar-access:grant-replay')
                    self.grants[name] = (deepcopy(balances), bounds)
                else:
                    before, earlier = self.grants[name]
                    low = (bounds[0] - earlier[1]) / 1e9
                    high = (bounds[1] - earlier[0]) / 1e9
                    # Active daily use can account for part of the elapsed time.
                    original_total, total = before['total'], balances['total']
                    tolerance = original_total['precision_seconds'] + total['precision_seconds'] + 2
                    require(0 < low <= high
                            and original_total['seconds'] - high - tolerance < total['seconds']
                            < original_total['seconds'] - low + tolerance,
                            'lunar-access:original-grant-deadline')
                    observed.setdefault('comparison', {})['original_positive_grant'] = True
        if stage in ('time-only-reboot', 'replacement-reboot'):
            before, bounds = self.grants[stage.removesuffix('-reboot')]
            grant = before['one_time']
            require(grant['seconds'] - (time.monotonic_ns() - bounds[0]) / 1e9
                    - grant['precision_seconds'] > 600, 'lunar-access:reboot-grant-margin')

    def check_app_policy(self, stage, policy):
        rows = {row[0]: row[1:] for row in policy['apps']}
        choice = 'allowed' if stage == 'allowed-policy' else 'conditional'
        require(self.profile is not None, 'lunar-access:profile')
        flatpak = self.profile['profile'] == 'lunar-flatpak'
        lunar = self.profile['targets']['lunar_policy_app'] if flatpak else LUNAR_POLICY_APP
        require(rows.get(lunar) == [choice, 'precise' if flatpak else 'pattern']
                and rows.get(MINECRAFT_POLICY_APP) == [choice, 'precise'],
                'lunar-access:saved-choices')
        rules = dict(policy['rules'])
        version_pattern = None
        if not flatpak:
            version_pattern = self.profile['targets']['version_pattern']
            require(rules.get(lunar) == version_pattern, 'lunar-access:version-pattern')
        # AppImageLauncher can regenerate the versioned desktop ID on update.
        # Compare those rows by the exact wildcard while retaining the stable
        # alias, every other app ID, and the number and policy of all rows.
        def policy_id(app):
            if version_pattern is not None and app != lunar and rules[app] == version_pattern:
                return None
            return app

        saved = (deepcopy(policy['settings']), Counter(
            (policy_id(app), *access, rules[app]) for app, access in rows.items()))
        if stage == 'soft-policy':
            self.saved_policy = saved
        elif stage != 'allowed-policy':
            require(self.saved_policy == saved, 'lunar-access:saved-policy-changed')


def prepare(journey, guard):
    guard()
    journey.profile = LunarProfile(journey.transport, journey.context.verified).verify(prepare=True)
    guard()
    return {'profile': journey.profile, 'daytime': preset_ordinary_daytime(journey, guard)}


def execute(recorder, context):
    record_installed_journey(recorder, context, PLAN, timeout=1800,
        journey_type=LunarAccessJourney,
        actions={**fixture_actions(include_refusal=False), 'daytime-window': prepare})


E2E_CASES = {'appimagelauncher-login-autostart': execute}
