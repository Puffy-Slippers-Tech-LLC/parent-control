import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {notificationPreferences} from './notificationLogic.mjs';

const BUS = 'com.puffyslippers.OhNoParentControl1';

export function readNotificationPreferences(cancellable, received, failed) {
    Gio.DBus.system.call(BUS, '/com/puffyslippers/OhNoParentControl1', BUS,
        'GetOwnNotifications', null, new GLib.VariantType('(s)'), Gio.DBusCallFlags.NONE,
        5000, cancellable, (connection, result) => {
            try {
                const [encoded] = connection.call_finish(result).deep_unpack();
                received(notificationPreferences(JSON.parse(encoded)));
            } catch (error) {
                failed(error);
            }
        });
}
