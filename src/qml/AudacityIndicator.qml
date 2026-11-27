import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

// Audacity 3.x (mod-script-pipe) connection status; click to start Audacity 3 and wait for the pipe.
QQC2.ToolButton {
    id: ind
    readonly property bool connected: backend.audacityStatus === "connected"
    readonly property color dot: connected ? Kirigami.Theme.positiveTextColor
                                : backend.audacityStatus === "starting" ? Kirigami.Theme.neutralTextColor
                                : Kirigami.Theme.disabledTextColor
    QQC2.ToolTip.visible: hovered
    QQC2.ToolTip.text: connected ? qsTr("Audacity 3: %1").arg(backend.audacityInfo)
                                 : qsTr("Audacity 3: %1. Click to start it.").arg(backend.audacityInfo)
    onClicked: if (!connected) backend.launchAudacity()
    contentItem: RowLayout {
        spacing: Kirigami.Units.smallSpacing
        Rectangle {
            implicitWidth: Kirigami.Units.gridUnit * 0.6
            implicitHeight: implicitWidth
            radius: width / 2
            color: ind.dot
            Behavior on color { ColorAnimation { duration: Kirigami.Units.longDuration } }
            SequentialAnimation on opacity {
                running: backend.planRunning || backend.audacityStatus === "starting"
                loops: Animation.Infinite
                alwaysRunToEnd: true
                NumberAnimation { from: 1; to: 0.3; duration: 400 }
                NumberAnimation { from: 0.3; to: 1; duration: 400 }
            }
        }
        QQC2.Label {
            text: ind.connected ? qsTr("Audacity 3") : qsTr("Audacity 3 off")
            opacity: 0.8
        }
    }
}
