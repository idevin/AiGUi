import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

RowLayout {
    id: ind
    spacing: Kirigami.Units.smallSpacing
    readonly property color dotColor: backend.status === "online" ? Kirigami.Theme.positiveTextColor
                                     : backend.status === "offline" ? Kirigami.Theme.negativeTextColor
                                     : Kirigami.Theme.neutralTextColor
    Item {
        implicitWidth: Kirigami.Units.gridUnit * 0.9
        implicitHeight: implicitWidth
        Rectangle {
            id: halo
            anchors.centerIn: parent
            width: parent.width; height: width; radius: width / 2
            color: ind.dotColor
            opacity: 0
            SequentialAnimation on scale {
                loops: Animation.Infinite
                running: backend.status === "online" || backend.busy
                NumberAnimation { from: 0.6; to: 1.8; duration: backend.busy ? 700 : 1800; easing.type: Easing.OutQuad }
                PauseAnimation { duration: 400 }
            }
            SequentialAnimation on opacity {
                loops: Animation.Infinite
                running: backend.status === "online" || backend.busy
                NumberAnimation { from: 0.5; to: 0; duration: backend.busy ? 700 : 1800; easing.type: Easing.OutQuad }
                PauseAnimation { duration: 400 }
            }
        }
        Rectangle {
            anchors.centerIn: parent
            width: parent.width * 0.7; height: width; radius: width / 2
            color: ind.dotColor
            Behavior on color { ColorAnimation { duration: Kirigami.Units.longDuration } }
        }
    }
    QQC2.Label {
        text: backend.status === "online" ? ("Ollama " + backend.version + (backend.busy ? qsTr(" · generating…") : qsTr(" · online")))
            : backend.status === "offline" ? qsTr("Ollama offline") : qsTr("Checking…")
        opacity: 0.8
    }
}
