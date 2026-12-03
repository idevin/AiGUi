import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import AiGUi 1.0

QQC2.SpinBox {
    implicitHeight: Theme.inputHeight
    implicitWidth: 128
    Layout.preferredHeight: Theme.inputHeight
    Layout.minimumHeight: Theme.inputHeight
    Layout.minimumWidth: 120
    height: Theme.inputHeight
    leftPadding: Theme.inputPaddingH
    rightPadding: Theme.inputPaddingH
    topPadding: Theme.inputPaddingV
    bottomPadding: Theme.inputPaddingV
    editable: true
}
