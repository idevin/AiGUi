import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Popup for one skill (plugin): header with switch, description, its settings form
// (generated from the plugin's schema) and a small custom panel with actions.
QQC2.Popup {
    id: pop
    objectName: "pluginPopup"
    property string pluginId: ""
    property string seedText: ""
    property bool previewOpen: false
    property string reqId: ""
    property bool busy: false
    property string resultText: ""
    property bool resultOk: true

    readonly property var p: {
        const l = backend.plugins
        for (let i = 0; i < l.length; ++i)
            if (l[i].id === pluginId) return l[i]
        return null
    }

    modal: true
    focus: true
    parent: QQC2.Overlay.overlay
    anchors.centerIn: parent
    padding: 20
    width: Math.min(460, (parent ? parent.width : 460) - 40)
    closePolicy: previewOpen ? QQC2.Popup.NoAutoClose : (QQC2.Popup.CloseOnEscape | QQC2.Popup.CloseOnPressOutside)
    background: Panel { kind: "menu" }
    QQC2.Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
    onClosed: { if (previewOpen) previewOpen = false; busy = false }

    function openFor(id, text) {
        pluginId = id
        seedText = text || ""
        if (typeof backend.refreshPluginModels === "function")
            backend.refreshPluginModels()
        resultText = ""
        busy = false
        open()
    }

    Connections {
        target: backend
        function onPluginResult(rid, ok, text) {
            if (rid !== pop.reqId) return
            pop.busy = false
            pop.resultOk = ok
            pop.resultText = text
        }
    }

    contentItem: ColumnLayout {
        spacing: 12
        visible: pop.p !== null
        // Never grow past the popup background: long status lines elide instead.
        implicitWidth: pop.availableWidth
        width: pop.availableWidth

        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Image {
                Layout.preferredWidth: 48
                Layout.preferredHeight: 48
                sourceSize.width: 112
                sourceSize.height: 112
                fillMode: Image.PreserveAspectFit
                smooth: true
                source: pop.p ? pop.p.icon : ""
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 3
                QQC2.Label {
                    text: pop.p ? pop.p.name : ""
                    font.family: Theme.bodyFamily
                    font.pixelSize: 19
                    font.weight: Font.DemiBold
                }
                RowLayout {
                    spacing: 6
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Rectangle {
                        Layout.preferredWidth: 7
                        Layout.preferredHeight: 7
                        radius: 3.5
                        color: !(pop.p && pop.p.enabled) ? Qt.rgba(1, 1, 1, 0.25) : (pop.p && pop.p.statusOk) ? "#5fd38a" : "#e0a34a"
                    }
                    QQC2.Label {
                        objectName: "pluginStatus"
                        text: pop.p ? (pop.p.enabled ? pop.p.status : qsTr("Off")) : ""
                        font: Theme.smallFont
                        opacity: 0.7
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        elide: Text.ElideRight
                    }
                }
            }
            AppSwitch {
                objectName: "pluginSwitch"
                checked: pop.p ? pop.p.enabled : false
                onToggled: backend.setPluginEnabled(pop.pluginId, checked)
            }
        }

        QQC2.Label {
            Layout.fillWidth: true
            Layout.maximumWidth: pop.availableWidth
            wrapMode: Text.Wrap
            opacity: 0.75
            font: Theme.smallFont
            text: pop.p ? pop.p.description : ""
        }

        // ---- settings form from the plugin schema ----
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 8
            enabled: pop.p ? pop.p.enabled : false
            opacity: enabled ? 1 : 0.5
            Repeater {
                model: pop.p ? pop.p.fields : []
                delegate: RowLayout {
                    id: row
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: Theme.sectionSpacing
                    QQC2.Label {
                        text: row.modelData.label
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 8
                        elide: Text.ElideRight
                        wrapMode: Text.NoWrap
                    }
                    Loader {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        sourceComponent: row.modelData.type === "choice" ? choiceC
                                       : row.modelData.type === "int" ? intC
                                       : row.modelData.type === "bool" ? boolC : textC
                        property var field: row.modelData
                    }
                }
            }
        }
        Component {
            id: choiceC
            RowLayout {
                readonly property var f: parent && parent.field ? parent.field : ({ choices: [], value: "" })
                spacing: 8
                AppComboBox {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    model: parent.f.choices.map(c => c.label)
                    currentIndex: Math.max(0, parent.f.choices.findIndex(c => String(c.value) === String(parent.f.value)))
                    onActivated: backend.setPluginSetting(pop.pluginId, parent.f.key, parent.f.choices[index].value)
                }
                Rectangle {
                    objectName: "settingHelpIcon"
                    visible: !!parent.f.help
                    Layout.preferredWidth: 18
                    Layout.preferredHeight: 18
                    Layout.alignment: Qt.AlignVCenter
                    radius: 9
                    color: choiceHelpMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.12) : Qt.rgba(1, 1, 1, 0.05)
                    border.width: 1
                    border.color: choiceHelpMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.35) : Qt.rgba(1, 1, 1, 0.16)
                    QQC2.Label {
                        anchors.centerIn: parent
                        text: "?"
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        opacity: choiceHelpMouse.containsMouse ? 0.95 : 0.6
                    }
                    MouseArea {
                        id: choiceHelpMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.WhatsThisCursor
                    }
                    QQC2.ToolTip.visible: choiceHelpMouse.containsMouse
                    QQC2.ToolTip.delay: 300
                    QQC2.ToolTip.text: parent.f.help || ""
                }
            }
        }
        Component {
            id: intC
            AppSpinBox {
                readonly property var f: parent && parent.field ? parent.field : ({ min: 0, max: 100, value: 0 })
                from: f.min
                to: f.max
                value: f.value
                onValueModified: backend.setPluginSetting(pop.pluginId, f.key, value)
            }
        }
        Component {
            id: boolC
            // The switch keeps its natural width; help text lives on a small "?" icon right beside it,
            // so hovering the empty space of the row never shows a tooltip.
            RowLayout {
                readonly property var f: parent && parent.field ? parent.field : ({ value: false })
                spacing: 8
                AppSwitch {
                    id: boolSwitch
                    Layout.fillWidth: false
                    implicitWidth: implicitContentWidth + leftPadding + rightPadding
                    checked: !!parent.f.value
                    onToggled: backend.setPluginSetting(pop.pluginId, parent.f.key, checked)
                }
                Rectangle {
                    id: helpIcon
                    objectName: "settingHelpIcon"
                    visible: !!parent.f.help
                    Layout.preferredWidth: 18
                    Layout.preferredHeight: 18
                    Layout.alignment: Qt.AlignVCenter
                    radius: 9
                    color: helpMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.12) : Qt.rgba(1, 1, 1, 0.05)
                    border.width: 1
                    border.color: helpMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.35) : Qt.rgba(1, 1, 1, 0.16)
                    Behavior on color { ColorAnimation { duration: 140 } }
                    Behavior on border.color { ColorAnimation { duration: 140 } }
                    QQC2.Label {
                        anchors.centerIn: parent
                        text: "?"
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        opacity: helpMouse.containsMouse ? 0.95 : 0.6
                    }
                    MouseArea {
                        id: helpMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.WhatsThisCursor
                    }
                    QQC2.ToolTip.visible: helpMouse.containsMouse
                    QQC2.ToolTip.delay: 300
                    QQC2.ToolTip.text: parent.f.help || ""
                }
                Item { Layout.fillWidth: true }
            }
        }
        Component {
            id: textC
            AppTextField {
                readonly property var f: parent && parent.field ? parent.field : ({ value: "" })
                text: f.value
                onEditingFinished: backend.setPluginSetting(pop.pluginId, f.key, text)
            }
        }

        // Voice: what it does and the state of whisper.cpp.
        ColumnLayout {
            objectName: "voicePanel"
            visible: pop.p !== null && pop.p.panel === "voice"
            Layout.fillWidth: true
            spacing: 6
            QQC2.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                font: Theme.smallFont
                opacity: 0.75
                text: qsTr("Attach an audio file with the paperclip. Speech is transcribed on this computer with whisper.cpp and the text is given to the model. The app has no text-to-speech.")
            }
        }

        // Image: quick prompt box plus the ComfyUI state.
        ColumnLayout {
            objectName: "imagePanel"
            visible: pop.p !== null && pop.p.panel === "image"
            Layout.fillWidth: true
            spacing: 8
            enabled: pop.p ? pop.p.enabled : false
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                AppTextField {
                    id: imgPrompt
                    Layout.fillWidth: true
                    placeholderText: qsTr("Describe a picture…")
                    enabled: !backend.busy
                    onAccepted: if (text.trim().length > 0) { backend.generateImage(text); pop.close() }
                }
                AppButton {
                    primary: true
                    text: qsTr("Generate")
                    enabled: !backend.busy && imgPrompt.text.trim().length > 0
                    onClicked: { backend.generateImage(imgPrompt.text); pop.close() }
                }
            }
            QQC2.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                font: Theme.smallFont
                opacity: 0.6
                text: qsTr("Also: type /image <prompt> in the chat, or ask the model to draw something.")
            }
        }

        // Video: model download status with Cancel / Retry.
        ColumnLayout {
            id: videoPanel
            objectName: "videoPanel"
            visible: pop.p !== null && pop.p.panel === "video"
            Layout.fillWidth: true
            spacing: 8
            readonly property var dl: pop.p && pop.p.download ? pop.p.download : ({})
            Rectangle {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                implicitWidth: 0
                implicitHeight: dlCol.implicitHeight + 20
                radius: 12
                color: Qt.rgba(1, 1, 1, 0.04)
                border.width: 1
                border.color: Qt.rgba(1, 1, 1, 0.08)
                ColumnLayout {
                    id: dlCol
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Rectangle {
                            Layout.preferredWidth: 8
                            Layout.preferredHeight: 8
                            radius: 4
                            color: videoPanel.dl.state === "ready" ? "#5fd38a"
                                 : (videoPanel.dl.state === "downloading" || videoPanel.dl.state === "waiting_network") ? Theme.accent
                                 : videoPanel.dl.state === "error" ? "#e05a5a" : Qt.rgba(1, 1, 1, 0.3)
                        }
                        QQC2.Label {
                            objectName: "videoDownloadStatus"
                            text: qsTr("Model files: %1").arg(videoPanel.dl.text || "")
                            font: Theme.smallFont
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }
                        AppButton {
                            objectName: "videoDownloadCancel"
                            visible: videoPanel.dl.state === "downloading" || videoPanel.dl.state === "waiting_network"
                            text: qsTr("Cancel")
                            onClicked: backend.cancelVideoDownload()
                        }
                        AppButton {
                            objectName: "videoDownloadRetry"
                            visible: videoPanel.dl.state === "error" || videoPanel.dl.state === "missing"
                            enabled: pop.p ? pop.p.enabled : false
                            text: videoPanel.dl.state === "error" ? qsTr("Retry") : qsTr("Download")
                            onClicked: backend.retryVideoDownload()
                        }
                    }
                    QQC2.ProgressBar {
                        visible: videoPanel.dl.state === "downloading" || videoPanel.dl.state === "waiting_network"
                        Layout.fillWidth: true
                        from: 0
                        to: 100
                        value: Number(videoPanel.dl.percent || 0)
                    }
                }
            }
            QQC2.Label {
                Layout.fillWidth: true
                Layout.maximumWidth: pop.availableWidth
                wrapMode: Text.Wrap
                font: Theme.smallFont
                opacity: 0.6
                text: qsTr("In chat: “generate a video of …” (text to video), attach an image and write “animate this image”, or attach a video and write “restyle this video as anime”. With a video attached you can also edit it: “trim from 1 to 3 s”, “speed up 2x”, “add text \"Hello\"”, “add the logo” (attach an image too), “pixel art filter”.")
            }
        }

        // Music: model download status with Cancel / Retry.
        ColumnLayout {
            id: stemsPanel
            visible: pop.p !== null && pop.p.panel === "stems"
            Layout.fillWidth: true
            spacing: 8
            readonly property var dl: pop.p && pop.p.download ? pop.p.download : ({})
            Rectangle {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                implicitWidth: 0
                implicitHeight: stemsDlCol.implicitHeight + 20
                radius: 12
                color: Qt.rgba(1, 1, 1, 0.04)
                border.width: 1
                border.color: Qt.rgba(1, 1, 1, 0.08)
                ColumnLayout {
                    id: stemsDlCol
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Rectangle {
                            Layout.preferredWidth: 8
                            Layout.preferredHeight: 8
                            radius: 4
                            color: stemsPanel.dl.state === "ready" ? "#5fd38a"
                                 : (stemsPanel.dl.state === "downloading" || stemsPanel.dl.state === "waiting_network") ? Theme.accent
                                 : stemsPanel.dl.state === "error" ? "#e05a5a" : Qt.rgba(1, 1, 1, 0.3)
                        }
                        QQC2.Label {
                            objectName: "stemsDownloadStatus"
                            text: qsTr("Model files: %1").arg(stemsPanel.dl.text || "")
                            font: Theme.smallFont
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }
                        AppButton {
                            objectName: "stemsDownloadCancel"
                            visible: stemsPanel.dl.state === "downloading" || stemsPanel.dl.state === "waiting_network"
                            text: qsTr("Cancel")
                            onClicked: backend.cancelStemsDownload()
                        }
                        AppButton {
                            objectName: "stemsDownloadRetry"
                            visible: stemsPanel.dl.state === "error" || stemsPanel.dl.state === "missing"
                            text: qsTr("Download")
                            onClicked: backend.retryStemsDownload()
                        }
                    }
                    QQC2.ProgressBar {
                        visible: stemsPanel.dl.state === "downloading" || stemsPanel.dl.state === "waiting_network"
                        Layout.fillWidth: true
                        from: 0
                        to: 100
                        value: Number(stemsPanel.dl.percent || 0)
                    }
                }
            }
        }

        ColumnLayout {
            id: musicPanel
            objectName: "musicPanel"
            visible: pop.p !== null && pop.p.panel === "music"
            Layout.fillWidth: true
            spacing: 8
            readonly property var dl: pop.p && pop.p.download ? pop.p.download : ({})
            Rectangle {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                implicitWidth: 0
                implicitHeight: musicDlCol.implicitHeight + 20
                radius: 12
                color: Qt.rgba(1, 1, 1, 0.04)
                border.width: 1
                border.color: Qt.rgba(1, 1, 1, 0.08)
                ColumnLayout {
                    id: musicDlCol
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Rectangle {
                            Layout.preferredWidth: 8
                            Layout.preferredHeight: 8
                            radius: 4
                            color: musicPanel.dl.state === "ready" ? "#5fd38a"
                                 : (musicPanel.dl.state === "downloading" || musicPanel.dl.state === "waiting_network") ? Theme.accent
                                 : musicPanel.dl.state === "error" ? "#e05a5a" : Qt.rgba(1, 1, 1, 0.3)
                        }
                        QQC2.Label {
                            objectName: "musicDownloadStatus"
                            text: qsTr("Model files: %1").arg(musicPanel.dl.text || "")
                            font: Theme.smallFont
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }
                        AppButton {
                            objectName: "musicDownloadCancel"
                            visible: musicPanel.dl.state === "downloading" || musicPanel.dl.state === "waiting_network"
                            text: qsTr("Cancel")
                            onClicked: backend.cancelMusicDownload()
                        }
                        AppButton {
                            objectName: "musicDownloadRetry"
                            visible: musicPanel.dl.state === "error" || musicPanel.dl.state === "missing"
                            enabled: pop.p ? pop.p.enabled : false
                            text: musicPanel.dl.state === "error" ? qsTr("Retry") : qsTr("Download")
                            onClicked: backend.retryMusicDownload()
                        }
                    }
                    QQC2.ProgressBar {
                        visible: musicPanel.dl.state === "downloading" || musicPanel.dl.state === "waiting_network"
                        Layout.fillWidth: true
                        from: 0
                        to: 100
                        value: Number(musicPanel.dl.percent || 0)
                    }
                }
            }
            QQC2.Label {
                Layout.fillWidth: true
                Layout.maximumWidth: pop.availableWidth
                wrapMode: Text.Wrap
                font: Theme.smallFont
                opacity: 0.6
                text: qsTr("In chat: attach an MP3 or WAV track and write “remix this track as synthwave”, or write “generate a lo-fi song about rain” (text to music). With a track attached you can also apply quick effects: “slowed + reverb”, “nightcore”, “speed up 1.25x”, “pitch +2 semitones”, “vinyl”, “radio filter”, “trim from 0:10 to 0:30”, “fade out 3 s”, “normalize loudness”.")
            }
        }


        QQC2.Label {
            visible: pop.p !== null && pop.p.tools.length > 0 && pop.p.enabled
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            font: Theme.smallFont
            opacity: 0.5
            text: pop.p ? qsTr("Model tools: %1").arg(pop.p.tools.join(", ")) : ""
        }

        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            AppButton { text: qsTr("Close"); onClicked: pop.close() }
        }
    }
}
