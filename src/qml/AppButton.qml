import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Bento button: rounded graphite chip; primary = crimson fill.
QQC2.Button {
    id: b
    property bool primary: false
    implicitHeight: 34
    leftPadding: 16
    rightPadding: 16
    hoverEnabled: true
    background: Rectangle {
        radius: 12
        color: b.primary ? (b.down ? Theme.accentHover : b.hovered ? Qt.lighter(Theme.accent, 1.08) : Theme.accent)
                         : (b.down ? Qt.rgba(1, 1, 1, 0.14) : b.hovered ? Theme.hover : Theme.chip)
        border.width: b.primary ? 0 : 1
        border.color: Theme.hairlineStrong
        opacity: b.enabled ? 1 : 0.45
        Behavior on color { ColorAnimation { duration: 120 } }
    }
    contentItem: Item {
        implicitWidth: row.implicitWidth
        implicitHeight: row.implicitHeight
        Row {
            id: row
            spacing: 6
            anchors.centerIn: parent
            Kirigami.Icon {
                visible: b.icon.name.length > 0
                source: b.icon.name
                width: 16; height: 16
                anchors.verticalCenter: parent.verticalCenter
                color: "#ffffff"
            }
            QQC2.Label {
                text: b.text
                anchors.verticalCenter: parent.verticalCenter
                color: "#ffffff"
                opacity: b.enabled ? 1 : 0.5
                font.weight: b.primary ? Font.DemiBold : Font.Normal
            }
        }
    }
}
