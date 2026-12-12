import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Bento spin box: graphite rounded field, crimson focus border, quiet up/down chevrons.
QQC2.SpinBox {
    id: sb
    implicitHeight: Theme.inputHeight
    implicitWidth: 128
    Layout.preferredHeight: Theme.inputHeight
    Layout.minimumHeight: Theme.inputHeight
    Layout.minimumWidth: 120
    height: Theme.inputHeight
    leftPadding: Theme.inputPaddingH
    rightPadding: 30
    topPadding: Theme.inputPaddingV
    bottomPadding: Theme.inputPaddingV
    editable: true
    hoverEnabled: true

    background: Rectangle {
        radius: 12
        color: Theme.cardInset
        border.width: sb.activeFocus ? 1.5 : 1
        border.color: sb.activeFocus ? Theme.accent : Theme.hairlineStrong
        opacity: sb.enabled ? 1 : 0.5
        Behavior on border.color { ColorAnimation { duration: 140 } }
    }
    contentItem: TextInput {
        text: sb.textFromValue(sb.value, sb.locale)
        font: sb.font
        color: Kirigami.Theme.textColor
        selectionColor: Theme.accent
        selectedTextColor: "#ffffff"
        horizontalAlignment: Qt.AlignLeft
        verticalAlignment: Qt.AlignVCenter
        readOnly: !sb.editable
        validator: sb.validator
        inputMethodHints: sb.inputMethodHints
    }
    component Arrow: Item {
        property bool up: true
        property bool pressed: false
        property bool hovered: false
        Rectangle {
            anchors.fill: parent
            anchors.margins: 2
            radius: 6
            color: parent.pressed ? Qt.rgba(1, 1, 1, 0.14) : parent.hovered ? Qt.rgba(1, 1, 1, 0.08) : "transparent"
        }
        Canvas {
            anchors.centerIn: parent
            width: 10; height: 6
            onPaint: {
                const c = getContext("2d")
                c.reset()
                c.strokeStyle = "#c9c9cf"
                c.lineWidth = 1.6
                c.lineCap = "round"
                c.beginPath()
                if (up) { c.moveTo(1, 5); c.lineTo(5, 1); c.lineTo(9, 5) }
                else { c.moveTo(1, 1); c.lineTo(5, 5); c.lineTo(9, 1) }
                c.stroke()
            }
            Component.onCompleted: requestPaint()
        }
        property bool up2: up
    }
    up.indicator: Arrow {
        up: true
        pressed: sb.up.pressed
        hovered: sb.up.hovered
        x: sb.width - width - 5
        y: 4
        width: 22
        height: sb.height / 2 - 5
    }
    down.indicator: Arrow {
        up: false
        pressed: sb.down.pressed
        hovered: sb.down.hovered
        x: sb.width - width - 5
        y: sb.height / 2 + 1
        width: 22
        height: sb.height / 2 - 5
    }
}
