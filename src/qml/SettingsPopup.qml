import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

QQC2.Popup {
    id: popup
    objectName: "settingsPopup"
    property bool previewOpen: false

    readonly property var scaleLabels: ["75%", "90%", "100%", "110%", "125%", "150%", "175%", "200%"]
    readonly property var scaleValues: [0.75, 0.90, 1.0, 1.10, 1.25, 1.50, 1.75, 2.0]

    function scaleIndex(v) {
        let best = 2
        for (let i = 0; i < scaleValues.length; ++i)
            if (Math.abs(scaleValues[i] - v) < Math.abs(scaleValues[best] - v))
                best = i
        return best
    }

    modal: true
    focus: true
    padding: Kirigami.Units.largeSpacing * 1.5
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
        spacing: Kirigami.Units.largeSpacing

        QQC2.Label {
            text: qsTr("Settings")
            font.weight: Font.DemiBold
            font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.15
        }

        ColumnLayout {
            spacing: Kirigami.Units.smallSpacing
            QQC2.Label { text: qsTr("Model"); opacity: 0.7; font: Kirigami.Theme.smallFont }
            RowLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing
                QQC2.ComboBox {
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

        ColumnLayout {
            spacing: Kirigami.Units.smallSpacing
            QQC2.Label { text: qsTr("Interface scaling"); opacity: 0.7; font: Kirigami.Theme.smallFont }
            QQC2.ComboBox {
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
            QQC2.Label {
                visible: Math.abs(backend.uiScale - backend.appliedUiScale) > 0.001
                text: qsTr("Restart to apply")
                color: Kirigami.Theme.neutralTextColor
                font: Kirigami.Theme.smallFont
            }
        }

        Kirigami.Separator { Layout.fillWidth: true; opacity: 0.4 }

        AudacityIndicator { Layout.alignment: Qt.AlignLeft }
        StatusIndicator { Layout.alignment: Qt.AlignLeft }
    }
}
