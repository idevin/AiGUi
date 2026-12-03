import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import AiGUi 1.0

QQC2.ComboBox {
    implicitHeight: Theme.inputHeight
    Layout.preferredHeight: Theme.inputHeight
    leftPadding: Theme.inputPaddingH
    rightPadding: Theme.inputPaddingH + 8
    topPadding: Theme.inputPaddingV
    bottomPadding: Theme.inputPaddingV
}
