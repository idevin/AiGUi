import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Inline generated image: progress, preview, Save and Open.
Rectangle {
    id: card
    property var info: ({})
    property string uid: ""

    readonly property bool busy: info.state === "generating"
    readonly property bool failed: info.state === "error"
    readonly property bool stopped: info.state === "stopped"
    readonly property bool done: info.state === "done" && !!(info.path || info.url)

    implicitHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Kirigami.Units.largeSpacing
    color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.07)
    border.width: 1
    border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.35)

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.smallSpacing * 2

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            Kirigami.Icon {
                source: "folder-image"
                implicitWidth: Kirigami.Units.iconSizes.medium
                implicitHeight: implicitWidth
                SequentialAnimation on scale {
                    running: card.busy
                    loops: Animation.Infinite
                    alwaysRunToEnd: true
                    NumberAnimation { from: 1; to: 1.12; duration: 500; easing.type: Easing.InOutQuad }
                    NumberAnimation { from: 1.12; to: 1; duration: 500; easing.type: Easing.InOutQuad }
                }
            }
            ColumnLayout {
                spacing: 0
                Layout.fillWidth: true
                TextEdit {
                    objectName: "imageCardTitle"
                    text: card.info.prompt || qsTr("Image")
                    font.weight: Font.DemiBold
                    color: Kirigami.Theme.textColor
                    wrapMode: TextEdit.Wrap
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
                            imageTextMenu.target = parent
                            imageTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                        }
                    }
                }
                TextEdit {
                    objectName: "imageCardStatus"
                    color: Kirigami.Theme.textColor
                    text: card.failed ? qsTr("Generation failed")
                        : card.stopped ? qsTr("Stopped")
                        : card.done ? [card.info.label || card.info.model || "",
                                       (card.info.width && card.info.height) ? (card.info.width + "×" + card.info.height) : "",
                                       card.info.steps ? qsTr("%1 steps").arg(card.info.steps) : "",
                                       (card.info.elapsed_s > 0) ? qsTr("%1 s").arg(Number(card.info.elapsed_s).toFixed(1)) : ""
                                      ].filter(x => x).join(" · ")
                        : (card.info.stage || qsTr("Generating…"))
                    font: Theme.smallFont
                    opacity: 0.7
                    wrapMode: TextEdit.Wrap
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
                            imageTextMenu.target = parent
                            imageTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                        }
                    }
                }
            }
        }

        QQC2.ProgressBar {
            visible: card.busy
            Layout.fillWidth: true
            from: 0
            to: 1
            value: Number(card.info.progress || 0)
            indeterminate: Number(card.info.progress || 0) < 0.05
        }

        RowLayout {
            objectName: "imageCardStopRow"
            // Shown for the whole generation, from the first "Starting" frame.
            visible: card.busy
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            AnimeIconButton {
                objectName: "imageCardStop"
                buttonSize: Math.round(Kirigami.Units.gridUnit * 1.2)
                glyphScale: 0.62
                iconSource: (typeof sendStopIconPath !== "undefined") ? sendStopIconPath : ""
                text: qsTr("Stop")
                onClicked: backend.stop()
            }
        }

        TextEdit {
            objectName: "imageCardError"
            visible: card.failed && !!(card.info.error)
            text: card.info.error || ""
            wrapMode: TextEdit.Wrap
            color: Kirigami.Theme.negativeTextColor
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
                    imageTextMenu.target = parent
                    imageTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                }
            }
        }

        Image {
            id: preview
            visible: card.done
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(
                implicitHeight || 1,
                Math.max(Kirigami.Units.gridUnit * 12, parent.width * ((card.info.height || 1) / (card.info.width || 1)))
            )
            Layout.maximumHeight: Kirigami.Units.gridUnit * 28
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            smooth: true
            cache: false
            source: card.info.url || (card.info.path ? Qt.resolvedUrl("file://" + card.info.path) : "")
        }

        RowLayout {
            visible: card.done
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            AppButton {
                text: qsTr("Save")
                icon.name: "document-save"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: saveDialog.open()
            }
            AppButton {
                text: qsTr("Open")
                icon.name: "document-open"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: backend.openFile(card.info.path)
            }
            Item { Layout.fillWidth: true }
        }
    }

    RememberedFileDialog {
        directoryPurpose: "save_image"
        id: saveDialog
        title: qsTr("Save image")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("PNG image (*.png)"), qsTr("All files (*)")]
        defaultSuffix: "png"
        suggestedName: card.info.path ? String(card.info.path).split("/").pop() : "image.png"
        onAccepted: backend.saveFileAs(card.info.path, selectedFile)
    }

    // Right-click menu for the selectable text blocks (same look as the chat message menu).
    QQC2.Menu {
        id: imageTextMenu
        objectName: "imageTextMenu"
        property var target: null
        leftPadding: 6
        rightPadding: 6
        topPadding: 6
        bottomPadding: 6
        background: Panel { kind: "menu"; implicitWidth: 160 }
        QQC2.MenuItem {
            id: imageCopyItem
            objectName: "imageCopyItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Copy")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: imageCopyItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : imageCopyItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: imageCopyItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = imageTextMenu.target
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
            id: imageSelectAllItem
            objectName: "imageSelectAllItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Select All")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: imageSelectAllItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : imageSelectAllItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: imageSelectAllItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = imageTextMenu.target
                if (!t) return
                t.forceActiveFocus()
                t.selectAll()
            }
        }
    }
}
