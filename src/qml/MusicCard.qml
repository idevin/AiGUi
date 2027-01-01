import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Inline generated / remixed / processed music: progress with Stop, metadata, Play and Save as… (mp3 / wav).
Rectangle {
    id: card
    objectName: "musicCard"
    property var info: ({})
    property string uid: ""

    readonly property bool busy: info.state === "generating"
    readonly property bool failed: info.state === "error"
    readonly property bool stopped: info.state === "stopped"
    readonly property bool done: info.state === "done" && !!(info.path)
    readonly property string fileName: info.path ? String(info.path).split("/").pop() : ""

    implicitHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Kirigami.Units.largeSpacing
    clip: true
    color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.07)
    border.width: 1
    border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.35)

    function durationText(d) {
        d = Number(d || 0)
        if (d <= 0) return ""
        const m = Math.floor(d / 60)
        const s = Math.round(d - m * 60)
        return m + ":" + (s < 10 ? "0" : "") + s
    }

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
        Layout.minimumWidth: 0
        spacing: Kirigami.Units.smallSpacing * 2

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing * 2
            Rectangle {
                Layout.preferredWidth: 40
                Layout.preferredHeight: 40
                radius: 20
                color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.18)
                border.width: 1
                border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.5)
                Kirigami.Icon {
                    anchors.centerIn: parent
                    source: "audio-x-generic"
                    width: 24
                    height: 24
                    SequentialAnimation on scale {
                        running: card.busy
                        loops: Animation.Infinite
                        alwaysRunToEnd: true
                        NumberAnimation { from: 1; to: 1.12; duration: 500; easing.type: Easing.InOutQuad }
                        NumberAnimation { from: 1.12; to: 1; duration: 500; easing.type: Easing.InOutQuad }
                    }
                }
                MouseArea {
                    anchors.fill: parent
                    enabled: card.done
                    cursorShape: Qt.PointingHandCursor
                    onClicked: backend.openFile(card.info.path)
                }
            }
            ColumnLayout {
                spacing: 0
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                TextEdit {
                    objectName: "musicCardTitle"
                    text: card.done ? card.fileName : (card.info.title || card.info.prompt || qsTr("Music"))
                    font.weight: Font.DemiBold
                    color: Kirigami.Theme.textColor
                    // The title can be a long multi-line prompt while generating: wrap it inside the card.
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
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
                            musicTextMenu.target = parent
                            musicTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                        }
                    }
                }
                TextEdit {
                    objectName: "musicCardStatus"
                    color: Kirigami.Theme.textColor
                    text: card.failed ? qsTr("Music generation failed")
                        : card.stopped ? qsTr("Stopped")
                        : card.done ? [card.info.modeLabel || "", card.info.label || "",
                                       card.info.mode === "fx" ? (card.info.effects || "")
                                           : (card.info.style && card.info.style !== "Default" ? card.info.style : ""),
                                       card.durationText(card.info.duration),
                                       String(card.info.format || "").toUpperCase(),
                                       (card.info.elapsed_s > 0) ? qsTr("%1 s").arg(Number(card.info.elapsed_s).toFixed(0)) : ""
                                      ].filter(x => x).join(" · ")
                        : (card.info.stage || qsTr("Generating music…"))
                    font: Theme.smallFont
                    opacity: 0.7
                    wrapMode: TextEdit.Wrap
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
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
                            musicTextMenu.target = parent
                            musicTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                        }
                    }
                }
            }
        }

        // decorative waveform strip
        Row {
            visible: card.done
            Layout.fillWidth: true
            Layout.preferredHeight: 28
            spacing: 3
            clip: true
            Repeater {
                model: Math.max(1, Math.floor(col.width / 6))
                Rectangle {
                    required property int index
                    width: 3
                    readonly property real h: 6 + 20 * Math.abs(Math.sin(index * 0.7) * Math.cos(index * 0.23))
                    height: h
                    anchors.verticalCenter: parent.verticalCenter
                    radius: 1.5
                    color: index % 5 === 0 ? Theme.accent : Qt.rgba(1, 1, 1, 0.28)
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
                objectName: "musicCardStop"
                buttonSize: Math.round(Kirigami.Units.gridUnit * 1.2)
                glyphScale: 0.62
                iconSource: (typeof sendStopIconPath !== "undefined") ? sendStopIconPath : ""
                text: qsTr("Stop")
                onClicked: backend.stop()
            }
        }

        TextEdit {
            objectName: "musicCardError"
            visible: card.failed && !!(card.info.error)
            text: card.info.error || ""
            wrapMode: TextEdit.Wrap
            color: Kirigami.Theme.negativeTextColor
            Layout.fillWidth: true
            Layout.minimumWidth: 0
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
                    musicTextMenu.target = parent
                    musicTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                }
            }
        }

        ColumnLayout {
            id: promptInfo
            visible: card.done && !!(card.info.sentPrompt || card.info.enhancedPrompt)
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 2
            property bool expanded: false
            QQC2.Label {
                color: Kirigami.Theme.textColor
                objectName: "musicPromptToggle"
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
                objectName: "musicEnhancedPrompt"
                color: Kirigami.Theme.textColor
                visible: promptInfo.expanded
                text: card.info.enhancedPrompt || card.info.sentPrompt || ""
                font: Theme.smallFont
                opacity: 0.8
                wrapMode: TextEdit.Wrap
                Layout.fillWidth: true
                Layout.minimumWidth: 0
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
                        musicTextMenu.target = parent
                        musicTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                    }
                }
            }
            TextEdit {
                objectName: "musicOriginalPrompt"
                color: Kirigami.Theme.textColor
                visible: promptInfo.expanded && !!card.info.enhanced && !!(card.info.originalPrompt)
                         && card.info.originalPrompt !== card.info.enhancedPrompt
                text: qsTr("Original: %1").arg(card.info.originalPrompt || "")
                font: Theme.smallFont
                opacity: 0.5
                wrapMode: TextEdit.Wrap
                Layout.fillWidth: true
                Layout.minimumWidth: 0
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
                        musicTextMenu.target = parent
                        musicTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                    }
                }
            }
        }

        TextEdit {
            objectName: "musicCardPath"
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
                    musicTextMenu.target = parent
                    musicTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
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
        directoryPurpose: "save_audio"
        id: saveDialog
        title: qsTr("Save music")
        fileMode: FileDialog.SaveFile
        readonly property bool wav: String(card.info.format || "mp3") === "wav"
        nameFilters: wav ? [qsTr("WAV audio (*.wav)"), qsTr("MP3 audio (*.mp3)"), qsTr("All files (*)")]
                         : [qsTr("MP3 audio (*.mp3)"), qsTr("WAV audio (*.wav)"), qsTr("All files (*)")]
        defaultSuffix: wav ? "wav" : "mp3"
        suggestedName: card.fileName || "music.mp3"
        onAccepted: backend.saveAudioAs(card.info.path, selectedFile, wav ? "wav" : "mp3")
    }

    // Right-click menu for the selectable text blocks (same look as the chat message menu).
    QQC2.Menu {
        id: musicTextMenu
        objectName: "musicTextMenu"
        property var target: null
        leftPadding: 6
        rightPadding: 6
        topPadding: 6
        bottomPadding: 6
        background: Panel { kind: "menu"; implicitWidth: 160 }
        QQC2.MenuItem {
            id: musicCopyItem
            objectName: "musicCopyItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Copy")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: musicCopyItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : musicCopyItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: musicCopyItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = musicTextMenu.target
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
            id: musicSelectAllItem
            objectName: "musicSelectAllItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Select All")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: musicSelectAllItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : musicSelectAllItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: musicSelectAllItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = musicTextMenu.target
                if (!t) return
                t.forceActiveFocus()
                t.selectAll()
            }
        }
    }
}
