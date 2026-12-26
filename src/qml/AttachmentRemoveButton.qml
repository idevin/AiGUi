import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Small round "×" button on an attached file / audio / folder card in the chat dialog.
// Clicking it removes that attachment from the chat, the saved chat and later requests.
Item {
    id: btn
    property string uid: ""
    property string tip: qsTr("Remove attachment")
    objectName: "attachmentRemove"

    implicitWidth: 22
    implicitHeight: 22

    Rectangle {
        anchors.fill: parent
        radius: width / 2
        color: removeHover.hovered ? Theme.accent : Qt.rgba(1, 1, 1, 0.10)
        border.width: 1
        border.color: removeHover.hovered ? "#ff6b76" : Qt.rgba(1, 1, 1, 0.28)
        Behavior on color { ColorAnimation { duration: 120 } }
    }
    Text {
        anchors.centerIn: parent
        anchors.verticalCenterOffset: -1
        text: "\u00d7"
        color: "#ffffff"
        font.pixelSize: 16
        font.weight: Font.DemiBold
    }
    HoverHandler { id: removeHover; cursorShape: Qt.PointingHandCursor }
    TapHandler {
        acceptedButtons: Qt.LeftButton
        onTapped: if (btn.uid) backend.removeAttachment(btn.uid)
    }
    QQC2.ToolTip.visible: removeHover.hovered
    QQC2.ToolTip.delay: 400
    QQC2.ToolTip.text: btn.tip
}
