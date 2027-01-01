import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Effects
import org.kde.kirigami as Kirigami
import AiGUi 1.0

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

    property bool previewUserMenu: false
    readonly property bool isUser: msgRole === "user"
    readonly property bool editing: msg.isUser && backend.editingMessageIndex === msg.index
    readonly property bool isAudio: kind === "audio"
    readonly property bool isImage: kind === "image"
    readonly property bool isFolder: kind === "folder"
    readonly property bool isFile: kind === "file"
    readonly property bool isVideo: kind === "video"
    readonly property bool isMusic: kind === "music"
    readonly property bool isStems: kind === "stems"
    readonly property real maxW: Math.min(ListView.view.width - Kirigami.Units.gridUnit * 3, Kirigami.Units.gridUnit * 46)

    width: ListView.view.width
    implicitHeight: body.implicitHeight

    // Briefly highlighted after "Jump to message" from the chat Library.
    readonly property bool libraryHighlighted: ListView.view !== null
        && ((msg.uid.length > 0 && ListView.view.libraryHighlightUid === msg.uid)
            || (ListView.view.libraryHighlightRow === msg.index && ListView.view.libraryHighlightRow >= 0))
    Rectangle {
        anchors.fill: parent
        anchors.leftMargin: 4
        anchors.rightMargin: 4
        radius: 18
        color: Theme.accentSoft
        border.width: 1
        border.color: Theme.accent
        visible: opacity > 0
        opacity: msg.libraryHighlighted ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 350 } }
        z: -1
    }

    // Small anime-style Retry button left of a user message, vertically centered, only when nothing is running.
    AnimeIconButton {
        id: retryBeside
        objectName: "retryBesideMessage"
        visible: !backend.busy && msg.isUser && !msg.isAudio && !msg.isImage && !msg.isFolder && !msg.isFile
        anchors.right: body.left
        anchors.rightMargin: Kirigami.Units.smallSpacing + 10
        anchors.verticalCenter: body.verticalCenter
        buttonSize: Math.round(Kirigami.Units.gridUnit * 1.25)
        glyphScale: 0.78
        iconSource: (typeof retryIconPath !== "undefined") ? retryIconPath : ""
        text: qsTr("Retry")
        opacity: visible ? (hovered ? 1 : 0.7) : 0
        onClicked: backend.retryFromUser(msg.index)
    }

    // appearance: fade + slide
    opacity: isNew ? 0 : 1
    transform: Translate { id: shift; y: msg.isNew ? Kirigami.Units.gridUnit : 0 }
    Component.onCompleted: { msg.syncSegments(); if (isNew) { appear.start(); messagesModel.markSeen(index) } }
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
             : msg.isVideo ? Math.min(msg.maxW, Kirigami.Units.gridUnit * 40)
             : msg.isMusic ? Math.min(msg.maxW, Kirigami.Units.gridUnit * 36)
             : msg.isStems ? Math.min(msg.maxW, Kirigami.Units.gridUnit * 42)
             : msg.isUser ? (msg.editing ? Math.min(msg.maxW * 0.8, Kirigami.Units.gridUnit * 36)
                                         : Math.min(userText.implicitWidth + Kirigami.Units.largeSpacing * 2, msg.maxW * 0.8)) : msg.maxW
        // Extra breathing room above and below the user text bubble.
        readonly property real userOuterGap: msg.isUser && !msg.isAudio && !msg.isImage && !msg.isFolder && !msg.isFile ? 8 : 0
        y: userOuterGap
        implicitHeight: (msg.isImage ? (imageCard.item ? imageCard.item.implicitHeight : 0)
                      : msg.isAudio ? (audioCard.item ? audioCard.item.implicitHeight : 0)
                      : msg.isFolder ? (folderCard.item ? folderCard.item.implicitHeight : 0)
                      : msg.isFile ? (fileCard.item ? fileCard.item.implicitHeight : 0)
                      : msg.isVideo ? (videoCard.item ? videoCard.item.implicitHeight : 0)
                      : msg.isMusic ? (musicCard.item ? musicCard.item.implicitHeight : 0)
                      : msg.isStems ? (stemsCard.item ? stemsCard.item.implicitHeight : 0)
                      : msg.isUser ? userBubble.height : assistantCol.implicitHeight + assistantCol.y) + userOuterGap * 2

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

        Loader {
            id: videoCard
            active: msg.isVideo
            visible: active
            width: parent.width
            sourceComponent: VideoCard { info: msg.card; uid: msg.uid }
        }

        Loader {
            id: musicCard
            active: msg.isMusic
            visible: active
            width: parent.width
            sourceComponent: MusicCard { info: msg.card; uid: msg.uid }
        }
        Loader {
            id: stemsCard
            visible: msg.isStems
            active: msg.isStems
            anchors.left: parent.left
            anchors.right: parent.right
            sourceComponent: StemsCard { info: msg.card; uid: msg.uid }
        }

        // ----- user -----
        Rectangle {
            id: userBubble
            visible: msg.isUser && !msg.isAudio && !msg.isImage && !msg.isFolder && !msg.isFile
            width: parent.width
            readonly property real padV: Kirigami.Units.largeSpacing + 6
            height: msg.editing ? editCol.implicitHeight + padV * 2
                                : userText.contentHeight + padV * 2
            // Same corner radius as the Panel fill underneath, so the edit outline follows the bubble exactly.
            radius: Theme.surface("user").radius
            color: "transparent"
            Panel { kind: "user"; anchors.fill: parent; z: -1 }
            Rectangle {
                anchors.fill: parent
                radius: parent.radius
                color: "transparent"
                border.width: msg.editing ? 2 : 0
                border.color: Theme.accent
                visible: msg.editing
            }
            TextEdit {
                id: userText
                visible: !msg.editing
                anchors.fill: parent
                anchors.leftMargin: Kirigami.Units.largeSpacing
                anchors.rightMargin: Kirigami.Units.largeSpacing
                anchors.topMargin: userBubble.padV
                anchors.bottomMargin: userBubble.padV
                text: msg.isUser ? msg.msgText : ""
                readOnly: true
                selectByMouse: true
                persistentSelection: true
                wrapMode: TextEdit.Wrap
                color: Kirigami.Theme.highlightedTextColor
                selectionColor: Qt.darker(Theme.accent, 1.4)
                font: Theme.defaultFont
            }

            // ----- inline edit mode (Edit in the context menu) -----
            function startEdit() {
                editArea.text = msg.msgText
                editArea.cursorPosition = editArea.length
                editEnhanceOriginal = ""
                editArea.forceActiveFocus()
            }
            property string editEnhanceOriginal: ""
            property string editEnhanceNote: ""
            function submitEdit() {
                if (!editSave.enabled)
                    return
                backend.editAndResendMessage(msg.index, editArea.text)
            }
            ColumnLayout {
                id: editCol
                objectName: "userEditColumn"
                visible: msg.editing
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.leftMargin: Kirigami.Units.largeSpacing
                anchors.rightMargin: Kirigami.Units.largeSpacing
                anchors.topMargin: userBubble.padV
                spacing: Kirigami.Units.smallSpacing
                QQC2.ScrollView {
                    id: editScroll
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(Math.max(editArea.contentHeight + editArea.topPadding + editArea.bottomPadding,
                                                              Kirigami.Units.gridUnit * 2.2),
                                                     Kirigami.Units.gridUnit * 12)
                    contentWidth: availableWidth
                    QQC2.ScrollBar.vertical.policy: QQC2.ScrollBar.AlwaysOff
                    QQC2.TextArea {
                        id: editArea
                        objectName: "userEditArea"
                        width: editScroll.availableWidth
                        wrapMode: TextEdit.Wrap
                        selectByMouse: true
                        color: Kirigami.Theme.highlightedTextColor
                        selectionColor: "#f4f4f8"
                        selectedTextColor: "#141418"
                        placeholderTextColor: Qt.rgba(1, 1, 1, 0.45)
                        placeholderText: qsTr("Edit message…")
                        font: Theme.defaultFont
                        leftPadding: 10
                        rightPadding: 44
                        topPadding: 8
                        bottomPadding: 8
                        background: Item {
                            Rectangle {
                                anchors.fill: parent
                                radius: 10
                                color: Qt.rgba(0, 0, 0, 0.28)
                                border.width: 1
                                border.color: editArea.activeFocus ? Theme.accent : Qt.rgba(1, 1, 1, 0.14)
                            }
                            AnimeIconButton {
                                id: editEnhanceBtn
                                objectName: "userEditEnhanceButton"
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.rightMargin: 5
                                anchors.topMargin: 4
                                buttonSize: 29
                                glyphScale: 0.55
                                subtle: true
                                iconSource: (typeof enhanceIconPath !== "undefined") ? enhanceIconPath : ""
                                readonly property bool enhancingThis: msg.editing && backend.editEnhancing
                                text: enhancingThis ? qsTr("Cancel enhancing")
                                      : (userBubble.editEnhanceOriginal.length > 0 && editArea.text !== userBubble.editEnhanceOriginal
                                         ? qsTr("Revert") : qsTr("Enhance prompt"))
                                enabled: enhancingThis || editArea.text.trim().length > 0
                                opacity: enabled ? 1 : 0.4
                                onClicked: {
                                    if (enhancingThis) {
                                        backend.cancelEditEnhance()
                                    } else if (userBubble.editEnhanceOriginal.length > 0 && editArea.text !== userBubble.editEnhanceOriginal) {
                                        editArea.text = userBubble.editEnhanceOriginal
                                        userBubble.editEnhanceOriginal = ""
                                        editArea.forceActiveFocus()
                                    } else {
                                        userBubble.editEnhanceOriginal = ""
                                        backend.enhanceEditPrompt(editArea.text)
                                    }
                                }
                                Rectangle {
                                    anchors.centerIn: parent
                                    width: parent.width - 4
                                    height: width
                                    radius: width / 2
                                    color: "transparent"
                                    border.width: 2
                                    border.color: "#ffffff"
                                    visible: editEnhanceBtn.enhancingThis
                                    opacity: 0.9
                                    RotationAnimator on rotation {
                                        running: editEnhanceBtn.enhancingThis
                                        from: 0
                                        to: 360
                                        duration: 1100
                                        loops: Animation.Infinite
                                    }
                                    Rectangle {
                                        width: 6
                                        height: 4
                                        color: "#8f212a"
                                        anchors.top: parent.top
                                        anchors.topMargin: -2
                                        anchors.horizontalCenter: parent.horizontalCenter
                                    }
                                }
                            }
                        }
                        Connections {
                            target: backend
                            function onEditEnhanceFinished(ok, text, error) {
                                if (!msg.editing)
                                    return
                                if (ok && text.length > 0) {
                                    userBubble.editEnhanceOriginal = editArea.text
                                    editArea.text = text
                                    editArea.cursorPosition = editArea.length
                                    userBubble.editEnhanceNote = ""
                                } else if (error.length > 0) {
                                    userBubble.editEnhanceNote = error
                                }
                                editArea.forceActiveFocus()
                            }
                        }
                        Keys.onPressed: (event) => {
                            if (event.key === Qt.Key_Escape) {
                                backend.cancelEditMessage()
                                event.accepted = true
                            } else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter)
                                       && (!(event.modifiers & Qt.ShiftModifier) || (event.modifiers & Qt.ControlModifier))) {
                                userBubble.submitEdit()
                                event.accepted = true
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    QQC2.Label {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: userBubble.editEnhanceNote
                        visible: text.length > 0
                        font: Theme.smallFont
                        color: Kirigami.Theme.highlightedTextColor
                        opacity: 0.7
                        elide: Text.ElideRight
                    }
                    Item { Layout.fillWidth: userBubble.editEnhanceNote.length > 0 ? 0 : 1 }
                    AppButton {
                        id: editCancel
                        objectName: "userEditCancel"
                        text: qsTr("Cancel")
                        onClicked: backend.cancelEditMessage()
                    }
                    AppButton {
                        id: editSave
                        objectName: "userEditSave"
                        primary: true
                        text: qsTr("Save & Resend")
                        enabled: editArea.text.trim().length > 0 || backend.messageHasAttachments(msg.index)
                        onClicked: userBubble.submitEdit()
                    }
                }
            }
            TapHandler {
                acceptedButtons: Qt.RightButton
                gesturePolicy: TapHandler.ReleaseWithinBounds
                onTapped: (eventPoint) => {
                    userMsgMenu.popup(userBubble, eventPoint.position.x, eventPoint.position.y)
                }
            }
            QQC2.Menu {
                id: userMsgMenu
                objectName: "userMessageMenu"
                // Inset the items so the hover highlight stays inside the rounded menu border.
                leftPadding: 6
                rightPadding: 6
                topPadding: 6
                bottomPadding: 6
                Timer {
                    interval: 250
                    running: backend.previewUserMenu && userBubble.visible
                    repeat: false
                    onTriggered: userMsgMenu.popup(userBubble, userBubble.width * 0.55, userBubble.height * 0.7)
                }
                background: Panel { kind: "menu"; implicitWidth: 180 }
                QQC2.MenuItem {
                    id: retryItem
                    leftPadding: 10
                    rightPadding: 12
                    objectName: "userRetryItem"
                    hoverEnabled: true
                    background: Rectangle {
                        radius: 8
                        color: retryItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                             : retryItem.hovered ? Theme.popupHover : "transparent"
                    }
                    text: qsTr("Retry")
                    icon.source: (typeof retryIconPath !== "undefined") ? retryIconPath : ""
                    icon.width: 18
                    icon.height: 18
                    icon.color: "transparent"
                    contentItem: RowLayout {
                        spacing: 12
                        Image {
                            source: (typeof retryIconPath !== "undefined") ? retryIconPath : ""
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                            sourceSize.width: 36
                            sourceSize.height: 36
                            fillMode: Image.PreserveAspectFit
                        }
                        QQC2.Label {
                            text: retryItem.text
                            color: Theme.popupText
                            Layout.fillWidth: true
                        }
                    }
                    onTriggered: backend.retryFromUser(msg.index)
                }
                QQC2.MenuItem {
                    id: editItem
                    leftPadding: 10
                    rightPadding: 12
                    objectName: "userEditItem"
                    enabled: !backend.busy
                    hoverEnabled: true
                    background: Rectangle {
                        radius: 8
                        color: editItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                             : editItem.hovered ? Theme.popupHover : "transparent"
                    }
                    text: qsTr("Edit")
                    contentItem: RowLayout {
                        spacing: 12
                        Image {
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                            source: (typeof editMenuIconPath !== "undefined") ? editMenuIconPath : ""
                            sourceSize.width: 48
                            sourceSize.height: 48
                            fillMode: Image.PreserveAspectFit
                            smooth: true
                            opacity: editItem.enabled ? 1 : 0.45
                        }
                        QQC2.Label {
                            text: editItem.text
                            color: Theme.popupText
                            opacity: editItem.enabled ? 1 : 0.45
                            Layout.fillWidth: true
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                    onTriggered: backend.beginEditMessage(msg.index)
                }
                QQC2.MenuItem {
                    id: translateItem
                    leftPadding: 10
                    rightPadding: 12
                    objectName: "userTranslateItem"
                    visible: backend.plugins.some(p => p.id === "translator" && p.enabled)
                    height: visible ? implicitHeight : 0
                    text: qsTr("Translate…")
                    hoverEnabled: true
                    background: Rectangle {
                        radius: 8
                        color: translateItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                             : translateItem.hovered ? Theme.popupHover : "transparent"
                    }
                    contentItem: RowLayout {
                        spacing: 12
                        Image {
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                            source: {
                                const l = backend.plugins
                                for (let i = 0; i < l.length; ++i) if (l[i].id === "translator") return l[i].icon
                                return ""
                            }
                            sourceSize.width: 48
                            sourceSize.height: 48
                            fillMode: Image.PreserveAspectFit
                            smooth: true
                        }
                        QQC2.Label {
                            text: translateItem.text
                            color: Theme.popupText
                            Layout.fillWidth: true
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                    onTriggered: backend.translateMessage(msg.index)
                }
                QQC2.MenuItem {
                    id: copyItem
                    leftPadding: 10
                    rightPadding: 12
                    objectName: "userCopyItem"
                    text: qsTr("Copy")
                    hoverEnabled: true
                    background: Rectangle {
                        radius: 8
                        color: copyItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                             : copyItem.hovered ? Theme.popupHover : "transparent"
                    }
                    contentItem: RowLayout {
                        spacing: 12
                        Image {
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                            source: (typeof copyMenuIconPath !== "undefined") ? copyMenuIconPath : ""
                            sourceSize.width: 48
                            sourceSize.height: 48
                            fillMode: Image.PreserveAspectFit
                            smooth: true
                        }
                        QQC2.Label {
                            text: copyItem.text
                            color: Theme.popupText
                            Layout.fillWidth: true
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                    onTriggered: {
                        if (userText.selectedText.length > 0)
                            userText.copy()
                        else {
                            userText.selectAll()
                            userText.copy()
                            userText.deselect()
                        }
                    }
                }
            }
        }

        // ----- assistant -----
        ColumnLayout {
            id: assistantCol
            visible: !msg.isUser && !msg.isImage && !msg.isVideo && !msg.isMusic
            // Leave room under the user bubble (and its glow) while generating.
            y: msg.streaming ? 10 : 0
            readonly property bool headerVisible: assistantHeader.visible
            readonly property bool thinkVisible: thinkBox.visible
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
                    font: Theme.smallFont
                }
                QQC2.ToolButton {
                    id: stoppedRetry
                    objectName: "stoppedRetryButton"
                    visible: assistantHeader.showStats && msg.stats.indexOf("stopped") !== -1
                    Layout.alignment: Qt.AlignVCenter
                    Layout.preferredWidth: Kirigami.Units.iconSizes.smallMedium
                    Layout.preferredHeight: Kirigami.Units.iconSizes.smallMedium
                    padding: 2
                    display: QQC2.AbstractButton.IconOnly
                    text: qsTr("Retry")
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: qsTr("Retry")
                    QQC2.ToolTip.delay: 400
                    background: Rectangle {
                        radius: 6
                        color: stoppedRetry.hovered ? Theme.accentSoft : "transparent"
                    }
                    contentItem: Image {
                        source: (typeof retryIconPath !== "undefined") ? retryIconPath : ""
                        sourceSize.width: Kirigami.Units.iconSizes.smallMedium * 2
                        sourceSize.height: Kirigami.Units.iconSizes.smallMedium * 2
                        fillMode: Image.PreserveAspectFit
                        smooth: true
                    }
                    onClicked: backend.retryAssistant(msg.index)
                }
            }

            // ----- thinking -----
            ColumnLayout {
                id: thinkBox
                visible: msg.thinking.length > 0
                Layout.fillWidth: true
                spacing: 0
                // Collapsed by default, also while streaming; only a click opens it.
                property bool userExpanded: false
                readonly property bool live: msg.streaming && msg.msgText.length === 0
                readonly property bool expanded: userExpanded

                QQC2.AbstractButton {
                    id: thinkHeader
                    objectName: "thinkingHeader"
                    Layout.fillWidth: false
                    Layout.preferredWidth: 168
                    Layout.preferredHeight: 32
                    padding: 0
                    leftPadding: 10
                    rightPadding: 10
                    hoverEnabled: true
                    Accessible.name: thinkBox.live ? qsTr("Thinking") : qsTr("Thoughts")
                    onClicked: thinkBox.userExpanded = !thinkBox.userExpanded
                    background: Item {
                        Panel { kind: "chip"; anchors.fill: parent }
                    }
                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                    contentItem: RowLayout {
                        spacing: Kirigami.Units.smallSpacing
                        Image {
                            source: (typeof thinkIconPath !== "undefined") ? thinkIconPath : ""
                            Layout.preferredWidth: Kirigami.Units.iconSizes.small
                            Layout.preferredHeight: Kirigami.Units.iconSizes.small
                            sourceSize.width: Kirigami.Units.iconSizes.small * 2
                            sourceSize.height: Kirigami.Units.iconSizes.small * 2
                            fillMode: Image.PreserveAspectFit
                            smooth: true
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
                            font.italic: false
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
                    TextEdit {
                        id: thinkText
                        objectName: "thinkingBody"
                        x: Kirigami.Units.largeSpacing
                        y: Kirigami.Units.smallSpacing
                        width: parent.width - x
                        text: msg.thinking
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.Wrap
                        color: Kirigami.Theme.disabledTextColor
                        // Plain UI sans, regular weight, 1.5x smaller than the old small font.
                        font.family: Theme.defaultFont.family
                        font.italic: false
                        font.weight: Font.Normal
                        font.pointSize: Math.max(6, Math.round(Theme.smallFont.pointSize / 1.5 * 2) / 2)
                    }
                }
            }

            // ----- project tool calls -----
            ColumnLayout {
                id: toolLogBox
                objectName: "toolLogBox"
                visible: msg.toolLog && msg.toolLog.length > 0
                Layout.fillWidth: true
                spacing: 3
                // Expanded state lives here, keyed by row index, so it survives
                // the Repeater rebuilding its rows when toolLog changes.
                property var openRows: ({})
                Repeater {
                    model: msg.toolLog || []
                    delegate: ColumnLayout {
                        id: toolLine
                        objectName: "toolRow"
                        required property var modelData
                        required property int index
                        readonly property bool expanded: !!toolLogBox.openRows[index]
                        Layout.fillWidth: true
                        spacing: 2
                        QQC2.AbstractButton {
                            id: toolHeader
                            objectName: "toolRowHeader"
                            Layout.fillWidth: true
                            padding: 3
                            leftPadding: 6
                            rightPadding: 8
                            hoverEnabled: true
                            onClicked: {
                                const o = Object.assign({}, toolLogBox.openRows)
                                o[toolLine.index] = !toolLine.expanded
                                toolLogBox.openRows = o
                            }
                            background: Rectangle {
                                radius: 11
                                color: toolHeader.hovered ? Theme.hover : Theme.chip
                                border.width: 1
                                border.color: toolLine.expanded ? Qt.rgba(0.776, 0.180, 0.227, 0.45) : Qt.rgba(1, 1, 1, 0.06)
                            }
                            HoverHandler { cursorShape: Qt.PointingHandCursor }
                            contentItem: RowLayout {
                                spacing: 6
                                Image {
                                    objectName: "toolRowIcon"
                                    source: (typeof toolIconPath !== "undefined") ? toolIconPath : ""
                                    Layout.preferredWidth: Kirigami.Units.iconSizes.small
                                    Layout.preferredHeight: Kirigami.Units.iconSizes.small
                                    sourceSize.width: Kirigami.Units.iconSizes.small * 2
                                    sourceSize.height: Kirigami.Units.iconSizes.small * 2
                                    fillMode: Image.PreserveAspectFit
                                    smooth: true
                                }
                                QQC2.Label {
                                    id: toolName
                                    text: toolLine.modelData.name || "tool"
                                    color: "#f07178"
                                    font: Theme.smallFont
                                }
                                QQC2.Label {
                                    Layout.fillWidth: true
                                    text: toolLine.modelData.summary || ""
                                    visible: text.length > 0
                                    elide: Text.ElideRight
                                    opacity: 0.6
                                    font: Theme.smallFont
                                }
                                Item { Layout.fillWidth: true; visible: !(toolLine.modelData.summary || "").length }
                                QQC2.Label {
                                    objectName: "toolRowState"
                                    readonly property string st: toolLine.modelData.state || ""
                                    visible: st === "running" || st === "denied" || st === "error" || st === "pending"
                                    text: st === "running" ? qsTr("running…")
                                        : st === "denied" ? qsTr("denied")
                                        : st === "error" ? qsTr("failed")
                                        : st === "pending" ? qsTr("needs approval") : ""
                                    color: (st === "denied" || st === "error") ? "#ff6b73"
                                         : st === "pending" ? "#f07178" : Kirigami.Theme.disabledTextColor
                                    font: Theme.smallFont
                                }
                                QQC2.Label {
                                    text: toolLine.expanded ? "▾" : "▸"
                                    opacity: 0.6
                                    font: Theme.smallFont
                                }
                            }
                        }
                        // Allow / Deny card for a mutating desktop action.
                        Rectangle {
                            objectName: "approvalCard"
                            visible: (toolLine.modelData.state || "") === "pending"
                            Layout.fillWidth: true
                            Layout.leftMargin: Kirigami.Units.largeSpacing
                            implicitHeight: approvalCol.implicitHeight + Kirigami.Units.largeSpacing * 2
                            radius: 16
                            color: Theme.chip
                            border.width: 1
                            border.color: Qt.rgba(0.776, 0.180, 0.227, 0.45)
                            ColumnLayout {
                                id: approvalCol
                                anchors.fill: parent
                                anchors.margins: Kirigami.Units.largeSpacing
                                spacing: Kirigami.Units.smallSpacing
                                QQC2.Label {
                                    Layout.fillWidth: true
                                    text: toolLine.modelData.desc || toolLine.modelData.name || ""
                                    wrapMode: Text.Wrap
                                    font.bold: true
                                }
                                QQC2.Label {
                                    Layout.fillWidth: true
                                    text: qsTr("The model wants to do this on your computer.")
                                    wrapMode: Text.Wrap
                                    opacity: 0.65
                                    font: Theme.smallFont
                                }
                                RowLayout {
                                    spacing: Kirigami.Units.smallSpacing
                                    AppButton {
                                        objectName: "approveAllow"
                                        text: qsTr("Allow")
                                        primary: true
                                        onClicked: backend.approveTool(toolLine.index, "allow")
                                    }
                                    AppButton {
                                        objectName: "approveChat"
                                        text: qsTr("Allow for this chat")
                                        onClicked: backend.approveTool(toolLine.index, "chat")
                                    }
                                    AppButton {
                                        objectName: "approveDeny"
                                        text: qsTr("Deny")
                                        onClicked: backend.approveTool(toolLine.index, "deny")
                                    }
                                }
                            }
                        }
                        QQC2.Label {
                            objectName: "toolRowResult"
                            visible: toolLine.expanded
                            Layout.fillWidth: true
                            Layout.leftMargin: Kirigami.Units.largeSpacing
                            text: toolLine.modelData.result || ""
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            color: Kirigami.Theme.disabledTextColor
                            font: Theme.smallFont
                        }
                    }
                }
            }

            // ----- answer: markdown + code blocks -----
            // Stable copy of msg.segments. The backend hands QML a brand-new JS array on every
            // streaming tick, and assigning a new array to Repeater.model destroys and recreates
            // every row (each new row is laid out once at width 0, thousands of pixels tall,
            // before it gets its real width). Syncing rows in place keeps the existing Text and
            // code items alive while the answer streams in.
            Repeater {
                id: answerRepeater
                objectName: "answerRepeater"
                model: segmentModel
                delegate: Item {
                    id: seg
                    required property int index
                    required property string segType
                    required property string segText
                    required property string segLang
                    readonly property bool isCode: segType === "code"
                    Layout.fillWidth: true
                    implicitHeight: isCode ? code.implicitHeight : md.implicitHeight
                    TextEdit {
                        id: md
                        visible: !seg.isCode
                        width: parent.width - (msg.showStopInAnswer && index === 0 ? stopRow.reservedWidth : 0)
                        text: seg.isCode ? "" : seg.segText
                        textFormat: TextEdit.MarkdownText
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.Wrap
                        color: Kirigami.Theme.textColor
                        selectedTextColor: Kirigami.Theme.highlightedTextColor
                        selectionColor: Theme.accent
                        font: Theme.defaultFont
                        onLinkActivated: (link) => {
                            // Saved files (for example a translation) open with the default application.
                            if (link.indexOf("file:") === 0) backend.openFile(link)
                            else Qt.openUrlExternally(link)
                        }
                        HoverHandler { cursorShape: md.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor }
                    }
                    CodeBlock {
                        id: code
                        visible: seg.isCode
                        width: parent.width
                        code: seg.isCode ? seg.segText : ""
                        lang: seg.isCode ? seg.segLang : ""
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
                    font: Theme.smallFont
                    opacity: 0.7
                    onClicked: { backend.copyText(msg.msgText); done = true; resetTimer.restart() }
                    Timer { id: resetTimer; interval: 1500; onTriggered: copyAll.done = false }
                }
            }
        }
    }

        ListModel { id: segmentModel }
        function syncSegments() {
            const src = msg.segments || []
            const n = src.length
            for (let i = 0; i < n; ++i) {
                const s = src[i] || ({})
                const t = s.type || "text"
                const txt = s.text || ""
                const lang = s.lang || ""
                if (i >= segmentModel.count) {
                    segmentModel.append({ "segType": t, "segText": txt, "segLang": lang })
                    continue
                }
                const cur = segmentModel.get(i)
                if (cur.segType !== t) segmentModel.setProperty(i, "segType", t)
                if (cur.segText !== txt) segmentModel.setProperty(i, "segText", txt)
                if (cur.segLang !== lang) segmentModel.setProperty(i, "segLang", lang)
            }
            while (segmentModel.count > n)
                segmentModel.remove(segmentModel.count - 1)
        }

    // Small Stop button on the same row as the thinking dots / "Translating part …" progress text,
    // right-aligned, while this chat is generating or translating.
    readonly property bool showStopRow: backend.busy && !msg.isUser && !msg.isImage && !msg.isVideo && !msg.isMusic && msg.streaming
                                        && msg.index === ListView.view.count - 1
    readonly property bool showStopInAnswer: showStopRow && !assistantCol.headerVisible && !assistantCol.thinkVisible
    QtObject {
        id: stopRow
        readonly property real reservedWidth: stopRowButton.width + Kirigami.Units.largeSpacing
    }
    AnimeIconButton {
        id: stopRowButton
        objectName: "stopUnderMessage"
        visible: msg.showStopRow
        buttonSize: Math.round(Kirigami.Units.gridUnit * 1.2)
        glyphScale: 0.62
        iconSource: (typeof sendStopIconPath !== "undefined") ? sendStopIconPath : ""
        text: qsTr("Stop")
        onClicked: backend.stop()
        // Flush with the right edge of the user message bubble above (msg.width - gridUnit).
        x: msg.width - Kirigami.Units.gridUnit - width
        y: {
            const col = assistantCol
            let top = col.y
            let h = stopRowButton.height
            if (col.headerVisible) {
                top += assistantHeader.y
                h = assistantHeader.height
            } else if (col.thinkVisible) {
                top += thinkBox.y
                h = Math.min(thinkBox.height, Kirigami.Units.gridUnit * 1.8)
            } else if (answerRepeater.count > 0 && answerRepeater.itemAt(0)) {
                const first = answerRepeater.itemAt(0)
                top += answerRepeater.y + first.y
                h = first.height
            }
            return top + (h - height) / 2
        }
    }

    Connections {
        target: msg
        function onSegmentsChanged() { msg.syncSegments() }
    }
    Connections {
        target: backend
        function onEditingMessageIndexChanged() {
            if (msg.editing)
                Qt.callLater(userBubble.startEdit)
        }
    }
    Timer {
        interval: 300
        running: backend.previewUserEdit && msg.isUser && userBubble.visible && !backend.busy
        repeat: false
        onTriggered: backend.beginEditMessage(msg.index)
    }
}
