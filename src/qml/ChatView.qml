import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Dialogs
import QtQuick.Effects
import org.kde.kirigami as Kirigami
import AiGUi 1.0

Item {
    id: view
    property bool sidebarOpen: true
    property string pendingId: ""
    property bool stick: true
    property bool infoFits: false
    property bool infoOpen: true
    signal toggleSidebar()
    signal toggleInfo()
    signal settingsRequested()
    property string highlightUid: ""
    property int highlightRow: -1
    function jumpToMessage(uid, row) {
        if (uid && uid.length > 0) {
            for (let i = 0; i < list.count; ++i) {
                const idx = messagesModel.index(i, 0)
                if (messagesModel.data(idx, 0x0101 + 12) === uid) { row = i; break }
            }
        }
        if (row < 0 || row >= list.count)
            return
        view.stick = false
        list.positionViewAtIndex(row, ListView.Center)
        list.libraryHighlightUid = uid || ""
        list.libraryHighlightRow = row
        highlightTimer.restart()
    }
    Timer {
        id: highlightTimer
        interval: 2200
        onTriggered: { list.libraryHighlightUid = ""; list.libraryHighlightRow = -1 }
    }
    Connections {
        target: backend
        function onLibraryJumpRequested(uid, row) { view.jumpToMessage(uid, row) }
    }

    readonly property string chatTitle: {
        const cs = backend.chats || []
        for (let i = 0; i < cs.length; ++i)
            if (cs[i].id === backend.currentChatId) return cs[i].title || ""
        return ""
    }

    Panel { kind: "chat"; anchors.fill: parent; z: -1 }

    function switchTo(cid) {
        if (cid !== "" && cid === backend.currentChatId)
            return
        pendingId = cid
        switchAnim.restart()
    }
    property bool applyingEnhanced: false
    Connections {
        target: backend
        function onComposerDraftChanged() {
            // Switched chats: show the newly visible chat's own draft and enhance error note.
            view.applyingEnhanced = true
            input.text = backend.composerDraft
            view.applyingEnhanced = false
            input.cursorPosition = input.length
            enhanceNoteTimer.stop()
            enhanceStatus.note = backend.composerEnhanceNote
            if (enhanceStatus.note.length > 0)
                enhanceNoteTimer.restart()
        }
        function onEnhanceFinished(ok, text, error) {
            if (ok && text.length > 0) {
                view.applyingEnhanced = true
                input.text = text
                view.applyingEnhanced = false
                enhanceStatus.note = ""
                input.forceActiveFocus()
                input.cursorPosition = input.length
            } else if (error.length > 0) {
                enhanceStatus.note = error
                backend.setComposerEnhanceNote(error)
                enhanceNoteTimer.restart()
            }
        }
    }
    readonly property bool hasStaged: backend.hasStagedAttachments
    function sendInput() {
        const t = input.text.trim()
        // Staged attachments can be sent on their own, without any text.
        if (t.length === 0 && !view.hasStaged)
            return
        if (backend.enhancing)
            backend.cancelEnhance()
        backend.clearEnhanceRevert()
        view.stick = true
        if (backend.busy) {
            if (t.length > 0)
                backend.mergeDuringGeneration(t)
            else
                backend.commitStagedAttachments()
        } else {
            backend.send(t)
        }
        input.text = ""
        backend.composerCleared()
    }
    function attachUrls(urls) {
        let n = 0
        for (let i = 0; i < urls.length; ++i)
            if (backend.stagePath(urls[i].toString())) n++
        if (n > 0) { view.stick = true; input.forceActiveFocus() }
    }
    function bottomY() {
        return Math.max(list.originY, list.originY + list.contentHeight - list.height)
    }
    // Pin straight to the bottom with no animation. While a reply streams, the content
    // height changes every tick; an animation restarted on each change kept chasing a
    // moving target and made the view drift and bounce.
    property bool pinning: false
    function pinBottom() {
        if (scrollAnim.running) scrollAnim.stop()
        const target = view.bottomY()
        if (Math.abs(list.contentY - target) > 0.01) {
            view.pinning = true
            list.contentY = target
            view.pinning = false
        }
    }
    function updateStick() {
        view.stick = list.atYEnd || (list.contentY + list.height >= list.originY + list.contentHeight - Kirigami.Units.gridUnit * 2)
    }
    function scrollToEnd(animated) {
        const target = view.bottomY()
        if (!animated) { view.pinBottom(); return }
        if (Math.abs(list.contentY - target) < 1) return
        scrollAnim.to = target
        scrollAnim.restart()
    }

    SequentialAnimation {
        id: switchAnim
        ParallelAnimation {
            NumberAnimation { target: messages; property: "opacity"; to: 0; duration: Kirigami.Units.shortDuration; easing.type: Easing.InQuad }
            NumberAnimation { target: slide; property: "x"; to: -Kirigami.Units.gridUnit * 2; duration: Kirigami.Units.shortDuration; easing.type: Easing.InQuad }
        }
        ScriptAction {
            script: {
                if (view.pendingId === "") backend.newChat()
                else backend.openChat(view.pendingId)
                slide.x = Kirigami.Units.gridUnit * 2
                view.stick = true
                list.positionViewAtEnd()
                input.forceActiveFocus()
            }
        }
        ParallelAnimation {
            NumberAnimation { target: messages; property: "opacity"; to: 1; duration: Kirigami.Units.longDuration; easing.type: Easing.OutCubic }
            NumberAnimation { target: slide; property: "x"; to: 0; duration: Kirigami.Units.longDuration; easing.type: Easing.OutCubic }
        }
    }

    NumberAnimation {
        id: scrollAnim
        target: list
        property: "contentY"
        duration: Kirigami.Units.longDuration
        easing.type: Easing.OutCubic
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 8
        spacing: 0

        QQC2.ToolBar {
            Layout.fillWidth: true
            background: Item {}
            contentItem: RowLayout {
                spacing: Kirigami.Units.smallSpacing
                QQC2.ToolButton {
                    icon.name: view.sidebarOpen ? "sidebar-collapse-left" : "sidebar-expand-left"
                    display: QQC2.AbstractButton.IconOnly
                    text: qsTr("Sidebar")
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: view.toggleSidebar()
                }
                QQC2.Label {
                    text: view.chatTitle
                    font.family: Theme.bodyFamily
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                    Layout.maximumWidth: 420
                }
                Item { Layout.fillWidth: true }
                AnimeIconButton {
                    id: libraryBtn
                    objectName: "libraryButton"
                    visible: (backend.currentChatId || "").length > 0
                    iconSource: (typeof libraryMenuIconPath !== "undefined") ? libraryMenuIconPath : ""
                    glyphScale: 0.66
                    text: qsTr("Library")
                    onClicked: backend.requestLibrary(backend.currentChatId)
                }
                AnimeIconButton {
                    id: modelBtn
                    objectName: "modelMenuButton"
                    visible: (backend.currentModel || "").length > 0 || backend.models.length > 0
                    iconSource: (typeof modelChipIconPath !== "undefined") ? modelChipIconPath : ""
                    glyphScale: 0.66
                    previewState: modelMenu.opened ? 1 : 0
                    text: (backend.currentModel || qsTr("Model")) + "  ·  local"
                    onClicked: modelMenu.opened ? modelMenu.close() : modelMenu.popup(modelBtn, modelBtn.width - modelMenu.width, modelBtn.height + 6)
                }
                QQC2.ToolButton {
                    objectName: "infoToggle"
                    visible: view.infoFits
                    icon.name: view.infoOpen ? "sidebar-collapse-right" : "sidebar-expand-right"
                    display: QQC2.AbstractButton.IconOnly
                    text: view.infoOpen ? qsTr("Hide info column") : qsTr("Show info column")
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: view.toggleInfo()
                }
            }
        }

        Item {
            id: messages
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            transform: Translate { id: slide }

            QQC2.ScrollView {
                anchors.fill: parent
                QQC2.ScrollBar.horizontal.policy: QQC2.ScrollBar.AlwaysOff
                // Hide the native vertical scrollbar (with arrow buttons); wheel, trackpad and flick still scroll.
                QQC2.ScrollBar.vertical.policy: QQC2.ScrollBar.AlwaysOff

                ListView {
                    id: list
                    model: messagesModel
                    property string libraryHighlightUid: ""
                    property int libraryHighlightRow: -1
                    spacing: Kirigami.Units.largeSpacing
                    topMargin: Kirigami.Units.largeSpacing * 2
                    bottomMargin: Kirigami.Units.largeSpacing * 2
                    reuseItems: false
                    cacheBuffer: 4000
                    boundsBehavior: Flickable.StopAtBounds
                    delegate: MessageDelegate {}

                    // Only the user decides whether the view follows the bottom: scrolling up
                    // releases it, coming back to the bottom re-enables it. Programmatic pins
                    // and content growth never change it.
                    onMovementEnded: view.updateStick()
                    onDragEnded: view.updateStick()
                    onFlickEnded: view.updateStick()
                    // Wheel scrolling changes contentY without always starting a movement, so any
                    // contentY change that we did not make ourselves re-evaluates following.
                    onContentYChanged: if (!view.pinning && !scrollAnim.running) view.updateStick()
                    onContentHeightChanged: if (view.stick) view.pinBottom()
                    onHeightChanged: if (view.stick) view.pinBottom()
                    onCountChanged: if (view.stick) Qt.callLater(view.pinBottom)

                }
            }

            Kirigami.PlaceholderMessage {
                anchors.centerIn: parent
                width: Math.min(parent.width - Kirigami.Units.gridUnit * 4, Kirigami.Units.gridUnit * 26)
                visible: list.count === 0
                icon.source: appIconPath
                text: backend.status === "online" ? qsTr("Start a new conversation") : qsTr("Ollama is unavailable")
                explanation: backend.status === "online"
                    ? qsTr("Model: %1. Everything runs locally on this computer. Drop an audio file here to analyse it.").arg(backend.currentModel || "—")
                    : qsTr("Check that the ollama service is running (127.0.0.1:11434).")
                opacity: visible ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Kirigami.Units.longDuration } }
            }

            // drag & drop of audio files
            DropArea {
                id: drop
                anchors.fill: parent
                keys: ["text/uri-list"]
                onDropped: (ev) => { if (ev.hasUrls) { view.attachUrls(ev.urls); ev.acceptProposedAction() } }
            }
            Rectangle {
                anchors.fill: parent
                anchors.margins: Kirigami.Units.largeSpacing
                radius: Kirigami.Units.largeSpacing * 2
                color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.12)
                border.width: 2
                border.color: Theme.accent
                opacity: drop.containsDrag ? 1 : 0
                visible: opacity > 0
                scale: drop.containsDrag ? 1 : 0.96
                Behavior on opacity { NumberAnimation { duration: Kirigami.Units.shortDuration } }
                Behavior on scale { NumberAnimation { duration: Kirigami.Units.longDuration; easing.type: Easing.OutBack } }
                Kirigami.PlaceholderMessage {
                    anchors.centerIn: parent
                    icon.name: "audio-x-generic"
                    text: qsTr("Drop audio to analyse")
                    explanation: qsTr("WAV, FLAC, MP3, OGG, M4A: analysed locally")
                }
            }

            QQC2.RoundButton {
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.margins: Kirigami.Units.largeSpacing * 2
                icon.name: "go-down"
                opacity: view.stick ? 0 : 0.9
                visible: opacity > 0
                Behavior on opacity { NumberAnimation { duration: Kirigami.Units.shortDuration } }
                onClicked: { view.stick = true; view.scrollToEnd(true) }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: inputFrame.implicitHeight + Theme.sectionSpacing * 2
            Kirigami.Theme.colorSet: Kirigami.Theme.Window
            Kirigami.Theme.inherit: false
            // Red accent instead of the desktop scheme's blue focus/highlight.
            Kirigami.Theme.highlightColor: Theme.accent
            Kirigami.Theme.focusColor: Theme.accent
            Kirigami.Theme.hoverColor: Theme.accentHover
            color: "transparent"

            Rectangle {
                id: inputFrame
                objectName: "inputFrame"
                anchors.fill: parent
                anchors.margins: Theme.sectionSpacing
                radius: 24
                color: "transparent"
                border.width: input.activeFocus ? 1.5 : 0
                border.color: Theme.accent
                Behavior on border.color { ColorAnimation { duration: 140 } }
                implicitHeight: inputRow.implicitHeight + 2
                Panel { kind: "input"; anchors.fill: parent; z: -1 }

                ColumnLayout {
                    id: inputRow
                    anchors.fill: parent
                    anchors.margins: 1
                    spacing: 0

                    QQC2.ScrollView {
                        id: inputBox
                        Layout.fillWidth: true
                        // Long drafts scroll inside the composer without showing the native vertical scrollbar.
                        QQC2.ScrollBar.vertical.policy: QQC2.ScrollBar.AlwaysOff
                        Layout.preferredHeight: Math.min(Math.max(input.implicitHeight, Theme.chatAreaMinHeight * 0.7), Kirigami.Units.gridUnit * 8)
                        AppTextArea {
                            id: input
                            objectName: "chatInput"
                            placeholderText: qsTr("Type a message…  (Enter to send, Shift+Enter for a new line)")
                            focus: true
                            background: null
                            onTextChanged: if (!view.applyingEnhanced) backend.composerTextChanged(text)
                            // Pasting an image (screenshot, copied picture) stages it in the composer.
                            // Pasted files are staged too; plain text keeps the normal paste.
                            Keys.onShortcutOverride: (event) => {
                                if (event.matches(StandardKey.Paste) && backend.clipboardHasAttachment())
                                    event.accepted = true
                            }
                            Keys.onPressed: (event) => {
                                if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) {
                                    view.sendInput()
                                    event.accepted = true
                                } else if (event.matches(StandardKey.Paste) && backend.clipboardHasAttachment()) {
                                    if (backend.stageClipboard() > 0) {
                                        view.stick = true
                                        input.forceActiveFocus()
                                    }
                                    event.accepted = true
                                }
                            }
                        }
                    }

                    // Staged files, images, videos, audio and folders: inside the box, above the
                    // "..." and Enhance prompt buttons. Hidden while nothing is staged.
                    StagedAttachments {
                        id: stagedStrip
                        Layout.fillWidth: true
                        Layout.preferredHeight: count > 0 ? implicitHeight : 0
                    }

                    // Bottom toolbar inside the box: attach + image on the left, Send/Stop on the right.
                    RowLayout {
                        id: inputTools
                        Layout.fillWidth: true
                        Layout.leftMargin: 4
                        Layout.rightMargin: 8
                        Layout.bottomMargin: 8
                        spacing: 2
                        // Three dots: opens the Attach file / Attach folder menu.
                        QQC2.ToolButton {
                            id: attachBtn
                            objectName: "attachButton"
                            Layout.alignment: Qt.AlignVCenter
                            implicitWidth: 29
                            implicitHeight: 29
                            padding: 0
                            hoverEnabled: true
                            display: QQC2.AbstractButton.IconOnly
                            text: qsTr("More actions…")
                            Accessible.name: qsTr("More actions…")
                            QQC2.ToolTip.visible: hovered && !attachMenu.visible
                            QQC2.ToolTip.delay: 400
                            QQC2.ToolTip.text: qsTr("More actions…")
                            onClicked: attachMenu.visible ? attachMenu.close() : attachMenu.open()
                            background: Rectangle {
                                radius: width / 2
                                color: attachBtn.down ? Qt.rgba(1, 1, 1, 0.16)
                                     : (attachBtn.hovered || attachMenu.visible) ? Qt.rgba(1, 1, 1, 0.10)
                                     : "transparent"
                                border.width: (attachBtn.hovered || attachMenu.visible) ? 1 : 0
                                border.color: Qt.rgba(1, 1, 1, 0.12)
                                Behavior on color { ColorAnimation { duration: 140 } }
                            }
                            contentItem: Item {
                                Row {
                                    anchors.centerIn: parent
                                    spacing: 3
                                    Repeater {
                                        model: 3
                                        Rectangle {
                                            width: 4
                                            height: 4
                                            radius: 2
                                            color: (attachBtn.hovered || attachMenu.visible) ? "#ffffff" : "#d6d6da"
                                        }
                                    }
                                }
                            }

                            QQC2.Popup {
                                id: attachMenu
                                objectName: "attachMenu"
                                // previewState: 1 = force open (tests), 0 = normal.
                                property int previewState: 0
                                onPreviewStateChanged: {
                                    if (previewState === 1) open()
                                    else if (previewState < 0) close()
                                }
                                parent: QQC2.Overlay.overlay
                                modal: false
                                focus: true
                                padding: 6
                                closePolicy: QQC2.Popup.CloseOnEscape | QQC2.Popup.CloseOnPressOutside
                                width: Kirigami.Units.gridUnit * 11
                                implicitHeight: menuCol.implicitHeight + padding * 2
                                function placeAboveButton() {
                                    const overlay = QQC2.Overlay.overlay
                                    if (!overlay)
                                        return
                                    const pt = attachBtn.mapToItem(overlay, 0, 0)
                                    x = Math.max(Kirigami.Units.smallSpacing,
                                                 Math.min(pt.x, overlay.width - width - Kirigami.Units.smallSpacing))
                                    y = pt.y - height - Kirigami.Units.smallSpacing
                                }
                                onAboutToShow: placeAboveButton()
                                onOpened: placeAboveButton()
                                background: Panel { kind: "menu" }
                                enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 140 } }
                                exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: 100 } }

                                component AttachMenuItem: QQC2.ItemDelegate {
                                    id: mi
                                    property url iconSource
                                    Layout.fillWidth: true
                                    implicitHeight: Theme.inputHeight
                                    leftPadding: 10
                                    rightPadding: 12
                                    hoverEnabled: true
                                    background: Rectangle {
                                        radius: Kirigami.Units.largeSpacing / 1.5
                                        color: mi.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                                             : mi.hovered ? Theme.popupHover
                                             : "transparent"
                                        border.width: mi.hovered ? 1 : 0
                                        border.color: Qt.rgba(1, 1, 1, 0.18)
                                        Behavior on color { ColorAnimation { duration: 140 } }
                                    }
                                    contentItem: RowLayout {
                                        spacing: 12
                                        Image {
                                            Layout.preferredWidth: 24
                                            Layout.preferredHeight: 24
                                            source: mi.iconSource
                                            sourceSize.width: 48
                                            sourceSize.height: 48
                                            fillMode: Image.PreserveAspectFit
                                            smooth: true
                                            scale: mi.hovered ? 1.1 : 1
                                            Behavior on scale { NumberAnimation { duration: 160; easing.type: Easing.OutBack } }
                                        }
                                        QQC2.Label {
                                            text: mi.text
                                            Layout.fillWidth: true
                                            color: Theme.popupText
                                            elide: Text.ElideRight
                                        }
                                    }
                                }

                                contentItem: ColumnLayout {
                                    id: menuCol
                                    spacing: 2
                                    AttachMenuItem {
                                        objectName: "libraryMenuItem"
                                        text: qsTr("Library")
                                        iconSource: (typeof libraryMenuIconPath !== "undefined") ? libraryMenuIconPath : ""
                                        enabled: (backend.currentChatId || "").length > 0
                                        opacity: enabled ? 1 : 0.45
                                        onClicked: { attachMenu.close(); backend.requestLibrary(backend.currentChatId) }
                                    }
                                    AttachMenuItem {
                                        objectName: "attachFileItem"
                                        text: qsTr("Attach file…")
                                        iconSource: (typeof attachFileIconPath !== "undefined") ? attachFileIconPath : ""
                                        onClicked: { attachMenu.close(); fileDialog.open() }
                                    }
                                    AttachMenuItem {
                                        objectName: "attachFolderItem"
                                        text: qsTr("Attach folder…")
                                        iconSource: (typeof attachFolderIconPath !== "undefined") ? attachFolderIconPath : ""
                                        onClicked: { attachMenu.close(); folderDialog.open() }
                                    }
                                    AttachMenuItem {
                                        objectName: "generateImageItem"
                                        text: qsTr("Generate image")
                                        iconSource: (typeof generateImageMenuIconPath !== "undefined") ? generateImageMenuIconPath : ""
                                        enabled: !backend.busy && input.text.trim().length > 0
                                        opacity: enabled ? 1 : 0.45
                                        onClicked: {
                                            attachMenu.close()
                                            const t = input.text.trim()
                                            if (t.length === 0 || backend.busy)
                                                return
                                            view.stick = true
                                            backend.generateImage(t)
                                            input.text = ""
                                            backend.composerCleared()
                                        }
                                    }
                                }
                            }
                        }
                        AnimeIconButton {
                            id: enhanceBtn
                            objectName: "enhancePromptButton"
                            Layout.alignment: Qt.AlignVCenter
                            buttonSize: 29
                            glyphScale: 0.55
                            subtle: true
                            iconSource: (typeof enhanceIconPath !== "undefined") ? enhanceIconPath : ""
                            text: backend.enhancing ? qsTr("Cancel enhancing") : qsTr("Enhance prompt")
                            enabled: backend.enhancing || (!backend.busy && input.text.trim().length > 0)
                            opacity: enabled ? 1 : 0.4
                            Behavior on opacity { NumberAnimation { duration: 160 } }
                            onClicked: backend.enhancing ? backend.cancelEnhance() : backend.enhancePrompt(input.text)
                            Rectangle {
                                anchors.centerIn: parent
                                width: parent.width - 4
                                height: width
                                radius: width / 2
                                color: "transparent"
                                border.width: 2
                                border.color: Theme.accent
                                visible: backend.enhancing
                                opacity: 0.9
                                RotationAnimator on rotation {
                                    running: backend.enhancing
                                    from: 0
                                    to: 360
                                    duration: 1100
                                    loops: Animation.Infinite
                                }
                                // small gap in the ring, like a spinner
                                Rectangle {
                                    width: 6
                                    height: 4
                                    color: "#1b1b1e"
                                    anchors.top: parent.top
                                    anchors.topMargin: -2
                                    anchors.horizontalCenter: parent.horizontalCenter
                                }
                            }
                        }
                        QQC2.Label {
                            id: enhanceStatus
                            objectName: "enhanceStatus"
                            Layout.alignment: Qt.AlignVCenter
                            Layout.leftMargin: 6
                            font: Theme.smallFont
                            opacity: 0.7
                            visible: text.length > 0
                            elide: Text.ElideRight
                            Layout.maximumWidth: 260
                            text: backend.enhancing ? qsTr("Enhancing prompt…") : enhanceStatus.note
                            property string note: ""
                            Timer {
                                id: enhanceNoteTimer
                                interval: 5000
                                onTriggered: {
                                    enhanceStatus.note = ""
                                    backend.setComposerEnhanceNote("")
                                }
                            }
                        }
                        QQC2.ToolButton {
                            id: revertEnhanceBtn
                            objectName: "revertEnhanceButton"
                            Layout.alignment: Qt.AlignVCenter
                            visible: backend.canRevertEnhance && !backend.enhancing
                            text: qsTr("Revert")
                            display: QQC2.AbstractButton.TextOnly
                            font: Theme.smallFont
                            QQC2.ToolTip.visible: hovered
                            QQC2.ToolTip.text: qsTr("Restore the original draft")
                            onClicked: {
                                const t = backend.revertEnhancedPrompt()
                                if (t.length > 0) {
                                    view.applyingEnhanced = true
                                    input.text = t
                                    view.applyingEnhanced = false
                                }
                                enhanceStatus.note = ""
                                input.forceActiveFocus()
                            }
                        }
                        Item { Layout.fillWidth: true }
                        AnimeIconButton {
                            id: sendBtn
                            objectName: "sendButton"
                            Layout.alignment: Qt.AlignVCenter
                            readonly property bool showSend: !backend.busy
                            text: showSend ? qsTr("Send") : qsTr("Stop")
                            iconSource: showSend
                                ? ((typeof sendArrowIconPath !== "undefined") ? sendArrowIconPath : "")
                                : ((typeof sendStopIconPath !== "undefined") ? sendStopIconPath : "")
                            hoverRotation: showSend ? 28 : 0
                            glyphScale: 0.70
                            // Same compact size as the 29 px attach / enhance buttons on the left.
                            buttonSize: 29
                            accent: showSend && (input.text.trim().length > 0 || view.hasStaged)
                            enabled: backend.busy || input.text.trim().length > 0 || view.hasStaged
                            opacity: (backend.busy || input.text.trim().length > 0 || view.hasStaged) ? 1 : 0.45
                            Behavior on opacity { NumberAnimation { duration: 160 } }
                            onClicked: backend.busy ? backend.stop() : view.sendInput()
                        }
                    }
                }
            }
        }
    }

    RememberedFileDialog {
        directoryPurpose: "open"
        id: fileDialog
        title: qsTr("Attach file")
        fileMode: FileDialog.OpenFiles
        nameFilters: [
            qsTr("All files (*)"),
            qsTr("Documents (*.pdf *.docx *.doc *.odt *.rtf *.epub)"),
            qsTr("Spreadsheets & slides (*.xlsx *.xls *.ods *.pptx *.ppt *.odp)"),
            qsTr("Text & subtitles (*.txt *.md *.csv *.html *.srt *.vtt)"),
            qsTr("Images (*.png *.jpg *.jpeg *.webp *.gif)"),
            qsTr("Audio (*.mp3 *.wav *.ogg *.m4a *.flac)"),
            qsTr("Videos (*.mp4 *.webm *.mov *.mkv *.avi *.m4v)")
        ]
        onAccepted: view.attachUrls(selectedFiles)
    }

    RememberedFolderDialog {
        id: folderDialog
        title: qsTr("Attach folder")
        onAccepted: {
            if (backend.stageFolder(chosenFolder.toString())) {
                view.stick = true
                input.forceActiveFocus()
            }
        }
    }

    Shortcut { sequence: "Ctrl+O"; onActivated: attachMenu.open() }
    Shortcut { sequence: "Ctrl+N"; onActivated: view.switchTo("") }
    Shortcut { sequence: "Ctrl+Shift+T"; onActivated: backend.openPlugin("translator", "") }
    Shortcut { sequence: "Escape"; enabled: backend.busy; onActivated: backend.stop() }
    ModelMenu {
        id: modelMenu
        onInfoRequested: modelDialog.openInfo()
        onPullRequested: modelDialog.openPull()
        onSettingsRequested: view.settingsRequested()
    }
    ModelDialog { id: modelDialog }
}
