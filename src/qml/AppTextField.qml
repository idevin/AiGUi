import QtQuick
import QtQuick.Controls as QQC2
import AiGUi 1.0

QQC2.TextField {
    implicitHeight: Theme.inputHeight
    leftPadding: Theme.inputPaddingH
    rightPadding: Theme.inputPaddingH
    topPadding: Theme.inputPaddingV
    bottomPadding: Theme.inputPaddingV
    selectByMouse: true
}
