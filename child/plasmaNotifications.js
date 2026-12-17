import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {REMINDER_POPUP_SECONDS, ReminderSchedule, currentReminder, observeReminder,
    reminderSeconds, reminderText} from './notificationLogic.mjs';
import {readNotificationPreferences} from './notificationSettings.js';
import {ReminderPreview} from './reminderPreview.js';
import {logInfo} from './logger.js';

// The widget confirms a popup on its next refresh. Silence means it could not draw it.
const PRESENTATION_SECONDS = 5;

/** Own the child's reminders. The panel widget draws them as a Plasma popup. */
export class PlasmaNotifications {
    constructor(title, translations, onError, changed, openPreferences) {
        this.title = title;
        this.translations = translations;
        this.onError = onError;
        this.changed = changed;
        this.openPreferences = openPreferences;
        this.schedule = new ReminderSchedule();
        this.preferences = null;
        this.lastDelivery = null;
        this.deliveryGeneration = GLib.uuid_string_random();
        this._cancellable = new Gio.Cancellable();
        this._banner = null;
        this._fullscreen = false;
        this._closed = false;
        this._pending = false;
    }

    get current() { return this._banner?.reminder ? this._banner : null; }

    createPreview(canShow) {
        return new ReminderPreview(this.translations, canShow, (body, seconds, translations, onClosed) =>
            this._showBanner(body, seconds, 'critical', translations, null, canShow, onClosed));
    }

    refresh() {
        if (this._closed || this._pending) return;
        this._pending = true;
        readNotificationPreferences(this._cancellable, preferences => {
            this._pending = false;
            if (this._closed) return;
            this.schedule.retainThresholds(this.preferences?.reminders ?? [], preferences.reminders);
            this.preferences = preferences;
            logInfo('child.reminder-settings', {count: preferences.reminders.length,
                fullscreen: preferences.show_in_fullscreen});
            const current = this.current;
            if (current) {
                const saved = currentReminder(preferences, current.reminder);
                if (!saved) this._dismiss(current);
                else {
                    current.urgency = preferences.show_in_fullscreen ? 'critical' : 'high';
                    this._updateBanner(current, current.seconds);
                }
            }
            this.changed?.();
        }, error => {
            this._pending = false;
            // Keep the last verified preferences on read failure.
            if (!this._closed) this.onError?.(error, 'reminder-settings');
        });
    }

    update(remaining, active, softApp = false, fullscreen = false) {
        if (this._closed) return;
        this._fullscreen = fullscreen;
        const {clear, reminder} = this.schedule.sample(this.preferences?.reminders, remaining, active, softApp);
        // A preview can be available without an active countdown. Its session
        // guard still closes it on lock or desktop deactivation.
        if (this._banner && (this.current ? clear : !this._banner.canShow())) this._dismiss(this._banner);
        try {
            if (reminder) {
                const critical = this.preferences.show_in_fullscreen;
                logInfo('child.reminder-trigger', {threshold: reminderSeconds(reminder), remaining, critical});
                this._showBanner(reminderText(reminder, this.translations, softApp, remaining), remaining,
                    critical ? 'critical' : 'high', this.translations, reminder);
            } else if (this.current) {
                this._updateBanner(this.current, remaining);
            }
            if (this._banner) this._awaitPresentation(this._banner);
        } catch (error) {
            if (this._banner) this._dismiss(this._banner);
            this.onError?.(error, 'reminder-render');
        }
    }

    /** Everything the widget draws now, or null. */
    get view() {
        const banner = this._banner;
        if (!banner || this._suppressed(banner)) return null;
        const {id, translations, total} = banner;
        const left = Math.min(total, this._countdown(banner) ?? total);
        return {id, body: banner.notification.body, total, left,
            time: translations.text('COMPACT_SECONDS', {count: left}),
            visible: banner.visible, critical: banner.urgency === 'critical',
            rtl: translations.direction === 'rtl',
            preferences: translations.text('PREFERENCES'), dismiss: translations.text('DISMISS')};
    }

    /** Record which reminder the widget has on screen. */
    confirm(id) {
        const banner = this._banner;
        if (!banner) return;
        const suppressed = this._suppressed(banner);
        banner.visible = id === banner.id && !suppressed;
        this._observePopup(banner, suppressed ? 'suppressed' : banner.visible ? 'shown' : 'waiting');
        if (!banner.visible || banner.presented) return;
        banner.presented = true;
        this._stopTimer(banner);
        if (banner.autoClose) {
            banner.expiresAt = GLib.get_monotonic_time() + REMINDER_POPUP_SECONDS * 1_000_000;
            this._startTimer(banner, REMINDER_POPUP_SECONDS, () => this._dismiss(banner));
        }
        if (this.current === banner) this.lastDelivery = {...this.lastDelivery,
            ...this.observeCurrent(), monotonic_us: GLib.get_monotonic_time()};
        banner.delivered?.();
        banner.delivered = banner.failed = null;
    }

    dismiss(id) {
        if (this._banner?.id === id) this._dismiss(this._banner, 'dismissed');
    }

    _observePopup(banner, state) {
        // View runs every second. Record transitions only, and omit previews.
        if (!banner.reminder || banner.observedState === state) return;
        banner.observedState = state;
        logInfo('child.plasma-reminder', {threshold: reminderSeconds(banner.reminder), state,
            fullscreen: this._fullscreen, critical: banner.urgency === 'critical'});
    }

    observeCurrent(visible = this.current?.visible ?? false) {
        return observeReminder(this.current, visible);
    }

    _showBanner(body, seconds, urgency, translations, reminder, canShow = null, onClosed = null) {
        if (this._banner) this._dismiss(this._banner);
        const autoClose = seconds >= 60;
        const banner = {
            id: GLib.uuid_string_random(), reminder, seconds, urgency, translations, canShow, onClosed,
            notification: {title: this.title, body},
            softApp: Boolean(reminder && this.schedule.softApp),
            visible: false, presented: false, autoClose, timer: 0, expiresAt: null,
            total: autoClose ? REMINDER_POPUP_SECONDS : Math.ceil(seconds),
            remainingUntil: GLib.get_monotonic_time() + seconds * 1_000_000,
            isFullscreen: () => this._fullscreen,
            dismiss: () => this._dismiss(banner, 'dismissed'),
            preferences: () => {
                if (this._banner !== banner || !banner.visible) return;
                this._dismiss(banner);
                this.openPreferences?.();
            },
            countdown: () => this._countdown(banner),
        };
        if (!reminder) banner.ready = new Promise((resolve, reject) => {
            banner.delivered = resolve;
            banner.failed = reject;
        });
        this._banner = banner;
        if (reminder) this.lastDelivery = {...this.observeCurrent(),
            sequence: (this.lastDelivery?.sequence ?? 0) + 1, monotonic_us: GLib.get_monotonic_time()};
        this._awaitPresentation(banner);
        this.changed?.();
        return banner;
    }

    _updateBanner(banner, seconds) {
        banner.seconds = seconds;
        banner.remainingUntil = GLib.get_monotonic_time() + seconds * 1_000_000;
        banner.notification.body = reminderText(banner.reminder, this.translations, banner.softApp, seconds);
    }

    _countdown(banner) {
        const deadline = banner.autoClose ? banner.expiresAt : banner.remainingUntil;
        // Round, since the widget's one-second ticks land slightly early or late.
        return deadline === null || banner.seconds === 0 ? null :
            Math.max(0, Math.round((deadline - GLib.get_monotonic_time()) / 1_000_000));
    }

    _suppressed(banner) {
        return (banner.urgency === 'high' && this._fullscreen) || (banner.canShow && !banner.canShow());
    }

    // A reminder waiting for fullscreen to end is not late.
    _awaitPresentation(banner) {
        if (banner.presented) return;
        if (this._suppressed(banner)) this._stopTimer(banner);
        else if (!banner.timer) this._startTimer(banner, PRESENTATION_SECONDS, () => {
            const error = new Error('Reminder popup unavailable');
            this._dismiss(banner, 'unavailable', error);
            this.onError?.(error, 'reminder-render');
        });
    }

    _startTimer(banner, seconds, callback) {
        banner.timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, seconds * 1000, () => {
            banner.timer = 0;
            callback();
            return GLib.SOURCE_REMOVE;
        });
    }

    _stopTimer(banner) {
        if (banner.timer) GLib.source_remove(banner.timer);
        banner.timer = 0;
    }

    _dismiss(banner, state = 'closed', error = null) {
        if (this._banner !== banner) return;
        this._observePopup(banner, state);
        this._banner = null;
        banner.visible = false;
        this._stopTimer(banner);
        banner.failed?.(error ?? new Error('Preview was closed'));
        banner.onClosed?.();
        this.changed?.();
    }

    close() {
        if (this._closed) return;
        this._closed = true;
        this._cancellable.cancel();
        if (this._banner) this._dismiss(this._banner);
        this.lastDelivery = null;
    }
}
