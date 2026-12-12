import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Bento combo box: graphite rounded field with a hairline border that turns crimson on focus,
// and a graphite popup with rounded rows.
QQC2.ComboBox {
    id: cb
    implicitHeight: Theme.inputHeight
    Layout.preferredHeight: Theme.inputHeight
    leftPadding: Theme.inputPaddingH
    rightPadding: 34
    topPadding: Theme.inputPaddingV
    bottomPadding: Theme.inputPaddingV
    hoverEnabled: true

    background: Rectangle {
        radius: 12
        color: cb.down || cb.hovered ? Theme.hover : Theme.chip
        border.width: cb.activeFocus || cb.popup.visible ? 1.5 : 1
        border.color: cb.activeFocus || cb.popup.visible ? Theme.accent : Theme.hairlineStrong
        opacity: cb.enabled ? 1 : 0.5
        Behavior on border.color { ColorAnimation { duration: 140 } }
    }
    indicator: Item {
        x: cb.width - width - 12
        y: Math.round((cb.height - height) / 2)
        width: 12
        height: 8
        Canvas {
            anchors.fill: parent
            onPaint: {
                const c = getContext("2d")
                c.reset()
                c.strokeStyle = "#c9c9cf"
                c.lineWidth = 1.6
                c.lineCap = "round"
                c.beginPath(); c.moveTo(1, 1.5); c.lineTo(6, 6.5); c.lineTo(11, 1.5); c.stroke()
            }
        }
    }
    // A TextField (not a Label) because the KDE style touches it as a text input.
    contentItem: QQC2.TextField {
        text: cb.editable ? cb.editText : cb.displayText
        font: cb.font
        color: Kirigami.Theme.textColor
        selectionColor: Theme.accent
        selectedTextColor: "#ffffff"
        verticalAlignment: TextInput.AlignVCenter
        enabled: true
        readOnly: true
        padding: 0
        background: null
        opacity: cb.enabled ? 1 : 0.5
    }
    delegate: QQC2.ItemDelegate {
        id: di
        required property var model
        required property int index
        width: ListView.view ? ListView.view.width : cb.width
        height: 36
        leftPadding: 12
        highlighted: cb.highlightedIndex === index
        hoverEnabled: true
        contentItem: QQC2.Label {
            text: di.model[cb.textRole] !== undefined ? di.model[cb.textRole] : String(di.modelData)
            color: Kirigami.Theme.textColor
            font: di.font
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: 9
            color: di.highlighted ? Theme.accentSoft : di.hovered ? Qt.rgba(1, 1, 1, 0.06) : "transparent"
            Rectangle {
                visible: di.highlighted
                width: 3; height: 14; radius: 2
                x: 2
                anchors.verticalCenter: parent.verticalCenter
                color: Theme.accent
            }
        }
    }
    popup: QQC2.Popup {
        y: cb.height + 6
        width: cb.width
        implicitHeight: Math.min(contentItem.implicitHeight + topPadding + bottomPadding, 320)
        padding: 6
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: cb.popup.visible ? cb.delegateModel : null
            currentIndex: cb.highlightedIndex
            QQC2.ScrollIndicator.vertical: QQC2.ScrollIndicator {}
        }
        background: Panel { kind: "menu" }
    }
}
