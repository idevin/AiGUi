import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

// Icon-only "New chat" control. The plus is an anime-style tapered cross
// (cyan glow on the left, pink on the right). Hover: spring scale, 90° turn,
// glow; press: squish. Honours prefers-reduced-motion when Qt exposes it.
QQC2.ToolButton {
    id: btn
    objectName: "newChatButton"
    // 0 = follow the pointer; 1 = force hover (tests); -1 = force idle (tests).
    property int previewState: 0

    readonly property bool reduceMotion: !!(Qt.styleHints && Qt.styleHints.prefersReducedMotion)
    readonly property bool lit: previewState === 1 || (previewState === 0 && hovered)
    readonly property int motionMs: reduceMotion ? 0 : 220

    display: QQC2.AbstractButton.IconOnly
    text: qsTr("New chat")
    Accessible.name: qsTr("New chat")
    Accessible.role: Accessible.Button
    Accessible.onPressAction: clicked()
    QQC2.ToolTip.visible: previewState === 0 && hovered
    QQC2.ToolTip.delay: 400
    QQC2.ToolTip.text: text
    implicitWidth: Kirigami.Units.iconSizes.medium + Kirigami.Units.smallSpacing * 3
    implicitHeight: implicitWidth
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.TabFocus

    background: Rectangle {
        id: bg
        radius: width / 2
        color: btn.down ? Qt.rgba(1, 1, 1, 0.16)
             : btn.lit ? Qt.rgba(1, 1, 1, 0.10)
             : Qt.rgba(1, 1, 1, 0.05)
        border.width: 1
        border.color: btn.lit ? Qt.rgba(0.24, 0.90, 0.94, 0.55)
                              : Qt.rgba(1, 1, 1, 0.10)
        Behavior on color { ColorAnimation { duration: btn.motionMs } }
        Behavior on border.color { ColorAnimation { duration: btn.motionMs } }

        // Soft cyan/pink halo that intensifies on hover (no extra effects module).
        Rectangle {
            anchors.centerIn: parent
            width: parent.width + (btn.lit ? 6 : 0)
            height: width
            radius: width / 2
            z: -1
            opacity: btn.reduceMotion ? 0 : (btn.down ? 0.28 : (btn.lit ? 0.5 : 0.0))
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: "#663ce7f0" }
                GradientStop { position: 0.5; color: "#22ffffff" }
                GradientStop { position: 1.0; color: "#66ff6eb6" }
            }
            Behavior on opacity { NumberAnimation { duration: btn.motionMs; easing.type: Easing.OutCubic } }
            Behavior on width { NumberAnimation { duration: btn.motionMs; easing.type: Easing.OutCubic } }
        }
    }

    contentItem: Item {
        id: glyph
        scale: btn.reduceMotion ? 1 : (btn.down ? 0.88 : (btn.lit ? 1.08 : 1))
        rotation: btn.reduceMotion ? 0 : (btn.lit ? 90 : 0)
        Behavior on scale {
            enabled: !btn.reduceMotion
            NumberAnimation { duration: 220; easing.type: Easing.OutBack; easing.overshoot: 2.4 }
        }
        Behavior on rotation {
            enabled: !btn.reduceMotion
            NumberAnimation { duration: 240; easing.type: Easing.OutCubic }
        }

        Image {
            id: plus
            anchors.centerIn: parent
            width: Math.round(Math.min(parent.width, parent.height) * 0.72)
            height: width
            source: (typeof newChatIconPath !== "undefined") ? newChatIconPath : ""
            sourceSize.width: width * 2
            sourceSize.height: height * 2
            fillMode: Image.PreserveAspectFit
            smooth: true
            asynchronous: false
            visible: status === Image.Ready
        }

        // Fallback if the SVG failed to load (missing Qt SVG plugin, etc.).
        Canvas {
            anchors.fill: plus
            visible: plus.status !== Image.Ready
            onPaint: {
                const ctx = getContext("2d")
                ctx.reset()
                const s = width, c = s / 2
                ctx.translate(c, c)
                function blade() {
                    ctx.beginPath()
                    ctx.moveTo(0, -c * 0.86)
                    ctx.lineTo(c * 0.12, -c * 0.28)
                    ctx.lineTo(c * 0.12, c * 0.28)
                    ctx.lineTo(0, c * 0.86)
                    ctx.lineTo(-c * 0.12, c * 0.28)
                    ctx.lineTo(-c * 0.12, -c * 0.28)
                    ctx.closePath()
                }
                ctx.save(); ctx.shadowColor = "#3ce7f0"; ctx.shadowBlur = 4; ctx.translate(-0.8, 0)
                ctx.fillStyle = "#3ce7f0"; blade(); ctx.fill(); ctx.rotate(Math.PI / 2); blade(); ctx.fill(); ctx.restore()
                ctx.save(); ctx.shadowColor = "#ff6eb6"; ctx.shadowBlur = 4; ctx.translate(0.8, 0)
                ctx.fillStyle = "#ff6eb6"; blade(); ctx.fill(); ctx.rotate(Math.PI / 2); blade(); ctx.fill(); ctx.restore()
                ctx.fillStyle = "#ffffff"; blade(); ctx.fill(); ctx.rotate(Math.PI / 2); blade(); ctx.fill()
            }
            onWidthChanged: requestPaint()
        }
    }
}
