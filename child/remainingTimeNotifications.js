import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as MessageTray from 'resource:///org/gnome/shell/ui/messageTray.js';
import {ReminderSchedule, notificationPreferences, reminderSeconds, reminderText} from './notificationLogic.mjs';
import {showReminderBanner} from './reminderBanner.js';
import {logInfo} from './logger.js';

const BUS = 'com.puffyslippers.OhNoParentControl1';

/** Own only this extension's Shell notifications, never other apps' banners. */
export class RemainingTimeNotifications {
    constructor(title, logoPath, translations, onError, changed, openPreferences) {
        this.title = title;
        this.icon = new Gio.FileIcon({file: Gio.File.new_for_path(logoPath)});
        this.translations = translations;
        this.onError = onError;
        this.changed = changed;
        this.openPreferences = openPreferences;
        this.schedule = new ReminderSchedule();
        this.preferences = null;
        this.source = null;
        this.current = null;
        this.lastDelivery = null;
        this.deliveryGeneration = GLib.uuid_string_random();
        this.closed = false;
        this.pending = false;
        this.delivery = 0;
        this.cancellable = new Gio.Cancellable();
    }

    refresh() {
        if (this.closed || this.pending) return;
        this.pending = true;
        Gio.DBus.system.call(BUS, '/com/puffyslippers/OhNoParentControl1', BUS,
            'GetOwnNotifications', null, new GLib.VariantType('(s)'), Gio.DBusCallFlags.NONE,
            5000, this.cancellable, (connection, result) => {
                this.pending = false;
                if (this.closed) return;
                try {
                    const [encoded] = connection.call_finish(result).deep_unpack();
                    const preferences = notificationPreferences(JSON.parse(encoded));
                    // Delivery belongs to a threshold as well as an ID. Editing
                    // a delivered reminder must not suppress its new, later
                    // threshold; text/language edits must not replay it.
                    const previous = new Map(this.preferences?.reminders.map(reminder =>
                        [reminder.id, reminderSeconds(reminder)]) ?? []);
                    const unchanged = new Set(preferences.reminders.filter(reminder =>
                        previous.get(reminder.id) === reminderSeconds(reminder))
                        .map(reminder => reminder.id));
                    this.schedule.delivered = new Set([...this.schedule.delivered]
                        .filter(id => unchanged.has(id)));
                    this.preferences = preferences;
                    logInfo('child.reminder-settings', {count: preferences.reminders.length,
                        fullscreen: preferences.show_in_fullscreen});
                    if (this.deliveryReminder && !preferences.reminders.some(reminder =>
                        JSON.stringify(reminder) === JSON.stringify(this.deliveryReminder)))
                        this.clear();
                    if (this.current) {
                        const saved = this.preferences.reminders.find(reminder =>
                            reminder.id === this.current.reminder.id);
                        if (!saved || JSON.stringify(saved) !== JSON.stringify(this.current.reminder))
                            this.clear();
                        else {
                            this.current.urgency = this.preferences.show_in_fullscreen ? 'critical' : 'high';
                            this.current.notification.urgency = this.preferences.show_in_fullscreen
                                ? MessageTray.Urgency.CRITICAL : MessageTray.Urgency.HIGH;
                            this.current.notification.body = reminderText(saved, this.translations,
                                this.current.allowSoftApps, this.current.seconds);
                        }
                    }
                    this.changed();
                } catch (error) {
                    // Preserve the last saved configuration on read failure.
                    this.onError?.(error, 'reminder-settings');
                }
            });
    }

    update(remaining, active) {
        if (this.closed) return;
        if (!active || remaining <= 0) {
            this.clear();
            this.schedule.previous = null;
            return;
        }
        if (!this.preferences) return;
        if (this.schedule.previous !== null && remaining > this.schedule.previous + 2)
            this.clear(); // A renewed allowance makes the previous warning stale.
        const reminder = this.schedule.update(this.preferences.reminders, remaining, active);
        try {
            if (reminder) this.show(reminder);
            else if (this.current) {
                const current = this.current;
                if (!current.reminder.text.trim() && current.seconds >= 60 && remaining < 60)
                    this.querySoftApps(current.reminder, current);
                current.seconds = remaining;
                current.updateRemaining(remaining);
                current.notification.body = reminderText(current.reminder, this.translations,
                    current.allowSoftApps, remaining);
            }
        } catch (error) {
            // Notification failures must never interrupt countdown or locking.
            this.clear();
            this.onError?.(error, 'reminder-render');
        }
    }

    nextDelay(remaining, fallback) {
        // Second-based defaults must keep counting even above one minute.
        // Pending deliveries also retain fresh time while the policy read runs.
        if (this.deliveryReminder || (this.current && !this.current.reminder.text.trim() &&
            (this.current.reminder.unit === 'second' || remaining <= 60)))
            fallback = Math.min(fallback, 1);
        return this.preferences
            ? this.schedule.nextDelay(this.preferences.reminders, remaining, fallback) : fallback;
    }

    show(reminder) {
        this.clear();
        logInfo('child.reminder-trigger', {threshold: reminderSeconds(reminder),
            remaining: this.schedule.previous,
            critical: this.preferences.show_in_fullscreen});
        if (this.schedule.previous >= 60 || reminder.text.trim()) {
            this.present(reminder, false);
            return;
        }
        this.querySoftApps(reminder);
    }

    querySoftApps(reminder, current = null) {
        this.deliveryReminder = reminder;
        const delivery = this.delivery;
        Gio.DBus.system.call(BUS, '/com/puffyslippers/OhNoParentControl1', BUS,
            'GetOwnSessionAllowsSoftApps', null, new GLib.VariantType('(b)'),
            Gio.DBusCallFlags.NONE, 5000, this.cancellable, (connection, result) => {
                if (this.closed || delivery !== this.delivery) return;
                this.deliveryReminder = null;
                let allowSoftApps = false;
                try {
                    [allowSoftApps] = connection.call_finish(result).deep_unpack();
                } catch (error) {
                    // Another broker transaction can overlap this read. Keep
                    // the plain time warning for that expected refusal.
                    const remote = error instanceof GLib.Error
                        ? Gio.DBusError.get_remote_error(error) : null;
                    if (remote !== `${BUS}.Error.Busy`)
                        this.onError?.(error, 'reminder-policy');
                }
                try {
                    if (current) {
                        if (this.current !== current) return;
                        current.allowSoftApps = allowSoftApps;
                        current.notification.body = reminderText(reminder, this.translations,
                            allowSoftApps, current.seconds);
                    } else {
                        this.present(reminder, allowSoftApps);
                    }
                } catch (error) {
                    this.clear();
                    this.onError?.(error, 'reminder-render');
                }
            });
    }

    present(reminder, allowSoftApps) {
        const seconds = this.schedule.previous ?? reminderSeconds(reminder);
        const body = reminderText(reminder, this.translations, allowSoftApps, seconds);
        const urgency = this.preferences.show_in_fullscreen ? 'critical' : 'high';
        const banner = showReminderBanner(this.title, this.icon, body,
            urgency === 'critical' ? MessageTray.Urgency.CRITICAL : MessageTray.Urgency.HIGH,
            seconds, this.translations, this.openPreferences);
        const {source, notification} = banner;
        this.source = source;
        source.connect('destroy', () => {
            if (this.source === source) this.source = null;
        });
        const current = {...banner, reminder, urgency, allowSoftApps, seconds,
            id: GLib.uuid_string_random()};
        this.current = current;
        // Retain one in-memory presentation so an observer can still see a
        // five-second banner after it closes. The sequence detects missed or
        // duplicate deliveries even when more than one occurs between reads.
        this.lastDelivery = {...this.observeCurrent(Boolean(banner.card.visible)),
            sequence: (this.lastDelivery?.sequence ?? 0) + 1,
            monotonic_us: GLib.get_monotonic_time()};
        notification.connect('destroy', () => {
            if (this.current?.notification === notification) this.current = null;
        });
    }

    observeCurrent(visible) {
        const current = this.current;
        if (!current) return null;
        return {delivery_id: current.id, visible, fullscreen: current.isFullscreen(), seconds: current.seconds,
            body: visible ? current.notification.body : null,
            urgency: visible ? current.urgency : null,
            countdown: visible ? current.countdown() : null,
            soft_app_text_pending: visible && this.deliveryReminder === current.reminder};
    }

    clear() {
        this.delivery++;
        this.deliveryReminder = null;
        const source = this.source;
        this.source = null;
        this.current = null;
        source?.destroy();
    }

    close() {
        if (this.closed) return;
        this.closed = true;
        this.cancellable.cancel();
        this.clear();
        this.lastDelivery = null;
        this.translations = null;
        this.onError = null;
        this.changed = null;
    }
}
