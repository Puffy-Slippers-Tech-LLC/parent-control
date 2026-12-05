"""Shared localized PolicyKit request content for the broker and previews."""

import gettext

from . import messages as m


def format_requested_duration(duration_seconds: int, translations=None) -> str:
    """Render validated request seconds using the child's private context."""
    if translations is None:
        translations = gettext.NullTranslations()
    if duration_seconds == 0:
        return m.REST_OF_DAY.render(translations)
    hours, remainder = divmod(duration_seconds, 60 * 60)
    minutes, seconds = divmod(remainder, 60)
    parts = []
    for value, message in ((hours, m.hour_count), (minutes, m.minute_count),
                           (seconds, m.second_count)):
        if value:
            parts.append(message(value).render(translations))
    return m.DURATION_LIST_SEPARATOR.render(translations).join(parts)


def format_approval_message(duration_seconds, allow_soft_blocked_apps, translations, *, deferred=False,
                            replaced_saved_seconds=0, replaced_deadline=None, soft_app_seconds_left=0):
    """Render the parent's prompt with the soft-app time the approval results in.

    ``soft_app_seconds_left`` is the soft-app time left when the prompt opens,
    never past the new grant's end; the prompt counts it to the nearest minute.
    Approved minutes add to it, and the prompt gives one number when none is left. Rest of the day allows soft apps
    until midnight, like the grant itself. Without soft apps the time left
    stays, and the prompt says how long.
    """
    # Polkit expands details once, after translation. Account labels stay in
    # their own detail so literal $(...) in user data is never reinterpreted.
    operands = {
        'target': '$(target-account)',
        'duration': format_requested_duration(duration_seconds, translations),
    }
    left = (soft_app_seconds_left + 30) // 60 * 60
    total = duration_seconds + left
    details = []
    if not allow_soft_blocked_apps and left:
        template = m.POLKIT_GRANT_NO_ADDED_SOFT_APP_TIME
        details.append((m.POLKIT_SOFT_APP_TIME_STAYS % {
            'duration': format_requested_duration(left, translations),
        }).render(translations))
    elif not allow_soft_blocked_apps:
        template = m.POLKIT_GRANT
    elif not duration_seconds:
        template = m.POLKIT_GRANT_SOFT_APPS
    elif total == duration_seconds:
        template = m.POLKIT_GRANT_SOFT_APPS_FOR
    else:
        template = m.POLKIT_GRANT_SOFT_APPS_MORE
        operands['total'] = format_requested_duration(total, translations)
    request = (template % operands).render(translations)
    details.append((m.POLKIT_APPROVE_LATER if deferred else m.POLKIT_APPROVE_NOW).render(translations))
    if replaced_saved_seconds:
        replacement = m.POLKIT_REPLACES_SAVED % {
            'duration': format_requested_duration(replaced_saved_seconds, translations),
        }
        details.append(replacement.render(translations))
    if replaced_deadline is not None:
        replacement = m.POLKIT_REPLACES_DEADLINE % {'time': replaced_deadline}
        details.append(replacement.render(translations))
    return "\n\n".join((request, *details))
