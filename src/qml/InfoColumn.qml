import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Right-hand column of small compact cards. Every value comes from backend.info:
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
    spacing: 8
    readonly property var d: backend.info

    function gb(bytes) { return (bytes / 1073741824).toFixed(1) }
    function tokens(n) { return n >= 10000 ? (n / 1000).toFixed(0) + "k" : n >= 1000 ? (n / 1000).toFixed(1) + "k" : String(n) }

    // Compact tile: caption, value and optional sub-line on tight padding.
    component Tile: Item {
        id: tile
        property string title
        property string value
        property string note
        property real fraction: -1
        property int valueSize: 17
        property alias extra: extraHolder.data
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.alignment: Qt.AlignTop
        Layout.minimumWidth: 0
        Layout.preferredWidth: 1
        implicitHeight: col.implicitHeight + 22
        Panel { kind: "tile"; anchors.fill: parent }
        ColumnLayout {
            id: col
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 12
            anchors.topMargin: 10
            anchors.bottomMargin: 10
            spacing: 2
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                QQC2.Label {
                    text: tile.title
                    font.family: Theme.bodyFamily
                    font.pointSize: Math.max(6.5, Theme.smallFont.pointSize - 1)
                    font.letterSpacing: 0.8
                    opacity: 0.55
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
            }
            QQC2.Label {
                text: tile.value
                font.pixelSize: tile.valueSize
                font.weight: Font.DemiBold
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            QQC2.Label {
                text: tile.note
                font.family: Theme.bodyFamily
                font.pointSize: Math.max(6.5, Theme.smallFont.pointSize - 1)
                opacity: 0.55
                visible: text.length > 0
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            Rectangle {
                visible: tile.fraction >= 0
                Layout.fillWidth: true
                Layout.topMargin: 4
                implicitHeight: 4
                radius: 2
                color: Qt.rgba(1, 1, 1, 0.08)
                Rectangle {
                    width: parent.width * Math.min(1, tile.fraction)
                    height: parent.height
                    radius: 2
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
            if (aside.d.skill) return aside.d.skillNote || ""
            const bits = []
            if (aside.d.quant) bits.push(aside.d.quant)
            if (aside.d.params) bits.push(aside.d.params)
            if (aside.d.diskBytes > 0) bits.push(aside.gb(aside.d.diskBytes) + " GB")
            return bits.length ? bits.join("  ·  ") : qsTr("details unavailable")
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Tile {
            objectName: "infoContext"
            title: qsTr("CONTEXT")
            valueSize: 16
            value: aside.d.ctxUsed > 0 ? aside.tokens(aside.d.ctxUsed) + (aside.d.ctxTotal > 0 ? " / " + aside.tokens(aside.d.ctxTotal) : "") : "—"
            note: aside.d.ctxUsed <= 0 ? qsTr("no reply yet")
                : aside.d.ctxTotal > 0 ? qsTr("%1% of window").arg(Math.round(100 * aside.d.ctxUsed / aside.d.ctxTotal))
                : qsTr("not loaded")
            fraction: aside.d.ctxUsed > 0 && aside.d.ctxTotal > 0 ? aside.d.ctxUsed / aside.d.ctxTotal : -1
        }
        Tile {
            objectName: "infoSpeed"
            title: qsTr("SPEED")
            valueSize: 16
            value: aside.d.speed > 0 ? Math.round(aside.d.speed) + " tok/s" : "—"
            note: aside.d.speed > 0 ? "" : qsTr("no reply yet")
            extra: Row {
                id: bars
                spacing: 3
                height: 12
                readonly property var hist: aside.d.speedHist || []
                readonly property real peak: Math.max(1, ...hist)
                Repeater {
                    model: bars.hist
                    Rectangle {
                        required property real modelData
                        required property int index
                        width: 4
                        height: Math.max(2, 12 * modelData / bars.peak)
                        radius: 1.5
                        anchors.bottom: parent.bottom
                        color: index === bars.hist.length - 1 ? Theme.accent : Qt.rgba(1, 1, 1, 0.18)
                    }
                }
            }
        }
    }
    Tile {
        objectName: "infoGpu"
        title: qsTr("GPU MEMORY")
        value: aside.d.gpuTotal > 0 ? aside.gb(aside.d.gpuUsed) + " / " + aside.gb(aside.d.gpuTotal) + " GB"
             : aside.d.ollamaVram > 0 ? aside.gb(aside.d.ollamaVram) + " GB" : "—"
        note: {
            const name = aside.d.gpuName || qsTr("GPU")
            return aside.d.ollamaVram > 0 ? qsTr("%1  ·  Ollama %2 GB").arg(name).arg(aside.gb(aside.d.ollamaVram))
                 : aside.d.gpuTotal > 0 ? name : qsTr("not reported")
        }
        fraction: aside.d.gpuTotal > 0 ? aside.d.gpuUsed / aside.d.gpuTotal : -1
    }

    QQC2.Label {
        objectName: "skillsHeader"
        text: qsTr("SKILLS")
        Layout.topMargin: 16
        Layout.leftMargin: 6
        font.family: Theme.bodyFamily
        font.pointSize: Theme.smallFont.pointSize
        font.letterSpacing: 0.8
        opacity: 0.55
    }
    // Five 44 px skill icons do not fit in one row of the 236 px column, so they wrap into a grid.
    GridLayout {
        objectName: "skillsRow"
        Layout.fillWidth: true
        Layout.leftMargin: 2
        Layout.rightMargin: 2
        columns: 4
        columnSpacing: 10
        rowSpacing: 12
        Repeater {
            model: backend.plugins
            delegate: SkillCard {
                required property var modelData
                plugin: modelData
                onSettingsRequested: backend.openPlugin(modelData.id, "")
            }
        }
    }
    Item { Layout.preferredHeight: 4 }
}
    }
}
