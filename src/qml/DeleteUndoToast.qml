import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Bottom banner shown while a deleted chat can still be restored with Undo.
Item {
    id: toast
    objectName: "deleteUndoToast"
    readonly property bool active: (backend.pendingDeleteId || "").length > 0
    readonly property int durationMs: backend.deleteUndoMs || 10000
    visible: active || opacity > 0
    opacity: active ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: 160 } }

    property real remaining: 1
    onActiveChanged: {
        countdown.stop()
        if (active) {
            remaining = 1
            countdown.start()
        }
    }
    Connections {
        target: backend
        function onPendingDeleteChanged() {
            // A second deletion restarts the countdown for the new chat.
            if (toast.active) {
                countdown.stop()
                toast.remaining = 1
                countdown.start()
            }
        }
    }
    NumberAnimation {
        id: countdown
        target: toast
        property: "remaining"
        from: 1
        to: 0
        duration: toast.durationMs
        easing.type: Easing.Linear
    }

    implicitWidth: Math.min(520, row.implicitWidth + 28)
    implicitHeight: 52

    Panel { kind: "dialog"; anchors.fill: parent }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 1
        spacing: 0

        RowLayout {
            id: row
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: 16
            Layout.rightMargin: 8
            spacing: 12

            Rectangle {
                Layout.preferredWidth: 8
                Layout.preferredHeight: 8
                radius: 4
                color: Theme.accent
            }
            QQC2.Label {
                objectName: "deleteUndoText"
                Layout.fillWidth: true
                Layout.maximumWidth: 320
                text: qsTr("Chat deleted — \"%1\"").arg(backend.pendingDeleteTitle || qsTr("Untitled"))
                elide: Text.ElideRight
                color: Theme.popupText
            }
            QQC2.Button {
                id: undoBtn
                objectName: "deleteUndoButton"
                text: qsTr("Undo")
                hoverEnabled: true
                implicitHeight: 32
                leftPadding: 14
                rightPadding: 14
                background: Rectangle {
                    radius: 10
                    color: undoBtn.down ? Qt.rgba(0.776, 0.180, 0.227, 0.45)
                         : undoBtn.hovered ? Qt.rgba(0.776, 0.180, 0.227, 0.28) : Qt.rgba(0.776, 0.180, 0.227, 0.16)
                    border.width: 1
                    border.color: Qt.rgba(0.776, 0.180, 0.227, 0.7)
                }
                contentItem: QQC2.Label {
                    text: undoBtn.text
                    color: "#ff6b73"
                    font.weight: Font.DemiBold
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                onClicked: backend.undoDeleteChat()
            }
            QQC2.ToolButton {
                id: dismissBtn
                objectName: "deleteUndoDismissButton"
                text: "×"
                hoverEnabled: true
                implicitWidth: 30
                implicitHeight: 30
                font.pixelSize: 18
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: qsTr("Dismiss")
                background: Rectangle {
                    radius: 9
                    color: dismissBtn.hovered ? Theme.hover : "transparent"
                }
                contentItem: QQC2.Label {
                    text: dismissBtn.text
                    color: Theme.popupText
                    opacity: 0.7
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                onClicked: backend.commitPendingDelete()
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 3
            Layout.leftMargin: 14
            Layout.rightMargin: 14
            Layout.bottomMargin: 4
            Rectangle {
                anchors.fill: parent
                radius: 1.5
                color: Qt.rgba(1, 1, 1, 0.06)
            }
            Rectangle {
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: parent.width * toast.remaining
                radius: 1.5
                color: Theme.accent
                opacity: 0.85
            }
        }
    }
}
