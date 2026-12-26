import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Staged attachments inside the composer input box (above the "..." and Enhance buttons).
// They are not in the chat yet: they are committed to the chat dialog together with the
// next message. Each chip has a round "x" that removes it before sending.
Flow {
    id: strip
    objectName: "stagedAttachmentsStrip"
    readonly property var items: backend.stagedAttachments || []
    readonly property int count: items.length
    visible: count > 0
    spacing: 6
    leftPadding: 10
    rightPadding: 10
    topPadding: count > 0 ? 2 : 0
    bottomPadding: count > 0 ? 6 : 0

    Repeater {
        model: strip.items
        delegate: Rectangle {
            id: chip
            objectName: "stagedChip"
            readonly property var entry: modelData
            readonly property string entryId: entry.id || ""
            readonly property string entryKind: entry.kind || "file"
            readonly property bool isImage: entryKind === "image"
            property bool chipHovered: false
            height: 48
            width: isImage ? 48 : Math.min(250, chipRow.implicitWidth + 12)
            radius: 10
            color: Theme.chip
            border.width: 1
            border.color: chipHovered ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.75) : Qt.rgba(1, 1, 1, 0.12)
            clip: true
            Behavior on border.color { ColorAnimation { duration: 120 } }

            // Image preview thumbnail.
            Image {
                anchors.fill: parent
                anchors.margins: 1
                visible: chip.isImage
                source: chip.isImage ? (chip.entry.preview || "") : ""
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
                smooth: true
                mipmap: true
            }

            RowLayout {
                id: chipRow
                anchors.verticalCenter: parent.verticalCenter
                anchors.left: parent.left
                anchors.leftMargin: 8
                visible: !chip.isImage
                spacing: 7

                Image {
                    visible: chip.entryKind === "folder"
                    source: (typeof attachFolderIconPath !== "undefined") ? attachFolderIconPath : ""
                    Layout.preferredWidth: 22
                    Layout.preferredHeight: 22
                    sourceSize.width: 44
                    sourceSize.height: 44
                }
                Kirigami.Icon {
                    visible: chip.entryKind !== "folder"
                    source: chip.entryKind === "video" ? "video-x-generic"
                          : chip.entryKind === "audio" ? "audio-x-generic"
                          : chip.entryKind === "image" ? "image-x-generic"
                          : "text-x-generic"
                    Layout.preferredWidth: 22
                    Layout.preferredHeight: 22
                }
                ColumnLayout {
                    spacing: 0
                    Layout.maximumWidth: 170
                    Text {
                        objectName: "stagedChipName"
                        text: chip.entry.name || ""
                        color: "#f2f2f5"
                        font.weight: Font.DemiBold
                        elide: Text.ElideMiddle
                        Layout.maximumWidth: 170
                        Layout.fillWidth: true
                    }
                    Text {
                        objectName: "stagedChipMeta"
                        text: chip.entry.meta || chip.entryKind
                        color: "#c8c8d0"
                        font: Theme.smallFont
                        elide: Text.ElideRight
                        Layout.maximumWidth: 170
                        Layout.fillWidth: true
                    }
                }
                // Room for the remove button.
                Item { Layout.preferredWidth: 20; Layout.preferredHeight: 1 }
            }

            HoverHandler {
                id: chipHover
                onHoveredChanged: chip.chipHovered = hovered
                cursorShape: Qt.PointingHandCursor
            }
            TapHandler {
                acceptedButtons: Qt.LeftButton
                onTapped: backend.openFile(chip.entry.path || "")
            }
            QQC2.ToolTip.visible: chipHover.hovered && !removeHover.hovered
            QQC2.ToolTip.delay: 500
            QQC2.ToolTip.text: (chip.entry.name || "") + (chip.entry.meta ? "  ·  " + chip.entry.meta : "")

            // Round "x": remove this staged attachment before sending.
            Item {
                id: removeBtn
                objectName: "stagedRemove"
                width: 18
                height: 18
                anchors.top: parent.top
                anchors.right: parent.right
                anchors.topMargin: chip.isImage ? 3 : (parent.height - height) / 2
                anchors.rightMargin: chip.isImage ? 3 : 6
                z: 2
                Rectangle {
                    anchors.fill: parent
                    radius: width / 2
                    color: removeHover.hovered ? Theme.accent : Qt.rgba(0, 0, 0, 0.62)
                    border.width: 1
                    border.color: removeHover.hovered ? "#ff6b76" : Qt.rgba(1, 1, 1, 0.35)
                    Behavior on color { ColorAnimation { duration: 120 } }
                }
                Text {
                    anchors.centerIn: parent
                    anchors.verticalCenterOffset: -1
                    text: "\u00d7"
                    color: "#ffffff"
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                }
                HoverHandler { id: removeHover; cursorShape: Qt.PointingHandCursor }
                TapHandler {
                    acceptedButtons: Qt.LeftButton
                    onTapped: backend.removeStagedAttachment(chip.entryId)
                }
                QQC2.ToolTip.visible: removeHover.hovered
                QQC2.ToolTip.delay: 400
                QQC2.ToolTip.text: chip.entryKind === "folder" ? qsTr("Remove folder") : qsTr("Remove attachment")
            }
        }
    }
}
