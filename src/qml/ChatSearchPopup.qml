import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

QQC2.Popup {
    id: popup
    objectName: "chatSearchPopup"
    property bool previewOpen: false
    property string previewQuery: ""

    modal: true
    focus: true
    padding: Theme.modalPadding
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

    background: Panel { kind: "dialog" }
    QQC2.Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }

    function matches(title, projectName) {
        const q = searchField.text.trim().toLowerCase()
        if (!q)
            return true
        if ((title || "").toLowerCase().indexOf(q) !== -1)
            return true
        return (projectName || "").toLowerCase().indexOf(q) !== -1
    }

    ColumnLayout {
        id: col
        width: popup.availableWidth
        spacing: Theme.sectionSpacing

        QQC2.Label {
            text: qsTr("Search chats")
            font.weight: Font.DemiBold
            font.pointSize: Theme.defaultFont.pointSize * 1.15
            Layout.bottomMargin: Theme.titleSpacing - Theme.sectionSpacing
        }
        AppTextField {
            id: searchField
            objectName: "chatSearchField"
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.inputHeight
            placeholderText: qsTr("Filter by name")
        }

        ListView {
            id: results
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(contentHeight, Kirigami.Units.gridUnit * 18)
            Layout.topMargin: 2
            clip: true
            spacing: 4
            boundsBehavior: Flickable.StopAtBounds
            model: backend.chats

            delegate: QQC2.ItemDelegate {
                id: del
                required property var modelData
                width: ListView.view.width
                visible: popup.matches(modelData.title, modelData.projectName)
                height: visible ? implicitHeight : 0
                highlighted: modelData.id === backend.currentChatId
                // The Breeze style insets the background (leftInset), so the bar is placed
                // in delegate coordinates: inside the left padding, clear of the text.
                readonly property int barX: 7
                leftPadding: Math.max(Theme.inputPaddingH, barX + 3 + 8)
                hoverEnabled: true
                background: Rectangle {
                    id: rowBg
                    radius: 12
                    color: del.highlighted ? Theme.hover : del.hovered ? Qt.rgba(1, 1, 1, 0.06) : "transparent"
                    Rectangle {
                        visible: del.highlighted
                        width: 3; height: 16; radius: 2
                        x: del.barX - rowBg.x
                        anchors.verticalCenter: parent.verticalCenter
                        color: Theme.accent
                    }
                }
                rightPadding: Theme.inputPaddingH
                topPadding: Theme.inputPaddingV
                bottomPadding: Theme.inputPaddingV
                contentItem: ColumnLayout {
                    spacing: 2
                    QQC2.Label {
                        text: del.modelData.title
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                        font.weight: del.highlighted ? Font.DemiBold : Font.Normal
                    }
                    QQC2.Label {
                        text: del.modelData.when
                        opacity: 0.6
                        font: Theme.smallFont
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
                        if (popup.matches(backend.chats[i].title, backend.chats[i].projectName))
                            return false
                    return true
                }
                text: results.count === 0 ? qsTr("No chats yet") : qsTr("No matching chats")
                opacity: 0.6
            }
        }
    }
}
