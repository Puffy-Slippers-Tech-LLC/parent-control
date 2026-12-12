import GLib from 'gi://GLib';

const SURFACE_ID = 'child-screen-time-indicator';
const APPLICATION_ID = 'com.puffyslippers.OhNoParentControl.ChildUI';

/** Both desktops publish the same controls and notification delivery identities.
 * Each adapter supplies its native availability checks and ordinary handlers.
 */
export class PanelApplicationUiAdapter {
    constructor(indicator, reminderPreview = null) {
        this._indicator = indicator;
        this._reminderPreview = reminderPreview;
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
        const controls = this._controls();
        const element = (id, type, operations, enabled = state.enabled) =>
            ({id, type, visible: state.visible, enabled, ...operations});
        return [
            element(SURFACE_ID, 'child-panel', {
                getReminderState: () => this._reminderState(),
            }),
            element('child-request-button', 'button', {
                description: controls.description,
                getText: controls.requestText,
                activate: controls.request,
            }),
            element('child-remaining-time', 'label', {
                getText: controls.label,
                getValue: () => this._remainingSeconds(),
            }),
            element('child-request-tooltip', 'label', {
                getText: controls.tooltip,
            }),
            element('child-countdown-menu', 'menu', {
                activate: controls.openMenu,
            }),
            // The logical preference outlives the native transient popup.
            element('child-countdown-animation-toggle', 'boolean', {
                valueType: 'boolean',
                getText: controls.animationText,
                getValue: controls.animationEnabled,
                setValue: controls.setAnimation,
                activate: () => {
                    if (!controls.setAnimation(!controls.animationEnabled()))
                        throw new Error('Could not save countdown animation preference');
                },
            }, state.enabled && controls.writable),
        ];
    }

    _reminderState() {
        const notifications = this._indicator._notifications;
        const current = notifications?.current;
        return {seconds: this._remainingSeconds(), monotonic_us: GLib.get_monotonic_time(),
            generation: notifications?.deliveryGeneration ?? null,
            current: notifications?.observeCurrent(Boolean(current && this._notificationVisible(current))) ?? null,
            last_delivery: notifications?.lastDelivery ?? null};
    }

    close() {
        this._indicator = null;
        this._reminderPreview = null;
    }
}
