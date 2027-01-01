import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Inline Stem Fission separation & interactive stem mixer card.
// Bento dark surface, crimson #C62E3A accent, light readable selectable text (#fcfcfc).
Rectangle {
    id: card
    objectName: "stemsCard"
    property var info: ({})
    property string uid: ""

    readonly property bool busy: info.state === "separating" || info.state === "generating" || info.state === "mixing"
    readonly property bool failed: info.state === "error"
    readonly property bool stopped: info.state === "stopped"
    readonly property bool done: info.state === "done" && !!(info.stems && info.stems.length > 0)
    readonly property var stemsList: info.stems || []
    readonly property string playingKey: backend.stemsPlaying || ""

    property string saveSourcePath: ""
    property string saveDefaultName: "stem.wav"

    implicitHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Kirigami.Units.largeSpacing
    clip: true
    color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.07)
    border.width: 1
    border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.35)

    function fmtDb(v) {
        const n = Number(v || 0)
        return (n > 0 ? "+" : "") + n.toFixed(1) + " dB"
    }

    function fmtPan(v) {
        const n = Number(v || 0)
        if (Math.abs(n) < 0.04) return "C"
        return (n < 0 ? "L" : "R") + Math.round(Math.abs(n) * 100)
    }

    function persistStem(index, patch) {
        const next = []
        for (let i = 0; i < stemsList.length; ++i) {
            const s = Object.assign({}, stemsList[i])
            if (i === index) Object.assign(s, patch)
            next.push(s)
        }
        backend.updateStemsMixState(card.uid, JSON.stringify({ stems: next }))
    }

    function resetMix() {
        const next = []
        for (let i = 0; i < stemsList.length; ++i) {
            const s = Object.assign({}, stemsList[i], { gain_db: 0.0, pan: 0.0, mute: false, solo: false })
            next.push(s)
        }
        backend.updateStemsMixState(card.uid, JSON.stringify({ stems: next }))
    }

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.smallSpacing * 2

        // ---- Header ----
        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing * 2

            Rectangle {
                Layout.preferredWidth: 38
                Layout.preferredHeight: 38
                radius: 19
                color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.18)
                border.width: 1
                border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.5)
                Kirigami.Icon {
                    anchors.centerIn: parent
                    source: "audio-x-generic"
                    width: 22
                    height: 22
                    SequentialAnimation on scale {
                        running: card.busy
                        loops: Animation.Infinite
                        alwaysRunToEnd: true
                        NumberAnimation { from: 1; to: 1.12; duration: 500; easing.type: Easing.InOutQuad }
                        NumberAnimation { from: 1.12; to: 1; duration: 500; easing.type: Easing.InOutQuad }
                    }
                }
            }

            ColumnLayout {
                spacing: 2
                Layout.fillWidth: true
                Layout.minimumWidth: 0

                TextEdit {
                    objectName: "stemsCardTitle"
                    text: card.info.title || card.info.file || qsTr("Stems")
                    font.weight: Font.DemiBold
                    color: "#fcfcfc"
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
                }

                TextEdit {
                    objectName: "stemsCardStatus"
                    color: card.failed ? Theme.danger : "#fcfcfc"
                    opacity: card.failed ? 1.0 : 0.72
                    font: Theme.smallFont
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
                    text: {
                        if (card.busy) return card.info.stage || qsTr("Separating stems...")
                        if (card.failed) return card.info.error || qsTr("Separation failed")
                        if (card.stopped) return qsTr("Stopped")
                        const bits = []
                        if (card.info.model) bits.push(card.info.model)
                        if (card.info.quality) bits.push(card.info.quality)
                        if (card.info.elapsed_s) bits.push(Number(card.info.elapsed_s).toFixed(1) + " s")
                        if (card.info.vram_peak_mb) bits.push((Number(card.info.vram_peak_mb) / 1024).toFixed(1) + " GB VRAM")
                        return bits.join("  ·  ")
                    }
                }
            }

            AppButton {
                objectName: "stemsStopButton"
                visible: card.busy
                text: qsTr("Stop")
                icon.name: "process-stop"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: backend.stop()
            }
        }

        // ---- Busy progress bar ----
        QQC2.ProgressBar {
            visible: card.busy
            Layout.fillWidth: true
            from: 0
            to: 1
            value: Number(card.info.progress || 0)
            indeterminate: Number(card.info.progress || 0) <= 0.02
        }

        // ---- AI mix summary badge (when an AI mix plan was applied) ----
        Rectangle {
            visible: card.done && !!(card.info.ai_summary)
            Layout.fillWidth: true
            implicitHeight: aiSumText.implicitHeight + 12
            radius: 10
            color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.14)
            border.width: 1
            border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.35)
            TextEdit {
                id: aiSumText
                objectName: "stemsAiSummary"
                anchors.fill: parent
                anchors.margins: 6
                text: qsTr("AI Mix: %1").arg(card.info.ai_summary || "")
                color: "#fcfcfc"
                font: Theme.smallFont
                wrapMode: Text.Wrap
                readOnly: true
                selectByMouse: true
                padding: 0
                textFormat: TextEdit.PlainText
                selectionColor: Theme.accent
                selectedTextColor: "#ffffff"
            }
        }

        // ---- Per-stem interactive rows ----
        ColumnLayout {
            visible: card.done
            Layout.fillWidth: true
            spacing: 8

            Repeater {
                model: card.stemsList
                delegate: Rectangle {
                    id: stemRow
                    required property var modelData
                    required property int index
                    objectName: "stemRow_" + (modelData.name || index)
                    readonly property string stemKey: card.uid + ":" + (modelData.name || "")
                    readonly property bool isPlaying: card.playingKey === stemKey
                    readonly property bool isMuted: !!modelData.mute
                    readonly property bool isSolo: !!modelData.solo
                    readonly property color stemColor: modelData.color || Theme.accent

                    Layout.fillWidth: true
                    implicitHeight: rowCol.implicitHeight + 16
                    radius: 12
                    color: Qt.rgba(1, 1, 1, isMuted ? 0.02 : 0.045)
                    border.width: 1
                    border.color: isSolo ? Theme.accent : Qt.rgba(1, 1, 1, 0.08)

                    ColumnLayout {
                        id: rowCol
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 6

                        // Top strip: color dot, stem name, waveform, Play/Pause, S, M, Open, Save, Reset
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            Rectangle {
                                Layout.preferredWidth: 10
                                Layout.preferredHeight: 10
                                radius: 5
                                color: stemRow.stemColor
                            }

                            TextEdit {
                                objectName: "stemName_" + (stemRow.modelData.name || stemRow.index)
                                text: stemRow.modelData.label || stemRow.modelData.name || ""
                                font.weight: Font.DemiBold
                                color: "#fcfcfc"
                                opacity: stemRow.isMuted ? 0.45 : 1.0
                                readOnly: true
                                selectByMouse: true
                                padding: 0
                                textFormat: TextEdit.PlainText
                                Layout.preferredWidth: 74
                            }

                            Waveform {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 24
                                peaks: stemRow.modelData.peaks || []
                                barColor: stemRow.isMuted ? Qt.rgba(1, 1, 1, 0.25) : stemRow.stemColor
                                dimColor: Qt.rgba(1, 1, 1, 0.12)
                                opacity: stemRow.isMuted ? 0.45 : 0.95
                            }

                            QQC2.Label {
                                visible: stemRow.modelData.lufs !== undefined && stemRow.modelData.lufs !== null
                                text: Number(stemRow.modelData.lufs).toFixed(1) + " LUFS"
                                font: Theme.smallFont
                                color: "#fcfcfc"
                                opacity: 0.65
                            }

                            // Play / Pause single stem
                            AppButton {
                                objectName: "stemPlay_" + (stemRow.modelData.name || stemRow.index)
                                text: stemRow.isPlaying ? qsTr("Pause") : qsTr("Play")
                                icon.name: stemRow.isPlaying ? "media-playback-stop" : "media-playback-start"
                                display: QQC2.AbstractButton.IconOnly
                                implicitWidth: 28
                                implicitHeight: 28
                                QQC2.ToolTip.visible: hovered
                                QQC2.ToolTip.text: stemRow.isPlaying ? qsTr("Stop preview") : qsTr("Play stem")
                                onClicked: backend.playStem(card.uid, stemRow.modelData.name || "")
                            }

                            // Solo toggle
                            QQC2.ToolButton {
                                objectName: "stemSolo_" + (stemRow.modelData.name || stemRow.index)
                                text: "S"
                                implicitWidth: 26
                                implicitHeight: 26
                                checkable: true
                                checked: stemRow.isSolo
                                contentItem: QQC2.Label {
                                    text: "S"
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.weight: Font.Bold
                                    font.pixelSize: 11
                                    color: stemRow.isSolo ? "#ffffff" : "#fcfcfc"
                                }
                                background: Rectangle {
                                    radius: 6
                                    color: stemRow.isSolo ? Theme.accent : Qt.rgba(1, 1, 1, 0.07)
                                    border.width: 1
                                    border.color: stemRow.isSolo ? Theme.accent : Qt.rgba(1, 1, 1, 0.14)
                                }
                                QQC2.ToolTip.visible: hovered
                                QQC2.ToolTip.text: qsTr("Solo stem")
                                onClicked: card.persistStem(stemRow.index, { solo: !stemRow.isSolo })
                            }

                            // Mute toggle
                            QQC2.ToolButton {
                                objectName: "stemMute_" + (stemRow.modelData.name || stemRow.index)
                                text: "M"
                                implicitWidth: 26
                                implicitHeight: 26
                                checkable: true
                                checked: stemRow.isMuted
                                contentItem: QQC2.Label {
                                    text: "M"
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.weight: Font.Bold
                                    font.pixelSize: 11
                                    color: stemRow.isMuted ? "#111111" : "#fcfcfc"
                                }
                                background: Rectangle {
                                    radius: 6
                                    color: stemRow.isMuted ? "#f5a623" : Qt.rgba(1, 1, 1, 0.07)
                                    border.width: 1
                                    border.color: stemRow.isMuted ? "#f5a623" : Qt.rgba(1, 1, 1, 0.14)
                                }
                                QQC2.ToolTip.visible: hovered
                                QQC2.ToolTip.text: qsTr("Mute stem")
                                onClicked: card.persistStem(stemRow.index, { mute: !stemRow.isMuted })
                            }

                            // Open link consistent with FileCard / AudioCard
                            QQC2.Label {
                                text: qsTr("Open")
                                font: Theme.smallFont
                                color: "#ff8a92"
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: backend.openFile(stemRow.modelData.path || "")
                                }
                            }

                            // Save stem as...
                            QQC2.ToolButton {
                                implicitWidth: 24
                                implicitHeight: 24
                                icon.name: "document-save"
                                QQC2.ToolTip.visible: hovered
                                QQC2.ToolTip.text: qsTr("Save stem as...")
                                onClicked: {
                                    card.saveSourcePath = stemRow.modelData.path || ""
                                    card.saveDefaultName = (stemRow.modelData.name || "stem") + ".wav"
                                    saveStemDialog.open()
                                }
                            }
                        }

                        // Bottom strip: Gain (dB) slider + Pan slider
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8

                            QQC2.Label {
                                text: qsTr("Vol")
                                font: Theme.smallFont
                                color: "#fcfcfc"
                                opacity: 0.7
                            }
                            QQC2.Slider {
                                id: volSlider
                                objectName: "stemVol_" + (stemRow.modelData.name || stemRow.index)
                                Layout.fillWidth: true
                                from: -24.0
                                to: 12.0
                                stepSize: 0.5
                                value: Number(stemRow.modelData.gain_db || 0)
                                onMoved: card.persistStem(stemRow.index, { gain_db: Math.round(value * 10) / 10 })
                            }
                            QQC2.Label {
                                text: card.fmtDb(volSlider.value)
                                font: Theme.smallFont
                                color: "#fcfcfc"
                                opacity: 0.85
                                Layout.preferredWidth: 54
                                horizontalAlignment: Text.AlignRight
                            }

                            QQC2.Label {
                                text: qsTr("Pan")
                                font: Theme.smallFont
                                color: "#fcfcfc"
                                opacity: 0.7
                            }
                            QQC2.Slider {
                                id: panSlider
                                objectName: "stemPan_" + (stemRow.modelData.name || stemRow.index)
                                Layout.preferredWidth: 90
                                from: -1.0
                                to: 1.0
                                stepSize: 0.05
                                value: Number(stemRow.modelData.pan || 0)
                                onMoved: card.persistStem(stemRow.index, { pan: Math.round(value * 100) / 100 })
                            }
                            QQC2.Label {
                                text: card.fmtPan(panSlider.value)
                                font: Theme.smallFont
                                color: "#fcfcfc"
                                opacity: 0.85
                                Layout.preferredWidth: 30
                                horizontalAlignment: Text.AlignRight
                            }
                        }
                    }
                }
            }
        }

        // ---- Master transport & folder actions ----
        RowLayout {
            visible: card.done
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            AppButton {
                objectName: "stemsPlayAllButton"
                readonly property bool playingAll: card.playingKey === (card.uid + ":__all__")
                text: playingAll ? qsTr("Stop sync") : qsTr("Play all in sync")
                icon.name: playingAll ? "media-playback-stop" : "media-playback-start"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: backend.playStemsSync(card.uid)
            }

            AppButton {
                objectName: "stemsOpenFolderButton"
                text: qsTr("Open folder")
                icon.name: "folder-open"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: backend.openFile(card.info.out_dir || "")
            }

            AppButton {
                objectName: "stemsExportButton"
                text: qsTr("Export mix")
                icon.name: "document-export"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: backend.exportStemsMix(card.uid, "")
            }

            AppButton {
                objectName: "stemsResetButton"
                text: qsTr("Reset")
                onClicked: card.resetMix()
            }

            Item { Layout.fillWidth: true }
        }

        // ---- AI Mix bar ----
        RowLayout {
            visible: card.done
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            AppTextField {
                id: aiMixInput
                objectName: "stemsAiMixInput"
                Layout.fillWidth: true
                placeholderText: qsTr("AI mix instruction (e.g. upfront vocals, warm lo-fi, punchy drums...)")
                onAccepted: backend.aiMixStems(card.uid, aiMixInput.text)
            }

            AppButton {
                objectName: "stemsAiMixButton"
                text: qsTr("AI Mix")
                icon.name: "tools-wizard"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: backend.aiMixStems(card.uid, aiMixInput.text)
            }
        }
    }

    FileDialog {
        id: saveStemDialog
        title: qsTr("Save stem")
        fileMode: FileDialog.SaveFile
        currentFile: "file:///" + card.saveDefaultName
        nameFilters: [qsTr("WAV audio (*.wav)"), qsTr("All files (*)")]
        onAccepted: backend.saveFileAs(card.saveSourcePath, selectedFile)
    }
}
