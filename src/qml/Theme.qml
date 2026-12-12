pragma Singleton
import QtQuick
import org.kde.kirigami as Kirigami

// Shared design tokens. The app uses one look: Bento (graphite rounded cards, soft depth
// shadows, muted palette, crimson used sparingly through Theme.accent). Dark only.
QtObject {
    id: theme
    readonly property int inputHeight: 44
    readonly property int inputPaddingH: 16
    readonly property int inputPaddingV: 11
    readonly property int chatAreaMinHeight: 60
    readonly property int modalPadding: 22
    readonly property int sectionSpacing: 14
    readonly property color accent: "#C62E3A"
    readonly property color accentHover: "#A82631"
    readonly property color accentSoft: Qt.rgba(0.776, 0.180, 0.227, 0.16)
    readonly property int titleSpacing: 16

    // Layout
    readonly property int outerMargin: 14
    readonly property int gap: 14
    readonly property int infoColumnWidth: 236
    readonly property int infoMinWindowWidth: 1100

    // Palette
    readonly property color bg: "#0e0e10"
    readonly property color card: "#1a1a1d"
    readonly property color cardAlt: "#17171a"
    readonly property color cardRaised: "#1f1f23"
    readonly property color cardInset: "#101012"
    readonly property color chip: "#222226"
    readonly property color hover: "#2a2a2f"
    readonly property color hairline: Qt.rgba(1, 1, 1, 0.06)
    readonly property color hairlineStrong: Qt.rgba(1, 1, 1, 0.12)
    readonly property color shadowSoft: Qt.rgba(0, 0, 0, 0.5)
    readonly property color danger: "#ff6b73"
    // Popups and context menus sit above the cards, so they use a lighter graphite.
    readonly property color popupBg: "#33333a"
    readonly property color popupBorder: Qt.rgba(1, 1, 1, 0.16)
    readonly property color popupHover: Qt.rgba(0.776, 0.180, 0.227, 0.42)
    readonly property color popupText: "#f6f6f8"

    property FontLoader fInter: FontLoader { source: "fonts/Inter.ttf" }
    readonly property string bodyFamily: fInter.status === FontLoader.Ready ? fInter.name : Kirigami.Theme.defaultFont.family
    readonly property real basePt: Kirigami.Theme.defaultFont.pointSize
    readonly property font defaultFont: Qt.font({ family: bodyFamily, pointSize: basePt })
    readonly property font smallFont: Qt.font({ family: bodyFamily, pointSize: Math.max(7, basePt - 1.5) })
    readonly property font fixedFont: Qt.font({ family: Kirigami.Theme.fixedWidthFont.family, pointSize: basePt - 0.5 })

    // Surface description per kind: fill, border, radius, soft shadow.
    function surface(kind) {
        const o = { fill: "transparent", border: "transparent", bw: 0, radius: 12, shadow: 0, shadowColor: "transparent", shadowY: 0 }
        switch (kind) {
        case "sidebar": return Object.assign(o, { fill: card, border: hairline, bw: 1, radius: 28, shadow: 0.9, shadowColor: shadowSoft, shadowY: 14 })
        case "chat": return Object.assign(o, { fill: cardAlt, border: hairline, bw: 1, radius: 28, shadow: 0.9, shadowColor: shadowSoft, shadowY: 14 })
        case "tile": return Object.assign(o, { fill: "#1d1d21", border: hairline, bw: 1, radius: 24, shadow: 0.8, shadowColor: shadowSoft, shadowY: 12 })
        case "input": return Object.assign(o, { fill: cardRaised, border: Qt.rgba(1, 1, 1, 0.07), bw: 1, radius: 24, shadow: 0.8, shadowColor: shadowSoft, shadowY: 10 })
        case "user": return Object.assign(o, { fill: accent, radius: 22, shadow: 0.7, shadowColor: Qt.rgba(0.78, 0.18, 0.23, 0.18), shadowY: 8 })
        case "code": return Object.assign(o, { fill: cardInset, border: hairline, bw: 1, radius: 18 })
        case "row": return Object.assign(o, { fill: hover, radius: 16 })
        case "chip": return Object.assign(o, { fill: chip, border: hairline, bw: 1, radius: 14 })
        case "pill": return Object.assign(o, { fill: hover, radius: 15 })
        case "menu": return Object.assign(o, { fill: popupBg, border: popupBorder, bw: 1, radius: 16, shadow: 0.8, shadowColor: shadowSoft, shadowY: 10 })
        case "dialog": return Object.assign(o, { fill: cardRaised, border: hairlineStrong, bw: 1, radius: 26, shadow: 1.0, shadowColor: Qt.rgba(0, 0, 0, 0.6), shadowY: 18 })
        case "approval": return Object.assign(o, { fill: chip, border: Qt.rgba(0.776, 0.180, 0.227, 0.45), bw: 1, radius: 16 })
        }
        return o
    }
}
