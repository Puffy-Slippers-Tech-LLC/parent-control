pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as Templates
import org.kde.kirigami as Kirigami
import org.kde.layershell as LayerShell
import org.kde.plasma.components as PlasmaComponents3

// Draw the controller's current reminder. The controller owns its timing.
// It shares the GNOME reminder's artwork, and its sizes and colors from child/stylesheet.css.
Window {
    id: popup
    property var reminder: ({})
    readonly property string artwork: "file:///usr/share/oh-no-parent-control/"
    signal dismissed()
    signal preferencesRequested()

    width: Math.min(561, Screen.width - 16)
    height: card.implicitHeight + 36
    color: "transparent"
    flags: Qt.FramelessWindowHint

    // Only the overlay layer is above fullscreen apps. Never take their keyboard.
    LayerShell.Window.scope: "notification"
    LayerShell.Window.layer: reminder.critical ? LayerShell.Window.LayerOverlay : LayerShell.Window.LayerTop
    LayerShell.Window.anchors: LayerShell.Window.AnchorTop
    LayerShell.Window.margins.top: 8
    LayerShell.Window.keyboardInteractivity: LayerShell.Window.KeyboardInteractivityNone

    BorderImage {
        anchors.fill: parent
        source: popup.artwork + "reminder-frame.svg"
        border { left: 12; top: 12; right: 12; bottom: 12 }
    }
    RowLayout {
        id: card
        // Public automation ID, as in main.qml.
        objectName: "child-time-notification"
        anchors { fill: parent; margins: 18 }
        spacing: 11
        LayoutMirroring.enabled: popup.reminder.rtl === true
        LayoutMirroring.childrenInherit: true
        Accessible.role: Accessible.Notification
        Accessible.name: popup.reminder.body || ""

        Kirigami.Icon {
            source: "com.puffyslippers.OhNoParentControl"
            implicitWidth: 56
            implicitHeight: 56
            roundToIconSize: false
        }
        ColumnLayout {
            spacing: 4
            Text {
                Layout.fillWidth: true
                text: popup.reminder.body || ""
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                maximumLineCount: 8
                elide: Text.ElideRight
                color: "#242b4b"
                font.family: Kirigami.Theme.defaultFont.family
                font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.5
                font.weight: Font.DemiBold
            }
            RowLayout {
                Layout.rightMargin: 17
                visible: popup.reminder.total > 0
                spacing: 8
                Rectangle {
                    id: track
                    Layout.fillWidth: true
                    implicitHeight: 8
                    radius: 2
                    color: "#e1ddec"
                    border.color: "#cec9e1"
                    Rectangle {
                        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 1 }
                        width: (track.width - 2) * popup.reminder.left / popup.reminder.total
                        gradient: Gradient {
                            GradientStop { position: 0; color: "#06d7ee" }
                            GradientStop { position: 1; color: "#009df5" }
                        }
                    }
                }
                Text {
                    text: popup.reminder.time || ""
                    textFormat: Text.PlainText
                    color: "#424a70"
                    font.family: Kirigami.Theme.defaultFont.family
                    font.pointSize: Kirigami.Theme.defaultFont.pointSize * 0.9
                }
            }
        }
        Rectangle {
            Layout.fillHeight: true
            Layout.margins: 2
            implicitWidth: 1
            color: "#d4cfe4"
        }
        RowLayout {
            spacing: 6
            ActionButton {
                icon.source: popup.artwork + "reminder-preferences.svg"
                text: popup.reminder.preferences || ""
                onClicked: popup.preferencesRequested()
            }
            ActionButton {
                icon.source: popup.artwork + "reminder-dismiss.svg"
                text: popup.reminder.dismiss || ""
                onClicked: popup.dismissed()
            }
        }
    }

    component ActionButton: Templates.Button {
        id: button
        implicitWidth: 32
        implicitHeight: 32
        hoverEnabled: true
        contentItem: Image {
            source: button.icon.source
            sourceSize: Qt.size(32, 32)
        }
        background: Rectangle {
            radius: 5
            color: button.down ? "#c3d8fa" : button.hovered ? "#d4e6ff" : "transparent"
        }
        // Its own window, since the card has no room for it.
        PlasmaComponents3.ToolTip {
            popupType: Templates.Popup.Window
            y: button.height + 8
            text: button.text
        }
    }
}
