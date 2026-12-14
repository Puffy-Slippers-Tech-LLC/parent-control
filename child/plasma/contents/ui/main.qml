pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Effects
import QtQuick.Layouts
import QtQuick.Templates as Templates
import org.kde.kirigami as Kirigami
import org.kde.plasma.components as PlasmaComponents3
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
    property bool dividerBefore: false
    property bool dividerAfter: false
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
    // Plasma has no public API for a widget's place in its panel. Draw a divider on
    // each side that has room for another widget before the panel's edge.
    function placeDividers() {
        const inPanel = vertical || Plasmoid.formFactor === PlasmaCore.Types.Horizontal
        const start = mapToItem(null, 0, 0)
        const before = vertical ? start.y : start.x
        const after = vertical ? Window.height - before - height : Window.width - before - width
        const room = vertical ? width : height
        dividerBefore = inPanel && before > room
        dividerAfter = inPanel && after > room
    }
    Timer {
        interval: 1000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: {
            root.refresh()
            root.placeDividers()
        }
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
        // Qt draws a menu inside its own window by default. The panel's window
        // gets no clicks made elsewhere, so they could not close the menu.
        popupType: Controls.Popup.Window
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

    // Colors, fonts, corners and spacing come from the current Plasma theme.
    // Only the logo and the final-minute glow have fixed colors.
    fullRepresentation: Templates.Button {
        id: button
        readonly property real thickness: root.vertical ? width : height
        readonly property bool active: hovered || visualFocus
        readonly property real seconds: root.view.seconds ?? 0
        readonly property real dividerSpace: Kirigami.Units.largeSpacing + Kirigami.Units.smallSpacing
        Layout.minimumWidth: !root.available || root.vertical ? 0 : implicitWidth
        Layout.minimumHeight: !root.available || !root.vertical ? 0 : implicitHeight
        Layout.preferredWidth: Layout.minimumWidth
        Layout.preferredHeight: Layout.minimumHeight
        implicitWidth: implicitContentWidth + leftPadding + rightPadding
        implicitHeight: implicitContentHeight + topPadding + bottomPadding
        leftInset: !root.vertical && root.dividerBefore ? dividerSpace : 0
        rightInset: !root.vertical && root.dividerAfter ? dividerSpace : 0
        topInset: root.vertical && root.dividerBefore ? dividerSpace : 0
        bottomInset: root.vertical && root.dividerAfter ? dividerSpace : 0
        leftPadding: leftInset + (root.vertical ? 0 : Kirigami.Units.largeSpacing)
        rightPadding: rightInset + (root.vertical ? 0 : Kirigami.Units.largeSpacing)
        topPadding: topInset + (root.vertical ? Kirigami.Units.largeSpacing : 0)
        bottomPadding: bottomInset + (root.vertical ? Kirigami.Units.largeSpacing : 0)
        hoverEnabled: true
        visible: root.available
        enabled: root.available
        LayoutMirroring.enabled: root.view.rtl === true
        LayoutMirroring.childrenInherit: true
        Accessible.name: root.view.request || ""
        Accessible.description: root.view.description || ""
        onClicked: root.activate("request")
        // Flash each time the number changes, for as long as GNOME does.
        onSecondsChanged: if (root.view.animation && seconds < 60) flash.restart()
        Timer { id: flash; interval: 350 }
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.RightButton
            onClicked: root.activate("menu")
        }
        Repeater {
            model: [root.dividerBefore, root.dividerAfter]
            Kirigami.Separator {
                required property int index
                required property bool modelData
                readonly property real inset: Kirigami.Units.smallSpacing / 2
                visible: modelData
                x: root.vertical ? inset : index * (button.width - width)
                y: root.vertical ? index * (button.height - height) : inset
                width: root.vertical ? button.width - 2 * inset : 1
                height: root.vertical ? 1 : button.height - 2 * inset
            }
        }
        background: Rectangle {
            radius: Kirigami.Units.cornerRadius
            color: Qt.alpha(Kirigami.Theme.highlightColor, button.down ? 0.4 : button.active ? 0.28 : 0.16)
            border.color: Qt.alpha(Kirigami.Theme.highlightColor, button.down || button.active ? 1 : 0.6)
            // GNOME's final-minute glow, from stylesheet.css. Keep it inside the border.
            Item {
                anchors { fill: parent; margins: parent.border.width }
                clip: true
                visible: flash.running
                RectangularShadow {
                    anchors { fill: parent; margins: Kirigami.Units.smallSpacing }
                    radius: 4
                    blur: 8 * 1.2 // Qt's documented match for an 8px CSS blur.
                    spread: 2
                    color: Qt.rgba(1, 123 / 255, 99 / 255, 0.95)
                }
            }
        }
        contentItem: GridLayout {
            columns: root.vertical ? 1 : 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.smallSpacing
            Kirigami.Icon {
                id: icon
                Layout.alignment: Qt.AlignCenter
                source: Plasmoid.icon
                roundToIconSize: false
                implicitWidth: Math.max(Kirigami.Units.iconSizes.small,
                    Math.min(Kirigami.Units.iconSizes.medium, button.thickness - 2 * Kirigami.Units.smallSpacing))
                implicitHeight: implicitWidth
                // Fill the artwork's transparent center so that it stays clear on light panels.
                Rectangle {
                    anchors { fill: parent; margins: parent.width * 0.1 }
                    z: -1
                    radius: width * 0.15
                    color: "#281d7e"
                }
                RotationAnimator on rotation {
                    running: root.available && root.view.animation && root.view.seconds <= 10
                    from: 0
                    to: 360
                    duration: 1000
                    loops: Animation.Infinite
                    // A lock or new grant stops the spin at any angle. Stand the logo upright again.
                    onStopped: icon.rotation = 0
                }
            }
            PlasmaComponents3.Label {
                Layout.alignment: Qt.AlignCenter
                text: root.view.label || ""
                textFormat: Text.PlainText
                font: root.vertical ? Kirigami.Theme.smallFont : Kirigami.Theme.defaultFont
            }
        }
    }
}
