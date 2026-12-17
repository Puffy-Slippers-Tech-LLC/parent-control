(function (enabled) {
    const plugin = 'com.puffyslippers.ohnoParentControl';
    const layout = panels();
    if (!layout.length) {
        print('onpc-panel-starting');
        return;
    }

    // KDE publishes a QStringList. Do not rely on its own array prototype.
    if (enabled && Array.prototype.indexOf.call(knownWidgetTypes, plugin) === -1)
        throw new Error('The widget is unavailable');

    const instances = [];
    for (const panel of layout) {
        for (const widget of panel.widgets(plugin))
            instances.push({ panel, widget });
    }
    const connected = instances.filter(({ panel }) => panel.screen >= 0);
    const keep = enabled && connected.find(({ widget }) => widget.version);
    if (enabled && !keep) {
        if (instances.length && !connected.length)
            throw new Error('The widget panel is disconnected');
        // A missing plugin can leave a versionless instance. Replace it on
        // its existing panel, and keep it there until a replacement loads.
        const panel = connected.length ? connected[0].panel
            : layout.find(panel => panel.screen === 0) || layout.find(panel => panel.screen >= 0);
        if (!panel)
            throw new Error('No connected panel is available');
        const added = panel.addWidget(plugin);
        if (!added || added.type !== plugin)
            throw new Error('The widget could not be added');
        if (!added.version) {
            added.remove();
            throw new Error('The widget could not be loaded');
        }
        // Put it just before the clock. Without a clock it stays at the end.
        const clock = panel.widgets('org.kde.plasma.digitalclock')[0];
        if (clock && clock.index >= 0)
            added.index = clock.index;
    }
    for (const instance of instances) {
        if (instance !== keep)
            instance.widget.remove();
    }
    print('onpc-panel-ready');
})
