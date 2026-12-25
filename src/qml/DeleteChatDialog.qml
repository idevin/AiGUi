import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Confirmation shown before a chat is staged for deletion ("Delete chat?").
QQC2.Popup {
    id: dlg
    objectName: "deleteChatDialog"
    property string chatId: ""
    property string chatTitle: ""
    signal confirmed(string cid)
    modal: true
    focus: true
    anchors.centerIn: parent
    parent: QQC2.Overlay.overlay
    closePolicy: QQC2.Popup.CloseOnEscape | QQC2.Popup.CloseOnPressOutside
    padding: 22
    width: Math.min(400, (parent ? parent.width : 400) - 40)

    background: Panel { kind: "dialog" }
    QQC2.Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }

    function ask(cid, title) {
        chatId = cid || ""
        chatTitle = title || ""
        open()
        cancelBtn.forceActiveFocus()
    }
    function confirmDelete() {
        const cid = chatId
        chatId = ""
        close()
        if (cid.length > 0)
            confirmed(cid)
    }

    Shortcut {
        sequences: ["Return", "Enter", "Delete"]
        enabled: dlg.opened
        context: Qt.WindowShortcut
        onActivated: dlg.confirmDelete()
    }
    Shortcut {
        sequence: "Escape"
        enabled: dlg.opened
        context: Qt.WindowShortcut
        onActivated: dlg.close()
    }

    contentItem: ColumnLayout {
        spacing: 14

        QQC2.Label {
            objectName: "deleteChatDialogTitle"
            text: qsTr("Delete chat?")
            font.family: Theme.bodyFamily
            font.pixelSize: 18
            font.weight: Font.DemiBold
            color: Theme.popupText
            Layout.fillWidth: true
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: chatName.implicitHeight + 18
            radius: 12
            color: Qt.rgba(1, 1, 1, 0.04)
            border.width: 1
            border.color: Theme.hairline
            QQC2.Label {
                id: chatName
                objectName: "deleteChatDialogName"
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 12
                anchors.rightMargin: 12
                text: dlg.chatTitle.length > 0 ? dlg.chatTitle : qsTr("Untitled")
                elide: Text.ElideRight
                color: Theme.popupText
                font.weight: Font.Medium
            }
        }

        QQC2.Label {
            text: qsTr("The chat will be removed. You can undo this for a few seconds.")
            wrapMode: Text.WordWrap
            color: Theme.popupText
            opacity: 0.7
            Layout.fillWidth: true
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 4
            spacing: 10
            Item { Layout.fillWidth: true }
            AppButton {
                id: cancelBtn
                objectName: "deleteChatCancelButton"
                text: qsTr("Cancel")
                onClicked: dlg.close()
            }
            AppButton {
                id: confirmBtn
                objectName: "deleteChatConfirmButton"
                text: qsTr("Delete")
                primary: true
                onClicked: dlg.confirmDelete()
            }
        }
    }
}
