import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

QQC2.Slider {
    id: slider
    implicitHeight: 22
    Layout.preferredHeight: 22
    Layout.alignment: Qt.AlignVCenter
    padding: 0
    hoverEnabled: true
    background: Rectangle {
        x: slider.leftPadding
        y: (slider.height - height) / 2
        width: slider.availableWidth
        implicitWidth: 80
        implicitHeight: 4
        height: 4
        radius: 2
        color: "#39393f"
        Rectangle {
            width: parent.width * slider.visualPosition
            height: parent.height
            radius: 2
            color: Theme.accent
        }
    }
    handle: Rectangle {
        x: slider.leftPadding + slider.visualPosition * (slider.availableWidth - width)
        y: (slider.height - height) / 2
        implicitWidth: 12
        implicitHeight: 12
        radius: 6
        color: Theme.accent
        border.width: slider.hovered || slider.pressed || slider.visualFocus ? 1.5 : 1
        border.color: slider.hovered || slider.pressed || slider.visualFocus ? "#fcfcfc" : "#e3636c"
    }

}
