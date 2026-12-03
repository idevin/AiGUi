import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

// Inline generated image: progress, preview, Save and Open.
Rectangle {
    id: card
    property var info: ({})
    property string uid: ""

    readonly property bool busy: info.state === "generating"
    readonly property bool failed: info.state === "error"
    readonly property bool done: info.state === "done" && !!(info.path || info.url)

    implicitHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Kirigami.Units.largeSpacing
    color: Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.07)
    border.width: 1
    border.color: Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.35)

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.smallSpacing * 2

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            Kirigami.Icon {
                source: "folder-image"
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
                QQC2.Label {
                    text: card.info.prompt || qsTr("Image")
                    font.weight: Font.DemiBold
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
                QQC2.Label {
                    text: card.failed ? qsTr("Generation failed")
                        : card.done ? [card.info.label || card.info.model || "",
                                       (card.info.width && card.info.height) ? (card.info.width + "×" + card.info.height) : "",
                                       card.info.steps ? qsTr("%1 steps").arg(card.info.steps) : "",
                                       (card.info.elapsed_s > 0) ? qsTr("%1 s").arg(Number(card.info.elapsed_s).toFixed(1)) : ""
                                      ].filter(x => x).join(" · ")
                        : (card.info.stage || qsTr("Generating…"))
                    font: Kirigami.Theme.smallFont
                    opacity: 0.7
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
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

        QQC2.Label {
            visible: card.failed && !!(card.info.error)
            text: card.info.error || ""
            wrapMode: Text.Wrap
            color: Kirigami.Theme.negativeTextColor
            Layout.fillWidth: true
        }

        Image {
            id: preview
            visible: card.done
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(
                implicitHeight || 1,
                Math.max(Kirigami.Units.gridUnit * 12, parent.width * ((card.info.height || 1) / (card.info.width || 1)))
            )
            Layout.maximumHeight: Kirigami.Units.gridUnit * 28
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            smooth: true
            cache: false
            source: card.info.url || (card.info.path ? Qt.resolvedUrl("file://" + card.info.path) : "")
        }

        RowLayout {
            visible: card.done
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            QQC2.Button {
                text: qsTr("Save")
                icon.name: "document-save"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: saveDialog.open()
            }
            QQC2.Button {
                text: qsTr("Open")
                icon.name: "document-open"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: backend.openFile(card.info.path)
            }
            Item { Layout.fillWidth: true }
        }
    }

    FileDialog {
        id: saveDialog
        title: qsTr("Save image")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("PNG image (*.png)"), qsTr("All files (*)")]
        defaultSuffix: "png"
        currentFile: "file://" + (card.info.path ? String(card.info.path).split("/").pop() : "image.png")
        onAccepted: backend.saveFileAs(card.info.path, selectedFile)
    }
}
