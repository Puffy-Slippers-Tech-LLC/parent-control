import QtQuick
import QtQuick.Layouts
import QtQml.Models
import org.kde.breeze.components
import "base" as Theme

Theme.Login {
    id: login

    // SDDM extends the theme's Login. Plasma Login derives its Login from
    // this screen. Leave manual entry and unfamiliar form layouts alone.
    property Component ordinaryUser
    Component.onCompleted: {
        if (login.showUsernamePrompt === false && typeof login.startLogin === "function"
                && login.mainPasswordBox?.parent instanceof RowLayout && userList.delegate) {
            ordinaryUser = userList.delegate
            userList.delegate = users
        }
    }

    readonly property DelegateChooser users: DelegateChooser {
        role: "name"
        DelegateChoice {
            roleValue: "oh-no-parent-control"
            UserDelegate {
                id: station
                required property int index
                required property var model
                userName: model.name
                name: model.realName || userName
                avatarPath: model.icon.endsWith("/faces/.face.icon") || model.icon.startsWith("qrc:/")
                    ? "file:///usr/share/oh-no-parent-control/kiosk_account_icon.png" : model.icon
                needsPassword: false
                width: login.userList.userItemWidth
                height: login.userList.userItemHeight
                fontSize: login.userList.fontSize
                constrainText: login.userList.constrainText
                isCurrent: ListView.isCurrentItem

                // Breeze puts the password field and Log In button in one row.
                // Leave other layouts alone and restore the row on deselection.
                Binding {
                    target: login.mainPasswordBox.parent
                    property: "visible"
                    when: station.isCurrent && target instanceof RowLayout
                    value: false
                }

                // Escape and returning from "Other" can refocus the hidden row.
                Window.onActiveFocusItemChanged: {
                    if (isCurrent && login.activeFocus && login.visible && Window.activeFocusItem?.visible === false)
                        forceActiveFocus()
                }

                onIsCurrentChanged: {
                    if (isCurrent) {
                        login.mainPasswordBox.clear()
                        forceActiveFocus()
                    } else if (login.userList.activeFocus && login.userListCurrentItem?.needsPassword) {
                        login.mainPasswordBox.forceActiveFocus()
                    }
                }

                // The list's userSelected signal also fires on Escape.
                // Only activate on a deliberate click or keyboard action.
                Keys.onReturnPressed: clicked()
                Keys.onEnterPressed: clicked()
                onClicked: {
                    login.userListCurrentIndex = index
                    if (login.userListCurrentItem === this && login.userList.selectedUser === userName
                            && !login.showUsernamePrompt && login.enabled) {
                        login.mainPasswordBox.clear()
                        login.startLogin()
                    }
                }
            }
        }
        DelegateChoice { delegate: login.ordinaryUser }
    }
}
