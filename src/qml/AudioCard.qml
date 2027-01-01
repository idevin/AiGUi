import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Card for an attached audio file: analysis progress, animated waveform,
// spectrogram, key metrics and actions.
Rectangle {
    id: card
    property var info: ({})
    property string uid: ""
    readonly property var rep: info.report || ({})
    readonly property bool busy: info.state === "analyzing"
    readonly property bool failed: info.state === "error"
    readonly property bool done: info.state === "done"

    implicitHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Kirigami.Units.largeSpacing
    color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.07)
    border.width: 1
    border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.35)

    function n(v, digits, unit) {
        if (v === undefined || v === null) return "—"
        return Number(v).toFixed(digits) + (unit ? " " + unit : "")
    }
    function dur(s) {
        if (!s && s !== 0) return "—"
        const m = Math.floor(s / 60), r = Math.round(s % 60)
        return m + ":" + (r < 10 ? "0" : "") + r
    }
    function sub(path) {
        let o = card.rep
        for (const k of path.split(".")) { if (!o) return undefined; o = o[k] }
        return o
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
                source: "audio-x-generic"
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
                    objectName: "audioCardTitle"
                    text: card.info.file || ""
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
                            audioTextMenu.target = parent
                            audioTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                        }
                    }
                }
                TextEdit {
                    objectName: "audioCardStatus"
                    color: Kirigami.Theme.textColor
                    readonly property var f: card.rep.format || ({})
                    text: card.done ? [String(f.codec_short || "").toUpperCase(), (f.sample_rate || 0) + " Hz",
                                       f.channels === 1 ? qsTr("mono") : f.channels === 2 ? qsTr("stereo") : qsTr("%1 ch").arg(f.channels),
                                       f.bit_depth ? f.bit_depth + "-bit" : "", f.bitrate_kbps ? f.bitrate_kbps + " kbps" : "",
                                       card.dur(f.duration_s), (f.size_mb || 0) + " MB"].filter(x => x).join(" · ")
                         : card.failed ? qsTr("Analysis failed") : card.info.stage || ""
                    font: Theme.smallFont
                    opacity: 0.7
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
                            audioTextMenu.target = parent
                            audioTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                        }
                    }
                }
            }
            QQC2.Label {
                id: audioCardOpen
                objectName: "audioCardOpen"
                visible: !!(card.info.path)
                text: qsTr("Open")
                font.family: Theme.defaultFont.family
                font.pixelSize: Theme.defaultFont.pixelSize
                font.underline: audioCardOpenHover.hovered
                color: audioCardOpenHover.hovered ? "#ff8a92" : "#ff6b76"
                Layout.alignment: Qt.AlignVCenter
                Layout.leftMargin: Kirigami.Units.smallSpacing
                HoverHandler { id: audioCardOpenHover; cursorShape: Qt.PointingHandCursor }
                TapHandler {
                    acceptedButtons: Qt.LeftButton
                    onTapped: backend.openFile(card.info.path)
                }
                QQC2.ToolTip.visible: audioCardOpenHover.hovered
                QQC2.ToolTip.delay: 500
                QQC2.ToolTip.text: qsTr("Open with the default application")
            }
            AttachmentRemoveButton {
                id: audioRemove
                objectName: "audioCardRemove"
                uid: card.uid
                tip: qsTr("Remove attachment")
                Layout.alignment: Qt.AlignVCenter
                Layout.leftMargin: Kirigami.Units.smallSpacing
            }
            QQC2.BusyIndicator { running: card.busy; visible: card.busy; implicitWidth: Kirigami.Units.iconSizes.medium; implicitHeight: implicitWidth }
        }

        Waveform {
            Layout.fillWidth: true
            peaks: card.info.waveform || []
            busy: card.busy
            progress: card.info.progress || 0
        }

        QQC2.ProgressBar {
            Layout.fillWidth: true
            visible: card.busy
            from: 0; to: 1
            value: card.info.progress || 0
            Behavior on value { NumberAnimation { duration: Kirigami.Units.longDuration; easing.type: Easing.OutCubic } }
        }

        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: card.failed
            type: Kirigami.MessageType.Error
            text: card.info.error || ""
        }

        Image {
            id: spec
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? width * 200 / 900 : 0
            visible: card.done && (card.info.spectrogram || "").length > 0
            source: visible ? "file://" + card.info.spectrogram : ""
            fillMode: Image.Stretch
            smooth: true
            cache: false
            opacity: status === Image.Ready ? 1 : 0
            scale: status === Image.Ready ? 1 : 0.97
            Behavior on opacity { NumberAnimation { duration: 600; easing.type: Easing.OutCubic } }
            Behavior on scale { NumberAnimation { duration: 600; easing.type: Easing.OutCubic } }
            QQC2.Label {
                anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 4
                text: qsTr("Spectrogram (log frequency)")
                color: "white"; opacity: 0.8
                font: Theme.smallFont
            }
        }

        Flow {
            Layout.fillWidth: true
            visible: card.done
            spacing: Kirigami.Units.smallSpacing
            MetricTile {
                title: qsTr("Integrated loudness")
                value: card.n(card.sub("loudness.integrated_lufs"), 1, "LUFS")
                hint: qsTr("ITU-R BS.1770; streaming ≈ −14, podcast ≈ −16, broadcast −23")
            }
            MetricTile {
                title: qsTr("True peak")
                value: card.n(card.sub("peaks.true_peak_dbtp"), 1, "dBTP")
                level: card.sub("peaks.true_peak_dbtp") > 0 ? 2 : card.sub("peaks.true_peak_dbtp") > -1 ? 1 : 0
                hint: qsTr("Sample peak: %1 dBFS").arg(card.n(card.sub("peaks.sample_peak_dbfs"), 2))
            }
            MetricTile {
                title: qsTr("Clipping")
                value: card.sub("peaks.clipping_events") > 0 ? qsTr("%1 events").arg(card.sub("peaks.clipping_events")) : qsTr("none")
                level: card.sub("peaks.clipping_events") > 0 ? 2 : 0
            }
            MetricTile { title: qsTr("RMS"); value: card.n(card.sub("level.rms_dbfs"), 1, "dBFS") }
            MetricTile {
                title: qsTr("Loudness range")
                value: card.n(card.sub("loudness.loudness_range_lu"), 1, "LU")
                hint: qsTr("Crest factor: %1 dB").arg(card.n(card.sub("level.crest_factor_db"), 1))
            }
            MetricTile { title: qsTr("Dynamic range"); value: card.n(card.sub("dynamics.dynamic_range_db"), 1, "dB") }
            MetricTile {
                title: qsTr("Noise floor")
                value: card.n(card.sub("noise.noise_floor_dbfs"), 1, "dBFS")
                level: card.sub("noise.noise_floor_dbfs") > -50 ? 1 : 0
            }
            MetricTile {
                title: qsTr("Silence")
                value: qsTr("%1 × · %2 s").arg(card.sub("silence.count") || 0).arg(card.n(card.sub("silence.total_s"), 1))
            }
            MetricTile {
                title: qsTr("Tempo")
                value: card.sub("rhythm_key.bpm") ? card.n(card.sub("rhythm_key.bpm"), 0, "BPM") : "—"
            }
            MetricTile {
                title: qsTr("Key")
                value: card.sub("rhythm_key.key") || "—"
                hint: qsTr("Confidence: %1").arg(card.n(card.sub("rhythm_key.confidence"), 2))
            }
        }

        // spectral balance bars
        ColumnLayout {
            Layout.fillWidth: true
            visible: card.done
            spacing: 2
            QQC2.Label { text: qsTr("Spectral balance"); font: Theme.smallFont; opacity: 0.7
                color: Kirigami.Theme.textColor }
            Repeater {
                model: [
                    { name: qsTr("Low (20–250 Hz)"), v: card.sub("spectrum.low_pct") || 0 },
                    { name: qsTr("Mid (250 Hz–4 kHz)"), v: card.sub("spectrum.mid_pct") || 0 },
                    { name: qsTr("High (4 kHz+)"), v: card.sub("spectrum.high_pct") || 0 }
                ]
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    QQC2.Label { text: modelData.name; font: Theme.smallFont; Layout.preferredWidth: Kirigami.Units.gridUnit * 8
                        color: Kirigami.Theme.textColor }
                    Item {
                        Layout.fillWidth: true
                        implicitHeight: Kirigami.Units.smallSpacing * 2
                        Rectangle { anchors.fill: parent; radius: height / 2; color: Kirigami.Theme.textColor; opacity: 0.08 }
                        Rectangle {
                            height: parent.height; radius: height / 2
                            color: Theme.accent
                            width: card.done ? parent.width * Math.min(1, modelData.v / 100) : 0
                            Behavior on width { NumberAnimation { duration: 900; easing.type: Easing.OutCubic } }
                        }
                    }
                    QQC2.Label { text: Number(modelData.v).toFixed(0) + " %"; font: Theme.smallFont; Layout.preferredWidth: Kirigami.Units.gridUnit * 2.5; horizontalAlignment: Text.AlignRight
                        color: Kirigami.Theme.textColor }
                }
            }
        }

        // transcript (optional)
        ColumnLayout {
            id: transcriptSection
            readonly property bool noSpeech: {
                const sp = card.sub("speech")
                if (!sp || sp.error || sp.available === false) return false
                return sp.speech_detected === false || (sp.text !== undefined && !sp.text && !sp.note)
            }
            Layout.fillWidth: true
            visible: card.done && (!!card.sub("speech.text") || noSpeech)
            spacing: 2
            QQC2.Label {
                objectName: "audioCardSpeechTitle"
                color: Kirigami.Theme.textColor
                text: transcriptSection.noSpeech ? qsTr("Speech (whisper.cpp)")
                      : qsTr("Speech (%1, whisper.cpp)").arg(card.sub("speech.language") || "?")
                font: Theme.smallFont; opacity: 0.7
            }
            TextEdit {
                objectName: "audioCardTranscript"
                Layout.fillWidth: true
                text: transcriptSection.noSpeech ? qsTr("No speech detected") : (card.sub("speech.text") || "")
                wrapMode: TextEdit.Wrap
                color: transcriptSection.noSpeech ? "#a1a9b1" : Kirigami.Theme.textColor
                font.italic: true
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
                        audioTextMenu.target = parent
                        audioTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                    }
                }
            }
        }
        TextEdit {
            objectName: "audioCardSpeechNote"
            color: Kirigami.Theme.textColor
            Layout.fillWidth: true
            visible: card.done && !card.sub("speech.text") && !!(card.sub("speech.note") || card.sub("speech.error"))
            text: qsTr("Speech recognition: %1").arg(card.sub("speech.error") || card.sub("speech.note") || "")
            font: Theme.smallFont; opacity: 0.55
            wrapMode: TextEdit.Wrap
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
                    audioTextMenu.target = parent
                    audioTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: !card.busy
            spacing: 0
            QQC2.ToolButton {
                icon.name: "edit-copy"
                text: qsTr("Copy JSON")
                palette.buttonText: Kirigami.Theme.textColor
                visible: card.done
                display: QQC2.AbstractButton.TextBesideIcon
                font: Theme.smallFont
                onClicked: backend.copyReport(card.uid)
            }
            QQC2.ToolButton {
                icon.name: "view-refresh"
                text: (backend.whisperReady && backend.transcribeEnabled) ? qsTr("Re-analyse with speech") : qsTr("Re-analyse")
                display: QQC2.AbstractButton.TextBesideIcon
                palette.buttonText: Kirigami.Theme.textColor
                font: Theme.smallFont
                onClicked: backend.reanalyze(card.uid)
            }
            Item { Layout.fillWidth: true }
            QQC2.Label {
                color: Kirigami.Theme.textColor
                visible: card.done
                text: qsTr("analysed in %1 s").arg(card.n(card.rep.elapsed_s, 1))
                font: Theme.smallFont; opacity: 0.5
            }
        }
    }

    // Right-click menu for the selectable text blocks (same look as the chat message menu).
    QQC2.Menu {
        id: audioTextMenu
        objectName: "audioTextMenu"
        property var target: null
        leftPadding: 6
        rightPadding: 6
        topPadding: 6
        bottomPadding: 6
        background: Panel { kind: "menu"; implicitWidth: 160 }
        QQC2.MenuItem {
            id: audioCopyItem
            objectName: "audioCopyItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Copy")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: audioCopyItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : audioCopyItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: audioCopyItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = audioTextMenu.target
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
            id: audioSelectAllItem
            objectName: "audioSelectAllItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Select All")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: audioSelectAllItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : audioSelectAllItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: audioSelectAllItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = audioTextMenu.target
                if (!t) return
                t.forceActiveFocus()
                t.selectAll()
            }
        }
    }
}
