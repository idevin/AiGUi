import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Dialogs
import org.kde.kirigami as Kirigami
import AiGUi 1.0

Item {
    id: view
    property bool sidebarOpen: true
    property string pendingId: ""
    property bool stick: true
    signal toggleSidebar()

    function switchTo(cid) {
        if (cid !== "" && cid === backend.currentChatId)
            return
        pendingId = cid
        switchAnim.restart()
    }
    function sendInput() {
        const t = input.text.trim()
        if (t.length === 0 || backend.busy)
            return
        view.stick = true
        backend.send(t)
        input.text = ""
    }
    function attachUrls(urls) {
        let n = 0
        for (let i = 0; i < urls.length; ++i)
            if (backend.attachAudio(urls[i].toString())) n++
        if (n > 0) { view.stick = true; input.forceActiveFocus() }
    }
    function scrollToEnd(animated) {
        const target = Math.max(list.originY, list.originY + list.contentHeight - list.height)
        if (!animated) { list.contentY = target; return }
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
        spacing: 0

        QQC2.ToolBar {
            Layout.fillWidth: true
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
                Item { Layout.fillWidth: true }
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

                ListView {
                    id: list
                    model: messagesModel
                    spacing: Kirigami.Units.largeSpacing
                    topMargin: Kirigami.Units.largeSpacing * 2
                    bottomMargin: Kirigami.Units.largeSpacing * 2
                    reuseItems: false
                    cacheBuffer: 4000
                    boundsBehavior: Flickable.StopAtBounds
                    delegate: MessageDelegate {}

                    onContentYChanged: {
                        if (!scrollAnim.running && (moving || dragging || flicking || !atYEnd))
                            view.stick = atYEnd || (contentY + height >= originY + contentHeight - Kirigami.Units.gridUnit * 2)
                    }
                    onContentHeightChanged: if (view.stick) view.scrollToEnd(true)
                    onCountChanged: if (view.stick) Qt.callLater(view.scrollToEnd, true)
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
                color: Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.12)
                border.width: 2
                border.color: Kirigami.Theme.highlightColor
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

        Kirigami.Separator { Layout.fillWidth: true }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: inputRow.implicitHeight + Theme.modalPadding
            Kirigami.Theme.colorSet: Kirigami.Theme.Window
            Kirigami.Theme.inherit: false
            color: Kirigami.Theme.backgroundColor

            RowLayout {
                id: inputRow
                anchors.fill: parent
                anchors.margins: Theme.sectionSpacing
                spacing: Theme.sectionSpacing

                QQC2.ToolButton {
                    Layout.alignment: Qt.AlignBottom
                    icon.name: "mail-attachment"
                    display: QQC2.AbstractButton.IconOnly
                    text: qsTr("Attach audio file")
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: qsTr("Attach an audio file for analysis (Ctrl+O)")
                    onClicked: fileDialog.open()
                }
                QQC2.ToolButton {
                    Layout.alignment: Qt.AlignBottom
                    icon.name: "folder-image"
                    display: QQC2.AbstractButton.IconOnly
                    text: qsTr("Generate image")
                    enabled: !backend.busy && input.text.trim().length > 0
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: backend.comfyOnline ? qsTr("Generate an image from this prompt")
                                                            : qsTr("ComfyUI is offline — start the comfyui service")
                    onClicked: {
                        const t = input.text.trim()
                        if (t.length === 0 || backend.busy)
                            return
                        view.stick = true
                        backend.generateImage(t)
                        input.text = ""
                    }
                }
                Item {
                    id: inputBox
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(Math.max(input.implicitHeight, Theme.chatAreaMinHeight), Kirigami.Units.gridUnit * 9)
                    QQC2.ScrollView {
                        anchors.fill: parent
                        AppTextArea {
                            id: input
                            objectName: "chatInput"
                            placeholderText: qsTr("Type a message…  (Enter to send, Shift+Enter for a new line)")
                            focus: true
                            rightPadding: Theme.inputPaddingH + sendBtn.width + Kirigami.Units.smallSpacing
                            Keys.onPressed: (event) => {
                                if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) {
                                    view.sendInput()
                                    event.accepted = true
                                }
                            }
                        }
                    }
                    AnimeIconButton {
                        id: sendBtn
                        objectName: "sendButton"
                        anchors.right: parent.right
                        anchors.rightMargin: 4
                        anchors.verticalCenter: parent.verticalCenter
                        text: backend.busy ? qsTr("Stop") : qsTr("Send")
                        iconSource: backend.busy
                            ? ((typeof sendStopIconPath !== "undefined") ? sendStopIconPath : "")
                            : ((typeof sendArrowIconPath !== "undefined") ? sendArrowIconPath : "")
                        hoverRotation: backend.busy ? 0 : 28
                        glyphScale: 0.70
                        enabled: backend.busy || (input.text.trim().length > 0 && backend.status === "online")
                        opacity: (backend.busy || input.text.trim().length > 0) ? 1 : 0.45
                        Behavior on opacity { NumberAnimation { duration: 160 } }
                        onClicked: backend.busy ? backend.stop() : view.sendInput()
                    }
                }
            }
        }
    }

    FileDialog {
        id: fileDialog
        title: qsTr("Attach audio file")
        fileMode: FileDialog.OpenFiles
        nameFilters: [qsTr("Audio files (*.wav *.flac *.mp3 *.ogg *.oga *.opus *.m4a *.aac *.aiff *.aif)"), qsTr("All files (*)")]
        onAccepted: view.attachUrls(selectedFiles)
    }

    Shortcut { sequence: "Ctrl+O"; onActivated: fileDialog.open() }
    Shortcut { sequence: "Ctrl+N"; onActivated: view.switchTo("") }
    Shortcut { sequence: "Escape"; enabled: backend.busy; onActivated: backend.stop() }
}
