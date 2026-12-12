import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {PanelApplicationUiAdapter} from './panelApplicationUiAdapter.js';

const COUNTDOWN_ANIMATION_KEY = 'one-minute-countdown-animation';

export class GnomeApplicationUiAdapter extends PanelApplicationUiAdapter {
    _state() {
        const indicator = this._indicator;
        if (!indicator || indicator._destroyed)
            return {available: false, visible: false, enabled: false};
        // Shell hiding the panel during fullscreen play does not hide the
        // product's own controls. Check only its actor subtree.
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
        return !Main.sessionMode.isLocked && !Main.sessionMode.isGreeter &&
            (current.card?.visible ?? true);
    }

    _controls() {
        const indicator = this._indicator;
        return {
            description: indicator._requestButton.get_accessible().get_description(),
            requestText: () => indicator._requestButton.accessible_name,
            request: () => indicator._requestAccess(),
            label: () => indicator._label.text,
            tooltip: () => indicator._tooltip.text,
            openMenu: () => indicator._openContextMenu(),
            animationText: () => indicator._text('COUNTDOWN_ANIMATION'),
            animationEnabled: () => indicator._countdownAnimationsEnabled,
            setAnimation: enabled => indicator._setCountdownAnimationEnabled(enabled),
            writable: Boolean(indicator._settings?.is_writable(COUNTDOWN_ANIMATION_KEY)),
        };
    }

    _remainingSeconds() {
        if (!this._indicator._preview && !this._indicator._statusLoaded)
            throw new Error('Remaining time is unavailable');
        const remaining = this._indicator._timeUntilLock().seconds;
        if (!Number.isSafeInteger(remaining))
            throw new Error('Remaining time is unavailable');
        return Math.max(0, remaining);
    }
}
