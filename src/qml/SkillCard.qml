import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Effects
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Small round icon button for one skill (plugin): the anime icon only, no label, no switch.
// Left click turns the add-on on or off; right click opens its settings.
// On: full colour with a crimson ring and a soft glow. Off: dimmed and desaturated, no ring.
Item {
    id: card
    property var plugin: ({})
    property bool previewHover: false
    signal settingsRequested()
    readonly property bool on: !!plugin.enabled
    readonly property bool lit: hover.hovered || card.previewHover
    objectName: "skillIcon_" + (plugin.id || "")

    implicitWidth: 44
    implicitHeight: 44
    Layout.preferredWidth: 44
    Layout.preferredHeight: 44

    // soft crimson glow behind the ring while the skill is on
    Rectangle {
        anchors.centerIn: parent
        width: parent.width + 8
        height: width
        radius: width / 2
        color: "transparent"
        border.width: 4
        border.color: Theme.accent
        opacity: card.on ? (card.lit ? 0.55 : 0.32) : 0
        Behavior on opacity { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    }
    Rectangle {
        anchors.fill: parent
        radius: width / 2
        color: card.lit ? Qt.rgba(1, 1, 1, 0.09) : Qt.rgba(1, 1, 1, 0.04)
        border.width: card.on ? 2 : 1
        border.color: card.on ? Theme.accent : (card.lit ? Qt.rgba(1, 1, 1, 0.22) : Qt.rgba(1, 1, 1, 0.10))
        Behavior on color { ColorAnimation { duration: 180 } }
        Behavior on border.color { ColorAnimation { duration: 180 } }
    }

    Item {
        id: iconBox
        anchors.centerIn: parent
        width: 32
        height: 32
        scale: mouse.pressed ? 0.9 : (card.lit ? 1.06 : 1)
        Behavior on scale { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
        Image {
            id: icon
            anchors.fill: parent
            sourceSize.width: 96
            sourceSize.height: 96
            fillMode: Image.PreserveAspectFit
            smooth: true
            source: card.plugin.icon || ""
            visible: false
        }
        MultiEffect {
            anchors.fill: icon
            source: icon
            saturation: card.on ? 0 : -1
            brightness: card.on ? 0 : -0.15
            opacity: card.on ? 1 : 0.4
            Behavior on saturation { NumberAnimation { duration: 180 } }
            Behavior on opacity { NumberAnimation { duration: 180 } }
        }
    }

    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    MouseArea {
        id: mouse
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        onClicked: (e) => {
            if (e.button === Qt.RightButton)
                card.settingsRequested()
            else
                backend.setPluginEnabled(card.plugin.id, !card.on)
        }
        Accessible.role: Accessible.Button
        Accessible.name: card.plugin.name || ""
    }
    QQC2.ToolTip.visible: hover.hovered
    QQC2.ToolTip.delay: 400
    QQC2.ToolTip.text: {
        const name = card.plugin.name || ""
        const st = card.on ? (card.plugin.status || "") : qsTr("Off")
        return st.length > 0 ? name + " · " + st : name
    }
}
