// This model has only these configured launchers, kept separate from windows.
// Invoke KIO synchronously with the click so it uses the current Wayland input
// serial. A new Exec invocation hands its token to the primary GTK application.
var request = 'applications:com.puffyslippers.OhNoParentControl.ChildRequest.desktop';
var preferences = 'applications:com.puffyslippers.OhNoParentControl.ChildPreferences.desktop';

function open(tasks, urlRole, desktop) {
    for (let row = 0; row < tasks.count; row++) {
        const index = tasks.makeModelIndex(row);
        if (String(tasks.data(index, urlRole)) === desktop) {
            tasks.requestNewInstance(index);
            return;
        }
    }
    console.warn('Child launcher unavailable');
}
