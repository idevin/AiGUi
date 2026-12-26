import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

Rectangle {
    id: tile
    property string title
    property string value
    property string hint
    property int level: 0   // 0 normal, 1 warning, 2 problem
    implicitWidth: Kirigami.Units.gridUnit * 7.5
    implicitHeight: col.implicitHeight + Kirigami.Units.smallSpacing * 2
    radius: Kirigami.Units.smallSpacing * 1.5
    color: level === 2 ? Qt.rgba(Kirigami.Theme.negativeTextColor.r, Kirigami.Theme.negativeTextColor.g, Kirigami.Theme.negativeTextColor.b, 0.15)
         : level === 1 ? Qt.rgba(Kirigami.Theme.neutralTextColor.r, Kirigami.Theme.neutralTextColor.g, Kirigami.Theme.neutralTextColor.b, 0.15)
         : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.06)
    QQC2.ToolTip.visible: hint.length > 0 && hover.hovered
    QQC2.ToolTip.text: hint
    HoverHandler { id: hover }
    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: Kirigami.Units.smallSpacing
        spacing: 0
        QQC2.Label { text: tile.title; font: Theme.smallFont; opacity: 0.7; elide: Text.ElideRight; Layout.fillWidth: true
            color: Kirigami.Theme.textColor }
        QQC2.Label { text: tile.value; font.weight: Font.DemiBold; font.pointSize: Theme.defaultFont.pointSize * 1.15; elide: Text.ElideRight; Layout.fillWidth: true
            color: Kirigami.Theme.textColor }
    }
}
