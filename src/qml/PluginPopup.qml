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
                spacing: 3
                QQC2.Label {
                    text: pop.p ? pop.p.name : ""
                    font.family: Theme.bodyFamily
                    font.pixelSize: 19
                    font.weight: Font.DemiBold
                }
                RowLayout {
                    spacing: 6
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
            AppComboBox {
                readonly property var f: parent && parent.field ? parent.field : ({ choices: [], value: "" })
                model: f.choices.map(c => c.label)
                currentIndex: Math.max(0, f.choices.findIndex(c => String(c.value) === String(f.value)))
                onActivated: backend.setPluginSetting(pop.pluginId, f.key, f.choices[index].value)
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
            AppSwitch {
                readonly property var f: parent && parent.field ? parent.field : ({ value: false })
                checked: !!f.value
                onToggled: backend.setPluginSetting(pop.pluginId, f.key, checked)
                QQC2.ToolTip.visible: hovered && !!f.help
                QQC2.ToolTip.text: f.help || ""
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
