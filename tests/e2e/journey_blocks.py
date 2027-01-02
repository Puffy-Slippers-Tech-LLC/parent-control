"""Registered checkpoint fragments for composing installed journey recipes.

These declare the existing worker protocols, not customer expectations or
phase transitions. Each call returns a fresh mapping owned by its caller.
"""

import re

from private_artifacts import require


# Each Plasma greeter opens Parent under its own login service.
PARENT_COMMANDS = {'sddm': 'ui:plasma-parent-command-launch',
                   'plasmalogin': 'ui:plasmalogin-parent-command-launch'}


def prefixed_stages(prefix, screens):
    """Name an independent invocation without changing its public operations."""
    import re
    require(type(prefix) is str and re.fullmatch(r'[a-z][a-z0-9-]*', prefix),
            'journey:stage-prefix')
    return {prefix + '-' + stage: tag for stage, tag in screens.items()}


def countdown_activity():
    """Child work, retained unlock, countdown progression and observed lock."""
    return {
        **prefixed_stages('fresh', fresh_desktop('child')),
        'initial-countdown': 'ui:child-countdown-present',
        **native_activity_entry('activity', child='child'),
        'lock-ready': 'ui:fresh-child-desktop', 'lock': 'system:child-lock',
        **lock_challenge(account='child'), **lock_recipient(account='child'),
        'unlock-desktop': 'ui:fresh-child-desktop',
        'returned-countdown': 'ui:child-countdown-present',
        'returned-activity': 'ui:overlay-native-activity',
        **native_activity_resume('resume', child='child'),
        'usable-activity': 'ui:overlay-native-activity',
        'minute-progression': 'ui:child-countdown-present',
        'final-countdown-lock': 'ui:child-countdown-final-lock',
        'lock-input-ready': 'ui:child-natural-expiry-lock-ready',
        'lock-result': 'ui:child-natural-expiry-lock-result',
    }


def daily_time_settings(*, source, entry, window, initial_enabled, minutes):
    """FLOW13 daily-only through saved settings, before leaving Parent.

    The caller compares the initial grant, saved settings and resulting balances
    before the worker receives a reply. It may capture policy before DESK03.
    No revocation or approval is implicit.
    """
    require(window == 'new' and type(initial_enabled) is bool
            and type(minutes) is int and minutes in (1, 2, 4, 6, 10, 30)
            and (minutes != 30 or initial_enabled is False)
            and (source, entry) in (('gdm', 'fresh'), ('desktop', 'same-user')),
            'journey:daily-profile-binding')
    same = entry == 'same-user'
    return {
        **({'same-window-absent': 'ui:parent-new-window-absent',
            'same-desktop': 'ui:desktop',
            **prefixed_stages('same', parent_management())} if same else {
                **fresh_desktop('parent'), **parent_management()}),
        'profile-before': 'ui:time-explanation-reach-read',
        'profile-configured': ('ui:time-explanation-setup-thirty-read' if minutes == 30 else
                              f'ui:time-explanation-daily-{minutes}-'
                              + ('on' if initial_enabled else 'off') + '-read'),
        'profile-settings': 'ui:parent-selected',
    }


def daily_time_profile(*, source, entry, window, initial_enabled, minutes):
    """FLOW13 daily-only: explicit new Parent entry, zero grant, save, GDM."""
    return {
        **daily_time_settings(source=source, entry=entry, window=window,
                              initial_enabled=initial_enabled, minutes=minutes),
        'repeat-desktop': 'ui:desktop',
        'switch-user': 'system:parent-switch-user',
        'gdm-switched': 'ui:gdm-returned',
    }


def revocation_entry(*, child, approver, duration_seconds, allow_soft):
    """Real kiosk approval and retained Parent return for the fixed revoke slice.

    The caller owns response history, saved-policy assertions and balance reads.
    This declaration matches onpc_time_explanation::revoke_entry.
    """
    from kiosk_approved_flow import obtain_time
    return {
        **fresh_desktop('parent'), **parent_management(),
        'allowance-configured': 'ui:time-explanation-positive-read',
        'before-window': 'ui:retained-parent-leave',
        'switch-user': 'system:parent-switch-user', 'gdm-switched': 'ui:gdm-returned',
        **obtain_time(initial='default', child=child, approver=approver,
                      duration_seconds=duration_seconds, allow_soft=allow_soft, exit='automatic'),
        **prefixed_stages('return', fresh_desktop('parent')),
        **prefixed_stages('supplied', retained_parent_entry(source='same-user')),
    }


def grant_only_time_profile(*, source, entry, window, initial_enabled, revoke_first,
                            duration_seconds, request_initial, balance_readback=True,
                            daily_minutes=0, allow_soft=True):
    """FLOW13: explicit zero-grant/revoke gate, daily allowance, approval, GDM.

    The caller owns balance comparisons and the retained-window identity.
    Later recipes own their duration and all post-preparation assertions. A caller
    observing the approved grant in the child can omit the extra Parent round trip.
    """
    from kiosk_approved_flow import obtain_time
    require(type(initial_enabled) is bool and type(revoke_first) is bool
            and type(balance_readback) is bool and type(allow_soft) is bool
            and type(daily_minutes) is int and daily_minutes in (0, 4, 10, 30)
            and type(duration_seconds) is int and duration_seconds in (120, 180, 240, 480, 600, 1200)
            and (request_initial in ('default', 'selected') if allow_soft else request_initial == 'observed')
            and (source, entry, window) in (('gdm', 'fresh', 'new'),
                                          ('desktop', 'same-user', 'retained')),
            'time-profile:grant-binding')
    require(daily_minutes != 30 or not initial_enabled, 'time-profile:grant-binding')
    return {
        **({**fresh_desktop('parent'), **parent_management()} if window == 'new' else
           prefixed_stages('profile-entry', retained_parent_entry(source='same-user'))),
        'profile-before': 'ui:revoke-balances',
        **({'profile-revoke-open': 'ui:revoke-open',
            'profile-revoke-confirm': 'ui:revoke-confirm',
            'profile-cleared': 'ui:revoke-balances'} if revoke_first else {}),
        **({'profile-daily': 'ui:time-explanation-setup-thirty-read'} if daily_minutes == 30 else
           {'profile-daily': f'ui:time-explanation-daily-{daily_minutes}-'
                            + ('on' if initial_enabled else 'off') + '-read'} if daily_minutes else {
            'profile-zero': 'ui:time-explanation-zero-read' if initial_enabled else
                            'ui:time-explanation-setup-zero-read'}),
        'profile-window': 'ui:retained-parent-leave',
        'profile-switch': 'system:parent-switch-user', 'profile-gdm': 'ui:gdm-returned',
        **prefixed_stages('profile-request', obtain_time(initial=request_initial, child='fixture-child',
            approver='fixture-parent', duration_seconds=duration_seconds, allow_soft=allow_soft, exit='automatic')),
        **({
            **prefixed_stages('profile-return', fresh_desktop('parent')),
            **prefixed_stages('profile-result', retained_parent_entry(
                source='same-user', desktop_observation=False)),
            'profile-balance': 'ui:revoke-balances',
            'profile-final-switch': 'system:parent-switch-user',
            'profile-final-gdm': 'ui:gdm-returned',
        } if balance_readback else {}),
    }


DAILY_DOMINANT_TIME_OPERATIONS = {
    (600, 15): 'ui:time-explanation-setup-positive-read',
    (600, 20): 'ui:time-explanation-daily-20-on-read',
    (1200, 40): 'ui:time-explanation-daily-40-on-read',
}


def daily_dominant_time_profile(*, grant_seconds, daily_minutes, finish='gdm'):
    """FLOW13: approve at daily zero, then raise daily time without revocation.

    Cases retain both the Parent comparison and their later request-time check.
    Each caller supplies a declared grant and daily allowance pair.
    """
    require(type(grant_seconds) is int and type(daily_minutes) is int
            and (grant_seconds, daily_minutes) in DAILY_DOMINANT_TIME_OPERATIONS,
            'time-profile:daily-dominant-binding')
    require(finish in ('parent', 'gdm'), 'time-profile:daily-dominant-finish')
    return {
        **grant_only_time_profile(source='gdm', entry='fresh', window='new',
            initial_enabled=False, revoke_first=False, duration_seconds=grant_seconds,
            request_initial='observed', balance_readback=False, allow_soft=False),
        **prefixed_stages('profile-return', fresh_desktop('parent')),
        **prefixed_stages('profile-result', retained_parent_entry(
            source='same-user', desktop_observation=False)),
        'profile-balance': 'ui:revoke-balances',
        'dominant-configured': DAILY_DOMINANT_TIME_OPERATIONS[grant_seconds, daily_minutes],
        'dominant-settings': 'ui:parent-selected',
        **({'dominant-switch': 'system:parent-switch-user',
            'dominant-gdm': 'ui:gdm-returned'} if finish == 'gdm' else {}),
    }


def lock_challenge(prefix='', *, entry='curtain', account='parent'):
    """DESK06 declared curtain, fresh reveal guard and independent challenge."""
    import re
    require(type(prefix) is str and re.fullmatch(r'(?:[a-z][a-z0-9-]*-)?', prefix),
            'journey:lock-prefix')
    require(entry in ('curtain', 'challenge'), 'journey:lock-entry')
    require(account in ('parent', 'child'), 'journey:lock-account')
    if entry == 'challenge':
        return {prefix + 'challenge': 'ui:' + account + '-lock-challenge'}
    return {prefix + stage: 'ui:' + account + '-lock-' + operation for stage, operation in (
        ('curtain', 'curtain'), ('reveal-ready', 'reveal-ready'), ('challenge', 'challenge'))}


def lock_recipient(prefix='', *, account='parent'):
    """DESK07: two independent empty masked focused lock-recipient reads."""
    import re
    require(type(prefix) is str and re.fullmatch(r'(?:[a-z][a-z0-9-]*-)?', prefix),
            'journey:lock-prefix')
    require(account in ('parent', 'child'), 'journey:lock-account')
    return {prefix + 'lock-recipient-' + check: 'ui:' + account + '-lock-recipient-' + check
            for check in ('qualified', 'rechecked')}


def lock_wrong_attempt(account='child'):
    """DESK08 wrong attempt: two fresh `wrong-` proofs, then the same lock again."""
    return {**lock_recipient('wrong-', account=account),
            **lock_challenge('rejected-', entry='challenge', account=account)}


def custom_allowance(prefix, minutes):
    """Ordinary editor input and saved readback; selection belongs to the caller."""
    from accessible_ui import CUSTOM_ALLOWANCE_OPERATIONS, TEXT_VALUES
    require(type(minutes) is int and 'daily-' + str(minutes) in TEXT_VALUES
            and 'custom-' + str(minutes) + '-saved' in CUSTOM_ALLOWANCE_OPERATIONS,
            'journey:custom-allowance')
    return prefixed_stages(prefix, {
        'open': f'ui:custom-{minutes}-open',
        **{f'text-{action}': f'ui:text-daily-{minutes}-{action}'
           for action in ('focus', 'selected', 'read')},
        'saved': f'ui:custom-{minutes}-saved',
    })


def allowance_selection(prefix, values):
    """PARENT06: one canonical API selection and independent saved-value readback."""
    from accessible_ui import PRESETS
    require(type(values) is tuple and len(values) == 1
            and all(value == 'custom' or type(value) is int and value in PRESETS for value in values),
            'journey:allowance-keyboard')
    value = values[0]
    return prefixed_stages(prefix, {
        'ready': f'ui:allowance-keyboard-{value}-click',
        'confirm': f'ui:allowance-keyboard-{value}-selected',
    })


def language_selection(prefix, language, *, surface, child='existing'):
    """LANG01 chooser fragment; caller owns candidate and response expectations."""
    import re
    require(language in ('en', 'de', 'zh-Hans', 'he') and surface in ('parent', 'kiosk', 'overlay')
            and type(prefix) is str and re.fullmatch(r'[a-z][a-z0-9-]*', prefix),
            'language:choice-binding')
    require(child in ('existing', 'child') and (surface == 'kiosk' or child == 'existing'),
            'language:child-binding')
    owner = 'kiosk-riley' if surface == 'kiosk' and child == 'child' else surface
    return {prefix + '-open': 'ui:' + owner + '-language-open',
            prefix + '-choose': 'ui:' + owner + '-language-choose-' + language.lower()}


def overlay_license_read(prefix='', *, links='license'):
    """Owned About read/close fragment; callers declare preserved form endpoints."""
    import re
    require(type(prefix) is str and re.fullmatch(r'(?:[a-z][a-z0-9-]*-)?', prefix),
            'journey:overlay-about-binding')
    require(links in ('license', 'browser-links', 'information', 'summary'), 'journey:overlay-about-links')
    selected = {'license': ('license',), 'browser-links': ('website', 'privacy'),
        'information': ('website', 'privacy', 'support', 'license', 'legal-notices'),
        'summary': ()}[links]
    reads = (('summary-read', 'overlay-about-summary'),) if links == 'summary' else tuple(
        (link + '-read', 'overlay-' + link + '-read') for link in selected)
    return {prefix + stage: 'ui:' + operation for stage, operation in (
        *((('help-read', 'overlay-help-read'),) if links == 'information' else ()),
        ('about-open', 'overlay-information-about' if links == 'information' else 'overlay-about-open'),
        *reads,
        ('about-close-ready', 'overlay-about-close-ready'),
        ('about-closed', 'overlay-about-closed'),
        ('form-returned', 'overlay-valid-fraction-soft-read'))}


def native_window_app(route, *, instance):
    """Use Jordan's explicit S endpoint without replacing the original window.

    Only the qualified command-primary and desktop-secondary bindings belong
    here. The caller owns captures, independent entries and retention checks.
    """
    require((route, instance) in (('command', 'primary'), ('desktop', 'secondary')),
            'journey:native-window-binding')
    operation = 'ui:native-soft-' + instance + '-'
    return {
        **({'command': operation + 'command-launch'} if route == 'command' else {
            'launch': 'ui:native-soft-desktop-launch'}),
        **{action: operation + action for action in ('opened', 'submit', 'submitted')},
    }


def native_usable_app(route, *, child='other-child', role=None, desktop_observation=True,
                      kind='native', instance='primary'):
    """FLOW08 finite native usable scope; caller owns stages and later activity."""
    require(route in ('command', 'grid', 'files', 'desktop'), 'journey:native-route')
    require(kind in ('native', 'snap', 'flatpak') and (kind != 'native' or instance == 'primary'),
            'journey:fixture-binding')
    if route == 'desktop':
        require(kind == 'native' and (child in ('other-child', 'child') and role is None
                or child == 'other-child' and role == 'S')
                and desktop_observation is True, 'journey:native-desktop-binding')
        if role == 'S':
            return {'desktop': 'ui:native-soft-desktop',
                    'launch': 'ui:native-desktop-soft-launch',
                    **{action: 'ui:native-soft-' + action for action in ('opened', 'submit', 'submitted')}}
        stages = {'desktop': 'ui:native-desktop', 'launch': 'ui:native-desktop-launch',
                'opened': 'ui:native-opened',
                'submit': 'ui:native-submit', 'submitted': 'ui:native-submitted'}
        return {stage: tag.replace('ui:', 'ui:overlay-') if child == 'child' else tag
                for stage, tag in stages.items()}
    if route == 'files':
        require(kind == 'native' and (child == 'other-child' and role in (None, 'S')
                or child == 'child' and role is None)
                and type(desktop_observation) is bool, 'journey:native-files-binding')
        name = 'soft' if role == 'S' else 'allowed'
        operation = 'ui:' + ('overlay-' if child == 'child' else '') + 'native-'
        return {**({'desktop': operation + 'desktop'} if desktop_observation else {}),
                **{stage: operation + 'files-' + name + '-' + action for stage, action in (
                    ('files', 'launch'), ('opened', 'opened'),
                    ('submit', 'submit'), ('submitted', 'submitted'))}}
    if kind in ('snap', 'flatpak'):
        require((route == 'command' or instance == 'primary') and (child == 'other-child'
                or child == 'child' and role == 'A' and instance == 'primary') and role in ('A', 'H', 'S')
                and type(desktop_observation) is bool and instance in ('primary', 'secondary')
                and (instance == 'primary' or role == 'S'), 'journey:' + kind + '-binding')
        name = {'A': 'allowed', 'H': 'hard', 'S': 'soft'}[role]
        name += '-second' if instance == 'secondary' else ''
        operation = 'ui:' + ('overlay-' if child == 'child' else '') + kind + '-' + name + '-'
        return {stage: operation + action for stage, action in (
            *((('desktop', 'desktop'),) if desktop_observation else ()),
            *((('command', 'command-launch'),) if route == 'command' else (
                ('search-ready', 'search-ready'), ('search-focused', 'search-focused'),
                ('search-entered', 'search-entered'), ('app-grid', 'grid'))), ('opened', 'opened'),
            ('submit', 'submit'), ('submitted', 'submitted'))}
    require(type(desktop_observation) is bool and (desktop_observation or route == 'command'),
            'journey:native-desktop-binding')
    require(child in ('parent', 'child', 'other-child') and
            (child != 'parent' or route == 'command'), 'journey:native-child-binding')
    require(role is None or role == 'Alias' and route == 'grid' and child == 'other-child'
            or role == 'S' and child == 'other-child'
            or route == 'command' and
            (role in ('A', 'S') and child == 'child' or role in ('N', 'unmatched-soft', 'SpaceCopy', 'CommaCopy', 'VersionNext', 'VersionNonmatch', 'VersionExisting') and child == 'other-child'),
            'journey:native-role-binding')
    stages = {
        **({'desktop': 'ui:native-desktop'} if desktop_observation else {}),
        **({'command': 'ui:native-command-launch'} if route == 'command' else {
            'search-ready': 'ui:native-search-ready',
            'search-focused': 'ui:native-search-focused',
            'search-entered': 'ui:native-search-entered',
            'app-grid': 'ui:native-grid'}),
        'opened': 'ui:native-opened',
        'submit': 'ui:native-submit',
        'submitted': 'ui:native-submitted',
    }
    operation = {'child': 'overlay-native-', 'parent': 'parent-native-', 'other-child': 'native-'}[child]
    if role == 'Alias':
        return {stage: tag.replace('ui:native-', 'ui:native-alias-')
                if stage in ('search-ready', 'search-focused', 'search-entered', 'app-grid')
                else tag for stage, tag in stages.items()}
    if role is not None:
        operation += {'A': 'allowed-', 'S': 'soft-', 'N': 'nonmatching-',
                      'unmatched-soft': 'unmatched-soft-', 'SpaceCopy': 'space-copy-',
                      'CommaCopy': 'comma-copy-', 'VersionNext': 'version-next-',
                      'VersionNonmatch': 'version-nonmatch-', 'VersionExisting': 'version-existing-'}[role]
    return {stage: tag.replace('ui:native-', 'ui:' + operation)
            for stage, tag in stages.items()}


def flatpak_blocked_app(prefix, role, route, *, command_stage='denied'):
    """Jordan's hidden launcher plus independent command-policy denial."""
    require(role in ('A', 'H', 'S') and route in ('command', 'grid'),
            'journey:flatpak-denial-binding')
    require(command_stage in ('denied', 'command'), 'journey:flatpak-denial-stage')
    name = {'A': 'allowed', 'H': 'hard', 'S': 'soft'}[role]
    stages = {}
    if route == 'grid':
        stages = {stage: tag for stage, tag in native_usable_app(
            'grid', role=role, kind='flatpak').items()
            if stage in ('desktop', 'search-ready', 'search-focused', 'search-entered')}
        stages['desktop'] = 'ui:flatpak-' + name + '-grid-denial-desktop'
        stages['app-grid'] = 'ui:flatpak-' + name + '-grid-hidden'
    stages[command_stage] = 'ui:flatpak-' + name + '-command-blocked'
    return prefixed_stages(prefix, stages)


def native_blocked_app(role, *, route='command', child='other-child'):
    """FLOW08: native denial, without a launcher-visibility assertion."""
    require(child == 'other-child' or child == 'child' and route == 'command'
            and role in ('H', 'S'), 'journey:native-denial-child')
    if child == 'child':
        name = 'hard' if role == 'H' else 'soft'
        return {'command': 'ui:overlay-native-' + name + '-command-blocked'}
    if route == 'desktop':
        require(role in ('A', 'H', 'S'), 'journey:native-desktop-denial-binding')
        if role != 'A':
            name = 'hard' if role == 'H' else 'soft'
            return {'desktop': 'ui:native-' + name + '-desktop',
                    **{action: 'ui:native-desktop-' + name + '-' + action
                       for action in ('launch', 'denied')}}
        return {'desktop': 'ui:native-desktop', 'launch': 'ui:native-desktop-launch',
                'denied': 'ui:native-desktop-denied'}
    if route == 'files':
        require(role in ('A', 'H', 'S'), 'journey:native-files-denial-binding')
        name = {'A': 'allowed', 'H': 'hard', 'S': 'soft'}[role]
        return {'files': 'ui:native-files-' + name + '-launch',
                'denied': 'ui:native-files-' + name + '-denied'}
    if route == 'grid':
        require(role in ('A', 'Alias', 'H', 'S'), 'journey:native-denial-binding')
        if role in ('H', 'S'):
            name = 'hard' if role == 'H' else 'soft'
            return {stage: 'ui:native-' + name + '-' + action for stage, action in (
                ('desktop', 'desktop'), ('search-ready', 'search-ready'),
                ('search-focused', 'search-focused'), ('search-entered', 'search-entered'),
                ('app-grid', 'grid-blocked'), ('denied', 'grid-denied'))}
        stages = native_usable_app('grid', child='other-child',
                                   role='Alias' if role == 'Alias' else None)
        operation = 'ui:native-alias-' if role == 'Alias' else 'ui:native-'
        return {**{stage: (operation + 'grid-blocked' if stage == 'app-grid' else tag)
                for stage, tag in stages.items()
                if stage not in ('opened', 'submit', 'submitted')},
                'denied': operation + 'grid-denied'}
    require(route == 'command', 'journey:native-route')
    require(role in ('A', 'H', 'S', 'Alias', 'C', 'SpaceCopy', 'CommaCopy', 'VersionNext'), 'journey:native-denial-binding')
    if role == 'A':
        return {'command': 'ui:native-command-blocked'}
    name = {'H': 'hard', 'S': 'soft', 'Alias': 'alias', 'C': 'comma',
            'SpaceCopy': 'space-copy', 'CommaCopy': 'comma-copy', 'VersionNext': 'version-next'}[role]
    return {'command': 'ui:native-' + name + '-command-blocked'}


def game_usable_app(*, level=1, mode=None):
    """FLOW08: fixed offline level 1, one real move and independent effect."""
    require(type(level) is int and level == 1, 'journey:game-level')
    require(mode in (None, 'windowed', 'fullscreen'), 'journey:game-mode')
    return {'command': 'ui:game-fullscreen-command' if mode == 'fullscreen' else 'ui:game-command',
            'opened': 'ui:game-opened',
            **({'mode': f'ui:game-{mode}-level'} if mode is not None else {}),
            'move': 'ui:game-move', 'moved': 'ui:game-moved'}


def native_activity_entry(prefix, *, route='command', child='child', desktop_observation=True,
                          binding='activity'):
    """FLOW08 + APP04 capture; caller owns transition and comparison endpoints."""
    import re
    require(type(prefix) is str and re.fullmatch(r'[a-z][a-z0-9-]*', prefix),
            'journey:native-activity-prefix')
    require(binding == 'activity' or binding in ('policy', 'unmatched-soft')
            and child == 'other-child' and route == 'command', 'journey:native-activity-binding')
    stages = native_usable_app(route, child=child, desktop_observation=desktop_observation,
                               role='unmatched-soft' if binding == 'unmatched-soft' else None)
    if binding == 'activity':
        stages = {stage: tag.replace('native-command-launch', 'native-activity-launch')
                  for stage, tag in stages.items()}
        operation = {'child': 'overlay-native-', 'parent': 'parent-native-',
                     'other-child': 'native-'}[child] + 'activity'
    else:
        operation = 'native-' + binding + '-activity'
    return {**prefixed_stages(prefix, stages), f'{prefix}-capture': 'ui:' + operation}


def native_activity_resume(prefix, *, child, binding='activity'):
    """APP04 existing-window input/readback; callers compare their own captures."""
    require(child in ('parent', 'child', 'other-child'), 'journey:native-child-binding')
    require(binding == 'activity' or binding == 'policy-soft' and child == 'child',
            'journey:native-activity-binding')
    operation = {'child': 'overlay-native-', 'parent': 'parent-native-', 'other-child': 'native-'}[child]
    actions = (('activity', 'resubmit', 'submitted') if binding == 'activity'
               else ('policy-soft-activity', 'soft-resubmit', 'soft-submitted'))
    return prefixed_stages(prefix, {stage: 'ui:' + operation + action
        for stage, action in zip(('opened', 'submit', 'submitted'), actions)})


def filter_screens(kind, mask, prefix):
    """PARENT11 finite input stages; callers check the resulting catalogue."""
    import re
    from accessible_ui import FILTER_OPTIONS
    require(kind in FILTER_OPTIONS and type(mask) is int
            and 0 <= mask < (1 << len(FILTER_OPTIONS[kind]))
            and type(prefix) is str and re.fullmatch(r'[a-z][a-z0-9-]*', prefix),
            'journey:filter-binding')
    return {f'{prefix}-{action}': f'ui:filter-{kind}-{mask}-{action}'
            for action in ('open', *FILTER_OPTIONS[kind])}


def custom_child_selection(prefix, child):
    """Shared canonical UID selection and independent result checkpoints."""
    require(child in ('child', 'existing'), 'journey:custom-child')
    operations = (('child-picker-opened', 'child-choice-highlighted', 'parent-selected')
                  if child == 'child' else ('existing-child-picker-opened',
                      'existing-child-choice-highlighted', 'existing-returned'))
    # Stable recorder stage names retain their bindings; they mean one API
    # setter, selected UID readback and policy readback, never popup or focus.
    return {f'{prefix}-{suffix}': 'ui:' + operation
            for suffix, operation in zip(('open', 'focus', 'selected'), operations)}


def custom_save_entry(prefix, child, *, qualification=True):
    """Rapid saving; qualifications additionally exercise refusals and reload."""
    require(child in ('child', 'existing'), 'journey:custom-child')
    require(type(qualification) is bool, 'journey:custom-qualification')
    other = 'existing' if child == 'child' else 'child'
    return {
        **allowance_selection(prefix + '-choice', ('custom',)),
        **({
            f'{prefix}-open': 'ui:custom-6-open',
            f'{prefix}-focus': 'ui:text-daily-6-focus',
            f'{prefix}-wrong-child': 'ui:named-custom-wrong-child-refused',
            f'{prefix}-wrong-surface': 'ui:parent-trace-wrong-surface-refused',
        } if qualification else {}),
        f'{prefix}-rapid': 'ui:parent-custom-save-trace',
        **({
            f'{prefix}-saved': 'ui:custom-6-saved',
            **custom_child_selection(prefix + '-away', other),
            **custom_child_selection(prefix + '-back', child),
            f'{prefix}-reopened': 'ui:custom-6-reopen',
        } if qualification else {}),
    }


def ordinary_custom_save(prefix, child, value, *, qualification=True):
    """Select a child and commit the qualified ordinary custom value."""
    require(value == 7, 'journey:ordinary-custom-value')
    require(type(qualification) is bool, 'journey:custom-qualification')
    return {
        **custom_child_selection(prefix, child),
        f'{prefix}-setup': 'ui:named-custom-setup',
        **allowance_selection(prefix + '-choice', ('custom',)),
        **({
            f'{prefix}-editor': f'ui:custom-{value}-open',
            f'{prefix}-wrong-child': 'ui:named-custom-wrong-child-refused',
        } if qualification else {}),
        **{f'{prefix}-text-{suffix}': f'ui:text-daily-{value}-{suffix}'
           for suffix in ('focus', 'selected', 'read')},
        f'{prefix}-saved': f'ui:custom-{value}-saved',
    }


def observed_text(entry, binding):
    """UI22 declaration: UI25, one explicitly bound UI16 input, UI26."""
    import re
    require(type(entry) is str and re.fullmatch(r'[a-z][a-z0-9-]*', entry)
            and binding in ('body-first', 'body-clear'), 'journey:trace-binding')
    return {
        f'trace-{entry}-start': 'ui:feedback-trace-start',
        **{f'{entry}-{suffix}': f'ui:text-{binding}-{suffix}'
           for suffix in ('focus', 'selected', 'read')},
        f'trace-{entry}-finish': 'ui:feedback-trace-finish',
    }


def greeter_desktop_choice(name, session, provider='sddm'):
    """Choose a desktop on a Plasma greeter; `onpc_sddm::_choose_desktop` sends the keys.

    Plasma Login Manager's open list is read before the keys that choose in it."""
    from accessible_ui import GREETER_SESSIONS
    require(session in GREETER_SESSIONS[provider], 'journey:greeter-desktop')
    return {f'{name}-session-focus': f'ui:{provider}-session-focus',
            **({f'{name}-session-menu': f'ui:plasmalogin-session-menu-{session}'}
               if provider == 'plasmalogin' else {}),
            f'{name}-session': f'ui:{provider}-session-{session}'}


def sddm_sign_in(role, name=None, *, session=None, result='desktop', provider='sddm'):
    """Manual-username entry with both recipient proofs on a Plasma greeter.

    `name` prefixes a repeated entry; `session` chooses that desktop, at SDDM
    first and at Plasma Login Manager once the name is typed, because its
    typed-name form can restore an account's previous desktop.
    `cancel` returns from the typed account name to the
    account list; `wrong` submits a wrong password and `refused` the right one
    to a desktop the product refuses, or without `session` with time left but
    no safe way in; `time-denied` submits the right password
    at zero time, whose reason Plasma Login Manager must keep on screen. Each
    then reads the usable account list. Its refused desktop first reads the
    password form's brief failure text, as a wrong password does.
    The caller declares the `{name}-desktop` result of an admitted entry.
    `onpc_sddm::sign_in` performs the same entry.
    """
    name = role if name is None else name
    require(provider in ('sddm', 'plasmalogin'), 'journey:plasma-provider')
    require(role in ('parent', 'child', 'other-child') and type(name) is str
            and re.fullmatch(r'[a-z][a-z0-9-]*', name)
            and result in ('desktop', 'cancel', 'wrong', 'refused', 'time-denied'), 'journey:sddm-entry')
    routes = 'standard' if role == 'other-child' else role
    desktop = f'system:desktop-{routes}-{session}-{provider}'
    refused_desktop = result == 'refused' and session is not None
    stages = {f'{name}-prepare': f'{desktop}-prepare'} if refused_desktop else {}
    stages[f'{name}-greeter'] = f'ui:{provider}-greeter-ready'
    choice = {} if session is None else greeter_desktop_choice(name, session, provider)
    manual = f'plasmalogin-{role}' if provider == 'plasmalogin' else provider
    username = {f'{name}-username': f'ui:{manual}-manual-username'}
    stages.update({**choice, **username} if provider == 'sddm' else {**username, **choice})
    stages[f'{name}-username-set'] = f'ui:{provider}-{role}-username-set'
    if result == 'cancel':
        return {**stages, f'{name}-cancel': f'ui:{provider}-{role}-cancel'}
    stages.update({f'{name}-recipient': f'ui:{provider}-{role}-recipient',
                   f'{name}-recipient-rechecked': f'ui:{provider}-{role}-recipient-rechecked'})
    if refused_desktop:
        refused = {f'{name}-desktop-refused': f'{desktop}-refused'}
        return ({**stages, **refused, f'{name}-refused': f'ui:sddm-{role}-refused'} if provider == 'sddm' else
                {**stages, f'{name}-refused': f'ui:{provider}-{role}-wrong', **refused})
    if result != 'desktop':
        # Without a stated reason the greeter shows its wrong-password text.
        stages[f'{name}-refused'] = f'ui:{provider}-{role}-' + ('wrong' if result == 'refused' else result)
    return stages


def sddm_station_entry(*, provider='sddm'):
    """Press the station's Plasma greeter tile once and read its passwordless form.

    `onpc_sddm::enter_station` performs the same entry. After the station
    exits, the caller reads the provider's `station-returned` operation.
    """
    require(provider in ('sddm', 'plasmalogin'), 'journey:plasma-provider')
    return {'station-greeter': f'ui:{provider}-greeter-ready', 'station-open': f'ui:{provider}-station-open',
            'station-branch': 'ui:station-default-entry'}


def station_tile_choice(name, session=None, provider='sddm'):
    """Press Jordan's tile and move back to the station's, with `session` chosen for the station.

    Plasma Login Manager can restore an account's previous desktop on every
    move between tiles, so the choice follows the last one there.
    `onpc_sddm::_station_tile` performs the same input.
    """
    choice = {} if session is None else greeter_desktop_choice(name, session, provider)
    moves = {f'{name}-neighbor': f'ui:{provider}-station-neighbor', f'{name}-current': f'ui:{provider}-station-current'}
    return {f'{name}-greeter': f'ui:{provider}-greeter-ready',
            **({**choice, **moves} if provider == 'sddm' else {**moves, **choice})}


def station_desktop_choice(name, session, provider='sddm'):
    """Choose the desktop the station tile would open; `onpc_sddm::_choose_station_desktop`.

    SDDM has one choice; Plasma Login Manager's belongs to the station's tile."""
    return ({f'{name}-greeter': 'ui:sddm-greeter-ready', **greeter_desktop_choice(name, session)}
            if provider == 'sddm' else station_tile_choice(name, session, provider))


def sddm_station_x11_refusal(provider='sddm'):
    """Choose Xfce and require the station tile to be refused on the same greeter."""
    return {**station_desktop_choice('x11', 'xfce', provider),
            'x11-refused': f'ui:{provider}-station-x11-refused',
            'x11-returned': f'ui:{provider}-station-returned'}


def plasma_locker_unlock(name, result):
    """Answer the child's retained Plasma lock screen once it is in front.

    A parent's sign-out can bring the lock screen forward. After station
    exit, the parent signs in through SDDM and signs out first. Once the lock screen
    holds its hidden box, a repeated key wakes it. Before an `unlocked` answer
    the same password box stays open for over five minutes and another key shows
    it again; `unlocked-at-once` skips that wait. Two fresh recipient proofs
    precede one password and one Unlock.
    `time-denied` reads the exhaustion explanation on a desktop that stays
    locked; the unlocked results end at the same session, unlocked.
    `onpc_sddm::locker_unlock` performs the same entry; its challenge is
    `{name}-login`, declared through `sddm_challenges` with the child role.
    """
    require(result in ('time-denied', 'unlocked', 'unlocked-at-once') and re.fullmatch(r'[a-z][a-z0-9-]*', name),
            'journey:plasma-locker-entry')
    return {
        f'{name}-ready': 'ui:plasma-locker-child-ready',
        f'{name}-woken': 'ui:plasma-locker-child-woken',
        **({f'{name}-held': 'ui:plasma-locker-child-held'} if result == 'unlocked' else {}),
        f'{name}-recipient': 'ui:plasma-locker-child-recipient',
        f'{name}-recipient-rechecked': 'ui:plasma-locker-child-recipient-rechecked',
        **({f'{name}-denied': 'ui:plasma-locker-child-time-denied'} if result == 'time-denied' else
           {f'{name}-unlock': 'ui:plasma-locker-child-unlock',
            f'{name}-desktop': 'system:child-plasma-retained-desktop'}),
    }


def sddm_challenges(entries):
    """Challenge bindings for `sddm_sign_in` and `plasma_locker_unlock` entries as (role, name) pairs."""
    return {f'{name}-login': (role, f'{name}-recipient', f'{name}-recipient-rechecked')
            for role, name in entries}


def sddm_entries(screens):
    """(role, name) of every password entry of `sddm_sign_in` and `plasma_locker_unlock` in `screens`."""
    return tuple((match[1], stage.removesuffix('-recipient')) for stage, tag in screens.items()
                 if (match := re.fullmatch(r'ui:(?:sddm|plasmalogin|plasma-locker)-(parent|child|other-child)-recipient', tag)))


def plasma_invocations(stage_tags):
    """Declare the worker's Plasma greeter, lock screen and keyboard draft invocations."""
    return tuple(stage for stage, tag in stage_tags.items()
                 if tag.startswith(('ui:sddm-', 'ui:plasmalogin-', 'ui:plasma-locker-', 'ui:native-draft-'))
                 and not tag.endswith('-station-returned') and tag != PARENT_COMMANDS['plasmalogin'])


def sddm_desktop(role, name, entry, *, provider='sddm'):
    """From the greeter `role` signs in to a `fresh` Plasma desktop or the `retained` one.

    The guard first reads that no session, or exactly one locked one, waits.
    `onpc_plasma_lifecycle::enter` performs the same entry.
    """
    require(entry in ('fresh', 'retained'), 'journey:sddm-desktop')
    routes = 'standard' if role == 'other-child' else role
    return {f'{name}-entry-guard': f'system:{routes}-entry-{entry}',
            **sddm_sign_in(role, name, provider=provider),
            f'{name}-desktop': f'system:{routes}-plasma-' + ('desktop' if entry == 'fresh' else 'retained-desktop')}


def plasma_leave(role, name, *, logout=False):
    """Lock the unlocked Plasma desktop and show the greeter while keeping the session.

    With `logout` the account signs out to the greeter instead, while other
    desktops stay locked. `onpc_plasma_lifecycle::leave` observes the same stages.
    """
    routes = 'standard' if role == 'other-child' else role
    if logout:
        return {f'{name}-logout': f'system:{routes}-plasma-logout-retained'}
    return {f'{name}-lock': f'system:{routes}-plasma-lock',
            f'{name}-return': f'system:{routes}-plasma-return-greeter'}


def fresh_desktop(account, expected='success', *, product_free=False):
    """Direct fixture entry, with fresh recipient proofs before secret input.

    Deliberate wrong-account visits belong to the separate harness qualification.
    """
    require(account in ('parent', 'second-parent', 'other-child', 'child'), 'journey:desktop-binding')
    require(expected in ('success', 'time-denied') and
            (expected == 'success' or account in ('child', 'other-child')), 'journey:desktop-result')
    require(type(product_free) is bool and (not product_free or expected == 'success'),
            'journey:desktop-product-binding')
    if account == 'second-parent':
        require(not product_free, 'journey:desktop-product-binding')
        return {'installed-greeter': 'ui:gdm-second-parent-list',
                'parent-focused': 'ui:gdm-second-parent-focused',
                'recipient-qualified': 'ui:gdm-second-parent-recipient',
                'recipient-rechecked': 'ui:gdm-second-parent-recipient-rechecked',
                'desktop': 'ui:second-parent-desktop'}
    if account == 'child':
        return {
            'installed-greeter': 'ui:gdm-product-free-child-list' if product_free else 'ui:gdm-child-list',
            'child-focused': 'ui:gdm-product-free-child-focused' if product_free else 'ui:gdm-child-focused',
            'child-recipient-qualified': 'ui:gdm-child-recipient',
            'child-recipient-rechecked': 'ui:gdm-child-recipient-rechecked',
            ('desktop' if expected == 'success' else 'denied'):
                ('ui:fresh-child-desktop' if expected == 'success' else 'system:gdm-child-time-denied'),
        }
    if account == 'other-child':
        return {
            'installed-greeter': ('ui:gdm-product-free-standard-list' if product_free
                                  else 'ui:gdm-standard-list'),
            'standard-focused': ('ui:gdm-product-free-standard-focused' if product_free
                                 else 'ui:gdm-standard-focused'),
            'standard-recipient-qualified': 'ui:gdm-standard-recipient',
            'standard-recipient-rechecked': 'ui:gdm-standard-recipient-rechecked',
            ('desktop' if expected == 'success' else 'denied'):
                ('ui:standard-desktop' if expected == 'success' else 'system:gdm-child-time-denied'),
        }
    return {
        'installed-greeter': 'ui:gdm-product-free-list' if product_free else 'ui:gdm-list',
        'parent-focused': 'ui:gdm-product-free-focused' if product_free else 'ui:gdm-focused',
        'recipient-qualified': 'ui:gdm-parent-recipient',
        'recipient-rechecked': 'ui:gdm-parent-recipient-rechecked',
        'desktop': 'ui:fresh-parent-desktop' if product_free else 'ui:desktop',
    }


def desktop_return(prefix, *, account, action='switch-user'):
    """DESK03/04: read the bound desktop, leave, then observe the greeter.

    Matches onpc_desktop_session::switch_user or ::log_out in the caller's scope.
    The caller retains its next account/station entry and retained-work checks.
    """
    require(action in ('switch-user', 'logout'), 'journey:desktop-return-action')
    role = 'standard' if account == 'other-child' else account
    return prefixed_stages(prefix, {
        'desktop': fresh_desktop(account)['desktop'],
        action: f'system:{role}-{action}',
        'gdm-switched' if action == 'switch-user' else 'gdm-logged-out': 'ui:gdm-returned',
    })


def desktop_entry(account, *, source, entry, expected='success', source_account=None):
    """FLOW15 explicit fresh/retained/same/lock entry and independent result."""
    require(account in ('parent', 'second-parent', 'child', 'other-child'), 'journey:entry-account')
    require(expected in ('success', 'time-denied') and
            (expected == 'success' or account in ('child', 'other-child')), 'journey:entry-result')
    require((entry == 'fresh' and source == 'gdm')
            or (entry == 'retained' and source in ('gdm', 'desktop'))
            or (entry in ('fresh', 'retained') and source == 'pending-overlay'
                and account == 'child' and expected == 'success')
            or (entry == 'same' and source == 'desktop' and expected == 'success')
            or (entry == 'lock' and source == 'locked' and account == 'child'),
            'journey:entry-binding')
    role = 'standard' if account == 'other-child' else account
    screens = {}
    if entry == 'retained' and source == 'desktop':
        require(source_account in ('parent', 'second-parent', 'child', 'other-child') and source_account != account,
                'journey:entry-source-account')
        source_role = 'standard' if source_account == 'other-child' else source_account
        screens = {'source-desktop': fresh_desktop(source_account)['desktop'],
                   'source-switch': 'system:' + source_role + '-switch-user',
                   'source-greeter': 'ui:gdm-returned'}
    elif source == 'pending-overlay':
        require(source_account is None, 'journey:entry-source-account')
        fresh = entry == 'fresh'
        screens = {'pending-approval': ('ui:overlay-shell-sign-out-ready' if fresh
                                        else 'ui:overlay-shell-switch-user-ready'),
                   'source-switch': 'system:child-logout' if fresh else 'system:child-switch-user',
                   'source-greeter': 'ui:gdm-returned'}
    else:
        require(source_account is None, 'journey:entry-source-account')
    screens['entry-guard'] = 'system:' + role + '-entry-' + entry
    if entry in ('fresh', 'retained'):
        screens.update(fresh_desktop(account, expected))
        if source == 'pending-overlay' and entry == 'retained':
            # The retained fullscreen request hides Shell's Activities control.
            # Authenticate normally, then prove the active unlocked session;
            # the caller independently reads the usable preserved request.
            screens['desktop'] = 'system:child-desktop-identity'
    elif entry == 'same':
        screens['desktop'] = fresh_desktop(account)['desktop']
    else:
        if expected == 'success':
            screens.update(lock_challenge(account='child'))
            screens.update(lock_recipient(account='child'))
            screens['unlock-desktop'] = 'ui:fresh-child-desktop'
        else:
            screens.update({'curtain': 'ui:child-lock-curtain',
                            'reveal-ready': 'ui:child-lock-reveal-ready',
                            'time-denied': 'ui:child-lock-time-denied'})
    return screens


def retained_app_visit(prefix, *, account, source, source_account=None):
    """FLOW09: retained entry, immutable comparison, then original-window use.

    The caller binds the opened activity to its earlier capture in activity_checks
    and the first stage in activity_entries, before any entry input is released.
    """
    return {**prefixed_stages(prefix, desktop_entry(account, source=source, entry='retained',
                         source_account=source_account)),
            **native_activity_resume(prefix + '-activity', child=account)}


def retained_app_activities(users):
    """FLOW14: finite distinct users, explicit entry, capture, Switch User to GDM."""
    require(type(users) is tuple and bool(users) and all(type(user) is tuple and len(user) == 3
            for user in users), 'journey:activity-users')
    require(len({user[1] for user in users}) == len(users)
            and len({user[0] for user in users}) == len(users), 'journey:activity-distinct-users')
    screens = {}
    for prefix, account, entry in users:
        require(entry in ('fresh', 'retained'), 'journey:activity-entry')
        screens.update(prefixed_stages(prefix, desktop_entry(account, source='gdm', entry=entry)))
        screens.update(native_activity_entry(prefix + '-activity', child=account))
        role = 'standard' if account == 'other-child' else account
        screens.update(prefixed_stages(prefix, {'desktop-identity': 'system:' + role + '-entry-same',
            'switch-ready': fresh_desktop(account)['desktop'],
            'switch': 'system:' + role + '-switch-user', 'greeter': 'ui:gdm-returned'}))
    return screens


def retained_parent_entry(*, source='desktop', desktop_observation=True):
    """FLOW01 retained window read without launch or child reselection."""
    require(source in ('desktop', 'child-desktop', 'same-user'), 'retained-parent:source')
    require(type(desktop_observation) is bool and (desktop_observation or source == 'same-user'),
            'retained-parent:desktop-binding')
    return {
        **({'source-desktop': 'ui:fresh-child-desktop' if source == 'child-desktop' else 'ui:standard-desktop',
            'source-switch': 'system:child-switch-user' if source == 'child-desktop' else 'system:standard-switch-user',
            'source-greeter': 'ui:gdm-returned',
            **fresh_desktop('parent')} if source != 'same-user' else
           {'desktop': 'ui:desktop'} if desktop_observation else {}),
        'parent-retained': 'ui:retained-parent-read',
    }


def rejected_gdm_return():
    """DESK11: reobserve the rejected child prompt before Escape and list readback."""
    return {'denied-return-ready': 'ui:gdm-child-denied-return-ready',
            'denied-return-state': 'ui:gdm-child-denied-return-state',
            'denied-returned': 'ui:gdm-child-denied-returned'}


def station_entry(prefix=''):
    """Minimal passwordless station entry, without unrelated account visits."""
    require(prefix in ('', 'cancel-', 'escape-', 'initial-', 'renewed-'), 'journey:station-binding')
    return {
        prefix + 'station-list': 'ui:gdm-station-list',
        prefix + 'station-focused': 'ui:gdm-station-focused',
        prefix + 'station-branch': 'ui:' + ('station-initial-entry' if prefix in ('initial-', 'renewed-')
                                          else 'station-default-entry'),
    }


def parent_reopen():
    """LIFE01: normal closure, same-desktop launch and untouched selection read.

    Child reselection and persistence assertions belong to the caller.
    Matches onpc_lifecycle::reopen without adding selection repair.
    """
    return {
        'prior-window': 'ui:parent-window',
        'close-ready': 'ui:parent-restart-ready',
        'closed': 'ui:parent-search-closed',
        'same-desktop': 'ui:desktop',
        'same-parent-command': 'ui:parent-command-launch',
        'same-parent-window': 'ui:parent-window',
        'initial-selection': 'ui:parent-initial-selection',
    }


def parent_selection(*, child='child', screen_limits=False):
    """PARENT02, optionally reaching Screen Limits before reading settings.

    Selection alone preserves the current page. Callers own expected settings,
    later page navigation and any persistence comparisons.
    """
    require(child in ('child', 'existing') and type(screen_limits) is bool,
            'journey:parent-child')
    existing = child == 'existing'
    return {
        'child-picker-opened': 'ui:existing-child-picker-opened' if existing else 'ui:child-picker-opened',
        'child-choice-highlighted': ('ui:existing-child-choice-highlighted' if existing
                                     else 'ui:child-choice-highlighted'),
        'parent-selected': ('ui:discovery-ready' if existing else 'ui:parent-screen-page')
                           if screen_limits else
                           ('ui:existing-returned' if existing else 'ui:parent-selected'),
    }


def parent_management(*, child='child', parent=None, window='new'):
    """PARENT01/02: direct command, owned window and explicit child selection."""
    require(parent is None or parent in ('parent', 'second-parent'), 'journey:management-parent')
    require(window in ('new', 'retained') and (parent is not None or window == 'new'),
            'journey:management-window')
    if parent is not None:
        return {
            'desktop': fresh_desktop(parent)['desktop'],
            **({'parent-command': 'ui:parent-command-launch', 'parent-window': 'ui:parent-window'}
               if window == 'new' else prefixed_stages('refresh-peer', parent_selection(
                   child='child' if child == 'existing' else 'existing', screen_limits=True))),
            **parent_selection(child=child, screen_limits=True),
            'parent-retained': 'ui:retained-parent-read',
        }
    return {
        'parent-command': 'ui:parent-command-launch',
        'parent-window': 'ui:parent-window',
        **parent_selection(child=child, screen_limits=child == 'existing'),
    }


def limit_visit(prefix, edits, *, selected, child='existing'):
    """Parent GDM entry, the child's selection in a new Parent window, edits, sign-out.

    Matches onpc_sign_in_routes::parent_visit. The caller owns the edit stages
    and the selection observation; the visit's challenge ID is its prefix.
    """
    return {**prefixed_stages(prefix, fresh_desktop('parent')),
            **prefixed_stages(prefix, {**parent_management(child=child),
                                       'parent-selected': selected}),
            **edits, prefix + '-logout': 'system:parent-logout'}


def app_policy_entry(*, child, allowance, initial_rows=True):
    """Fresh Parent entry, caller-selected allowance and complete app rows.

    Callers own the initial/saved settings, balances and catalogue assertions.
    The allowance is an existing public operation, not a new time-profile route.
    None leaves the child's settings untouched for read-only or limits-off entry.
    Histories that read a specific saved rule can omit the initial full catalogue.
    """
    require(child in ('child', 'existing') and allowance in (None, 'time-explanation-setup-thirty-read')
            and type(initial_rows) is bool,
            'journey:app-policy-entry-binding')
    return {
        **fresh_desktop('parent'), **parent_management(child=child),
        'parent-selected': 'ui:existing-returned' if child == 'existing' else 'ui:parent-screen-page',
        **({'allowance-configured': 'ui:' + allowance,
            'saved-settings': 'ui:existing-returned' if child == 'existing' else 'ui:parent-selected'}
           if allowance is not None else {}),
        'apps-page': 'ui:existing-apps' if child == 'existing' else 'ui:parent-apps-page',
        **({'initial-rows': 'ui:existing-parent-app-rows' if child == 'existing' else 'ui:parent-app-rows'}
           if initial_rows else {}),
    }


def overlay_entry(prefix, route, *, form_operation='overlay-request-form'):
    """REQUEST02/13 input followed by REQUEST03's independent fixed-child read."""
    import re
    require(type(prefix) is str and re.fullmatch(r'[a-z][a-z0-9-]*', prefix)
            and route in ('command', 'panel', 'panel-reopen'), 'journey:overlay-binding')
    from accessible_ui import OVERLAY_GRANT_FORMS
    require(form_operation in ('overlay-request-form', *OVERLAY_GRANT_FORMS, 'overlay-valid-excluded-read',
                               'request-overlay-jordan-ready', 'request-overlay-riley-ready',
                               'overlay-valid-fraction-soft-read', 'overlay-fraction-estimate-refresh',
                               'overlay-language-initial',
                               'overlay-language-form-en', 'overlay-language-form-de',
                               'overlay-language-form-he', 'language-history-overlay-he-casey',
                               'language-history-overlay-he-jamie',
                               'overlay-long-approver-select'),
            'journey:overlay-form-binding')
    return {
        **({prefix + '-reveal': 'ui:overlay-panel-reveal-ready'} if route == 'panel-reopen' else {}),
        **({prefix + '-panel': 'ui:overlay-panel-ready'} if route != 'command' else {}),
        prefix + '-launch': 'ui:child-command-launch' if route == 'command' else 'ui:overlay-panel-launch',
        **({prefix + '-overview': 'ui:overlay-panel-overview'} if route == 'panel-reopen' else {}),
        prefix + '-form': 'ui:' + form_operation,
    }


def product_free_desktop():
    """Fresh administrator login and command context before installing the app."""
    stages = fresh_desktop('parent', product_free=True)
    stages.update({
        'command-context': 'system:parent-command-context',
    })
    return stages


def package_installation():
    """LIFE04 declaration: fresh admin entry, one input and separate readback.

    The caller owns phase/assertion boundaries, package selection and any
    qualification-only wrong-entry checks. No reboot is implicit.
    """
    return {
        **product_free_desktop(),
        'package-submitted': 'system:parent-command-context',
        'package-result': 'system:parent-command-context',
    }


def restart_reentry(surface):
    """LIFE07 Close, ordinary exit and reopening on the installation boot."""
    require(surface in ('parent', 'overlay', 'kiosk'), 'journey:restart-surface')
    if surface == 'kiosk':
        return {
            'kiosk-close': 'ui:restart-kiosk-close',
            'kiosk-closed': 'ui:restart-kiosk-closed',
            'kiosk-exit': 'ui:restart-kiosk-exit',
            'kiosk-returned': 'ui:gdm-station-returned',
            **station_entry('renewed-'),
            'kiosk-reentry': 'ui:restart-kiosk-read',
        }
    return {
        surface + '-close': 'ui:restart-' + surface + '-close',
        surface + '-closed': 'ui:restart-' + surface + '-closed',
        **({'overlay-exit': 'ui:restart-overlay-exit',
            'overlay-desktop': 'ui:overlay-desktop'} if surface == 'overlay' else {}),
        surface + '-relaunch': 'ui:' + ('parent' if surface == 'parent' else 'child') + '-command-launch',
        surface + '-reentry': 'ui:restart-' + surface + '-read',
    }


def restart_kiosk_usability(prefix=None):
    """Select the declared approver, then independently require usable requests."""
    screens = {
        'usable-kiosk-approver': 'ui:kiosk-language-jordan-jamie',
        'usable-kiosk': 'ui:restart-kiosk-usable',
    }
    return prefixed_stages(prefix, screens) if prefix is not None else screens


def restart_request_usability(prefix, station_prefix):
    """Fresh Child App and station reads after the caller's Parent logout."""
    return {
        **prefixed_stages(prefix + '-child', fresh_desktop('child')),
        prefix + '-overlay-launch': 'ui:child-command-launch',
        prefix + '-usable-overlay': 'ui:restart-overlay-usable',
        prefix + '-child-logout': 'system:child-logout',
        **station_entry(station_prefix), **restart_kiosk_usability(prefix),
        prefix + '-kiosk-exit': 'ui:kiosk-request-cancel',
        prefix + '-kiosk-returned': 'ui:gdm-station-returned',
    }


def reboot_desktop():
    """Fresh administrator observations for the declared post-reboot challenge."""
    return {'reboot-' + stage: tag for stage, tag in fresh_desktop('parent').items()}


def parent_search():
    """SEARCH06: whole query, ending at the focused result before launch."""
    return {
        'search-ready': 'ui:parent-search-ready',
        'search-focused': 'ui:parent-search-focused',
        'search-entered': 'ui:parent-search-entered',
        'app-grid': 'ui:app-grid',
    }
