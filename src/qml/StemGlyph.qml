import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

Canvas {
    id: glyph
    property string kind: "play"
    property color tint: "#fcfcfc"
    implicitWidth: 16
    implicitHeight: 16
    onKindChanged: requestPaint()
    onTintChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
        const c = getContext("2d")
        c.reset()
        c.save()
        c.scale(width / 24, height / 24)
        c.strokeStyle = tint
        c.fillStyle = tint
        c.lineWidth = 2
        c.lineCap = "round"
        c.lineJoin = "round"
        c.beginPath()
        switch (kind) {
        case "play":
            c.moveTo(7, 4); c.lineTo(20, 12); c.lineTo(7, 20); c.closePath(); c.fill()
            break
        case "pause":
            c.fillRect(6, 4, 4, 16); c.fillRect(14, 4, 4, 16)
            break
        case "stop":
            c.fillRect(5, 5, 14, 14)
            break
        case "folder":
            c.moveTo(3, 6); c.lineTo(3, 19); c.lineTo(21, 19); c.lineTo(21, 8)
            c.lineTo(12, 8); c.lineTo(10, 5); c.lineTo(3, 5); c.closePath(); c.stroke()
            break
        case "export":
            c.moveTo(12, 3); c.lineTo(12, 15)
            c.moveTo(7, 10); c.lineTo(12, 15); c.lineTo(17, 10)
            c.moveTo(4, 16); c.lineTo(4, 20); c.lineTo(20, 20); c.lineTo(20, 16)
            c.stroke()
            break
        case "save":
            c.moveTo(4, 4); c.lineTo(17, 4); c.lineTo(20, 7); c.lineTo(20, 20)
            c.lineTo(4, 20); c.closePath(); c.stroke()
            c.beginPath()
            c.moveTo(8, 4); c.lineTo(8, 9); c.lineTo(15, 9); c.lineTo(15, 4)
            c.moveTo(8, 20); c.lineTo(8, 14); c.lineTo(16, 14); c.lineTo(16, 20)
            c.stroke()
            break
        case "wand":
            c.moveTo(4, 20); c.lineTo(16, 8)
            c.moveTo(12, 4); c.lineTo(12, 4)
            c.moveTo(18, 2); c.lineTo(18, 8); c.moveTo(15, 5); c.lineTo(21, 5)
            c.moveTo(5, 4); c.lineTo(5, 9); c.moveTo(2.5, 6.5); c.lineTo(7.5, 6.5)
            c.moveTo(20, 14); c.lineTo(20, 19); c.moveTo(17.5, 16.5); c.lineTo(22.5, 16.5)
            c.stroke()
            break
        }
        c.restore()
    }

}
