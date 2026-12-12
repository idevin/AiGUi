import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

Kirigami.ApplicationWindow {
    id: root
    title: "Ollama Chat"
    width: Kirigami.Units.gridUnit * 64
    height: Kirigami.Units.gridUnit * 42
    minimumWidth: Kirigami.Units.gridUnit * 32
    minimumHeight: Kirigami.Units.gridUnit * 24
    // The app is dark-only; this pins the window background to the (forced dark) theme.
    Kirigami.Theme.colorSet: Kirigami.Theme.Window
    Kirigami.Theme.inherit: false
    // Red accent instead of the desktop scheme's blue focus/highlight.
    Kirigami.Theme.highlightColor: Theme.accent
    Kirigami.Theme.focusColor: Theme.accent
    Kirigami.Theme.hoverColor: Theme.accentHover
    color: Kirigami.Theme.backgroundColor

    property bool sidebarOpen: width > Kirigami.Units.gridUnit * 40

    pageStack.globalToolBar.style: Kirigami.ApplicationHeaderStyle.None
    pageStack.initialPage: Kirigami.Page {
        id: page
        padding: 0
        globalToolBarStyle: Kirigami.ApplicationHeaderStyle.None
        Kirigami.Theme.colorSet: Kirigami.Theme.Window
        Kirigami.Theme.inherit: true
        background: Rectangle { color: Kirigami.Theme.backgroundColor }

        RowLayout {
            anchors.fill: parent
            spacing: 0

            Sidebar {
                id: sidebar
                Layout.fillHeight: true
                Layout.preferredWidth: root.sidebarOpen ? Kirigami.Units.gridUnit * 15 : 0
                visible: Layout.preferredWidth > 1
                Behavior on Layout.preferredWidth {
                    NumberAnimation { duration: Kirigami.Units.longDuration; easing.type: Easing.InOutCubic }
                }
                onChatRequested: (cid) => chat.switchTo(cid)
                onNewChatRequested: chat.switchTo("")
            }
            Kirigami.Separator {
                Layout.fillHeight: true
                visible: sidebar.visible
            }
            ChatView {
                id: chat
                Layout.fillWidth: true
                Layout.fillHeight: true
                sidebarOpen: root.sidebarOpen
                onToggleSidebar: root.sidebarOpen = !root.sidebarOpen
            }
        }
    }

    Connections {
        target: backend
        function onErrorOccurred(msg) { root.showPassiveNotification(qsTr("Error: %1").arg(msg), "long") }
        function onNoticeOccurred(msg) { root.showPassiveNotification(msg, "long") }
    }
}
