import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// A text, code or image file attached from the File picker.
Rectangle {
    id: card
    property var info: ({})
    property string uid: ""

    implicitHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Kirigami.Units.largeSpacing * 1.5
    color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.18)
    border.width: 1
    border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.45)

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            Kirigami.Icon {
                source: (card.info.fileKind || "") === "image" ? "image-x-generic" : "text-x-generic"
                implicitWidth: Kirigami.Units.iconSizes.smallMedium
                implicitHeight: implicitWidth
            }
            ColumnLayout {
                spacing: 0
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                QQC2.Label {
                    text: card.info.file || qsTr("File")
                    font.weight: Font.DemiBold
                    elide: Text.ElideMiddle
                    Layout.fillWidth: true
                }
                QQC2.Label {
                    text: {
                        const kind = card.info.fileKind || "file"
                        const kb = Number(card.info.size_kb || 0)
                        const size = kb >= 1024 ? (kb / 1024).toFixed(1) + " MB" : kb.toFixed(1) + " KB"
                        return kind + " · " + size
                    }
                    font: Theme.smallFont
                    opacity: 0.7
                    Layout.fillWidth: true
                }
            }
            QQC2.Label {
                id: openLink
                objectName: "fileCardOpen"
                visible: !!(card.info.path)
                text: qsTr("Open")
                font.family: Theme.defaultFont.family; font.pixelSize: Theme.defaultFont.pixelSize
                font.underline: openHover.hovered
                color: openHover.hovered ? "#ff8a92" : "#ff6b76"
                Layout.alignment: Qt.AlignVCenter
                Layout.leftMargin: Kirigami.Units.smallSpacing
                HoverHandler { id: openHover; cursorShape: Qt.PointingHandCursor }
                TapHandler {
                    acceptedButtons: Qt.LeftButton
                    cursorShape: Qt.PointingHandCursor
                    onTapped: backend.openFile(card.info.path)
                }
                QQC2.ToolTip.visible: openHover.hovered
                QQC2.ToolTip.delay: 500
                QQC2.ToolTip.text: qsTr("Open with the default application")
            }
        }

        Image {
            visible: (card.info.fileKind || "") === "image" && !!(card.info.path)
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? Math.min(280, implicitHeight) : 0
            source: visible ? ("file://" + card.info.path) : ""
            fillMode: Image.PreserveAspectFit
            asynchronous: true
        }
    }
}
