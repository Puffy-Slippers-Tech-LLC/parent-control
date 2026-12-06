"""247/248: two homework/game cycles with retained or fresh child departures."""
from copy import deepcopy
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from accessible_ui import (GDM_DENIAL_OPERATIONS, KIOSK_BOUND_OPERATIONS, MATCH_APPS, MATCH_RULES, PRESET_LABELS,
                           NAMED_CHILD_OPERATIONS, OVERLAY_BOUND_OPERATIONS)
from calendar_fixture import preset_ordinary_daytime
from countdown import CountdownSample
from daily_soft_profile import MINIMUM_RUNNING_SECONDS, SECONDS_MARGIN, elapsed_interval
from feedback_composition import text_fragment
from game_permission import APPS
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (allowance_selection, app_policy_entry, custom_allowance,
                            desktop_entry, fresh_desktop, game_usable_app, overlay_entry,
                            parent_reopen, parent_selection, prefixed_stages, rejected_gdm_return,
                            station_entry)
from named_app_set import saved_rows
from natural_expiry_observation import await_natural_expiry
from native_fixtures import fixture_actions
from policy_edits import AppPolicyJourney, policy_edit
from private_artifacts import require
from request_composition import _estimate_read_bounds
from request_flow import RequestFlowJourney, approval_and_return
from synthetic_files import work_document_actions
from ui_observations import SettingsObservation


# Leave three minutes for approval-to-entry overhead and a slow guest before
# the required five minutes of usable time at the public countdown read.
EXPIRY_GRANT_SECONDS = 480
BREAK_SECONDS = 480
EARN_SECONDS, MORE_SECONDS, HOME_SECONDS = 600, 300, 900


def build_plan(*, fresh=False):
    """Keep both histories in one composition, declaring each work lifetime."""
    # The declarations below are local to this binding, including remembered
    # choices and immutable activity comparisons.
    screens = app_policy_entry(child='existing', allowance=None, initial_rows=False)
    del screens['apps-page']
    screens.update({'initial-balance': 'ui:time-explanation-setup-zero-read',
                    'initial-settings': 'ui:existing-returned', 'apps-page': 'ui:existing-apps'})
    logins = set(fresh_desktop('parent'))
    challenges = {'parent-login': ('parent', 'recipient-qualified', 'recipient-rechecked')}
    texts, saves, activities, entries, overlays, kiosks, requests = ({} for _ in range(7))
    settings = {'parent-selected': SettingsObservation('existing-fixture-child', False, ('0 minutes',)),
                'initial-settings': SettingsObservation('existing-fixture-child', True, ('0 minutes',))}
    for index, (app, draft, access) in enumerate(APPS):
        screens.update(policy_edit(app, draft, access, 'policy-' + str(index), setup=True))
    screens.update({**text_fragment('catalogue-clear', 'clear'), **saved_rows(APPS, 'saved'),
                    'setup-leave': 'ui:desktop', 'setup-switch': 'system:parent-switch-user',
                    'setup-gdm': 'ui:gdm-returned'})

    def entry(prefix, account, retained=False, expected='success', capture=None):
        result = prefixed_stages(prefix, desktop_entry(account, source='gdm',
            entry='retained' if retained else 'fresh', expected=expected))
        if retained and account == 'other-child' and expected == 'success':
            result[prefix + '-desktop'] = 'system:standard-desktop-identity'
        logins.update(stage for stage in result if not stage.endswith('entry-guard'))
        role = 'recipient' if account == 'parent' else 'child-recipient' if account == 'child' else 'standard-recipient'
        challenges[prefix] = (account, prefix + '-' + role + '-qualified', prefix + '-' + role + '-rechecked')
        if capture is not None:
            entries[prefix + '-entry-guard'] = capture
        return result

    def leave(prefix, account):
        role = 'standard' if account == 'other-child' else account
        action = 'logout' if fresh and account == 'other-child' else 'switch-user'
        return {prefix + '-leave': 'system:' + role + '-desktop-identity',
                prefix + '-switch': 'system:' + role + '-' + action, prefix + '-gdm': 'ui:gdm-returned'}

    def work(prefix, actions, text, prior='No submitted draft', who='jordan', capture=None, result='same'):
        fragment = {prefix + '-' + action: 'ui:work-' + who + '-' +
                    ('activity' if action == 'capture' else action) for action in actions}
        texts.update({stage: (text, prior) for stage in fragment})
        if 'saved' in actions:
            saves[prefix + '-saved-bytes'] = (who, text)
        if capture is not None:
            activities[prefix + '-capture'] = (capture, result)
        return fragment

    def reopen_work(prefix, text, capture):
        return work(prefix, ('open', 'opened', 'submit', 'submitted', 'capture'), text,
                    capture=capture, result='replaced')

    local_parents = {'overlay': 'other-parent', 'kiosk': 'other-parent'}
    last_seconds, last_soft = 1800, False

    def approval(prefix, surface, parent, seconds, soft, capture, *, recovery=False):
        nonlocal last_seconds, last_soft
        before = ('other-child', local_parents[surface], last_seconds, last_soft)
        bound = ('other-child', parent, seconds, soft)
        request = dict(child='existing-fixture-child',
            approver='fixture-parent' if parent == 'parent' else 'other-fixture-parent',
            duration_seconds=seconds, allow_soft=soft)
        if surface == 'overlay':
            flow = approval_and_return(prefix='new', entry='open', surface=surface, **request)
            if prefix == 'cycle-2-home':
                # A fullscreen game hides Shell's Activities control.
                flow['returned'] = 'system:standard-desktop-identity'
                panel = flow.pop('countdown')
                flow.update({'overlay-closed': 'ui:overlay-closed', 'countdown': panel})
            fragment = {**prefixed_stages(prefix, overlay_entry('request', 'panel',
                form_operation='request-overlay-jordan-ready')),
                prefix + '-remembered': 'ui:overlay-request-read',
                **prefixed_stages(prefix, flow)}
            overlays.update({stage: bound for stage, tag in fragment.items()
                             if tag.removeprefix('ui:') in OVERLAY_BOUND_OPERATIONS})
            overlays[prefix + '-remembered'] = before
        else:
            retained = not fresh or recovery
            child_entry = 'retained' if retained else 'fresh'
            flow = approval_and_return(prefix='new', entry='open', surface='kiosk',
                                       child_entry=child_entry, **request)
            if retained:
                flow['retained-desktop'] = 'system:standard-desktop-identity'
            fragment = {**prefixed_stages(prefix, station_entry('cancel-')),
                prefix + '-remembered-child': 'ui:kiosk-request-child',
                prefix + '-remembered': 'ui:kiosk-request-read', **prefixed_stages(prefix, flow)}
            kiosks.update({stage: bound for stage, tag in fragment.items()
                           if tag.removeprefix('ui:') in KIOSK_BOUND_OPERATIONS})
            kiosks[prefix + '-remembered'] = before
            entry_prefix = prefix + '-' + child_entry
            logins.update(prefixed_stages(entry_prefix, fresh_desktop('other-child')))
            challenges[entry_prefix] = ('other-child', entry_prefix + '-standard-recipient-qualified',
                                       entry_prefix + '-standard-recipient-rechecked')
            if retained:
                entries[entry_prefix + '-entry-guard'] = capture
        requests[prefix] = (surface, bound)
        local_parents[surface] = parent
        last_seconds, last_soft = seconds, soft
        return fragment

    def parent_return(prefix):
        return {**entry(prefix, 'parent', True), prefix + '-retained': 'ui:retained-parent-read'}

    def riley_visit(prefix):
        return {**entry(prefix, 'child', True, capture='riley-work-capture'),
            **work(prefix + '-work', ('capture', 'resubmit', 'submitted'),
                   'Riley saved synthetic work', who='riley', capture='riley-work-capture')}

    screens.update({**entry('riley-initial', 'child'),
        **work('riley-work', ('open', 'opened', 'edit', 'save', 'saved', 'submit', 'submitted', 'capture'),
               'Riley saved synthetic work', who='riley'), **leave('riley-initial', 'child')})
    prior_work = 'No submitted draft'
    for cycle, mode in ((1, 'windowed'), (2, 'fullscreen')):
        root = 'cycle-' + str(cycle)
        homework, resumed = 'homework cycle ' + str(cycle), 'work again cycle ' + str(cycle)
        first_parent, second_parent = (('parent', 'other-parent') if cycle == 1 else ('other-parent', 'parent'))
        work_capture = root + '-homework-capture'
        screens.update({**parent_return(root + '-daily-parent'),
            **allowance_selection(root + '-daily', (60 * cycle,)),
            root + '-daily-settings': 'ui:existing-returned', root + '-daily-balance': 'ui:time-explanation-refresh-read',
            **leave(root + '-daily-parent', 'parent'),
            **entry(root + '-entry', 'other-child', cycle == 2 and not fresh,
                    capture='cycle-1-final-work-capture' if cycle == 2 and not fresh else None)})
        if fresh and cycle == 2:
            screens.update(reopen_work(root + '-reopened', prior_work, 'cycle-1-final-work-capture'))
        screens.update({**work(root + '-homework',
                (*(('open', 'opened') if cycle == 1 else ()), 'edit', 'save', 'saved', 'submit', 'submitted', 'capture'),
                homework, prior_work),
            root + '-daily-game-denied': 'ui:game-command-blocked', root + '-daily-hard-denied': 'ui:native-hard-command-blocked',
            root + '-earn-before': 'ui:child-countdown-present',
            **approval(root + '-earn', 'overlay', first_parent, EARN_SECONDS, True, work_capture),
            **prefixed_stages(root + '-first-game', {**game_usable_app(level=1, mode=mode), 'capture': 'ui:game-policy-activity'}),
            **work(root + '-earned-work', ('capture',), homework, capture=work_capture),
            root + '-more-before': 'ui:child-countdown-present', **leave(root + '-more', 'other-child'),
            **parent_return(root + '-more-balance-parent'), root + '-more-balance': 'ui:revoke-balances',
            **leave(root + '-more-balance-parent', 'parent'),
            **approval(root + '-more', 'kiosk', second_parent, MORE_SECONDS, True, work_capture)})
        if fresh:
            screens.update({**reopen_work(root + '-more-reopened', homework, work_capture),
                **prefixed_stages(root + '-more-new-game', {**game_usable_app(level=1, mode=mode), 'capture': 'ui:game-policy-activity'})})
            work_capture = root + '-more-reopened-capture'
            game_capture = root + '-more-new-game-capture'
        else:
            screens.update({root + '-more-game': 'ui:game-policy-activity', root + '-more-move': 'ui:game-resume',
                            root + '-more-played': 'ui:game-resumed-activity'})
            game_capture = root + '-first-game-capture'
            activities[root + '-more-game'] = (game_capture, 'same')
        screens.update({**work(root + '-more-work', ('capture',), homework, capture=work_capture),
            root + '-more-hard-denied': 'ui:native-hard-command-blocked', root + '-home-before': 'ui:child-countdown-present',
            **approval(root + '-home', 'overlay', first_parent, HOME_SECONDS, False, work_capture),
            root + '-home-game': 'ui:game-policy-activity' if fresh else 'ui:game-resumed-activity',
            root + '-soft-expiry': 'ui:work-jordan-activity',
            root + '-soft-return-greeter': 'system:standard-return-greeter',
            root + '-soft-greeter': 'ui:gdm-returned',
            **entry(root + '-soft-unlock', 'other-child', True, capture=work_capture),
            root + '-home-closed': 'ui:game-policy-closed', root + '-home-denied': 'ui:game-command-blocked',
            **work(root + '-again', ('edit', 'save', 'saved', 'submit', 'submitted', 'capture'), resumed, homework),
            root + '-break-before': 'ui:child-countdown-present', **leave(root + '-break', 'other-child'),
            **parent_return(root + '-break-balance-parent'), root + '-break-balance': 'ui:revoke-balances',
            **leave(root + '-break-balance-parent', 'parent'),
            **approval(root + '-break', 'kiosk', second_parent, BREAK_SECONDS, True,
                       root + '-again-capture')})
        activities[root + '-home-game'] = (game_capture if fresh else root + '-more-played', 'same')
        activities[root + '-home-closed'] = (game_capture, 'closed')
        texts[root + '-soft-expiry'] = (homework, homework)
        activities[root + '-soft-expiry'] = (work_capture, 'same')
        entries[root + '-soft-expiry'] = work_capture
        work_capture = root + '-again-capture'
        if fresh:
            screens.update(reopen_work(root + '-break-reopened', resumed, work_capture))
            work_capture = root + '-break-reopened-capture'
        screens.update(prefixed_stages(root + '-break-game', {**game_usable_app(level=1, mode=mode), 'capture': 'ui:game-policy-activity'}))
        saved_allowance = (PRESET_LABELS[60 * cycle],)
        settings[root + '-daily-settings'] = SettingsObservation('existing-fixture-child', True, saved_allowance)
        prefix = root + '-refused'
        attempt = custom_allowance(prefix + '-daily', 60 * cycle + 1)
        del attempt[prefix + '-daily-text-read'], attempt[prefix + '-daily-saved']
        screens.update({prefix + '-before': 'ui:child-countdown-present',
            **leave(prefix, 'other-child'), **parent_return(prefix + '-parent'),
            prefix + '-before-balance': 'ui:time-explanation-refresh-read', **attempt,
            prefix + '-dialog': 'ui:parent-save-refused-dismiss',
            prefix + '-settings': 'ui:existing-returned', prefix + '-balance': 'ui:time-explanation-refresh-read',
            **leave(prefix + '-parent', 'parent'),
            **entry(prefix + '-child', 'other-child', not fresh, capture=work_capture if not fresh else None),
            prefix + '-return-countdown': 'ui:child-countdown-present'})
        if fresh:
            screens.update(reopen_work(prefix + '-reopened', resumed, work_capture))
            work_capture = prefix + '-reopened-capture'
            screens.update(prefixed_stages(prefix + '-new-game', {
                **game_usable_app(level=1, mode=mode), 'capture': 'ui:game-policy-activity'}))
        else:
            screens.update({prefix + '-game': 'ui:game-policy-activity',
                prefix + '-move': 'ui:game-resume', prefix + '-played': 'ui:game-resumed'})
            activities[prefix + '-game'] = (root + '-break-game-capture', 'same')
        screens.update({prefix + '-hard': 'ui:native-hard-command-blocked',
            **work(prefix + '-work', ('capture', 'resubmit', 'submitted'), resumed, capture=work_capture)})
        settings[prefix + '-settings'] = SettingsObservation('existing-fixture-child', True, saved_allowance)
        screens.update({**leave(root + '-off', 'other-child'), **parent_return(root + '-off-parent'),
            root + '-off-toggle': 'ui:parent-toggle-disabled', root + '-off-settings': 'ui:existing-returned',
            **leave(root + '-off-parent', 'parent'),
            **entry(root + '-off-child', 'other-child', not fresh, capture=work_capture if not fresh else None)})
        if fresh:
            screens.update(reopen_work(root + '-off-reopened', resumed, work_capture))
            work_capture = root + '-off-reopened-capture'
        screens.update({root + '-off-countdown': 'ui:child-countdown-absent', root + '-off-hard': 'ui:native-hard-command-blocked',
            root + '-off-game-denied': 'ui:game-' + ('command-blocked' if fresh else 'secondary-command-blocked')})
        if not fresh:
            screens.update({root + '-off-game-close': 'ui:game-resumed-close', root + '-off-game-closed': 'ui:game-closed'})
        screens.update({**leave(root + '-on', 'other-child'), **parent_return(root + '-on-parent'),
            root + '-on-toggle': 'ui:parent-toggle-enabled', **allowance_selection(root + '-on-zero', (0,)),
            root + '-on-settings': 'ui:existing-returned',
            root + '-on-balance': 'ui:time-explanation-refresh-read', **leave(root + '-on-parent', 'parent'),
            **entry(root + '-denied', 'other-child', not fresh, expected='time-denied'),
            **prefixed_stages(root + '-entry', rejected_gdm_return()),
            **approval(root + '-visit', 'kiosk', first_parent, EXPIRY_GRANT_SECONDS, cycle == 1, work_capture)})
        visit_work = root + '-visit-work'
        if fresh:
            screens.update(reopen_work(visit_work, resumed, work_capture))
        else:
            screens.update(work(visit_work, ('capture', 'resubmit', 'submitted'), resumed, capture=work_capture))
        screens.update({**(prefixed_stages(root + '-visit-game', {**game_usable_app(level=1, mode=mode), 'capture': 'ui:game-policy-activity'}) if cycle == 1 else
               {root + '-visit-game-denied': 'ui:game-fullscreen-command-blocked'}),
            root + '-natural-expiry': 'ui:work-jordan-activity', root + '-lock-input-ready': 'ui:child-natural-expiry-lock-ready',
            root + '-lock-result': 'ui:child-natural-expiry-lock-result', root + '-curtain': 'ui:child-lock-curtain',
            root + '-reveal-ready': 'ui:child-lock-reveal-ready', root + '-time-denied': 'ui:child-lock-time-denied',
            root + '-return-greeter': 'system:standard-return-greeter', root + '-denied-returned': 'ui:gdm-returned',
            **approval(root + '-recovery', 'kiosk', second_parent, 1200, cycle == 2, root + '-visit-work-capture', recovery=True),
            **work(root + '-recovered-work', ('capture', 'resubmit', 'submitted'), resumed, capture=root + '-visit-work-capture'),
            **({root + '-recovery-closed': 'ui:game-policy-closed', root + '-recovery-game-denied': 'ui:game-command-blocked'} if cycle == 1 else
               prefixed_stages(root + '-recovery-game', {**game_usable_app(level=1, mode=mode), 'capture': 'ui:game-policy-activity'})),
            root + '-recovery-hard': 'ui:native-hard-command-blocked',
            **work(root + '-final-work', ('capture',), resumed, capture=root + '-visit-work-capture'),
            **leave(root + '-revoke', 'other-child'), **parent_return(root + '-revoke-parent'),
            **{root + '-revoke-' + action: 'ui:revoke-' + operation for action, operation in
               (('open', 'open'), ('warning', 'warning'), ('confirm', 'confirm'))},
            root + '-revoked-settings': 'ui:existing-returned', root + '-revoked-balance': 'ui:time-explanation-refresh-read',
            **leave(root + '-revoke-parent', 'parent'), **entry(root + '-revoked', 'other-child', not fresh, expected='time-denied'),
            **prefixed_stages(root + '-revoked', rejected_gdm_return())})
        if cycle == 1:
            screens.update({**riley_visit(root + '-riley'), **leave(root + '-riley', 'child')})
        texts[root + '-natural-expiry'] = (resumed, resumed)
        entries[root + '-natural-expiry'] = root + '-visit-work-capture'
        activities[root + '-natural-expiry'] = (root + '-visit-work-capture', 'same')
        if cycle == 1:
            activities[root + '-recovery-closed'] = (root + '-visit-game-capture', 'closed')
        settings[root + '-off-settings'] = SettingsObservation('existing-fixture-child', False, saved_allowance)
        for suffix in ('on-settings', 'revoked-settings'):
            settings[root + '-' + suffix] = SettingsObservation('existing-fixture-child', True, ('0 minutes',))
        prior_work = resumed
    screens.update({**parent_return('final-parent'), **prefixed_stages('reopen', parent_reopen()),
        **prefixed_stages('final', parent_selection(child='existing', screen_limits=True)),
        'final-settings': 'ui:existing-returned', 'final-balance': 'ui:time-explanation-refresh-read',
        'final-apps': 'ui:existing-apps', **saved_rows(APPS, 'final'),
        **leave('final-parent', 'parent'), **riley_visit('final-riley'), 'cleanup': 'system:child-desktop-identity'})
    settings['final-settings'] = SettingsObservation('existing-fixture-child', True, ('0 minutes',))
    plan = JourneyPlan(
        prefix='homework-game', worker_mode='homework_game_fresh' if fresh else 'homework_game', screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: 'step-1' if not stage.startswith(('cycle-', 'final-', 'reopen-')) else
                     'step-2' if stage.startswith('cycle-') else 'step-3' for stage in screens},
            'installed-greeter': 'start', 'cleanup': 'step-3'},
        stage_actions={'setup-detached': 'daytime-window', 'desktop': 'native-verify',
            'setup-switch': 'work-prepare', 'cleanup': 'work-cleanup',
            **{stage.removesuffix('-bytes'): stage for stage in saves},
            **{f'cycle-{cycle}-{expiry}': expiry
               for cycle in (1, 2) for expiry in ('natural-expiry', 'soft-expiry')}},
        child_bindings={stage: 'existing' for stage, tag in screens.items() if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
        settings_checks=settings,
        match_checks={prefix + '-' + role + '-match': (app, rule) for prefix in ('saved', 'final')
            for role, app, rule in (('a', MATCH_APPS['A'], MATCH_RULES[0]), ('h', MATCH_APPS['H'], MATCH_RULES[3]),
                                    ('game', MATCH_APPS['Game'], MATCH_RULES[-1]))},
        access_checks={prefix + '-' + role + '-access': (app, access) for prefix in ('saved', 'final')
            for role, (app, _draft, access) in zip(('a', 'h', 'game'), APPS)},
        invocations=tuple(stage for stage, tag in screens.items() if stage in logins
            or tag.removeprefix('ui:') in GDM_DENIAL_OPERATIONS or stage.endswith(
                ('request-panel', 'request-launch', 'request-form', 'natural-expiry', 'soft-expiry',
                 'lock-input-ready', 'lock-result'))),
        challenges=challenges, work_texts=texts, activity_checks=activities, activity_entries=entries,
        overlay_request=('other-child', 'parent', EARN_SECONDS, True), overlay_requests=overlays,
        kiosk_request=('other-child', 'parent', EARN_SECONDS, True), kiosk_requests=kiosks,
        assertions_after={'cleanup': 'visible-result'})
    return plan, saves, requests


PLAN, SAVES, REQUESTS = build_plan()
FRESH_PLAN, FRESH_SAVES, FRESH_REQUESTS = build_plan(fresh=True)


class HomeworkGameJourney(RequestFlowJourney, AppPolicyJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        self.fresh = plan is FRESH_PLAN
        self.request_bindings = FRESH_REQUESTS if self.fresh else REQUESTS
        super().__init__(context, progress, plan, actions={
            **fixture_actions(include_refusal=False, profile='game'),
            **work_document_actions(saves=FRESH_SAVES if self.fresh else SAVES), 'daytime-window': preset_ordinary_daytime,
            'natural-expiry': self.natural_expiry, 'soft-expiry': self.soft_expiry})
        self.estimates = {}
        self.break_balances = {}
        self.samples = {}
        self.expiry_results = {}
        self.request_balances = {}
        self.soft_expiries = 0

    def check_calendar(self, guard):
        guard()
        clock = self.vm.local_calendar()
        now = datetime.fromtimestamp(clock['epoch_ns'] / 1e9, ZoneInfo(clock['timezone']))
        midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), now.tzinfo)
        remaining = midnight.timestamp() - now.timestamp()
        require(remaining > 5400, 'homework-game:midnight-margin')
        return {'seconds_before_midnight': remaining}

    def check_estimate(self, observed):
        # The usable-time estimate and time to lock have separate comparisons.
        pass

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        balance = observed.get('ui', {}).get('time_explanation')
        if stage.endswith(('-more-balance', '-break-balance')):
            request_balance = observed['ui']['revoke_cancel']['balances']
            require(request_balance['child'] == 'existing-fixture-child', 'homework-game:balance-child')
            self.request_balances[stage.removesuffix('-balance')] = deepcopy(request_balance)
        if balance is not None:
            require(balance['child'] == 'existing-fixture-child', 'homework-game:balance-child')
            daily, grant, total = (balance[key]['seconds'] for key in ('daily', 'one_time', 'total'))
            require(total == daily + grant, 'homework-game:balance-sum')
            if stage == 'initial-balance' or stage.endswith(('-on-balance', '-revoked-balance')) or stage == 'final-balance':
                require(daily == grant == total == 0, 'homework-game:cleared-time')
            if stage.endswith('-daily-balance'):
                require(daily >= 300 and grant == 0, 'homework-game:daily-only')
            if stage.endswith('-refused-before-balance'):
                require(daily >= MINIMUM_RUNNING_SECONDS and grant >= MINIMUM_RUNNING_SECONDS,
                        'homework-game:break-balance-margin')
                self.break_balances[stage[:7]] = (deepcopy(balance), tuple(self.ui.read_bounds))
            if stage.endswith('-refused-balance'):
                before, bounds = self.break_balances[stage[:7]]
                low, high = elapsed_interval(bounds, self.ui.read_bounds, maximum_seconds=BREAK_SECONDS)
                # Jordan is away during both reads. Allow the last usage update
                # to settle without mistaking it for an allowance change.
                require(daily > 0 and abs(daily - before['daily']['seconds']) <= SECONDS_MARGIN,
                        'homework-game:daily-balance-after-refusal')
                for key, seconds in (('one_time', grant), ('total', total)):
                    require(seconds > 0 and low - SECONDS_MARGIN <= before[key]['seconds'] - seconds
                            <= high + SECONDS_MARGIN, 'homework-game:elapsed-balance-after-refusal')
        if self.plan.screen_tags.get(stage) == 'ui:child-countdown-present':
            self.check_panel(stage, observed)
        if stage == 'desktop':
            observed['calendar'] = self.check_calendar(lambda: self.context.lease.guard())
        if stage.endswith('-time-denied'):
            require(observed['ui']['lock']['surface_id'] == self.expiry_results[stage[:7]]['lock']['surface_id'],
                    'homework-game:original-natural-lock')

    def check_panel(self, stage, observed):
        current = CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'],
                                          child='existing-fixture-child')
        self.samples[stage] = current
        actual, timestamp = current.countdown.seconds, current.countdown.observed_monotonic_ns
        margin = 300 if stage.endswith('-visit-countdown') else MINIMUM_RUNNING_SECONDS
        require(actual >= margin, 'homework-game:countdown-margin')
        root = stage[:7]
        if stage.endswith('-refused-return-countdown'):
            before = self.samples[root + '-refused-before'].countdown
            expected, start = before.seconds, before.observed_monotonic_ns
        elif stage.endswith('-countdown'):
            prefix = stage.removesuffix('-countdown')
            expected, start = self.estimates[prefix]
            _surface, (_, _, requested, soft) = self.request_bindings[prefix]
            if prefix.endswith(('-more', '-home')):
                prior = root + ('-earn-countdown' if prefix.endswith('-more') else '-more-countdown')
                before = self.samples[prior].countdown
                expected = before.seconds + (requested if soft else 0)
                start = before.observed_monotonic_ns
            elif soft:
                expected = requested
        else:
            return
        elapsed = (timestamp - start) / 1e9
        require(0 < elapsed <= 600 and expected - elapsed - SECONDS_MARGIN <= actual
                <= expected + SECONDS_MARGIN, 'homework-game:time-to-lock')

    def check_request(self, stage, observed):
        super().check_request(stage, observed)
        if not stage.endswith('-new-estimate'):
            return
        prefix = stage.removesuffix('-new-estimate')
        _surface, bound = self.request_bindings[prefix]
        choice = observed['ui']['valid_choice']
        requested = bound[2]
        require(choice['estimate']['kind'] == 'fixed', 'homework-game:fixed-estimate')
        actual = choice['estimate']['seconds']
        start, end = _estimate_read_bounds(choice, 'homework-game:estimate-read-bounds')
        if prefix.endswith(('-visit', '-recovery')):
            require(actual == requested, 'homework-game:replacement-time')
        else:
            if prefix.endswith('-earn'):
                before = self.samples[prefix + '-before'].countdown
                prior, earliest, latest = before.seconds, before.observed_monotonic_ns, before.observed_monotonic_ns
                floor = 0
            elif prefix.endswith('-home'):
                # The panel is showing game time. Use the preceding total
                # estimate for the usable-time calculation on this form.
                prior, earliest = self.estimates[prefix[:7] + '-more']
                latest = earliest
                floor = 0
            else:
                balance = self.request_balances[prefix]
                prior, floor = (balance[key]['seconds'] for key in ('total', 'daily'))
                earliest, latest = balance['read_started_ns'], balance['observed_monotonic_ns']
            low, high = (start - latest) / 1e9, (end - earliest) / 1e9
            require(0 <= low <= high <= 600 and high - low + 2 * SECONDS_MARGIN < requested,
                    'homework-game:request-balance-age')
            require(max(floor, prior - high) + requested - SECONDS_MARGIN <= actual
                    <= max(floor, prior - low) + requested + SECONDS_MARGIN,
                    'homework-game:request-increment')
        self.estimates[prefix] = actual, end
        observed.setdefault('comparison', {})['requested_time_added_to_current_balance'] = True

    def check_activity(self, stage, observed):
        super().check_activity(stage, observed)
        if self.fresh and stage.endswith(('-more-new-game-capture', '-refused-new-game-capture')):
            current = self.activity_observations[stage]
            prior = '-first-game-capture' if stage.endswith('-more-new-game-capture') else '-break-game-capture'
            earlier = self.activity_observations[stage[:7] + prior]
            # Logout ends the old session. This case requires the same child
            # playing in a new session/window, unlike a same-session relaunch.
            require(current.owner is not None and earlier.owner is not None
                    and current.owner[0] == earlier.owner[0]
                    and current.owner[1] != earlier.owner[1],
                    'homework-game:fresh-game-session')
            require(current.binding == earlier.binding
                    and current.pid != earlier.pid and current.endpoint != earlier.endpoint
                    and current.state == earlier.state,
                    'homework-game:fresh-game-activity')
            observed['comparison'] = {'fresh_session': True, 'new_game_window': True,
                                      'activity_unchanged': True, 'outcome': 'passed'}
        if stage.endswith(('-again-capture', '-homework-capture')) and stage != 'cycle-1-homework-capture':
            current = self.activity_observations[stage]
            if self.fresh:
                earlier_stage = stage[:7] + ('-more-reopened-capture' if stage.endswith('-again-capture')
                                            else '-reopened-capture')
            else:
                earlier_stage = 'cycle-1-homework-capture'
            earlier = self.activity_observations[earlier_stage]
            require((current.pid, current.endpoint, current.owner) == (earlier.pid, earlier.endpoint, earlier.owner),
                    'homework-game:original-homework-window')

    @staticmethod
    def natural_expiry(journey, guard):
        cycle = 'cycle-' + str(len(journey.expiry_results) + 1)
        result = await_natural_expiry(journey, guard, journey.samples[cycle + '-visit-countdown'],
            journey.activity_observations[cycle + '-visit-work-capture'], maximum_seconds=600, child='existing')
        journey.expiry_results[cycle] = result
        return result

    @staticmethod
    def soft_expiry(journey, guard):
        cycle = f'cycle-{journey.soft_expiries + 1}'
        result = await_natural_expiry(journey, guard, journey.samples[cycle + '-home-countdown'],
            journey.activity_observations[journey.plan.activity_entries[cycle + '-soft-expiry']],
            maximum_seconds=1500, child='existing',
            early_seconds=SECONDS_MARGIN, late_seconds=SECONDS_MARGIN)
        journey.soft_expiries += 1
        return result


def execute(recorder, context):
    from e2e_fixture_preparation import GAME_SUBSETS
    context.fixture_subsets = GAME_SUBSETS
    context.fixture_caller = 'E2E-050/overlay-first-retained'
    record_installed_journey(recorder, context, PLAN, timeout=5400, journey_type=HomeworkGameJourney)


def execute_fresh(recorder, context):
    from e2e_fixture_preparation import GAME_SUBSETS
    context.fixture_subsets = GAME_SUBSETS
    context.fixture_caller = 'E2E-050/overlay-first-fresh'
    record_installed_journey(recorder, context, FRESH_PLAN, timeout=5400, journey_type=HomeworkGameJourney)


E2E_CASES = {'overlay-first-retained': execute, 'overlay-first-fresh': execute_fresh}
