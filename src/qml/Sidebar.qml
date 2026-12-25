import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Effects
import org.kde.kirigami as Kirigami
import AiGUi 1.0

Rectangle {
    id: sidebar
    objectName: "sidebar"
    signal chatRequested(string cid)
    signal newChatRequested()
    property string previewMenuChatId: ""
    function openSettings() { settingsPopup.open() }

    Kirigami.Theme.colorSet: Kirigami.Theme.View
    Kirigami.Theme.inherit: false
    // Red accent instead of the desktop scheme's blue focus/highlight.
    Kirigami.Theme.highlightColor: Theme.accent
    Kirigami.Theme.focusColor: Theme.accent
    Kirigami.Theme.hoverColor: Theme.accentHover
    color: "transparent"
    clip: false

    Panel { kind: "sidebar"; anchors.fill: parent; z: -1 }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            Layout.bottomMargin: Kirigami.Units.smallSpacing
            spacing: Kirigami.Units.smallSpacing
            Item { Layout.fillWidth: true }
            AnimeIconButton {
                id: searchBtn
                objectName: "searchChatsButton"
                text: qsTr("Search chats")
                iconSource: (typeof searchChatsIconPath !== "undefined") ? searchChatsIconPath : ""
                hoverRotation: 12
                glyphScale: 0.70
                onClicked: searchPopup.open()
            }
            NewChatButton {
                id: newChatBtn
                onClicked: sidebar.newChatRequested()
            }
        }

        QQC2.ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            QQC2.ScrollBar.horizontal.policy: QQC2.ScrollBar.AlwaysOff

            ListView {
                id: chatList
                model: backend.sidebarRows
                spacing: 7
                clip: true
                leftMargin: 6
                rightMargin: 10
                topMargin: 4
                boundsBehavior: Flickable.StopAtBounds

                delegate: QQC2.ItemDelegate {
                    id: del
                    required property var modelData
                    required property int index
                    readonly property string rowType: modelData.rowType || "chat"
                    readonly property bool isSection: rowType === "section"
                    readonly property bool isProject: rowType === "project"
                    readonly property bool isArchivedSection: rowType === "archived-section"
                    readonly property bool isArchivedChat: rowType === "chat" && !!(modelData.archived)
                    width: ListView.view.width - ListView.view.leftMargin - ListView.view.rightMargin
                    highlighted: rowType === "chat" && modelData.id === backend.currentChatId
                    hoverEnabled: rowType !== "section"
                    leftPadding: 24
                    readonly property bool isBusy: del.rowType === "chat" && !!del.modelData.id
                                                   && backend.busyChatIds.indexOf(del.modelData.id) >= 0
                    background: Item {
                        // Active process: breathing crimson tint + pulsing crimson border.
                        Rectangle {
                            id: busyGlow
                            anchors.fill: parent
                            visible: del.isBusy
                            radius: Theme.surface("row").radius
                            color: Qt.rgba(0.776, 0.180, 0.227, 0.16)
                            border.width: 1
                            border.color: Theme.accent
                            opacity: 0.55
                            SequentialAnimation on opacity {
                                running: del.isBusy && del.visible
                                loops: Animation.Infinite
                                NumberAnimation { from: 0.45; to: 1.0; duration: 900; easing.type: Easing.InOutSine }
                                NumberAnimation { from: 1.0; to: 0.45; duration: 900; easing.type: Easing.InOutSine }
                            }
                        }
                        Rectangle {
                            anchors.fill: parent
                            visible: del.hovered && !del.highlighted && !del.isSection
                            radius: Theme.surface("row").radius
                            color: Qt.rgba(1, 1, 1, 0.06)
                        }
                        Panel { kind: "row"; anchors.fill: parent; visible: del.highlighted }
                        Rectangle {
                            visible: del.highlighted
                            width: 3; height: 22; radius: 2
                            x: 7; anchors.verticalCenter: parent.verticalCenter
                            color: Theme.accent
                        }
                    }
                    opacity: 0
                    Component.onCompleted: appear.start()
                    NumberAnimation on opacity { id: appear; running: false; to: 1; duration: Kirigami.Units.longDuration }

                    contentItem: Item {
                        implicitHeight: del.isSection ? sectionLabel.implicitHeight + 6
                                      : del.isArchivedSection ? archivedHeader.implicitHeight + 8
                                      : del.isProject ? projectRow.implicitHeight
                                      : Math.max(chatRow.implicitHeight, 54)

                        QQC2.Label {
                            id: sectionLabel
                            visible: del.isSection
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            text: del.modelData.title || ""
                            font.family: Theme.bodyFamily
                            font.pointSize: Theme.smallFont.pointSize
                            opacity: 0.45
                        }

                        RowLayout {
                            id: archivedHeader
                            visible: del.isArchivedSection
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: Kirigami.Units.smallSpacing
                            QQC2.Label {
                                text: del.modelData.title || qsTr("Archived")
                                font.family: Theme.bodyFamily
                                font.pointSize: Theme.smallFont.pointSize
                                opacity: 0.55
                                Layout.fillWidth: true
                            }
                            QQC2.Label {
                                text: del.modelData.expanded ? "▾" : "▸"
                                opacity: 0.45
                                font: Theme.smallFont
                            }
                        }

                        RowLayout {
                            id: projectRow
                            visible: del.isProject
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: Kirigami.Units.smallSpacing
                            Item {
                                Layout.preferredWidth: 32
                                Layout.preferredHeight: 32
                                Rectangle {
                                    anchors.fill: parent
                                    radius: 8
                                    color: del.modelData.tint || "#3ce7f0"
                                    opacity: 0.16
                                }
                                Image {
                                    anchors.fill: parent
                                    anchors.margins: 1
                                    source: (typeof projectBotIconPath !== "undefined") ? projectBotIconPath : ""
                                    sourceSize.width: 52
                                    sourceSize.height: 52
                                    fillMode: Image.PreserveAspectFit
                                    smooth: true
                                }
                            }
                            QQC2.Label {
                                text: del.modelData.title || ""
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                                font.weight: Font.DemiBold
                            }
                            Kirigami.Icon {
                                source: "arrow-right"
                                implicitWidth: Kirigami.Units.iconSizes.small
                                implicitHeight: Kirigami.Units.iconSizes.small
                                rotation: del.modelData.expanded ? 90 : 0
                                opacity: 0.7
                            }
                        }

                        RowLayout {
                            id: chatRow
                            visible: del.rowType === "chat"
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.leftMargin: 16 + (del.modelData.nested ? 28 : 0)
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: Kirigami.Units.smallSpacing
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                QQC2.Label {
                                    text: del.modelData.title || ""
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                    font.weight: del.highlighted ? Font.DemiBold : Font.Normal
                                }
                                QQC2.Label {
                                    text: del.modelData.when || ""
                                    opacity: 0.6
                                    font: Theme.smallFont
                                }
                            }
                            // Mini equalizer shown while this chat has a process running.
                            Item {
                                id: busyEq
                                objectName: "chatBusyIndicator"
                                visible: del.isBusy
                                Layout.preferredWidth: 16
                                Layout.preferredHeight: 16
                                Layout.alignment: Qt.AlignVCenter
                                Layout.rightMargin: 2
                                Row {
                                    anchors.centerIn: parent
                                    spacing: 2
                                    Repeater {
                                        model: 3
                                        Rectangle {
                                            id: bar
                                            required property int index
                                            width: 3
                                            height: 14
                                            radius: 1.5
                                            color: Theme.accent
                                            anchors.bottom: parent.bottom
                                            transformOrigin: Item.Bottom
                                            scale: 0.35
                                            SequentialAnimation on scale {
                                                running: del.isBusy && del.visible
                                                loops: Animation.Infinite
                                                PauseAnimation { duration: bar.index * 140 }
                                                NumberAnimation { from: 0.35; to: 1.0; duration: 380; easing.type: Easing.InOutSine }
                                                NumberAnimation { from: 1.0; to: 0.35; duration: 380; easing.type: Easing.InOutSine }
                                                PauseAnimation { duration: (2 - bar.index) * 140 }
                                            }
                                        }
                                    }
                                }
                            }
                            QQC2.ToolButton {
                                id: moreBtn
                                objectName: "chatMoreButton"
                                display: QQC2.AbstractButton.TextOnly
                                text: "⋯"
                                visible: del.rowType === "chat"
                                opacity: del.hovered || del.highlighted || rowMenu.opened ? 1 : 0
                                Behavior on opacity { NumberAnimation { duration: Kirigami.Units.shortDuration } }
                                font.pixelSize: 20
                                implicitWidth: 28
                                implicitHeight: 28
                                QQC2.ToolTip.visible: hovered
                                QQC2.ToolTip.text: qsTr("Chat actions")
                                onClicked: rowMenu.open()
                                Timer {
                                    interval: 200
                                    running: sidebar.previewMenuChatId.length > 0 && sidebar.previewMenuChatId === (del.modelData.id || "")
                                    repeat: false
                                    onTriggered: rowMenu.open()
                                }
                                Connections {
                                    target: sidebar
                                    function onPreviewMenuChatIdChanged() {
                                        if (sidebar.previewMenuChatId.length === 0)
                                            rowMenu.close()
                                    }
                                }
                                QQC2.Menu {
                                    id: rowMenu
                                    objectName: "chatActionsMenu"
                                    // Inset the items so the hover highlight stays inside the rounded menu border.
                                    leftPadding: 6
                                    rightPadding: 6
                                    topPadding: 6
                                    bottomPadding: 6
                                    background: Panel { kind: "menu"; implicitWidth: 190 }
                                    QQC2.MenuItem {
                                        id: archiveItem
                                        leftPadding: 10
                                        rightPadding: 12
                                        objectName: "chatArchiveItem"
                                        text: del.isArchivedChat ? qsTr("Unarchive") : qsTr("Archive")
                                        hoverEnabled: true
                                        background: Rectangle {
                                            radius: 8
                                            color: archiveItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                                                 : archiveItem.hovered ? Theme.popupHover : "transparent"
                                        }
                                        contentItem: RowLayout {
                                            spacing: 12
                                            Image {
                                                Layout.preferredWidth: 22
                                                Layout.preferredHeight: 22
                                                source: del.isArchivedChat
                                                    ? ((typeof unarchiveMenuIconPath !== "undefined") ? unarchiveMenuIconPath : "")
                                                    : ((typeof archiveMenuIconPath !== "undefined") ? archiveMenuIconPath : "")
                                                sourceSize.width: 48
                                                sourceSize.height: 48
                                                fillMode: Image.PreserveAspectFit
                                                smooth: true
                                            }
                                            QQC2.Label {
                                                text: archiveItem.text
                                                color: Theme.popupText
                                                Layout.fillWidth: true
                                                verticalAlignment: Text.AlignVCenter
                                            }
                                        }
                                        onTriggered: {
                                            if (del.isArchivedChat)
                                                backend.unarchiveChat(del.modelData.id)
                                            else
                                                backend.archiveChat(del.modelData.id)
                                        }
                                    }
                                    QQC2.MenuItem {
                                        id: deleteItem
                                        leftPadding: 10
                                        rightPadding: 12
                                        objectName: "chatDeleteItem"
                                        text: qsTr("Delete")
                                        hoverEnabled: true
                                        background: Rectangle {
                                            radius: 8
                                            color: deleteItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                                                 : deleteItem.hovered ? Theme.popupHover : "transparent"
                                        }
                                        contentItem: RowLayout {
                                            spacing: 12
                                            Image {
                                                Layout.preferredWidth: 22
                                                Layout.preferredHeight: 22
                                                source: (typeof deleteMenuIconPath !== "undefined") ? deleteMenuIconPath : ""
                                                sourceSize.width: 48
                                                sourceSize.height: 48
                                                fillMode: Image.PreserveAspectFit
                                                smooth: true
                                            }
                                            QQC2.Label {
                                                text: deleteItem.text
                                                color: "#ff6b73"
                                                Layout.fillWidth: true
                                                verticalAlignment: Text.AlignVCenter
                                            }
                                        }
                                        onTriggered: backend.deleteChat(del.modelData.id)
                                    }
                                }
                            }
                        }
                    }
                    onClicked: {
                        if (del.isProject)
                            backend.toggleProject(del.modelData.projectPath)
                        else if (del.isArchivedSection)
                            backend.toggleArchivedSection()
                        else if (del.rowType === "chat")
                            sidebar.chatRequested(del.modelData.id)
                    }
                }

                Image {
                    id: emptyClock
                    objectName: "emptyClock"
                    anchors.centerIn: parent
                    width: Kirigami.Units.gridUnit * 5
                    height: width
                    visible: chatList.count === 0
                    source: (typeof emptyClockIconPath !== "undefined") ? emptyClockIconPath : ""
                    sourceSize.width: width * 2
                    sourceSize.height: height * 2
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                    asynchronous: false
                    Accessible.role: Accessible.Graphic
                    Accessible.name: qsTr("No conversations yet")
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: Kirigami.Units.smallSpacing
            spacing: Kirigami.Units.smallSpacing
            AnimeIconButton {
                id: settingsBtn
                objectName: "settingsButton"
                text: qsTr("Settings")
                iconSource: (typeof settingsIconPath !== "undefined") ? settingsIconPath : ""
                hoverRotation: 45
                glyphScale: 0.72
                onClicked: settingsPopup.open()
            }
            QQC2.Label {
                id: sidebarModelName
                objectName: "sidebarModelName"
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter | Qt.AlignRight
                horizontalAlignment: Text.AlignRight
                text: backend.currentModel || ""
                elide: Text.ElideLeft
                opacity: 0.55
                font: Theme.smallFont
                QQC2.ToolTip.visible: modelNameHover.hovered && text.length > 0
                QQC2.ToolTip.text: text
                HoverHandler { id: modelNameHover }
                TapHandler { onTapped: settingsPopup.open() }
            }
        }
    }

    ChatSearchPopup { id: searchPopup }
    SettingsPopup { id: settingsPopup }
}
