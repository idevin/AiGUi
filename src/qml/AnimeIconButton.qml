import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Compact icon-only button: white glyph with cyan/pink hover glow.
// previewState: 0 = follow the pointer, 1 = force hover (tests), -1 = force idle (tests).
QQC2.ToolButton {
    id: btn
    property url iconSource
    property int hoverRotation: 0
    property int previewState: 0
    property real glyphScale: 0.72
    // 0 = default size; otherwise the button diameter in px.
    property int buttonSize: 0
    // Crimson filled look (used by the Send button once there is text).
    property bool accent: false
    // Subtle look: no filled circle while idle, only a light background on hover.
    property bool subtle: false

    readonly property bool reduceMotion: !!(Qt.styleHints && Qt.styleHints.prefersReducedMotion)
    readonly property bool lit: previewState === 1 || (previewState === 0 && hovered)
    readonly property int motionMs: reduceMotion ? 0 : 220

    display: QQC2.AbstractButton.IconOnly
    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: clicked()
    QQC2.ToolTip.visible: previewState === 0 && hovered
    QQC2.ToolTip.delay: 400
    QQC2.ToolTip.text: text
    implicitWidth: buttonSize > 0 ? buttonSize : Kirigami.Units.iconSizes.smallMedium + Kirigami.Units.smallSpacing * 2
    implicitHeight: implicitWidth
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.TabFocus

    background: Rectangle {
        radius: width / 2
        color: btn.accent ? (btn.down ? Theme.accentHover : btn.lit ? Qt.lighter(Theme.accent, 1.12) : Theme.accent)
             : btn.subtle ? (btn.down ? Qt.rgba(1, 1, 1, 0.16) : btn.lit ? Qt.rgba(1, 1, 1, 0.10) : "transparent")
             : btn.buttonSize > 0 ? (btn.down ? Qt.rgba(1, 1, 1, 0.18) : btn.lit ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(1, 1, 1, 0.09))
             : btn.down ? Qt.rgba(1, 1, 1, 0.16)
             : btn.lit ? Qt.rgba(1, 1, 1, 0.10)
             : Qt.rgba(1, 1, 1, 0.05)
        border.width: (btn.subtle && !btn.lit && !btn.accent) ? 0 : 1
        border.color: btn.accent ? Qt.rgba(1, 1, 1, 0.14)
                    : btn.lit ? Theme.accent
                              : Qt.rgba(1, 1, 1, 0.10)
        Behavior on color { ColorAnimation { duration: btn.motionMs } }
        Behavior on border.color { ColorAnimation { duration: btn.motionMs } }

        Rectangle {
            anchors.centerIn: parent
            width: parent.width + (btn.lit ? 5 : 0)
            height: width
            radius: width / 2
            z: -1
            opacity: (btn.reduceMotion || btn.accent) ? 0 : (btn.down ? 0.28 : (btn.lit ? 0.5 : 0.0))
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
        scale: btn.reduceMotion ? 1 : (btn.down ? 0.88 : (btn.lit ? 1.08 : 1))
        rotation: btn.reduceMotion ? 0 : (btn.lit ? btn.hoverRotation : 0)
        Behavior on scale {
            enabled: !btn.reduceMotion
            NumberAnimation { duration: 220; easing.type: Easing.OutBack; easing.overshoot: 2.4 }
        }
        Behavior on rotation {
            enabled: !btn.reduceMotion
            NumberAnimation { duration: 240; easing.type: Easing.OutCubic }
        }
        Image {
            anchors.centerIn: parent
            width: Math.round(Math.min(parent.width, parent.height) * btn.glyphScale)
            height: width
            source: btn.iconSource
            sourceSize.width: width * 2
            sourceSize.height: height * 2
            fillMode: Image.PreserveAspectFit
            smooth: true
            asynchronous: false
        }
    }
}
