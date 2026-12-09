import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Item {
    id: msg
    required property int index
    required property string msgRole
    required property string msgText
    required property string thinking
    required property var segments
    required property bool streaming
    required property bool isNew
    required property string errorText
    required property string modelName
    required property string stats
    required property string kind
    required property var card
    required property var plan
    required property string uid
    required property var toolLog

    readonly property bool isUser: msgRole === "user"
    readonly property bool isAudio: kind === "audio"
    readonly property bool isImage: kind === "image"
    readonly property bool isFolder: kind === "folder"
    readonly property bool isFile: kind === "file"
    readonly property real maxW: Math.min(ListView.view.width - Kirigami.Units.gridUnit * 3, Kirigami.Units.gridUnit * 46)

    width: ListView.view.width
    implicitHeight: body.implicitHeight

    // appearance: fade + slide
    opacity: isNew ? 0 : 1
    transform: Translate { id: shift; y: msg.isNew ? Kirigami.Units.gridUnit : 0 }
    Component.onCompleted: if (isNew) { appear.start(); messagesModel.markSeen(index) }
    ParallelAnimation {
        id: appear
        NumberAnimation { target: msg; property: "opacity"; to: 1; duration: Kirigami.Units.longDuration * 1.3; easing.type: Easing.OutCubic }
        NumberAnimation { target: shift; property: "y"; to: 0; duration: Kirigami.Units.longDuration * 1.3; easing.type: Easing.OutCubic }
    }

    Item {
        id: body
        x: msg.isUser ? msg.width - width - Kirigami.Units.gridUnit : Kirigami.Units.gridUnit
        width: msg.isImage ? Math.min(msg.maxW, Kirigami.Units.gridUnit * 40)
             : msg.isAudio ? Math.min(msg.maxW, Kirigami.Units.gridUnit * 36)
             : msg.isFolder ? Math.min(msg.maxW, Kirigami.Units.gridUnit * 30)
             : msg.isFile ? Math.min(msg.maxW, Kirigami.Units.gridUnit * 28)
             : msg.isUser ? Math.min(userText.implicitWidth + Kirigami.Units.largeSpacing * 2, msg.maxW * 0.8) : msg.maxW
        implicitHeight: msg.isImage ? (imageCard.item ? imageCard.item.implicitHeight : 0)
                      : msg.isAudio ? (audioCard.item ? audioCard.item.implicitHeight : 0)
                      : msg.isFolder ? (folderCard.item ? folderCard.item.implicitHeight : 0)
                      : msg.isFile ? (fileCard.item ? fileCard.item.implicitHeight : 0)
                      : msg.isUser ? userBubble.height : assistantCol.implicitHeight

        // ----- attached audio file -----
        Loader {
            id: audioCard
            active: msg.isAudio
            visible: active
            width: parent.width
            sourceComponent: AudioCard { info: msg.card; uid: msg.uid }
        }

        Loader {
            id: imageCard
            active: msg.isImage
            visible: active
            width: parent.width
            sourceComponent: ImageCard { info: msg.card; uid: msg.uid }
        }

        Loader {
            id: folderCard
            active: msg.isFolder
            visible: active
            width: parent.width
            sourceComponent: FolderCard { info: msg.card; uid: msg.uid }
        }

        Loader {
            id: fileCard
            active: msg.isFile
            visible: active
            width: parent.width
            sourceComponent: FileCard { info: msg.card; uid: msg.uid }
        }

        // ----- user -----
        Rectangle {
            id: userBubble
            visible: msg.isUser && !msg.isAudio && !msg.isImage && !msg.isFolder && !msg.isFile
            width: parent.width
            height: userText.contentHeight + Kirigami.Units.largeSpacing * 2
            radius: Kirigami.Units.largeSpacing * 1.5
            color: Kirigami.Theme.highlightColor
            TextEdit {
                id: userText
                anchors.fill: parent
                anchors.margins: Kirigami.Units.largeSpacing
                text: msg.isUser ? msg.msgText : ""
                readOnly: true
                selectByMouse: true
                wrapMode: TextEdit.Wrap
                color: Kirigami.Theme.highlightedTextColor
                selectionColor: Qt.darker(Kirigami.Theme.highlightColor, 1.4)
                font: Kirigami.Theme.defaultFont
            }
        }

        // ----- assistant -----
        ColumnLayout {
            id: assistantCol
            visible: !msg.isUser && !msg.isImage
            width: parent.width
            spacing: Kirigami.Units.smallSpacing

            RowLayout {
                id: assistantHeader
                // The assistant icon is gone. Keep this row only for the typing dots or the token stats.
                readonly property bool showTyping: msg.streaming && msg.msgText.length === 0 && msg.thinking.length === 0
                readonly property bool showStats: msg.stats.length > 0 && !msg.streaming
                visible: showTyping || showStats
                spacing: Kirigami.Units.smallSpacing
                TypingIndicator {
                    visible: assistantHeader.showTyping
                    Layout.alignment: Qt.AlignVCenter
                }
                QQC2.Label {
                    text: msg.stats
                    visible: assistantHeader.showStats
                    opacity: 0.5
                    font: Kirigami.Theme.smallFont
                }
            }

            // ----- thinking -----
            ColumnLayout {
                id: thinkBox
                visible: msg.thinking.length > 0
                Layout.fillWidth: true
                spacing: 0
                property bool userSet: false
                property bool userExpanded: false
                readonly property bool live: msg.streaming && msg.msgText.length === 0
                readonly property bool expanded: userSet ? userExpanded : live

                QQC2.AbstractButton {
                    id: thinkHeader
                    objectName: "thinkingHeader"
                    Layout.fillWidth: true
                    padding: 0
                    leftPadding: 0
                    hoverEnabled: true
                    Accessible.name: thinkBox.live ? qsTr("Thinking") : qsTr("Thoughts")
                    onClicked: { thinkBox.userSet = true; thinkBox.userExpanded = !thinkBox.expanded }
                    background: Rectangle {
                        radius: 6
                        color: thinkHeader.hovered ? Qt.rgba(1, 1, 1, 0.06) : "transparent"
                    }
                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                    contentItem: RowLayout {
                        spacing: Kirigami.Units.smallSpacing
                        Kirigami.Icon {
                            source: "lightbulb"
                            implicitWidth: Kirigami.Units.iconSizes.small
                            implicitHeight: Kirigami.Units.iconSizes.small
                            SequentialAnimation on opacity {
                                running: thinkBox.live
                                loops: Animation.Infinite
                                alwaysRunToEnd: true
                                NumberAnimation { from: 1; to: 0.3; duration: 600 }
                                NumberAnimation { from: 0.3; to: 1; duration: 600 }
                            }
                        }
                        QQC2.Label {
                            text: thinkBox.live ? qsTr("Thinking…") : qsTr("Thoughts")
                            opacity: thinkHeader.hovered ? 1 : 0.7
                            font.italic: true
                            Layout.fillWidth: true
                        }
                    }
                }
                Item {
                    Layout.fillWidth: true
                    clip: true
                    Layout.preferredHeight: thinkBox.expanded ? thinkText.implicitHeight + Kirigami.Units.smallSpacing * 2 : 0
                    opacity: thinkBox.expanded ? 1 : 0
                    Behavior on Layout.preferredHeight { NumberAnimation { duration: Kirigami.Units.longDuration; easing.type: Easing.InOutCubic } }
                    Behavior on opacity { NumberAnimation { duration: Kirigami.Units.longDuration } }
                    Rectangle {
                        x: Kirigami.Units.smallSpacing * 2
                        y: Kirigami.Units.smallSpacing
                        width: 2
                        height: thinkText.implicitHeight
                        color: Kirigami.Theme.disabledTextColor
                        opacity: 0.5
                    }
                    TextEdit {
                        id: thinkText
                        x: Kirigami.Units.largeSpacing * 2
                        y: Kirigami.Units.smallSpacing
                        width: parent.width - x
                        text: msg.thinking
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.Wrap
                        color: Kirigami.Theme.disabledTextColor
                        font.italic: true
                        font.pointSize: Kirigami.Theme.smallFont.pointSize
                    }
                }
            }

            // ----- project tool calls -----
            ColumnLayout {
                id: toolLogBox
                visible: msg.toolLog && msg.toolLog.length > 0
                Layout.fillWidth: true
                spacing: 2
                Repeater {
                    model: msg.toolLog || []
                    delegate: ColumnLayout {
                        id: toolLine
                        required property var modelData
                        property bool expanded: false
                        Layout.fillWidth: true
                        spacing: 2
                        QQC2.AbstractButton {
                            id: toolHeader
                            Layout.fillWidth: true
                            padding: 0
                            leftPadding: 0
                            hoverEnabled: true
                            onClicked: toolLine.expanded = !toolLine.expanded
                            background: Rectangle {
                                radius: 6
                                color: toolHeader.hovered ? Qt.rgba(1, 1, 1, 0.06) : "transparent"
                            }
                            HoverHandler { cursorShape: Qt.PointingHandCursor }
                            contentItem: RowLayout {
                                spacing: 6
                                QQC2.Label {
                                    Layout.fillWidth: true
                                    text: {
                                        const name = toolLine.modelData.name || "tool"
                                        const summary = toolLine.modelData.summary || ""
                                        return summary ? (name + " · " + summary) : name
                                    }
                                    elide: Text.ElideRight
                                    opacity: 0.72
                                    font: Kirigami.Theme.smallFont
                                }
                            }
                        }
                        TextEdit {
                            visible: toolLine.expanded
                            Layout.fillWidth: true
                            Layout.leftMargin: 0
                            text: toolLine.modelData.result || ""
                            readOnly: true
                            selectByMouse: true
                            wrapMode: TextEdit.Wrap
                            color: Kirigami.Theme.disabledTextColor
                            font: Kirigami.Theme.smallFont
                        }
                    }
                }
            }

            // ----- answer: markdown + code blocks -----
            Repeater {
                model: msg.segments
                delegate: Item {
                    id: seg
                    required property var modelData
                    readonly property bool isCode: modelData.type === "code"
                    Layout.fillWidth: true
                    implicitHeight: isCode ? code.implicitHeight : md.implicitHeight
                    TextEdit {
                        id: md
                        visible: !seg.isCode
                        width: parent.width
                        text: seg.isCode ? "" : seg.modelData.text
                        textFormat: TextEdit.MarkdownText
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.Wrap
                        color: Kirigami.Theme.textColor
                        selectedTextColor: Kirigami.Theme.highlightedTextColor
                        selectionColor: Kirigami.Theme.highlightColor
                        font: Kirigami.Theme.defaultFont
                        onLinkActivated: (link) => Qt.openUrlExternally(link)
                        HoverHandler { cursorShape: md.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor }
                    }
                    CodeBlock {
                        id: code
                        visible: seg.isCode
                        width: parent.width
                        code: seg.isCode ? seg.modelData.text : ""
                        lang: seg.isCode ? seg.modelData.lang : ""
                    }
                }
            }

            PlanCard {
                Layout.fillWidth: true
                Layout.topMargin: Kirigami.Units.smallSpacing
                visible: (msg.plan.steps || []).length > 0
                plan: msg.plan
                uid: msg.uid
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: msg.errorText.length > 0
                type: Kirigami.MessageType.Error
                text: msg.errorText
            }

            RowLayout {
                visible: !msg.streaming && msg.msgText.length > 0
                spacing: 0
                QQC2.ToolButton {
                    id: copyAll
                    property bool done: false
                    icon.name: done ? "checkmark" : "edit-copy"
                    text: done ? qsTr("Copied") : qsTr("Copy answer")
                    display: QQC2.AbstractButton.TextBesideIcon
                    font: Kirigami.Theme.smallFont
                    opacity: 0.7
                    onClicked: { backend.copyText(msg.msgText); done = true; resetTimer.restart() }
                    Timer { id: resetTimer; interval: 1500; onTriggered: copyAll.done = false }
                }
            }
        }
    }
}
