import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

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
                    text: "Боковая панель"
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: view.toggleSidebar()
                }
                QQC2.Label { text: "Модель:" }
                QQC2.ComboBox {
                    id: modelBox
                    model: backend.models
                    enabled: !backend.busy && count > 0
                    Layout.preferredWidth: Kirigami.Units.gridUnit * 12
                    displayText: count > 0 ? currentText : "нет моделей"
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
                    text: "Обновить список моделей"
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: backend.refreshModels()
                }
                QQC2.Switch {
                    text: "Размышления"
                    checked: backend.thinkEnabled
                    onToggled: backend.thinkEnabled = checked
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: "Режим thinking у qwen3 (выключите для быстрых ответов)"
                }
                Item { Layout.fillWidth: true }
                StatusIndicator {}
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
                text: backend.status === "online" ? "Начните новый разговор" : "Ollama недоступна"
                explanation: backend.status === "online"
                    ? "Модель: " + (backend.currentModel || "—") + ". Всё работает локально на этом компьютере."
                    : "Проверьте, что служба ollama запущена (127.0.0.1:11434)."
                opacity: visible ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Kirigami.Units.longDuration } }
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
            implicitHeight: inputRow.implicitHeight + Kirigami.Units.largeSpacing * 2
            Kirigami.Theme.colorSet: Kirigami.Theme.Window
            Kirigami.Theme.inherit: false
            color: Kirigami.Theme.backgroundColor

            RowLayout {
                id: inputRow
                anchors.fill: parent
                anchors.margins: Kirigami.Units.largeSpacing
                spacing: Kirigami.Units.largeSpacing

                QQC2.ScrollView {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(Math.max(input.implicitHeight, Kirigami.Units.gridUnit * 2.2), Kirigami.Units.gridUnit * 9)
                    QQC2.TextArea {
                        id: input
                        placeholderText: "Напишите сообщение…  (Enter — отправить, Shift+Enter — новая строка)"
                        wrapMode: TextEdit.Wrap
                        focus: true
                        Keys.onPressed: (event) => {
                            if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) {
                                view.sendInput()
                                event.accepted = true
                            }
                        }
                    }
                }
                QQC2.Button {
                    Layout.alignment: Qt.AlignBottom
                    text: backend.busy ? "Стоп" : "Отправить"
                    icon.name: backend.busy ? "media-playback-stop" : "document-send"
                    enabled: backend.busy || (input.text.trim().length > 0 && backend.status === "online")
                    onClicked: backend.busy ? backend.stop() : view.sendInput()
                }
            }
        }
    }

    Shortcut { sequence: "Ctrl+N"; onActivated: view.switchTo("") }
    Shortcut { sequence: "Escape"; enabled: backend.busy; onActivated: backend.stop() }
}
