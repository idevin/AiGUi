import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// A text, code or image file attached from the File picker.
Rectangle {
    id: card
    property var info: ({})
    property string uid: ""

    implicitHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Kirigami.Units.largeSpacing * 1.5
    color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.18)
    border.width: 1
    border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.45)

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            Kirigami.Icon {
                source: (card.info.fileKind || "") === "image" ? "image-x-generic" : "text-x-generic"
                implicitWidth: Kirigami.Units.iconSizes.smallMedium
                implicitHeight: implicitWidth
            }
            ColumnLayout {
                spacing: 0
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                TextEdit {
                    objectName: "fileCardTitle"
                    text: card.info.file || qsTr("File")
                    font.weight: Font.DemiBold
                    color: Kirigami.Theme.textColor
                    wrapMode: TextEdit.NoWrap
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    clip: contentWidth > width
                    readOnly: true
                    selectByMouse: true
                    selectByKeyboard: true
                    persistentSelection: true
                    activeFocusOnPress: true
                    padding: 0
                    textFormat: TextEdit.PlainText
                    selectionColor: Theme.accent
                    selectedTextColor: "#ffffff"
                    HoverHandler { cursorShape: Qt.IBeamCursor }
                    TapHandler {
                        acceptedButtons: Qt.RightButton
                        onTapped: (eventPoint) => {
                            fileTextMenu.target = parent
                            fileTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                        }
                    }
                }
                TextEdit {
                    objectName: "fileCardMeta"
                    color: Kirigami.Theme.textColor
                    text: {
                        const kind = card.info.fileKind || "file"
                        const kb = Number(card.info.size_kb || 0)
                        const size = kb >= 1024 ? (kb / 1024).toFixed(1) + " MB" : kb.toFixed(1) + " KB"
                        return kind + " · " + size
                    }
                    font: Theme.smallFont
                    opacity: 0.7
                    Layout.fillWidth: true
                    readOnly: true
                    selectByMouse: true
                    selectByKeyboard: true
                    persistentSelection: true
                    activeFocusOnPress: true
                    padding: 0
                    textFormat: TextEdit.PlainText
                    selectionColor: Theme.accent
                    selectedTextColor: "#ffffff"
                    HoverHandler { cursorShape: Qt.IBeamCursor }
                    TapHandler {
                        acceptedButtons: Qt.RightButton
                        onTapped: (eventPoint) => {
                            fileTextMenu.target = parent
                            fileTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                        }
                    }
                }
            }
            QQC2.Label {
                id: openLink
                objectName: "fileCardOpen"
                visible: !!(card.info.path)
                text: qsTr("Open")
                font.family: Theme.defaultFont.family; font.pixelSize: Theme.defaultFont.pixelSize
                font.underline: openHover.hovered
                color: openHover.hovered ? "#ff8a92" : "#ff6b76"
                Layout.alignment: Qt.AlignVCenter
                Layout.leftMargin: Kirigami.Units.smallSpacing
                HoverHandler { id: openHover; cursorShape: Qt.PointingHandCursor }
                TapHandler {
                    acceptedButtons: Qt.LeftButton
                    cursorShape: Qt.PointingHandCursor
                    onTapped: backend.openFile(card.info.path)
                }
                QQC2.ToolTip.visible: openHover.hovered
                QQC2.ToolTip.delay: 500
                QQC2.ToolTip.text: qsTr("Open with the default application")
            }
            AttachmentRemoveButton {
                id: fileRemove
                objectName: "fileCardRemove"
                uid: card.uid
                tip: qsTr("Remove attachment")
                Layout.alignment: Qt.AlignVCenter
                Layout.leftMargin: Kirigami.Units.smallSpacing
            }
        }

        Image {
            visible: (card.info.fileKind || "") === "image" && !!(card.info.path)
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? Math.min(280, implicitHeight) : 0
            source: visible ? ("file://" + card.info.path) : ""
            fillMode: Image.PreserveAspectFit
            asynchronous: true
        }
    }

    // Right-click menu for the selectable text blocks (same look as the chat message menu).
    QQC2.Menu {
        id: fileTextMenu
        objectName: "fileTextMenu"
        property var target: null
        leftPadding: 6
        rightPadding: 6
        topPadding: 6
        bottomPadding: 6
        background: Panel { kind: "menu"; implicitWidth: 160 }
        QQC2.MenuItem {
            id: fileCopyItem
            objectName: "fileCopyItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Copy")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: fileCopyItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : fileCopyItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: fileCopyItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = fileTextMenu.target
                if (!t) return
                if (t.selectedText.length > 0) {
                    t.copy()
                } else {
                    t.selectAll()
                    t.copy()
                    t.deselect()
                }
            }
        }
        QQC2.MenuItem {
            id: fileSelectAllItem
            objectName: "fileSelectAllItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Select All")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: fileSelectAllItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : fileSelectAllItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: fileSelectAllItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = fileTextMenu.target
                if (!t) return
                t.forceActiveFocus()
                t.selectAll()
            }
        }
    }
}
