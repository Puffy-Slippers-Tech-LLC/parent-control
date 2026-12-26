import QtQuick
import org.kde.plasma.login as PlasmaLogin

SessionManagementScreen {
    id: screen

    // Plasma Login Manager shows what a sign-in module says, then replaces it
    // with "Login Failed" when the attempt is refused. Its last message is
    // PAM's closing error. Keep the one before it, such as the time-limit
    // reason, on the form that made the attempt. A wrong password alone gives
    // only the closing error.
    property var moduleMessages: null
    property string refusalReason

    // The screen takes only visual children. Hold the rest in properties.
    readonly property Connections signInAttempt: Connections {
        target: screen
        function onLoginRequest() {
            screen.refusalReason = ""
            screen.moduleMessages = []
        }
    }

    readonly property Connections signInOutcome: Connections {
        target: PlasmaLogin.Authenticator
        function onInformationMessage(message) {
            screen.moduleMessages?.push(message)
        }
        // A refusal arrives twice. The second finds no attempt.
        function onLoginFailed() {
            if (screen.moduleMessages?.length > 1)
                screen.refusalReason = screen.moduleMessages[screen.moduleMessages.length - 2]
            screen.moduleMessages = null
        }
        function onLoginSucceeded() {
            screen.moduleMessages = null
        }
    }

    readonly property Connections accountChange: Connections {
        target: PlasmaLogin.GreeterState
        function onUserListIndexChanged() {
            screen.refusalReason = ""
        }
        function onUserPromptUsernameChanged() {
            screen.refusalReason = ""
        }
    }

    readonly property Binding refusalNotice: Binding {
        target: screen
        property: "notificationMessage"
        value: screen.refusalReason
        when: screen.refusalReason !== ""
    }
}
