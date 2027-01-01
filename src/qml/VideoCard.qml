import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Inline generated / edited video: progress, poster with Play, metadata, Play and Save as…
Rectangle {
    id: card
    objectName: "videoCard"
    property var info: ({})
    property string uid: ""

    readonly property bool busy: info.state === "generating"
    readonly property bool failed: info.state === "error"
    readonly property bool stopped: info.state === "stopped"
    readonly property bool done: info.state === "done" && !!(info.path)

    implicitHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Kirigami.Units.largeSpacing
    color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.07)
    border.width: 1
    border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.35)

    function durationText(d) {
        d = Number(d || 0)
        if (d <= 0) return ""
        const m = Math.floor(d / 60)
        const s = d - m * 60
        return m + ":" + (s < 10 ? "0" : "") + s.toFixed(1)
    }

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.smallSpacing * 2

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            Kirigami.Icon {
                source: "video-x-generic"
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
                    id: videoCardTitle
                    objectName: "videoCardTitle"
                    text: card.info.prompt || qsTr("Video")
                    font.weight: Font.DemiBold
                    color: Kirigami.Theme.textColor
                    wrapMode: TextEdit.Wrap
                    Layout.fillWidth: true
                    // Keep the title to two lines like the former elided label; the full text stays selectable (Select All, Ctrl+C).
                    clip: lineCount > 2
                    readonly property real twoLineHeight: lineCount > 0 ? contentHeight / lineCount * 2 : implicitHeight
                    Layout.preferredHeight: lineCount > 2 ? twoLineHeight : implicitHeight
                    Layout.maximumHeight: lineCount > 2 ? twoLineHeight : implicitHeight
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
                            videoTextMenu.target = parent
                            videoTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                        }
                    }
                    QQC2.Label {
                        visible: videoCardTitle.lineCount > 2
                        text: "\u2026"
                        font: videoCardTitle.font
                        color: videoCardTitle.color
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        leftPadding: 2
                        background: Rectangle { color: card.color }
                    }
                }
                TextEdit {
                    objectName: "videoCardStatus"
                    color: Kirigami.Theme.textColor
                    text: card.failed ? qsTr("Video generation failed")
                        : card.stopped ? qsTr("Stopped")
                        : card.done ? [card.info.modeLabel || "", card.info.label || "",
                                       card.info.scenes > 0 ? qsTr("%1 scenes").arg(card.info.scenes) : "",
                                       card.info.style && card.info.mode !== "edit" ? card.info.style : "",
                                       (card.info.width && card.info.height) ? (card.info.width + "×" + card.info.height) : "",
                                       card.durationText(card.info.duration),
                                       (card.info.elapsed_s > 0) ? qsTr("%1 s").arg(Number(card.info.elapsed_s).toFixed(0)) : "",
                                       card.info.durationNote || ""
                                      ].filter(x => x).join(" · ")
                        : (card.info.stage || qsTr("Generating video…"))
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
                            videoTextMenu.target = parent
                            videoTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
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
            visible: card.busy
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            AnimeIconButton {
                objectName: "videoCardStop"
                buttonSize: Math.round(Kirigami.Units.gridUnit * 1.2)
                glyphScale: 0.62
                iconSource: (typeof sendStopIconPath !== "undefined") ? sendStopIconPath : ""
                text: qsTr("Stop")
                onClicked: backend.stop()
            }
        }

        TextEdit {
            objectName: "videoCardError"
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
                    videoTextMenu.target = parent
                    videoTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                }
            }
        }

        Item {
            id: posterBox
            visible: card.done
            Layout.fillWidth: true
            readonly property real ratio: (card.info.width > 0 && card.info.height > 0) ? card.info.height / card.info.width : 9 / 16
            Layout.preferredHeight: Math.min(parent.width * ratio, Kirigami.Units.gridUnit * 22)
            Layout.maximumHeight: Kirigami.Units.gridUnit * 22

            Rectangle {
                anchors.fill: parent
                radius: Kirigami.Units.largeSpacing * 0.75
                color: "#000000"
                clip: true
                Image {
                    anchors.fill: parent
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    source: card.info.posterUrl || ""
                }
            }
            Rectangle {
                anchors.centerIn: parent
                width: 56
                height: 56
                radius: 28
                color: playMouse.containsMouse ? Theme.accent : Qt.rgba(0, 0, 0, 0.55)
                border.width: 2
                border.color: Qt.rgba(1, 1, 1, 0.85)
                Behavior on color { ColorAnimation { duration: 150 } }
                Canvas {
                    anchors.fill: parent
                    onPaint: {
                        const ctx = getContext("2d")
                        ctx.reset()
                        ctx.fillStyle = "#ffffff"
                        ctx.beginPath()
                        ctx.moveTo(width * 0.40, height * 0.30)
                        ctx.lineTo(width * 0.72, height * 0.50)
                        ctx.lineTo(width * 0.40, height * 0.70)
                        ctx.closePath()
                        ctx.fill()
                    }
                }
            }
            Rectangle {
                visible: card.durationText(card.info.duration).length > 0
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.margins: 8
                radius: 6
                color: Qt.rgba(0, 0, 0, 0.6)
                width: durLabel.implicitWidth + 12
                height: durLabel.implicitHeight + 4
                QQC2.Label {
                    id: durLabel
                    anchors.centerIn: parent
                    text: card.durationText(card.info.duration)
                    color: "#ffffff"
                    font: Theme.smallFont
                }
            }
            MouseArea {
                id: playMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: backend.openFile(card.info.path)
            }
        }

        ColumnLayout {
            id: scenarioInfo
            visible: !!(card.info.scenario) && !card.failed
            Layout.fillWidth: true
            spacing: 2
            property bool expanded: false
            QQC2.Label {
                color: Kirigami.Theme.textColor
                objectName: "videoScenarioToggle"
                text: (scenarioInfo.expanded ? "▾ " : "▸ ") + qsTr("Scenario")
                font: Theme.smallFont
                opacity: 0.65
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: scenarioInfo.expanded = !scenarioInfo.expanded
                }
            }
            TextEdit {
                objectName: "videoScenarioText"
                color: Kirigami.Theme.textColor
                visible: scenarioInfo.expanded
                text: card.info.scenario || ""
                font: Theme.smallFont
                opacity: 0.8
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
            }
        }

        ColumnLayout {
            id: promptInfo
            visible: card.done && !!(card.info.sentPrompt || card.info.enhancedPrompt)
            Layout.fillWidth: true
            spacing: 2
            property bool expanded: false
            QQC2.Label {
                color: Kirigami.Theme.textColor
                objectName: "videoPromptToggle"
                text: (promptInfo.expanded ? "▾ " : "▸ ") + (card.info.enhanced ? qsTr("Enhanced prompt") : qsTr("Prompt sent to the model"))
                font: Theme.smallFont
                opacity: 0.65
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: promptInfo.expanded = !promptInfo.expanded
                }
            }
            TextEdit {
                objectName: "videoEnhancedPrompt"
                color: Kirigami.Theme.textColor
                visible: promptInfo.expanded
                text: card.info.enhancedPrompt || card.info.sentPrompt || ""
                font: Theme.smallFont
                opacity: 0.8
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
                        videoTextMenu.target = parent
                        videoTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                    }
                }
            }
            TextEdit {
                objectName: "videoOriginalPrompt"
                color: Kirigami.Theme.textColor
                visible: promptInfo.expanded && !!card.info.enhanced && !!(card.info.originalPrompt)
                         && card.info.originalPrompt !== card.info.enhancedPrompt
                text: qsTr("Original: %1").arg(card.info.originalPrompt || "")
                font: Theme.smallFont
                opacity: 0.5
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
                        videoTextMenu.target = parent
                        videoTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                    }
                }
            }
        }

        TextEdit {
            objectName: "videoCardPath"
            color: Kirigami.Theme.textColor
            visible: card.done
            text: card.info.path || ""
            font: Theme.smallFont
            opacity: 0.5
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
                    videoTextMenu.target = parent
                    videoTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                }
            }
        }

        RowLayout {
            visible: card.done
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            AppButton {
                text: qsTr("Play")
                icon.name: "media-playback-start"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: backend.openFile(card.info.path)
            }
            AppButton {
                text: qsTr("Save as…")
                icon.name: "document-save"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: saveDialog.open()
            }
            Item { Layout.fillWidth: true }
        }
    }

    RememberedFileDialog {
        directoryPurpose: "save_video"
        id: saveDialog
        title: qsTr("Save video")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("MP4 video (*.mp4)"), qsTr("All files (*)")]
        defaultSuffix: "mp4"
        suggestedName: card.info.path ? String(card.info.path).split("/").pop() : "video.mp4"
        onAccepted: backend.saveFileAs(card.info.path, selectedFile)
    }
    // Right-click menu for the selectable text blocks (same look as the chat message menu).
    QQC2.Menu {
        id: videoTextMenu
        objectName: "videoTextMenu"
        property var target: null
        leftPadding: 6
        rightPadding: 6
        topPadding: 6
        bottomPadding: 6
        background: Panel { kind: "menu"; implicitWidth: 160 }
        QQC2.MenuItem {
            id: videoCopyItem
            objectName: "videoCopyItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Copy")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: videoCopyItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : videoCopyItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: videoCopyItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = videoTextMenu.target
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
            id: videoSelectAllItem
            objectName: "videoSelectAllItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Select All")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: videoSelectAllItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : videoSelectAllItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: videoSelectAllItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = videoTextMenu.target
                if (!t) return
                t.forceActiveFocus()
                t.selectAll()
            }
        }
    }
}
