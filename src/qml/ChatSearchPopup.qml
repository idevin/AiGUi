import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

QQC2.Popup {
    id: popup
    objectName: "chatSearchPopup"
    property bool previewOpen: false
    property string previewQuery: ""

    modal: true
    focus: true
    padding: Kirigami.Units.largeSpacing
    closePolicy: QQC2.Popup.CloseOnEscape | QQC2.Popup.CloseOnPressOutside
    parent: QQC2.Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(Kirigami.Units.gridUnit * 24, QQC2.Overlay.overlay ? QQC2.Overlay.overlay.width - Kirigami.Units.gridUnit * 2 : Kirigami.Units.gridUnit * 24)
    implicitHeight: col.implicitHeight + padding * 2
    onOpened: {
        searchField.text = previewQuery
        searchField.forceActiveFocus()
        searchField.selectAll()
    }
    onPreviewOpenChanged: {
        if (previewOpen)
            open()
        else
            close()
    }
    onClosed: if (previewOpen) previewOpen = false

    background: Rectangle {
        color: "#1e1e1e"
        border.color: Qt.rgba(1, 1, 1, 0.14)
        border.width: 1
        radius: Kirigami.Units.largeSpacing
    }
    QQC2.Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }

    function matches(title) {
        const q = searchField.text.trim().toLowerCase()
        if (!q)
            return true
        return (title || "").toLowerCase().indexOf(q) !== -1
    }

    ColumnLayout {
        id: col
        width: popup.availableWidth
        spacing: Kirigami.Units.smallSpacing

        QQC2.Label {
            text: qsTr("Search chats")
            font.weight: Font.DemiBold
        }
        QQC2.TextField {
            id: searchField
            objectName: "chatSearchField"
            Layout.fillWidth: true
            placeholderText: qsTr("Filter by name")
            selectByMouse: true
        }

        ListView {
            id: results
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(contentHeight, Kirigami.Units.gridUnit * 18)
            clip: true
            spacing: 2
            boundsBehavior: Flickable.StopAtBounds
            model: backend.chats

            delegate: QQC2.ItemDelegate {
                id: del
                required property var modelData
                width: ListView.view.width
                visible: popup.matches(modelData.title)
                height: visible ? implicitHeight : 0
                highlighted: modelData.id === backend.currentChatId
                contentItem: ColumnLayout {
                    spacing: 0
                    QQC2.Label {
                        text: del.modelData.title
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                        font.weight: del.highlighted ? Font.DemiBold : Font.Normal
                    }
                    QQC2.Label {
                        text: del.modelData.when
                        opacity: 0.6
                        font: Kirigami.Theme.smallFont
                    }
                }
                onClicked: {
                    popup.close()
                    sidebar.chatRequested(modelData.id)
                }
            }

            QQC2.Label {
                anchors.centerIn: parent
                width: parent.width - Kirigami.Units.gridUnit
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                visible: {
                    if (results.count === 0)
                        return true
                    const q = searchField.text.trim()
                    if (!q)
                        return false
                    for (let i = 0; i < backend.chats.length; ++i)
                        if (popup.matches(backend.chats[i].title))
                            return false
                    return true
                }
                text: results.count === 0 ? qsTr("No chats yet") : qsTr("No matching chats")
                opacity: 0.6
            }
        }
    }
}
