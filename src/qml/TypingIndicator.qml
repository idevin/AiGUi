import QtQuick
import org.kde.kirigami as Kirigami

Row {
    id: dots
    spacing: Kirigami.Units.smallSpacing
    property bool running: visible
    Repeater {
        model: 3
        delegate: Rectangle {
            id: dot
            required property int index
            width: Kirigami.Units.gridUnit * 0.5
            height: width
            radius: width / 2
            color: Kirigami.Theme.textColor
            opacity: 0.3
            SequentialAnimation on y {
                running: dots.running
                loops: Animation.Infinite
                PauseAnimation { duration: dot.index * 150 }
                NumberAnimation { from: 0; to: -Kirigami.Units.smallSpacing * 2; duration: 280; easing.type: Easing.OutQuad }
                NumberAnimation { to: 0; duration: 280; easing.type: Easing.InQuad }
                PauseAnimation { duration: (2 - dot.index) * 150 + 200 }
            }
            SequentialAnimation on opacity {
                running: dots.running
                loops: Animation.Infinite
                PauseAnimation { duration: dot.index * 150 }
                NumberAnimation { from: 0.3; to: 0.9; duration: 280 }
                NumberAnimation { to: 0.3; duration: 280 }
                PauseAnimation { duration: (2 - dot.index) * 150 + 200 }
            }
        }
    }
}
