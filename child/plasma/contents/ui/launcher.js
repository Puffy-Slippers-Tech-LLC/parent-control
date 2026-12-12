// This model has exactly one configured launcher, kept separate from windows.
// Invoke KIO synchronously with the click so it uses the current Wayland input
// serial. A new Exec invocation hands its token to the primary GTK application.
var desktop = 'applications:com.puffyslippers.OhNoParentControl.ChildRequest.desktop';

function openRequest(tasks, launcherRole) {
    for (let row = 0; row < tasks.count; row++) {
        const index = tasks.makeModelIndex(row);
        if (tasks.data(index, launcherRole)) {
            tasks.requestNewInstance(index);
            return;
        }
    }
    console.warn('Child request launcher unavailable');
}
