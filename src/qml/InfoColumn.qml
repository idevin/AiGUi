import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Right-hand column of small cards. Every value comes from backend.info:
// model details from Ollama /api/show and /api/tags, context from the last reply's
// prompt_eval_count + eval_count against the loaded context length in /api/ps,
// GPU memory from nvidia-smi, speed from the last reply's eval_count / eval_duration.
Item {
    id: infoRoot
    clip: flick.contentHeight > flick.height

    Flickable {
        id: flick
        anchors.fill: parent
        contentWidth: width
        contentHeight: aside.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        QQC2.ScrollBar.vertical: QQC2.ScrollBar { policy: QQC2.ScrollBar.AsNeeded; width: 6 }

ColumnLayout {
    id: aside
    width: flick.width
    spacing: Theme.gap
    readonly property var d: backend.info

    function gb(bytes) { return (bytes / 1073741824).toFixed(1) }
    function tokens(n) { return n >= 10000 ? (n / 1000).toFixed(0) + "k" : n >= 1000 ? (n / 1000).toFixed(1) + "k" : String(n) }

    component Tile: Item {
        id: tile
        property string title
        property string value
        property string note
        property real fraction: -1
        property alias extra: extraHolder.data
        Layout.fillWidth: true
        implicitHeight: col.implicitHeight + 36
        Panel { kind: "tile"; anchors.fill: parent }
        ColumnLayout {
            id: col
            anchors.fill: parent
            anchors.margins: 18
            spacing: 6
            QQC2.Label { text: tile.title; font.family: Theme.bodyFamily; font.pointSize: Theme.smallFont.pointSize; font.letterSpacing: 0.8; opacity: 0.55 }
            QQC2.Label { text: tile.value; font.pixelSize: 24; font.weight: Font.DemiBold; elide: Text.ElideRight; Layout.fillWidth: true }
            QQC2.Label { text: tile.note; font: Theme.smallFont; opacity: 0.55; visible: text.length > 0; wrapMode: Text.Wrap; Layout.fillWidth: true }
            Rectangle {
                visible: tile.fraction >= 0
                Layout.fillWidth: true
                Layout.topMargin: 4
                implicitHeight: 6
                radius: 3
                color: Qt.rgba(1, 1, 1, 0.08)
                Rectangle {
                    width: parent.width * Math.min(1, tile.fraction)
                    height: parent.height
                    radius: 3
                    color: Theme.accent
                    Behavior on width { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
                }
            }
            Item { id: extraHolder; Layout.fillWidth: true; implicitHeight: childrenRect.height }
        }
    }

    Tile {
        objectName: "infoModel"
        title: qsTr("MODEL")
        value: aside.d.model || "—"
        note: {
            const bits = []
            if (aside.d.quant) bits.push(aside.d.quant)
            if (aside.d.params) bits.push(aside.d.params)
            if (aside.d.diskBytes > 0) bits.push(aside.gb(aside.d.diskBytes) + " GB")
            return bits.length ? bits.join("  ·  ") : qsTr("details unavailable")
        }
    }
    Tile {
        objectName: "infoContext"
        title: qsTr("CONTEXT")
        value: aside.d.ctxUsed > 0 ? aside.tokens(aside.d.ctxUsed) + (aside.d.ctxTotal > 0 ? " / " + aside.tokens(aside.d.ctxTotal) : "") : "—"
        note: aside.d.ctxUsed <= 0 ? qsTr("no reply in this chat yet")
            : aside.d.ctxTotal > 0 ? qsTr("%1% of the window").arg(Math.round(100 * aside.d.ctxUsed / aside.d.ctxTotal))
            : qsTr("model is not loaded")
        fraction: aside.d.ctxUsed > 0 && aside.d.ctxTotal > 0 ? aside.d.ctxUsed / aside.d.ctxTotal : -1
    }
    Tile {
        objectName: "infoGpu"
        title: qsTr("GPU MEMORY")
        value: aside.d.gpuTotal > 0 ? aside.gb(aside.d.gpuUsed) + " / " + aside.gb(aside.d.gpuTotal) + " GB"
             : aside.d.ollamaVram > 0 ? aside.gb(aside.d.ollamaVram) + " GB" : "—"
        note: {
            const name = aside.d.gpuName || qsTr("GPU")
            return aside.d.ollamaVram > 0 ? qsTr("%1  ·  Ollama uses %2 GB").arg(name).arg(aside.gb(aside.d.ollamaVram))
                 : aside.d.gpuTotal > 0 ? name : qsTr("not reported")
        }
        fraction: aside.d.gpuTotal > 0 ? aside.d.gpuUsed / aside.d.gpuTotal : -1
    }
    Tile {
        objectName: "infoSpeed"
        title: qsTr("SPEED")
        value: aside.d.speed > 0 ? Math.round(aside.d.speed) + " tok/s" : "—"
        note: aside.d.speed > 0 ? "" : qsTr("no reply yet")
        extra: Row {
            id: bars
            spacing: 5
            height: 40
            readonly property var hist: aside.d.speedHist || []
            readonly property real peak: Math.max(1, ...hist)
            Repeater {
                model: bars.hist
                Rectangle {
                    required property real modelData
                    required property int index
                    width: 12
                    height: Math.max(4, 40 * modelData / bars.peak)
                    radius: 3
                    anchors.bottom: parent.bottom
                    color: index === bars.hist.length - 1 ? Theme.accent : Qt.rgba(1, 1, 1, 0.14)
                }
            }
        }
    }

    QQC2.Label {
        objectName: "skillsHeader"
        text: qsTr("SKILLS")
        Layout.topMargin: 6
        Layout.leftMargin: 6
        font.family: Theme.bodyFamily
        font.pointSize: Theme.smallFont.pointSize
        font.letterSpacing: 0.8
        opacity: 0.55
    }
    RowLayout {
        objectName: "skillsRow"
        Layout.fillWidth: true
        Layout.leftMargin: 2
        spacing: 14
        Repeater {
            model: backend.plugins
            delegate: SkillCard {
                required property var modelData
                plugin: modelData
                onSettingsRequested: backend.openPlugin(modelData.id, "")
            }
        }
        Item { Layout.fillWidth: true }
    }
    Item { Layout.preferredHeight: 4 }
}
    }
}
