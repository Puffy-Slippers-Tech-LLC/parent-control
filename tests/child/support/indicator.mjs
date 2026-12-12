import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {softAppDeadline, timeUntilLock} from '../../../child/indicatorLogic.mjs';

export function loadPanelAdapter(context) {
    const source = readFileSync(new URL('../../../child/panelApplicationUiAdapter.js', import.meta.url), 'utf8')
        .replace(/^import[^\n]+\n/gm, '')
        .replace('export class PanelApplicationUiAdapter', 'class PanelApplicationUiAdapter');
    vm.runInContext(source, context, {filename: 'panelApplicationUiAdapter.js'});
}

// Host-only adapter for the production indicator class. Each call creates a
// fresh VM context; its platform dependencies are explicit test inputs. Real
// Shell lifecycle and input behavior remain covered by the nested-Shell suite.
export function createIndicator({Gio = {}, ...dependencies} = {}) {
    const source = readFileSync(
        new URL('../../../child/remainingTimeIndicator.js', import.meta.url), 'utf8')
        .replace(/^import[\s\S]*?;\n/gm, '')
        .replace('export const RemainingTimeIndicator', 'globalThis.RemainingTimeIndicator');
    const context = vm.createContext({
        GObject: {registerClass: klass => klass},
        PanelMenu: {Button: class {}},
        GLib: {Error: class extends Error {}, get_monotonic_time: () => 0},
        Gio: {Cancellable: class { cancel() {} }, ...Gio},
        // No game time is left unless a test supplies the broker's answer.
        queryOwnSoftAppLock: async () => 0,
        softAppDeadline, timeUntilLock,
        ...dependencies,
    });
    vm.runInContext(source, context, {filename: 'remainingTimeIndicator.js'});
    return new context.RemainingTimeIndicator();
}
