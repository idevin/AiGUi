import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Small Bento dialogs for the model menu: "info" (details from /api/show) and "pull" (download with progress).
QQC2.Popup {
    id: dlg
    objectName: mode === "pull" ? "modelPullDialog" : "modelInfoDialog"
    property string mode: "info"
    property bool previewOpen: false
    modal: true
    focus: true
    anchors.centerIn: parent
    parent: QQC2.Overlay.overlay
    closePolicy: previewOpen ? QQC2.Popup.NoAutoClose : (QQC2.Popup.CloseOnEscape | QQC2.Popup.CloseOnPressOutside)
    padding: 20
    width: Math.min(420, (parent ? parent.width : 420) - 40)

    background: Panel { kind: "dialog" }
    QQC2.Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }

    function openInfo() { mode = "info"; backend.refreshModelMenu(); open() }
    function openPull() {
        mode = "pull"
        if (!backend.pullState.active && (backend.pullState.done || (backend.pullState.error || "").length > 0))
            backend.resetPullState()
        open()
        pullField.forceActiveFocus()
    }
    onClosed: if (previewOpen) previewOpen = false

    readonly property var info: backend.info || ({})
    function gb(b) { return b > 0 ? (b / 1073741824).toFixed(1) + " GB" : "—" }
    function num(n) { return n > 0 ? Number(n).toLocaleString(Qt.locale(), "f", 0) : "—" }

    contentItem: ColumnLayout {
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Image {
                Layout.preferredWidth: 24
                Layout.preferredHeight: 24
                sourceSize.width: 48; sourceSize.height: 48
                source: dlg.mode === "pull"
                    ? ((typeof modelPullIconPath !== "undefined") ? modelPullIconPath : "")
                    : ((typeof modelInfoIconPath !== "undefined") ? modelInfoIconPath : "")
            }
            QQC2.Label {
                text: dlg.mode === "pull" ? qsTr("Pull model") : qsTr("Model info")
                font.family: Theme.bodyFamily
                font.pixelSize: 17
                font.weight: Font.DemiBold
                Layout.fillWidth: true
            }
        }

        // ---- info ----
        GridLayout {
            visible: dlg.mode === "info"
            Layout.fillWidth: true
            columns: 2
            columnSpacing: 18
            rowSpacing: 8
            component K: QQC2.Label { opacity: 0.6; font: Theme.smallFont }
            component V: QQC2.Label { color: Theme.popupText; Layout.fillWidth: true; elide: Text.ElideRight; wrapMode: Text.WrapAnywhere }
            K { text: qsTr("Model") }
            V { text: dlg.info.model || "—"; font.weight: Font.DemiBold }
            K { text: qsTr("Family") }
            V { text: dlg.info.family || "—" }
            K { text: qsTr("Parameters") }
            V { text: dlg.info.params || "—" }
            K { text: qsTr("Quantization") }
            V { text: dlg.info.quant || "—" }
            K { text: qsTr("Context length") }
            V { text: dlg.info.contextLength ? qsTr("%1 tokens").arg(dlg.num(dlg.info.contextLength)) : "—" }
            K { text: qsTr("Size on disk") }
            V { text: dlg.gb(dlg.info.diskBytes || 0) }
            K { text: qsTr("In memory") }
            V { text: dlg.info.loaded ? qsTr("Loaded · %1 in VRAM").arg(dlg.gb(dlg.info.ollamaVram || 0)) : qsTr("Not loaded") }
            K { text: qsTr("Capabilities") }
            V { text: (dlg.info.capabilities && dlg.info.capabilities.length) ? dlg.info.capabilities.join(", ") : "—" }
        }

        // ---- pull ----
        QQC2.Label {
            visible: dlg.mode === "pull"
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            opacity: 0.7
            font: Theme.smallFont
            text: qsTr("Download a model from the Ollama library, e.g. qwen3:4b")
        }
        AppTextField {
            id: pullField
            objectName: "modelPullField"
            visible: dlg.mode === "pull"
            Layout.fillWidth: true
            placeholderText: "name:tag"
            enabled: !backend.pullState.active
            onAccepted: if (text.trim().length > 0) backend.pullModel(text.trim())
        }
        Item {
            visible: dlg.mode === "pull" && ((backend.pullState.model || "").length > 0)
            Layout.fillWidth: true
            implicitHeight: pullCol.implicitHeight
            ColumnLayout {
                id: pullCol
                anchors.fill: parent
                spacing: 6
                QQC2.Label {
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                    font: Theme.smallFont
                    color: (backend.pullState.error || "").length > 0 ? "#ff8a92" : Theme.popupText
                    text: (backend.pullState.model || "") + " · " + (backend.pullState.done ? qsTr("done") : (backend.pullState.status || ""))
                }
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 6
                    radius: 3
                    color: Qt.rgba(1, 1, 1, 0.10)
                    Rectangle {
                        height: parent.height
                        radius: 3
                        width: parent.width * Math.max(0, Math.min(1, backend.pullState.progress || 0))
                        color: (backend.pullState.error || "").length > 0 ? "#ff8a92" : Theme.accent
                        Behavior on width { NumberAnimation { duration: 150 } }
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 4
            Item { Layout.fillWidth: true }
            AppButton {
                visible: dlg.mode === "pull" && backend.pullState.active
                text: qsTr("Cancel download")
                onClicked: backend.cancelPull()
            }
            AppButton {
                visible: dlg.mode === "pull" && !backend.pullState.active
                objectName: "modelPullStart"
                text: qsTr("Pull")
                enabled: pullField.text.trim().length > 0
                onClicked: backend.pullModel(pullField.text.trim())
            }
            AppButton {
                text: dlg.mode === "pull" && backend.pullState.active ? qsTr("Hide") : qsTr("Close")
                onClicked: dlg.close()
            }
        }
    }
}
