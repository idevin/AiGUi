import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

AppButton {
    id: action
    property string glyph: ""
    leftPadding: 12
    rightPadding: 12
    contentItem: Item {
        implicitWidth: actionRow.implicitWidth
        implicitHeight: Math.max(16, actionRow.implicitHeight)
        Row {
            id: actionRow
            anchors.centerIn: parent
            spacing: 6
            StemGlyph {
                width: 16
                height: 16
                anchors.verticalCenter: parent.verticalCenter
                kind: action.glyph
            }
            QQC2.Label {
                anchors.verticalCenter: parent.verticalCenter
                text: action.text
                color: "#fcfcfc"
                font.weight: action.primary ? Font.DemiBold : Font.Normal
            }
        }
    }

}
