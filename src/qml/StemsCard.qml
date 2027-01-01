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

    readonly property bool busy: ["separating", "starting", "downloading", "queued", "generating", "mixing", "exporting"].indexOf(info.state) >= 0
    readonly property bool hasStems: !!(info.stems && info.stems.length > 0)
    readonly property bool failed: info.state === "error"
    readonly property bool stopped: info.state === "stopped"
    readonly property bool done: (info.state === "done" || info.state === "stopped") && hasStems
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





    readonly property string skillIcon: {
        const list = backend.plugins
        for (let i = 0; i < list.length; ++i)
            if (list[i].id === "stems") return list[i].icon || ""
        return ""
    }

    readonly property var silentPeaks: {
        const a = []
        for (let i = 0; i < 64; ++i) a.push(0)
        return a
    }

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
                Image {
                    objectName: "stemsCardIcon"
                    anchors.centerIn: parent
                    source: card.skillIcon
                    sourceSize.width: 96
                    sourceSize.height: 96
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                    width: 36
                    height: 36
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
                        if (card.stopped) return card.info.stage || qsTr("Stopped")
                        const bits = []
                        if (card.info.model) bits.push(card.info.model)
                        if (card.info.quality) bits.push(card.info.quality)
                        if (card.info.elapsed_s) bits.push(Number(card.info.elapsed_s).toFixed(1) + " s")
                        if (card.info.vram_peak_mb) bits.push((Number(card.info.vram_peak_mb) / 1024).toFixed(1) + " GB VRAM")
                        return bits.join("  ·  ")
                    }
                }
            }

            StemAction {
                objectName: "stemsStopButton"
                visible: card.busy
                text: qsTr("Stop")
                glyph: "stop"
                onClicked: backend.stopStems(card.uid)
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

        TextEdit {
            objectName: "stemsCardNotice"
            visible: !!(card.info.notice)
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: card.info.notice || ""
            color: "#fcfcfc"
            font: Theme.smallFont
            wrapMode: Text.Wrap
            readOnly: true
            selectByMouse: true
            textFormat: TextEdit.PlainText
            selectionColor: Theme.accent
            selectedTextColor: "#fcfcfc"
        }

        TextEdit {
            objectName: "stemsCardMixError"
            visible: !!(card.info.mix_error)
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: card.info.mix_error || ""
            color: Theme.danger
            font: Theme.smallFont
            wrapMode: Text.Wrap
            readOnly: true
            selectByMouse: true
            textFormat: TextEdit.PlainText
            selectionColor: Theme.accent
            selectedTextColor: "#fcfcfc"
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
                    readonly property bool isSilent: (modelData.lufs !== undefined && modelData.lufs !== null && Number(modelData.lufs) <= -70)
                        || (modelData.peak_db !== undefined && modelData.peak_db !== null && Number(modelData.peak_db) <= -70)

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
                                Layout.preferredWidth: 90
                                Layout.minimumWidth: 90
                                Layout.maximumWidth: 90
                            }

                            Waveform {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 60
                                Layout.preferredHeight: 24
                                peaks: stemRow.isSilent ? card.silentPeaks : (stemRow.modelData.peaks || [])
                                barColor: stemRow.isMuted ? Qt.rgba(1, 1, 1, 0.25) : stemRow.stemColor
                                dimColor: Qt.rgba(1, 1, 1, 0.12)
                                opacity: stemRow.isMuted ? 0.45 : 0.95
                            }

                            RowLayout {
                                objectName: "stemControls_" + (stemRow.modelData.name || stemRow.index)
                                Layout.preferredWidth: 256
                                Layout.minimumWidth: 256
                                Layout.maximumWidth: 256
                                spacing: 6

                                QQC2.Label {
                                    objectName: "stemLufs_" + (stemRow.modelData.name || stemRow.index)
                                    Layout.preferredWidth: 78
                                    Layout.minimumWidth: 78
                                    Layout.maximumWidth: 78
                                    horizontalAlignment: Text.AlignRight
                                    text: stemRow.isSilent ? qsTr("Silent")
                                        : (stemRow.modelData.lufs !== undefined && stemRow.modelData.lufs !== null)
                                            ? Number(stemRow.modelData.lufs).toFixed(1) + " LUFS" : "—"
                                    font: Theme.smallFont
                                    color: "#fcfcfc"
                                    opacity: 0.85
                                    HoverHandler { id: loudnessHover }
                                    QQC2.ToolTip.visible: loudnessHover.hovered && stemRow.isSilent
                                    QQC2.ToolTip.text: qsTr("This stem contains only silence or residual noise (at or below -70 LUFS).")
                                }

                                StemControl {
                                    objectName: "stemPlay_" + (stemRow.modelData.name || stemRow.index)
                                    text: stemRow.isPlaying ? qsTr("Pause") : qsTr("Play")
                                    glyph: stemRow.isPlaying ? "pause" : "play"
                                    active: stemRow.isPlaying
                                    QQC2.ToolTip.visible: hovered
                                    QQC2.ToolTip.text: stemRow.isPlaying ? qsTr("Stop preview") : qsTr("Play stem")
                                    onClicked: backend.playStem(card.uid, stemRow.modelData.name || "")
                                }

                                StemControl {
                                    objectName: "stemSolo_" + (stemRow.modelData.name || stemRow.index)
                                    text: "S"
                                    active: stemRow.isSolo
                                    Accessible.name: qsTr("Solo stem")
                                    QQC2.ToolTip.visible: hovered
                                    QQC2.ToolTip.text: qsTr("Solo stem")
                                    onClicked: card.persistStem(stemRow.index, { solo: !stemRow.isSolo })
                                }

                                StemControl {
                                    objectName: "stemMute_" + (stemRow.modelData.name || stemRow.index)
                                    text: "M"
                                    active: stemRow.isMuted
                                    Accessible.name: qsTr("Mute stem")
                                    QQC2.ToolTip.visible: hovered
                                    QQC2.ToolTip.text: qsTr("Mute stem")
                                    onClicked: card.persistStem(stemRow.index, { mute: !stemRow.isMuted })
                                }

                                QQC2.Label {
                                    objectName: "stemOpen_" + (stemRow.modelData.name || stemRow.index)
                                    Layout.preferredWidth: 36
                                    Layout.minimumWidth: 36
                                    Layout.maximumWidth: 36
                                    horizontalAlignment: Text.AlignHCenter
                                    text: qsTr("Open")
                                    font: Theme.smallFont
                                    color: "#ff8a92"
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: backend.openFile(stemRow.modelData.path || "")
                                    }
                                }

                                StemControl {
                                    objectName: "stemSave_" + (stemRow.modelData.name || stemRow.index)
                                    text: qsTr("Save stem as...")
                                    glyph: "save"
                                    QQC2.ToolTip.visible: hovered
                                    QQC2.ToolTip.text: qsTr("Save stem as...")
                                    onClicked: {
                                        card.saveSourcePath = stemRow.modelData.path || ""
                                        card.saveDefaultName = (stemRow.modelData.name || "stem") + ".wav"
                                        saveStemDialog.open()
                                    }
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
                            StemSlider {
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
                            StemSlider {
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

            StemAction {
                objectName: "stemsPlayAllButton"
                readonly property bool playingAll: card.playingKey === (card.uid + ":__all__")
                text: playingAll ? qsTr("Stop sync") : qsTr("Play all in sync")
                glyph: playingAll ? "stop" : "play"
                onClicked: backend.playStemsSync(card.uid)
            }

            StemAction {
                objectName: "stemsOpenFolderButton"
                text: qsTr("Open folder")
                glyph: "folder"
                onClicked: backend.openFile(card.info.out_dir || "")
            }

            StemAction {
                objectName: "stemsExportButton"
                text: qsTr("Export mix")
                glyph: "export"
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

            StemAction {
                objectName: "stemsAiMixButton"
                text: qsTr("AI Mix")
                glyph: "wand"
                primary: true
                onClicked: backend.aiMixStems(card.uid, aiMixInput.text)
            }
        }
    }

    RememberedFileDialog {
        directoryPurpose: "save_audio"
        id: saveStemDialog
        title: qsTr("Save stem")
        fileMode: FileDialog.SaveFile
        suggestedName: card.saveDefaultName
        nameFilters: [qsTr("WAV audio (*.wav)"), qsTr("All files (*)")]
        onAccepted: backend.saveFileAs(card.saveSourcePath, selectedFile)
    }
}
