import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

// Audacity 4 running / not running. Click to start it. Processing itself is local.
QQC2.ToolButton {
    id: ind
    readonly property bool running: backend.audacityStatus === "running"
    readonly property color dot: running ? Kirigami.Theme.positiveTextColor
                                : Kirigami.Theme.disabledTextColor
    QQC2.ToolTip.visible: hovered
    QQC2.ToolTip.text: running ? qsTr("Audacity 4 is running")
                               : qsTr("Audacity 4 is not running. Click to start it.")
    onClicked: if (!running) backend.launchAudacity()
    contentItem: RowLayout {
        spacing: Kirigami.Units.smallSpacing
        Rectangle {
            implicitWidth: Kirigami.Units.gridUnit * 0.6
            implicitHeight: implicitWidth
            radius: width / 2
            color: ind.dot
            Behavior on color { ColorAnimation { duration: Kirigami.Units.longDuration } }
            SequentialAnimation on opacity {
                running: backend.planRunning
                loops: Animation.Infinite
                alwaysRunToEnd: true
                NumberAnimation { from: 1; to: 0.3; duration: 400 }
                NumberAnimation { from: 0.3; to: 1; duration: 400 }
            }
        }
        QQC2.Label {
            text: ind.running ? qsTr("Audacity 4") : qsTr("Audacity 4 off")
            opacity: 0.8
        }
    }
}
