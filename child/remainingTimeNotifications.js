import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as MessageTray from 'resource:///org/gnome/shell/ui/messageTray.js';
import {ReminderSchedule, currentReminder, observeReminder, reminderSeconds, reminderText} from './notificationLogic.mjs';
import {readNotificationPreferences} from './notificationSettings.js';
import {showReminderBanner} from './reminderBanner.js';
import {logInfo} from './logger.js';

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
        this.cancellable = new Gio.Cancellable();
    }

    refresh() {
        if (this.closed || this.pending) return;
        this.pending = true;
        readNotificationPreferences(this.cancellable, preferences => {
            this.pending = false;
            if (this.closed) return;
            this.schedule.retainThresholds(this.preferences?.reminders ?? [], preferences.reminders);
            this.preferences = preferences;
            logInfo('child.reminder-settings', {count: preferences.reminders.length,
                fullscreen: preferences.show_in_fullscreen});
            if (this.current) {
                const saved = currentReminder(preferences, this.current.reminder);
                if (!saved) this.clear();
                else {
                    this.current.urgency = preferences.show_in_fullscreen ? 'critical' : 'high';
                    this.current.notification.urgency = preferences.show_in_fullscreen
                        ? MessageTray.Urgency.CRITICAL : MessageTray.Urgency.HIGH;
                    this.current.notification.body = reminderText(saved, this.translations,
                        this.current.softApp, this.current.seconds);
                }
            }
            this.changed();
        }, error => {
            this.pending = false;
            // Preserve the last saved configuration on read failure.
            if (!this.closed) this.onError?.(error, 'reminder-settings');
        });
    }

    // remaining is the time until lock; softApp says that it is soft-app time.
    update(remaining, active, softApp = false) {
        if (this.closed) return;
        const {clear, reminder} = this.schedule.sample(this.preferences?.reminders, remaining, active, softApp);
        if (clear) this.clear();
        try {
            if (reminder) this.show(reminder);
            else if (this.current) {
                const current = this.current;
                current.seconds = remaining;
                current.softApp = softApp;
                current.updateRemaining(remaining);
                current.notification.body = reminderText(current.reminder, this.translations,
                    softApp, remaining);
            }
        } catch (error) {
            // Notification failures must never interrupt countdown or locking.
            this.clear();
            this.onError?.(error, 'reminder-render');
        }
    }

    nextDelay(remaining, fallback) {
        return this.schedule.nextDelay(this.preferences?.reminders ?? [], remaining, fallback,
            this.current?.reminder);
    }

    show(reminder) {
        this.clear();
        logInfo('child.reminder-trigger', {threshold: reminderSeconds(reminder),
            remaining: this.schedule.previous,
            critical: this.preferences.show_in_fullscreen});
        this.present(reminder);
    }

    present(reminder) {
        const seconds = this.schedule.previous ?? reminderSeconds(reminder);
        const softApp = this.schedule.softApp;
        const body = reminderText(reminder, this.translations, softApp, seconds);
        const urgency = this.preferences.show_in_fullscreen ? 'critical' : 'high';
        const banner = showReminderBanner(this.title, this.icon, body,
            urgency === 'critical' ? MessageTray.Urgency.CRITICAL : MessageTray.Urgency.HIGH,
            seconds, this.translations, this.openPreferences);
        const {source, notification} = banner;
        this.source = source;
        source.connect('destroy', () => {
            if (this.source === source) this.source = null;
        });
        const current = {...banner, reminder, urgency, softApp, seconds,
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
        return observeReminder(this.current, visible);
    }

    clear() {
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
