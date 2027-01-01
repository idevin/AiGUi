import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

QQC2.AbstractButton {
    id: ctl
    property bool active: false
    property string glyph: ""
    implicitWidth: 28
    implicitHeight: 28
    Layout.preferredWidth: 28
    Layout.minimumWidth: 28
    Layout.maximumWidth: 28
    Layout.preferredHeight: 28
    Layout.minimumHeight: 28
    Layout.maximumHeight: 28
    padding: 0
    hoverEnabled: true
    Accessible.name: text
    Accessible.role: Accessible.Button
    background: Rectangle {
        radius: width / 2
        color: ctl.active ? Theme.accent : (ctl.down || ctl.hovered ? Theme.hover : "#2b2b30")
        border.width: 1
        border.color: ctl.active ? Theme.accent : (ctl.visualFocus ? "#fcfcfc" : Qt.rgba(1, 1, 1, 0.14))
    }
    contentItem: Item {
        StemGlyph {
            anchors.centerIn: parent
            width: 12
            height: 12
            visible: ctl.glyph.length > 0
            kind: ctl.glyph || "play"
        }
        QQC2.Label {
            anchors.centerIn: parent
            visible: ctl.glyph.length === 0
            text: ctl.text
            color: "#fcfcfc"
            font.weight: Font.Bold
            font.pixelSize: 11
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }

}
