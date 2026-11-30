import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {TimeLimitsState} from 'resource:///org/gnome/shell/misc/timeLimitsManager.js';
import GLib from 'gi://GLib';
import {UiError} from './applicationUi.js';

const SURFACE_ID = 'child-screen-time-indicator';
const APPLICATION_ID = 'com.puffyslippers.OhNoParentControl.ChildUI';
const COUNTDOWN_ANIMATION_KEY = 'one-minute-countdown-animation';

/** GNOME mapping for the desktop-neutral Application UI transport.
 *
 * An adapter publishes listSurfaces(), elements(surfaceId), and close(). Element
 * descriptors contain stable id/type, current visible/enabled flags, and finite
 * UI operation callbacks. This adapter alone interprets Shell session/actors.
 */
export class GnomeApplicationUiAdapter {
    constructor(indicator, reminderPreview = null) {
        this._indicator = indicator;
        this._reminderPreview = reminderPreview;
    }

    _state() {
        const indicator = this._indicator;
        if (!indicator || indicator._destroyed)
            return {available: false, visible: false, enabled: false};
        // Only the product's own actor subtree defines logical visibility.
        // Shell hides the surrounding panel during fullscreen play, but that
        // presentation change does not make the request operation unavailable.
        let visible = !Main.sessionMode.isLocked && !Main.sessionMode.isGreeter &&
            indicator.container.visible;
        let actor = indicator._requestButton;
        while (visible && actor && actor !== indicator.container) {
            visible = actor.visible;
            actor = actor.get_parent();
        }
        visible = visible && actor === indicator.container;
        return {available: true, visible,
            enabled: visible && indicator._requestButton.reactive &&
                !indicator._requestButton.checked};
    }

    _notificationVisible(current) {
        // Session transitions can precede the renderer hiding its actor.
        // Banners remain independent of the panel's fullscreen visibility.
        return !Main.sessionMode.isLocked && !Main.sessionMode.isGreeter &&
            (current.card?.visible ?? true);
    }

    listSurfaces() {
        const state = this._state();
        if (!state.available) return [];
        const surfaces = [{id: SURFACE_ID, application_id: APPLICATION_ID,
            type: 'child-panel', visible: state.visible, enabled: state.enabled,
            modal: false, parent_id: null}];
        if (this._reminderPreview?.current) surfaces.push({
            id: 'child-reminder-preview', application_id: APPLICATION_ID,
            type: 'notification', visible: this._notificationVisible(this._reminderPreview.current),
            enabled: this._notificationVisible(this._reminderPreview.current),
            modal: false, parent_id: null});
        if (this._indicator._notifications?.current) surfaces.push({
            id: 'child-time-notification', application_id: APPLICATION_ID,
            delivery_id: this._indicator._notifications.current.id,
            type: 'notification', visible: this._notificationVisible(this._indicator._notifications.current),
            enabled: this._notificationVisible(this._indicator._notifications.current), modal: false, parent_id: null});
        return surfaces;
    }

    elements(surfaceId) {
        const state = this._state();
        if (surfaceId === 'child-reminder-preview' && state.available) {
            const current = this._reminderPreview?.current;
            if (!current) return null;
            const visible = this._notificationVisible(current);
            const element = (id, type, operations) => ({id, type, visible, enabled: visible, ...operations});
            return [
                element(surfaceId, 'notification', {getText: () => current.notification.title}),
                element('child-reminder-preview-message', 'label', {
                    getText: () => current.notification.body, getValue: () => 'critical',
                }),
                element('child-reminder-preview-close', 'button', {
                    activate: () => this._reminderPreview.dismiss(),
                }),
                element('child-reminder-preview-preferences', 'button', {
                    activate: () => current.preferences(),
                }),
                element('child-reminder-preview-countdown', 'label', {
                    visible: visible && current.countdown?.() !== null,
                    getValue: () => current.countdown?.() ?? null,
                }),
            ];
        }
        if (surfaceId === 'child-time-notification' && state.available) {
            const current = this._indicator._notifications?.current;
            if (!current) return null;
            const visible = this._notificationVisible(current);
            const element = (id, type, operations) =>
                ({id, type, visible, enabled: visible, ...operations});
            return [
                element(surfaceId, 'notification', {
                    getText: () => current.notification.title,
                    getValue: () => {
                        if (this._indicator?._notifications?.current?.notification !== current.notification)
                            throw new Error('Notification delivery is no longer current');
                        return current.id;
                    },
                }),
                element('child-time-notification-message', 'label', {
                    getText: () => current.notification.body,
                    getValue: () => current.seconds,
                }),
                element('child-time-notification-urgency', 'label', {
                    getValue: () => current.urgency,
                }),
                element('child-time-notification-close', 'button', {activate: () => current.dismiss()}),
                element('child-time-notification-preferences', 'button', {activate: () => current.preferences()}),
                element('child-time-notification-countdown', 'label', {
                    visible: visible && current.countdown?.() !== null,
                    getValue: () => current.countdown?.() ?? null,
                }),
            ];
        }
        if (surfaceId !== SURFACE_ID || !state.available) return null;
        const indicator = this._indicator;
        const element = (id, type, operations, enabled = state.enabled) =>
            ({id, type, visible: state.visible, enabled, ...operations});
        return [
            element(SURFACE_ID, 'child-panel', {
                getReminderState: () => this._reminderState(),
            }),
            element('child-request-button', 'button', {
                // describeControl updates the native accessibility object.
                description: indicator._requestButton.get_accessible().get_description(),
                getText: () => indicator._requestButton.accessible_name,
                activate: () => indicator._requestAccess(),
            }),
            element('child-remaining-time', 'label', {
                getText: () => indicator._label.text,
                getValue: () => this._remainingSeconds(indicator._displayedSeconds()),
            }),
            element('child-request-tooltip', 'label', {
                getText: () => indicator._tooltip.text,
            }),
            element('child-countdown-menu', 'menu', {
                activate: () => indicator._openContextMenu(),
            }),
            // The logical preference outlives the native transient popup.
            element('child-countdown-animation-toggle', 'boolean', {
                valueType: 'boolean',
                getText: () => indicator._text('COUNTDOWN_ANIMATION'),
                getValue: () => indicator._countdownAnimationsEnabled,
                setValue: enabled => indicator._setCountdownAnimationEnabled(enabled),
                activate: () => {
                    if (!indicator._setCountdownAnimationEnabled(!indicator._countdownAnimationsEnabled))
                        throw new Error('Could not save countdown animation preference');
                },
            }, state.enabled && Boolean(indicator._settings?.is_writable(COUNTDOWN_ANIMATION_KEY))),
        ];
    }

    _remainingSeconds(remaining = this._indicator._remainingSeconds()) {
        if (!this._indicator._preview && !this._indicator._statusLoaded)
            throw new Error('Remaining time is unavailable');
        if (!Number.isSafeInteger(remaining))
            throw new Error('Remaining time is unavailable');
        // A past deadline represents zero remaining time, including hidden reads.
        return Math.max(0, remaining);
    }

    _reminderState() {
        const notifications = this._indicator._notifications;
        const current = notifications?.current;
        return {seconds: this._remainingSeconds(), monotonic_us: GLib.get_monotonic_time(),
            generation: notifications?.deliveryGeneration ?? null,
            current: notifications?.observeCurrent(Boolean(current && this._notificationVisible(current))) ?? null,
            last_delivery: notifications?.lastDelivery ?? null};
    }

    nativeAllowanceDeadline() {
        const manager = Main.timeLimitsManager;
        if (!this._state().available || !manager.parentalControlsSessionLimitsEnabled ||
            manager.state === TimeLimitsState.DISABLED)
            throw new Error('Native remaining time is unavailable');
        const end = manager.dailyLimitTime;
        if (end === 0)
            throw new UiError('SessionInactive');
        if (!Number.isFinite(end) || end < 0)
            throw new Error('Native remaining time is unavailable');
        // Read the supported native deadline directly, including ongoing use.
        // Never substitute a retained panel estimate or completed usage here.
        const remaining = Math.max(0, end - manager.getCurrentTime());
        const deadline = GLib.get_monotonic_time() + Math.floor(remaining * 1_000_000);
        if (!Number.isSafeInteger(deadline) || deadline < 0)
            throw new Error('Native remaining time is unavailable');
        return deadline;
    }

    close() {
        this._indicator = null;
        this._reminderPreview = null;
    }
}
