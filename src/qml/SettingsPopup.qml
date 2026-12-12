import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

QQC2.Popup {
    id: popup
    objectName: "settingsPopup"
    property bool previewOpen: false
    // 1 = force the Restart and apply footer visible (used by --test-qml grabs)
    property int previewState: 0

    readonly property var scaleLabels: ["75%", "90%", "100%", "110%", "125%", "150%", "175%", "200%"]
    readonly property var scaleValues: [0.75, 0.90, 1.0, 1.10, 1.25, 1.50, 1.75, 2.0]
    readonly property bool scaleDirty: Math.abs(backend.uiScale - backend.appliedUiScale) > 0.001
    readonly property bool showRestart: scaleDirty || previewState === 1

    function scaleIndex(v) {
        let best = 2
        for (let i = 0; i < scaleValues.length; ++i)
            if (Math.abs(scaleValues[i] - v) < Math.abs(scaleValues[best] - v))
                best = i
        return best
    }

    modal: true
    focus: true
    padding: Theme.modalPadding
    closePolicy: QQC2.Popup.CloseOnEscape | QQC2.Popup.CloseOnPressOutside
    parent: QQC2.Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(Kirigami.Units.gridUnit * 26, QQC2.Overlay.overlay ? QQC2.Overlay.overlay.width - Kirigami.Units.gridUnit * 2 : Kirigami.Units.gridUnit * 26)
    implicitHeight: col.implicitHeight + padding * 2
    onPreviewOpenChanged: {
        if (previewOpen)
            open()
        else
            close()
    }
    onClosed: if (previewOpen) previewOpen = false

    background: Rectangle {
        color: "#1e1e1e"
        border.color: Qt.rgba(1, 1, 1, 0.14)
        border.width: 1
        radius: Kirigami.Units.largeSpacing
    }
    QQC2.Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }

    ColumnLayout {
        id: col
        width: popup.availableWidth
        spacing: Theme.sectionSpacing

        QQC2.Label {
            text: qsTr("Settings")
            font.weight: Font.DemiBold
            font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.15
            Layout.bottomMargin: Theme.titleSpacing - Theme.sectionSpacing
        }

        ColumnLayout {
            spacing: Kirigami.Units.smallSpacing
            QQC2.Label { text: qsTr("Model"); opacity: 0.7; font: Kirigami.Theme.smallFont }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.sectionSpacing
                AppComboBox {
                    id: modelBox
                    model: backend.models
                    enabled: !backend.busy && count > 0
                    Layout.fillWidth: true
                    displayText: count > 0 ? currentText : qsTr("no models")
                    onActivated: backend.currentModel = currentText
                    function sync() { currentIndex = backend.models.indexOf(backend.currentModel) }
                    Component.onCompleted: sync()
                    Connections {
                        target: backend
                        function onModelsChanged() { modelBox.sync() }
                        function onCurrentModelChanged() { modelBox.sync() }
                    }
                }
                QQC2.ToolButton {
                    icon.name: "view-refresh"
                    implicitHeight: Theme.inputHeight
                    implicitWidth: Theme.inputHeight
                    display: QQC2.AbstractButton.IconOnly
                    text: qsTr("Refresh model list")
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: backend.refreshModels()
                }
            }
        }

        QQC2.Switch {
            text: qsTr("Thinking")
            checked: backend.thinkEnabled
            onToggled: backend.thinkEnabled = checked
            QQC2.ToolTip.visible: hovered
            QQC2.ToolTip.text: qsTr("qwen3 thinking mode (turn off for faster answers)")
        }
        QQC2.Switch {
            text: qsTr("Speech")
            checked: backend.transcribeEnabled
            enabled: backend.whisperReady
            onToggled: backend.transcribeEnabled = checked
            QQC2.ToolTip.visible: hovered
            QQC2.ToolTip.text: backend.whisperReady ? qsTr("Transcribe speech in attached audio (whisper.cpp, local)")
                                                    : qsTr("Speech recognition needs whisper.cpp and a ggml model")
        }

        QQC2.Switch {
            objectName: "appControlSwitch"
            text: qsTr("App control")
            checked: backend.appControlEnabled
            onToggled: backend.appControlEnabled = checked
            QQC2.ToolTip.visible: hovered
            QQC2.ToolTip.text: qsTr("Let the model control desktop apps. Every change asks you to Allow or Deny first.")
        }
        ColumnLayout {
            objectName: "appControlTools"
            visible: backend.appControlEnabled
            Layout.fillWidth: true
            Layout.leftMargin: Kirigami.Units.largeSpacing
            spacing: 2
            QQC2.Label { text: qsTr("App control tools"); opacity: 0.7; font: Kirigami.Theme.smallFont }
            QQC2.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                opacity: 0.55
                font: Kirigami.Theme.smallFont
                text: qsTr("Without asking: list_windows, ui_tree, screen_look, volume and media status, clipboard read.") + "\n"
                    + qsTr("Ask first: focus/close/minimize window, launch_app, media_control, volume, notify, open_path, open_url, dbus_call, ui_click, ui_set_text, x_click, x_type, x_key.")
            }
        }

        ColumnLayout {
            spacing: Kirigami.Units.smallSpacing
            QQC2.Label { text: qsTr("Interface scaling"); opacity: 0.7; font: Kirigami.Theme.smallFont }
            AppComboBox {
                id: scaleBox
                Layout.fillWidth: true
                model: popup.scaleLabels
                currentIndex: popup.scaleIndex(backend.uiScale)
                onActivated: backend.uiScale = popup.scaleValues[index]
                Connections {
                    target: backend
                    function onUiScaleChanged() { scaleBox.currentIndex = popup.scaleIndex(backend.uiScale) }
                }
            }
        }

        ColumnLayout {
            spacing: Kirigami.Units.smallSpacing
            QQC2.Label { text: qsTr("Image generation"); opacity: 0.7; font: Kirigami.Theme.smallFont }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.sectionSpacing
                QQC2.Label { text: qsTr("Model"); Layout.preferredWidth: Kirigami.Units.gridUnit * 6 }
                AppComboBox {
                    id: imageModelBox
                    Layout.fillWidth: true
                    model: backend.imageModelLabels
                    currentIndex: Math.max(0, backend.imageModelIds.indexOf(backend.imageModel))
                    onActivated: backend.imageModel = backend.imageModelIds[index]
                    Connections {
                        target: backend
                        function onImageGenChanged() {
                            imageModelBox.currentIndex = Math.max(0, backend.imageModelIds.indexOf(backend.imageModel))
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.sectionSpacing
                QQC2.Label { text: qsTr("Size"); Layout.preferredWidth: Kirigami.Units.gridUnit * 6 }
                AppComboBox {
                    id: imageSizeBox
                    Layout.fillWidth: true
                    model: backend.imageSizePresets
                    currentIndex: Math.max(0, backend.imageSizePresets.indexOf(backend.imageSize))
                    onActivated: backend.imageSize = backend.imageSizePresets[index]
                    Connections {
                        target: backend
                        function onImageGenChanged() {
                            imageSizeBox.currentIndex = Math.max(0, backend.imageSizePresets.indexOf(backend.imageSize))
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.sectionSpacing
                QQC2.Label { text: qsTr("Steps"); Layout.preferredWidth: Kirigami.Units.gridUnit * 6 }
                AppSpinBox {
                    id: imageStepsBox
                    from: 1
                    to: 60
                    value: backend.imageSteps
                    onValueModified: backend.imageSteps = value
                    Connections {
                        target: backend
                        function onImageGenChanged() { imageStepsBox.value = backend.imageSteps }
                    }
                }
            }
            QQC2.Switch {
                text: qsTr("Refine prompt")
                checked: backend.imageRefine
                onToggled: backend.imageRefine = checked
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: qsTr("Let the chat model expand the prompt before generating")
            }
            QQC2.Label {
                text: backend.comfyOnline ? qsTr("ComfyUI online") : qsTr("ComfyUI offline — start the comfyui service")
                color: backend.comfyOnline ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.neutralTextColor
                font: Kirigami.Theme.smallFont
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            QQC2.Label { text: qsTr("Project index"); opacity: 0.7; font: Kirigami.Theme.smallFont }
            AppComboBox {
                id: embedBox
                Layout.fillWidth: true
                model: backend.embedModelChoices
                onActivated: backend.embedModel = currentText
                function sync() {
                    const i = backend.embedModelChoices.indexOf(backend.embedModel)
                    currentIndex = i >= 0 ? i : 0
                }
                Component.onCompleted: sync()
                Connections {
                    target: backend
                    function onProjectIndexChanged() { embedBox.sync() }
                }
            }
            QQC2.Label {
                Layout.fillWidth: true
                text: backend.projectIndexStatus
                wrapMode: Text.Wrap
                opacity: 0.65
                font: Kirigami.Theme.smallFont
            }
            QQC2.Button {
                text: qsTr("Rebuild index")
                Layout.alignment: Qt.AlignLeft
                onClicked: backend.rebuildProjectIndex()
            }
        }

        Kirigami.Separator { Layout.fillWidth: true; opacity: 0.4 }

        StatusIndicator { Layout.alignment: Qt.AlignLeft }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: Theme.sectionSpacing
            visible: popup.showRestart
            height: visible ? implicitHeight : 0
            Item { Layout.fillWidth: true }
            QQC2.Button {
                id: restartBtn
                objectName: "restartAndApplyButton"
                text: qsTr("Restart and apply")
                highlighted: true
                implicitHeight: Theme.inputHeight
                leftPadding: Theme.inputPaddingH
                rightPadding: Theme.inputPaddingH
                topPadding: Theme.inputPaddingV
                bottomPadding: Theme.inputPaddingV
                onClicked: backend.restartAndApply()
                background: Rectangle {
                    implicitHeight: Theme.inputHeight
                    radius: 8
                    color: restartBtn.down ? Qt.darker(Theme.accent, 1.15)
                                           : (restartBtn.hovered ? Qt.lighter(Theme.accent, 1.08)
                                                                 : Theme.accent)
                }
                contentItem: QQC2.Label {
                    text: restartBtn.text
                    color: Kirigami.Theme.highlightedTextColor
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    font.weight: Font.DemiBold
                }
            }
        }
    }
}
