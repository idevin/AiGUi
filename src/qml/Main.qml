import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

Kirigami.ApplicationWindow {
    id: root
    title: "AiGUi"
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
    color: Theme.bg
    font.family: Theme.bodyFamily
    font.pointSize: Theme.basePt

    property bool sidebarOpen: width > Kirigami.Units.gridUnit * 40
    // The info column (model, context, GPU, speed) hides itself on narrow windows.
    readonly property bool infoFits: width >= Theme.infoMinWindowWidth
    readonly property bool infoVisible: backend.infoPanelOpen && infoFits
    // Poll Ollama and the GPU only while the column is actually on screen.
    readonly property bool infoLive: infoVisible && visible && visibility !== Window.Minimized
    onInfoLiveChanged: backend.setInfoActive(infoLive)
    Component.onCompleted: backend.setInfoActive(infoLive)

    // Close to system tray: hide the window instead of quitting while the setting is on and a tray exists.
    onClosing: function(close) {
        if (backend.minimizeToTrayOnClose()) {
            close.accepted = false
            root.hide()
        }
    }

    PluginPopup { id: pluginPopup }
    Connections {
        target: backend
        function onPluginOpenRequested(pid, text) { pluginPopup.openFor(pid, text) }
    }

    pageStack.globalToolBar.style: Kirigami.ApplicationHeaderStyle.None
    pageStack.initialPage: Kirigami.Page {
        id: page
        padding: 0
        globalToolBarStyle: Kirigami.ApplicationHeaderStyle.None
        Kirigami.Theme.colorSet: Kirigami.Theme.Window
        Kirigami.Theme.inherit: true
        background: Rectangle { color: Theme.bg }

        RowLayout {
            anchors.fill: parent
            anchors.margins: Theme.outerMargin
            spacing: Theme.gap

            Sidebar {
                id: sidebar
                Layout.fillHeight: true
                Layout.preferredWidth: root.sidebarOpen ? Kirigami.Units.gridUnit * 17 : 0
                visible: Layout.preferredWidth > 1
                Behavior on Layout.preferredWidth {
                    NumberAnimation { duration: Kirigami.Units.longDuration; easing.type: Easing.InOutCubic }
                }
                onChatRequested: (cid) => chat.switchTo(cid)
                onNewChatRequested: chat.switchTo("")
                onDeleteRequested: (cid, title) => deleteChatDialog.ask(cid, title)
            }
            ChatView {
                id: chat
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumWidth: 300
                sidebarOpen: root.sidebarOpen
                infoFits: root.infoFits
                infoOpen: backend.infoPanelOpen
                onToggleSidebar: root.sidebarOpen = !root.sidebarOpen
                onToggleInfo: backend.infoPanelOpen = !backend.infoPanelOpen
                onSettingsRequested: sidebar.openSettings()
            }
            InfoColumn {
                objectName: "infoColumn"
                Layout.fillHeight: true
                visible: root.infoVisible
                Layout.preferredWidth: visible ? Theme.infoColumnWidth : 0
                Layout.minimumWidth: visible ? Theme.infoColumnWidth : 0
                Layout.maximumWidth: visible ? Theme.infoColumnWidth : 0
            }
        }
    }

    LibraryPanel {
        id: libraryPanel
    }
    Connections {
        target: backend
        function onLibraryOpenRequested(cid) { libraryPanel.openFor(cid) }
    }

    DeleteChatDialog {
        id: deleteChatDialog
        onConfirmed: (cid) => backend.stageDeleteChat(cid)
    }

    DeleteUndoToast {
        id: deleteUndoToast
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.outerMargin + 118
        width: implicitWidth
        height: implicitHeight
        z: 100
    }

    Connections {
        target: backend
        function onErrorOccurred(msg) { root.showPassiveNotification(qsTr("Error: %1").arg(msg), "long") }
        function onNoticeOccurred(msg) { root.showPassiveNotification(msg, "long") }
    }
}
