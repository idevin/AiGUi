import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Bento switch: a rounded graphite track that turns crimson (Theme.accent) when on,
// with a soft white knob. Replaces the stock KDE indicator.
QQC2.Switch {
    id: sw
    hoverEnabled: true
    spacing: 10
    padding: 2

    indicator: Item {
        implicitWidth: 42
        implicitHeight: 24
        x: sw.leftPadding
        y: sw.topPadding + Math.round((sw.availableHeight - height) / 2)

        Rectangle {
            id: track
            anchors.fill: parent
            radius: height / 2
            color: sw.checked ? (sw.hovered ? Qt.lighter(Theme.accent, 1.08) : Theme.accent) : Theme.hover
            border.width: 1
            border.color: sw.checked ? Qt.rgba(1, 1, 1, 0.10) : (sw.hovered ? Qt.rgba(1, 1, 1, 0.22) : Theme.hairlineStrong)
            opacity: sw.enabled ? 1 : 0.45
            Behavior on color { ColorAnimation { duration: 160 } }
            Behavior on border.color { ColorAnimation { duration: 160 } }
        }
        Rectangle {
            id: knob
            width: 18
            height: 18
            radius: 9
            y: 3
            x: sw.checked ? parent.width - width - 3 : 3
            color: sw.checked ? "#ffffff" : "#c9c9cf"
            opacity: sw.enabled ? 1 : 0.6
            Behavior on x { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
            Behavior on color { ColorAnimation { duration: 160 } }
        }
        // focus ring
        Rectangle {
            anchors.fill: parent
            anchors.margins: -3
            radius: height / 2
            color: "transparent"
            border.width: 2
            border.color: Theme.accent
            visible: sw.visualFocus
        }
    }

    contentItem: QQC2.Label {
        leftPadding: sw.indicator.width + sw.spacing
        text: sw.text
        font: sw.font
        color: Kirigami.Theme.textColor
        opacity: sw.enabled ? 1 : 0.5
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
}
