import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

// Chip for an attached folder: "<folder name> · N files", with an expandable file list.
Rectangle {
    id: chip
    property var info: ({})
    property string uid: ""
    property bool expanded: false

    readonly property var files: (info && info.files) ? info.files : []
    readonly property string folderName: (info && info.folder) ? info.folder : ""
    readonly property int count: files.length

    implicitHeight: col.implicitHeight + 20
    radius: Kirigami.Units.largeSpacing * 1.5
    color: "#1e1e1e"
    border.width: 1
    border.color: Qt.rgba(1, 1, 1, 0.14)

    ColumnLayout {
        id: col
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 10
        spacing: 6

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Image {
                Layout.preferredWidth: 26
                Layout.preferredHeight: 26
                source: (typeof attachFolderIconPath !== "undefined") ? attachFolderIconPath : ""
                sourceSize.width: 52
                sourceSize.height: 52
                fillMode: Image.PreserveAspectFit
                smooth: true
            }
            QQC2.Label {
                Layout.fillWidth: true
                text: {
                    const state = (chip.info && chip.info.indexState) ? chip.info.indexState : ""
                    const done = (chip.info && chip.info.indexDone) ? chip.info.indexDone : 0
                    const total = (chip.info && chip.info.indexTotal) ? chip.info.indexTotal : 0
                    const indexed = (chip.info && chip.info.indexedFiles) ? chip.info.indexedFiles : chip.count
                    if (state === "indexing" && chip.info && chip.info.indexStage === "Embedding")
                        return chip.folderName + " · " + qsTr("embedding") + " " + done + "/" + total
                    if (state === "indexing")
                        return chip.folderName + " · " + qsTr("indexing") + " " + done + "/" + total
                    if (state === "error")
                        return chip.folderName + " · " + qsTr("index failed")
                    if (state === "ready") {
                        const mode = (chip.info && chip.info.searchMode) ? chip.info.searchMode : ""
                        const base = chip.folderName + " · " + indexed + (indexed === 1 ? qsTr(" file indexed") : qsTr(" files indexed"))
                        return mode ? (base + " · " + mode) : base
                    }
                    return chip.folderName + " · " + chip.count + (chip.count === 1 ? qsTr(" file") : qsTr(" files"))
                }
                font.weight: Font.DemiBold
                color: "#f1f3f8"
                elide: Text.ElideMiddle
            }
            QQC2.Label {
                text: chip.expanded ? qsTr("Hide") : qsTr("Show")
                opacity: (typeof hoverArea !== "undefined" && hoverArea && hoverArea.containsMouse) ? 1 : 0.6
                font: Kirigami.Theme.smallFont
            }
        }

        QQC2.Label {
            visible: (chip.info && chip.info.note) ? chip.info.note.length > 0 : false
            Layout.fillWidth: true
            text: (chip.info && chip.info.note) ? chip.info.note : ""
            wrapMode: Text.Wrap
            opacity: 0.75
            font: Kirigami.Theme.smallFont
        }

        ColumnLayout {
            visible: chip.expanded
            Layout.fillWidth: true
            spacing: 2
            Repeater {
                model: chip.files
                QQC2.Label {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.leftMargin: 36
                    text: modelData.rel + "  (" + modelData.kind + ")"
                    elide: Text.ElideMiddle
                    opacity: 0.8
                    font: Kirigami.Theme.smallFont
                }
            }
        }
    }

    MouseArea {
        id: hoverArea
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: chip.expanded = !chip.expanded
    }
}
