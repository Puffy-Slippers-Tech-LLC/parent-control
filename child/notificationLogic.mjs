/* Reminder decisions shared by the child desktops. */
export const REMINDER_POPUP_SECONDS = 5;

export function notificationPreferences(raw) {
    if (!raw || typeof raw.show_in_fullscreen !== 'boolean' ||
        !Array.isArray(raw.reminders) || raw.reminders.length > 64)
        throw new Error('Invalid notification preferences');
    const ids = new Set();
    for (const reminder of raw.reminders) {
        if (!reminder || typeof reminder.id !== 'string' || reminder.id.length > 64 ||
            !/^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/.test(reminder.id) || ids.has(reminder.id) ||
            !['minute', 'second'].includes(reminder.unit) ||
            !Number.isSafeInteger(reminder.value) || reminder.value <= 0 ||
            reminderSeconds(reminder) > 0xFFFFFFFF || typeof reminder.text !== 'string' ||
            Array.from(reminder.text).length > 4096 || reminder.text.includes('\0'))
            throw new Error('Invalid notification preferences');
        ids.add(reminder.id);
    }
    return raw;
}

export function reminderSeconds(reminder) {
    return reminder.value * (reminder.unit === 'minute' ? 60 : 1);
}

export function currentReminder(preferences, reminder) {
    const saved = preferences.reminders.find(candidate => candidate.id === reminder.id);
    return saved && saved.value === reminder.value && saved.unit === reminder.unit &&
        saved.text === reminder.text ? saved : null;
}

export function observeReminder(current, visible) {
    if (!current) return null;
    return {delivery_id: current.id, visible, fullscreen: current.isFullscreen(), seconds: current.seconds,
        soft_app: current.softApp,
        body: visible ? current.notification.body : null,
        urgency: visible ? current.urgency : null,
        countdown: visible ? current.countdown() : null};
}

// softApp says that the time until lock is soft-app time; default text names it.
export function reminderText(reminder, translations, softApp = false, remaining = null) {
    if (reminder.text.trim()) return reminder.text;
    const seconds = remaining ?? reminderSeconds(reminder);
    const minutes = reminder.unit === 'minute' && seconds >= 60;
    const count = remaining === null ? reminder.value : minutes ? Math.ceil(seconds / 60) : seconds;
    const time = translations.text(minutes ? 'MINUTE_COUNT' : 'SECOND_COUNT', {count});
    const key = !softApp ? 'TIME_REMAINING_NOTIFICATION'
        : seconds < 60 ? 'TIME_REMAINING_SAVE_GAMES_NOTIFICATION' : 'TIME_REMAINING_GAMES_NOTIFICATION';
    return translations.text(key, {time});
}

export class ReminderSchedule {
    constructor() {
        this.previous = null;
        this.delivered = new Set();
        this.softApp = false;
    }

    retainThresholds(previous, reminders) {
        // Changing a threshold rearms its ID. Text and language edits do not.
        const thresholds = new Map(previous.map(reminder => [reminder.id, reminderSeconds(reminder)]));
        const unchanged = new Set(reminders.filter(reminder =>
            thresholds.get(reminder.id) === reminderSeconds(reminder)).map(reminder => reminder.id));
        this.delivered = new Set([...this.delivered].filter(id => unchanged.has(id)));
    }

    sample(reminders, remaining, active, softApp) {
        const timeKindChanged = this.softApp !== softApp;
        this.softApp = softApp;
        if (!active || remaining <= 0) {
            this.previous = null;
            return {clear: true, reminder: null};
        }
        if (!reminders) return {clear: false, reminder: null};
        let clear = false;
        if (timeKindChanged && this.previous !== null) {
            // Entering game time crosses passed thresholds. Returning to total
            // time starts from the current balance.
            this.delivered.clear();
            this.previous = softApp ? Infinity : null;
            clear = true;
        } else if (this.previous !== null && remaining > this.previous + 2) {
            clear = true;
        }
        return {clear, reminder: this.update(reminders, remaining, active)};
    }

    update(reminders, remaining, active) {
        const previous = this.previous;
        this.previous = remaining;
        if (!active || !Number.isFinite(remaining) || remaining <= 0) return null;
        // Do not replay passed reminders at login or when preferences load.
        // If a delayed estimate crosses several, deliver only the nearest one.
        const crossed = reminders.filter(reminder => {
            const seconds = reminderSeconds(reminder);
            // Integer estimates may wobble by a second at query boundaries.
            // Additional usable time above that tolerance rearms the reminder.
            if (remaining > seconds + 2) this.delivered.delete(reminder.id);
            return !this.delivered.has(reminder.id) && remaining <= seconds && (previous === null
                ? remaining === seconds : previous > seconds);
        }).sort((a, b) => reminderSeconds(a) - reminderSeconds(b));
        for (const reminder of crossed) this.delivered.add(reminder.id);
        return crossed[0] ?? null;
    }

    nextDelay(reminders, remaining, fallback, current = null) {
        // Second-based defaults keep counting even above one minute.
        if (current && !current.text.trim() && (current.unit === 'second' || remaining <= 60))
            fallback = Math.min(fallback, 1);
        return reminders.reduce((delay, reminder) => {
            const until = remaining - reminderSeconds(reminder);
            return until > 0 ? Math.min(delay, until) : delay;
        }, fallback);
    }
}
