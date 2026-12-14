pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.plasmoid
import org.kde.plasma.workspace.dbus as DBus
import org.kde.taskmanager as TaskManager
import "launcher.js" as Launcher

PlasmoidItem {
    id: root
    readonly property string service: "com.puffyslippers.OhNoParentControl.Plasma"
    readonly property string path: "/com/puffyslippers/OhNoParentControl/Plasma"
    readonly property bool vertical: Plasmoid.formFactor === PlasmaCore.Types.Vertical
    property var view: ({})
    property bool pending: false
    readonly property bool available: view.visible === true
    readonly property string shownReminder: view.reminder && reminder.item?.visible ? view.reminder.id : ""
    Plasmoid.status: available ? PlasmaCore.Types.ActiveStatus : PlasmaCore.Types.HiddenStatus
    preferredRepresentation: fullRepresentation
    toolTipMainText: view.request || ""
    toolTipSubText: view.tooltip || ""

    TaskManager.TasksModel {
        id: tasks
        launcherList: [Launcher.request, Launcher.preferences]
        separateLaunchers: true
        launchInPlace: false
        hideActivatedLaunchers: false
        groupMode: TaskManager.TasksModel.GroupDisabled
        // Reminders ignore fullscreen windows on other displays and desktops.
        filterByScreen: true
        screenGeometry: Plasmoid.containment.screenGeometry
        filterByVirtualDesktop: true
        virtualDesktop: desktops.currentDesktop
    }
    TaskManager.VirtualDesktopInfo { id: desktops }

    function activate(action) {
        if (!available) return
        if (action === "request")
            Launcher.open(tasks, TaskManager.AbstractTasksModel.LauncherUrlWithoutIcon, Launcher.request)
        else if (action === "preferences")
            Launcher.open(tasks, TaskManager.AbstractTasksModel.LauncherUrlWithoutIcon, Launcher.preferences)
        else if (action === "menu")
            options.popup()
    }
    Plasmoid.onActivated: root.activate("request")

    // KWin keeps a fullscreen window on top until another window on its display is used.
    function fullscreen() {
        const has = (index, role) => Boolean(tasks.data(index, role))
        if (tasks.activeTask.valid) return has(tasks.activeTask, TaskManager.AbstractTasksModel.IsFullScreen)
        for (let row = 0; row < tasks.count; row++) {
            const index = tasks.makeModelIndex(row)
            if (has(index, TaskManager.AbstractTasksModel.IsFullScreen) &&
                !has(index, TaskManager.AbstractTasksModel.IsMinimized)) return true
        }
        return false
    }

    // Read the unprivileged controller's current view, never a system clock.
    // A failed call drops stale input and the next tick reattaches after restart.
    function refresh() {
        if (pending) return
        pending = true
        const shown = shownReminder
        DBus.SessionBus.asyncCall({
            service: root.service, path: root.path, iface: root.service, member: "View", signature: "(sbbs)",
            arguments: [String(Plasmoid.id), vertical, fullscreen(), shown]
        }, reply => {
            pending = false
            view = JSON.parse(reply.value)
            // Confirm a popup that just appeared without waiting for the next tick.
            if (shownReminder !== shown) refresh()
        }, () => {
            pending = false
            view = {}
        })
    }
    Timer {
        interval: 1000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }
    DBus.SignalWatcher {
        busType: DBus.BusType.Session
        service: root.service
        path: root.path
        iface: root.service
        // Signal arguments arrive as D-Bus value objects, not JS strings.
        function dbusAction(id, action) {
            if (String(id) === String(Plasmoid.id)) root.activate(String(action))
        }
        function dbusChanged() { root.refresh() }
    }
    // Load the popup separately so that the countdown survives if it cannot load.
    Loader {
        id: reminder
        active: Boolean(root.view.reminder)
        source: "Reminder.qml"
        onLoaded: {
            item.reminder = Qt.binding(() => root.view.reminder || {})
            // Show it on the panel's display, normally the primary one. Qt picks
            // a new window's display by position, even over its screen property.
            item.x = root.Screen.virtualX
            item.y = root.Screen.virtualY
            item.visible = true
        }
    }
    Connections {
        target: reminder.item
        function onDismissed() { root.dismissReminder() }
        // KWin closes the popup if its display goes away. The next tick draws it again.
        function onClosing() { root.view = {} }
        function onPreferencesRequested() {
            root.activate("preferences")
            root.dismissReminder()
        }
    }
    function dismissReminder() {
        DBus.SessionBus.asyncCall({
            service: root.service, path: root.path, iface: root.service, member: "DismissReminder",
            signature: "(ss)", arguments: [String(Plasmoid.id), root.view.reminder.id]
        })
    }
    Component.onDestruction: DBus.SessionBus.asyncCall({
        service: root.service, path: root.path, iface: root.service, member: "Detach", signature: "(s)",
        arguments: [String(Plasmoid.id)]
    })

    Controls.Menu {
        id: options
        Controls.MenuItem {
            text: root.view.animationText || ""
            checkable: true
            checked: root.view.animation === true
            enabled: root.available && root.view.writable === true
            onTriggered: DBus.SessionBus.asyncCall({
                service: root.service, path: root.path, iface: root.service,
                member: "SetAnimation", signature: "(sb)",
                arguments: [String(Plasmoid.id), checked]
            }, () => root.refresh(), () => root.refresh())
        }
    }

    fullRepresentation: Controls.ToolButton {
        id: button
        Layout.minimumWidth: !root.available || root.vertical ? 0 : implicitWidth
        Layout.minimumHeight: !root.available || !root.vertical ? 0 : implicitHeight
        Layout.preferredWidth: Layout.minimumWidth
        Layout.preferredHeight: Layout.minimumHeight
        visible: root.available
        enabled: root.available
        Accessible.name: root.view.request || ""
        Accessible.description: root.view.description || ""
        onClicked: root.activate("request")
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.RightButton
            onClicked: root.activate("menu")
        }
        contentItem: RowLayout {
            spacing: Kirigami.Units.smallSpacing
            Kirigami.Icon {
                id: icon
                visible: !root.vertical
                source: Plasmoid.icon
                Layout.preferredHeight: Kirigami.Units.iconSizes.small
                Layout.preferredWidth: Layout.preferredHeight
                RotationAnimator on rotation {
                    running: root.available && root.view.animation && root.view.seconds <= 10
                    from: 0
                    to: 360
                    duration: 1000
                    loops: Animation.Infinite
                }
            }
            Controls.Label {
                id: countdown
                text: root.view.label || ""
                textFormat: Text.PlainText
                horizontalAlignment: Text.AlignHCenter
                font.bold: true
                SequentialAnimation on opacity {
                    running: root.available && root.view.animation && root.view.seconds < 60
                    loops: Animation.Infinite
                    NumberAnimation { from: 1; to: 0.5; duration: 500 }
                    NumberAnimation { from: 0.5; to: 1; duration: 500 }
                    onStopped: countdown.opacity = 1
                }
            }
        }
    }
}
