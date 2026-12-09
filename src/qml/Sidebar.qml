import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Rectangle {
    id: sidebar
    signal chatRequested(string cid)
    signal newChatRequested()

    Kirigami.Theme.colorSet: Kirigami.Theme.View
    Kirigami.Theme.inherit: false
    color: Kirigami.Theme.backgroundColor
    clip: true

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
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
                spacing: 2
                clip: true
                boundsBehavior: Flickable.StopAtBounds

                delegate: QQC2.ItemDelegate {
                    id: del
                    required property var modelData
                    required property int index
                    readonly property string rowType: modelData.rowType || "chat"
                    readonly property bool isSection: rowType === "section"
                    readonly property bool isProject: rowType === "project"
                    width: ListView.view.width
                    highlighted: rowType === "chat" && modelData.id === backend.currentChatId
                    hoverEnabled: rowType !== "section"
                    opacity: 0
                    Component.onCompleted: appear.start()
                    NumberAnimation on opacity { id: appear; running: false; to: 1; duration: Kirigami.Units.longDuration }

                    contentItem: Item {
                        implicitHeight: del.isSection ? sectionLabel.implicitHeight + 6
                                      : del.isProject ? projectRow.implicitHeight
                                      : chatRow.implicitHeight

                        QQC2.Label {
                            id: sectionLabel
                            visible: del.isSection
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            text: del.modelData.title || ""
                            font: Kirigami.Theme.smallFont
                            opacity: 0.45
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
                            visible: !del.isSection && !del.isProject
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.leftMargin: del.modelData.nested ? 28 : 0
                            spacing: Kirigami.Units.smallSpacing
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0
                                QQC2.Label {
                                    text: del.modelData.title || ""
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                    font.weight: del.highlighted ? Font.DemiBold : Font.Normal
                                }
                                QQC2.Label {
                                    text: del.modelData.when || ""
                                    opacity: 0.6
                                    font: Kirigami.Theme.smallFont
                                }
                            }
                            QQC2.ToolButton {
                                icon.name: "edit-delete"
                                display: QQC2.AbstractButton.IconOnly
                                text: qsTr("Delete chat")
                                visible: del.rowType === "chat"
                                opacity: del.hovered || del.highlighted ? 1 : 0
                                Behavior on opacity { NumberAnimation { duration: Kirigami.Units.shortDuration } }
                                QQC2.ToolTip.visible: hovered
                                QQC2.ToolTip.text: text
                                onClicked: backend.deleteChat(del.modelData.id)
                            }
                        }
                    }
                    onClicked: {
                        if (del.isProject)
                            backend.toggleProject(del.modelData.projectPath)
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
                font: Kirigami.Theme.smallFont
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
