import QtQuick
import QtQuick.Effects
import AiGUi 1.0

// Bento surface: rounded fill (always drawn, so software rendering still shows the card) with an optional soft depth shadow (MultiEffect) and a hairline border.
Item {
    id: p
    property string kind: "chat"
    readonly property var s: Theme.surface(kind)
    readonly property real r: s.radius

    Rectangle {
        id: fillSrc
        anchors.fill: parent
        radius: p.r
        color: p.s.fill
    }
    Rectangle {
        id: shadowFill
        anchors.fill: parent
        radius: p.r
        color: p.s.fill
        visible: false
        layer.enabled: p.s.shadow > 0
        layer.smooth: true
    }
    MultiEffect {
        visible: p.s.shadow > 0
        anchors.fill: shadowFill
        source: shadowFill
        autoPaddingEnabled: true
        shadowEnabled: true
        shadowColor: p.s.shadowColor
        shadowBlur: p.s.shadow
        shadowVerticalOffset: p.s.shadowY
        shadowOpacity: 1.0
    }
    Rectangle {
        anchors.fill: parent
        radius: p.r
        color: "transparent"
        border.width: p.s.bw
        border.color: p.s.border
        visible: p.s.bw > 0
    }
}
