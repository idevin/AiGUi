import QtQuick
import QtQuick.Controls as QQC2
import AiGUi 1.0

// Bento text field: graphite rounded field, hairline border, crimson focus ring.
QQC2.TextField {
    id: tf
    implicitHeight: Theme.inputHeight
    leftPadding: Theme.inputPaddingH
    rightPadding: Theme.inputPaddingH
    topPadding: Theme.inputPaddingV
    bottomPadding: Theme.inputPaddingV
    selectByMouse: true
    color: "#ececec"
    placeholderTextColor: "#8f8f8f"
    selectionColor: Theme.accent
    selectedTextColor: "#ffffff"
    background: Rectangle {
        radius: 12
        color: Theme.cardInset
        border.width: tf.activeFocus ? 1.5 : 1
        border.color: tf.activeFocus ? Theme.accent : Theme.hairlineStrong
        opacity: tf.enabled ? 1 : 0.5
        Behavior on border.color { ColorAnimation { duration: 140 } }
    }
}
