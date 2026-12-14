import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Compact Bento card for one skill (plugin): anime icon, name, one-line status, on/off switch.
// Clicking the card (not the switch) opens the skill's popup.
Item {
    id: card
    property var plugin: ({})
    property bool previewHover: false
    signal opened()
    Layout.fillWidth: true
    implicitHeight: 66
    objectName: "skillCard_" + (plugin.id || "")

    Panel { kind: "tile"; anchors.fill: parent }
    Rectangle {
        anchors.fill: parent
        radius: 24
        color: "transparent"
        border.width: 1
        border.color: Theme.accent
        opacity: (hover.hovered || card.previewHover) ? 0.9 : 0
        Behavior on opacity { NumberAnimation { duration: 140 } }
    }
    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    MouseArea {
        anchors.fill: parent
        onClicked: card.opened()
        Accessible.role: Accessible.Button
        Accessible.name: card.plugin.name || ""
    }
    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 12
        anchors.rightMargin: 12
        spacing: 10
        Image {
            Layout.preferredWidth: 40
            Layout.preferredHeight: 40
            sourceSize.width: 96
            sourceSize.height: 96
            fillMode: Image.PreserveAspectFit
            smooth: true
            source: card.plugin.icon || ""
            opacity: card.plugin.enabled ? 1 : 0.45
            Behavior on opacity { NumberAnimation { duration: 140 } }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 2
            QQC2.Label {
                text: card.plugin.name || ""
                font.family: Theme.bodyFamily
                font.pixelSize: 15
                font.weight: Font.DemiBold
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            RowLayout {
                spacing: 5
                Layout.fillWidth: true
                Rectangle {
                    Layout.preferredWidth: 6
                    Layout.preferredHeight: 6
                    radius: 3
                    color: !card.plugin.enabled ? Qt.rgba(1, 1, 1, 0.25) : card.plugin.statusOk ? "#5fd38a" : "#e0a34a"
                }
                QQC2.Label {
                    text: card.plugin.enabled ? (card.plugin.status || "") : qsTr("Off")
                    font: Theme.smallFont
                    opacity: 0.6
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
            }
        }
        AppSwitch {
            objectName: "skillSwitch"
            checked: !!card.plugin.enabled
            onToggled: backend.setPluginEnabled(card.plugin.id, checked)
            QQC2.ToolTip.visible: hovered
            QQC2.ToolTip.text: checked ? qsTr("Turn %1 off").arg(card.plugin.name) : qsTr("Turn %1 on").arg(card.plugin.name)
        }
    }
}
