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

    readonly property bool busy: ["separating", "starting", "downloading", "queued", "generating", "mixing", "exporting", "remixing", "enhancing"].indexOf(info.state) >= 0
    readonly property bool hasStems: !!(info.stems && info.stems.length > 0)
    readonly property bool failed: info.state === "error"
    readonly property bool stopped: info.state === "stopped"
    readonly property bool done: (info.state === "done" || info.state === "stopped") && hasStems
    // Once stems exist they stay visible, also while AI Mix / export / remix / enhance runs.
    readonly property bool showStems: hasStems && info.state !== "error"
    readonly property bool bottomBusy: busy && hasStems
    readonly property var stemsList: info.stems || []
    readonly property string playingKey: backend.stemsPlaying || ""
    readonly property bool isMixResult: !!(info.mix_path)
    property int enhanceSeqSeen: 0
    property string enhanceOriginal: ""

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
                visible: card.busy && !card.hasStems
                text: qsTr("Stop")
                glyph: "stop"
                onClicked: backend.stopStems(card.uid)
            }
        }

        // ---- Busy progress bar ----
        QQC2.ProgressBar {
            objectName: "stemsTopProgress"
            id: stemsTopProgress
            visible: card.busy && !card.hasStems
            Layout.fillWidth: true
            from: 0
            to: 1
            value: Number(card.info.progress || 0)
            indeterminate: Number(card.info.progress || 0) <= 0.02
            background: Rectangle {
                implicitHeight: 6
                radius: 3
                color: Qt.rgba(1, 1, 1, 0.10)
            }
            contentItem: Item {
                implicitHeight: 6
                Rectangle {
                    height: 6
                    radius: 3
                    anchors.verticalCenter: parent.verticalCenter
                    color: Theme.accent
                    width: stemsTopProgress.indeterminate ? parent.width * 0.3 : parent.width * stemsTopProgress.visualPosition
                    x: stemsTopProgress.indeterminate ? (parent.width - width) * (0.5 + 0.5 * Math.sin(stemsTopProgress.indetPhase)) : 0
                    property real indetPhase: 0
                    SequentialAnimation on indetPhase {
                        running: stemsTopProgress.indeterminate && stemsTopProgress.visible
                        loops: Animation.Infinite
                        NumberAnimation { from: 0; to: 2 * Math.PI; duration: 1600 }
                    }
                }
            }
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
            visible: card.showStems && !!(card.info.ai_summary)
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

        // ---- Mix result: full mixed track delivered with its processed stems ----
        Rectangle {
            objectName: "stemsMixSection"
            visible: card.showStems && card.isMixResult
            Layout.fillWidth: true
            implicitHeight: mixRow.implicitHeight + 16
            radius: 12
            color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.12)
            border.width: 1
            border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.45)
            RowLayout {
                id: mixRow
                anchors.fill: parent
                anchors.margins: 8
                spacing: 8
                StemControl {
                    objectName: "stemsMixPlayButton"
                    readonly property bool playingMix: card.playingKey === (card.uid + ":__mix__")
                    glyph: playingMix ? "stop" : "play"
                    text: playingMix ? qsTr("Stop mix") : qsTr("Play mix")
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: playingMix ? qsTr("Stop mix") : qsTr("Play mix")
                    onClicked: backend.playStemsMix(card.uid)
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 1
                    TextEdit {
                        objectName: "stemsMixLabel"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: card.info.mix_label || qsTr("Mix")
                        color: "#fcfcfc"
                        font.weight: Font.DemiBold
                        wrapMode: Text.Wrap
                        readOnly: true
                        selectByMouse: true
                        padding: 0
                        textFormat: TextEdit.PlainText
                        selectionColor: Theme.accent
                        selectedTextColor: "#ffffff"
                    }
                    TextEdit {
                        objectName: "stemsMixSummary"
                        visible: text.length > 0
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: card.info.mix_summary || ""
                        color: "#fcfcfc"
                        opacity: 0.75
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
                StemAction {
                    objectName: "stemsMixOpenButton"
                    text: qsTr("Open mix")
                    glyph: "folder"
                    onClicked: backend.openFile(card.info.mix_path || "")
                }
            }
        }

        TextEdit {
            objectName: "stemsProcessedHeader"
            visible: card.showStems && card.isMixResult
            text: qsTr("Processed stems")
            color: "#fcfcfc"
            opacity: 0.8
            font: Theme.smallFont
            readOnly: true
        }

        // ---- Per-stem interactive rows ----
        ColumnLayout {
            objectName: "stemsRows"
            visible: card.showStems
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
                    opacity: card.bottomBusy ? 0.7 : 1.0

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
                                    enabled: !card.bottomBusy
                                    text: "S"
                                    active: stemRow.isSolo
                                    Accessible.name: qsTr("Solo stem")
                                    QQC2.ToolTip.visible: hovered
                                    QQC2.ToolTip.text: qsTr("Solo stem")
                                    onClicked: card.persistStem(stemRow.index, { solo: !stemRow.isSolo })
                                }

                                StemControl {
                                    objectName: "stemMute_" + (stemRow.modelData.name || stemRow.index)
                                    enabled: !card.bottomBusy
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
                                enabled: !card.bottomBusy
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
                                enabled: !card.bottomBusy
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
            objectName: "stemsTransportRow"
            visible: card.showStems && !card.bottomBusy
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

        // ---- In-place progress area while mixing / exporting / remixing / enhancing ----
        Rectangle {
            objectName: "stemsBottomProgress"
            visible: card.bottomBusy
            Layout.fillWidth: true
            implicitHeight: bottomBusyRow.implicitHeight + 16
            radius: 12
            color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.10)
            border.width: 1
            border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.40)
            RowLayout {
                id: bottomBusyRow
                anchors.fill: parent
                anchors.margins: 8
                spacing: 10
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 6
                    TextEdit {
                        objectName: "stemsBottomStage"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: card.info.stage || qsTr("Working…")
                        color: "#fcfcfc"
                        font: Theme.smallFont
                        wrapMode: Text.Wrap
                        readOnly: true
                        padding: 0
                        textFormat: TextEdit.PlainText
                    }
                    QQC2.ProgressBar {
                        objectName: "stemsBottomProgressBar"
                        id: stemsBottomProgressBar
                        Layout.fillWidth: true
                        from: 0
                        to: 1
                        value: Number(card.info.progress || 0)
                        indeterminate: Number(card.info.progress || 0) <= 0.02
            background: Rectangle {
                implicitHeight: 6
                radius: 3
                color: Qt.rgba(1, 1, 1, 0.10)
            }
            contentItem: Item {
                implicitHeight: 6
                Rectangle {
                    height: 6
                    radius: 3
                    anchors.verticalCenter: parent.verticalCenter
                    color: Theme.accent
                    width: stemsBottomProgressBar.indeterminate ? parent.width * 0.3 : parent.width * stemsBottomProgressBar.visualPosition
                    x: stemsBottomProgressBar.indeterminate ? (parent.width - width) * (0.5 + 0.5 * Math.sin(stemsBottomProgressBar.indetPhase)) : 0
                    property real indetPhase: 0
                    SequentialAnimation on indetPhase {
                        running: stemsBottomProgressBar.indeterminate && stemsBottomProgressBar.visible
                        loops: Animation.Infinite
                        NumberAnimation { from: 0; to: 2 * Math.PI; duration: 1600 }
                    }
                }
            }
                    }
                }
                StemAction {
                    objectName: "stemsBottomStopButton"
                    text: qsTr("Stop")
                    glyph: "stop"
                    onClicked: backend.stopStems(card.uid)
                }
            }
        }

        // ---- AI Mix bar ----
        RowLayout {
            objectName: "stemsAiMixRow"
            visible: card.showStems && !card.bottomBusy
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            AppTextField {
                id: aiMixInput
                objectName: "stemsAiMixInput"
                Layout.fillWidth: true
                placeholderText: qsTr("AI mix instruction (e.g. upfront vocals, warm lo-fi, punchy drums...)")
                onAccepted: backend.aiMixStems(card.uid, aiMixInput.text)
            }

            AnimeIconButton {
                id: aiMixEnhanceBtn
                objectName: "stemsAiMixEnhanceButton"
                Layout.alignment: Qt.AlignVCenter
                buttonSize: 29
                glyphScale: 0.55
                subtle: true
                readonly property bool enhancingThis: card.info.state === "enhancing"
                iconSource: (typeof enhanceIconPath !== "undefined") ? enhanceIconPath : ""
                text: enhancingThis ? qsTr("Cancel enhancing")
                      : (card.enhanceOriginal.length > 0 && aiMixInput.text !== card.enhanceOriginal
                         ? qsTr("Revert") : qsTr("Enhance prompt"))
                enabled: enhancingThis || (!card.busy && aiMixInput.text.trim().length > 0)
                opacity: enabled ? 1 : 0.4
                Behavior on opacity { NumberAnimation { duration: 160 } }
                onClicked: {
                    if (enhancingThis) {
                        backend.cancelStemsMixEnhance(card.uid)
                    } else if (card.enhanceOriginal.length > 0 && aiMixInput.text !== card.enhanceOriginal) {
                        aiMixInput.text = card.enhanceOriginal
                        card.enhanceOriginal = ""
                    } else {
                        card.enhanceOriginal = ""
                        backend.enhanceStemsMix(card.uid, aiMixInput.text)
                    }
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: parent.width - 4
                    height: width
                    radius: width / 2
                    color: "transparent"
                    border.width: 2
                    border.color: Theme.accent
                    visible: aiMixEnhanceBtn.enhancingThis
                    opacity: 0.9
                    RotationAnimator on rotation {
                        running: aiMixEnhanceBtn.enhancingThis
                        from: 0
                        to: 360
                        duration: 1100
                        loops: Animation.Infinite
                    }
                    Rectangle {
                        width: 6
                        height: 4
                        color: "#1b1b1e"
                        anchors.top: parent.top
                        anchors.topMargin: -2
                        anchors.horizontalCenter: parent.horizontalCenter
                    }
                }
            }

            StemAction {
                objectName: "stemsAiMixButton"
                text: qsTr("AI Mix")
                glyph: "wand"
                primary: true
                onClicked: backend.aiMixStems(card.uid, aiMixInput.text)
            }
        }

        TextEdit {
            objectName: "stemsEnhanceNote"
            visible: card.showStems && !card.bottomBusy && !!(card.info.enhance_error)
            Layout.fillWidth: true
            text: card.info.state === "enhancing" ? qsTr("Enhancing prompt…") : (card.info.enhance_error || "")
            color: "#fcfcfc"
            opacity: 0.7
            font: Theme.smallFont
            wrapMode: Text.Wrap
            readOnly: true
        }
    }

    function applyEnhanced() {
        const seq = Number(card.info.enhance_seq || 0)
        if (seq > card.enhanceSeqSeen && card.info.enhanced_instruction) {
            card.enhanceSeqSeen = seq
            card.enhanceOriginal = card.info.enhance_original || ""
            aiMixInput.text = card.info.enhanced_instruction
        }
    }
    onInfoChanged: applyEnhanced()
    Component.onCompleted: enhanceSeqSeen = Number(info.enhance_seq || 0)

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
