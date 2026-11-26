import QtQuick
import org.kde.kirigami as Kirigami

// Animated waveform: a "scanning" placeholder while analysing, then the real
// peaks revealed left to right.
Canvas {
    id: wf
    property var peaks: []
    property bool busy: false
    property real progress: 0
    property real reveal: 0
    property real phase: 0
    property color barColor: Kirigami.Theme.highlightColor
    property color dimColor: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.18)
    implicitHeight: Kirigami.Units.gridUnit * 4

    onPeaksChanged: { if (peaks && peaks.length > 0) { reveal = 0; revealAnim.restart() } requestPaint() }
    onRevealChanged: requestPaint()
    onPhaseChanged: if (busy) requestPaint()
    onProgressChanged: requestPaint()
    onWidthChanged: requestPaint()
    Component.onCompleted: if (peaks && peaks.length > 0) reveal = 1

    NumberAnimation { id: revealAnim; target: wf; property: "reveal"; from: 0; to: 1; duration: 1100; easing.type: Easing.OutCubic }
    NumberAnimation on phase { running: wf.busy && wf.visible; from: 0; to: Math.PI * 2; duration: 1400; loops: Animation.Infinite }

    onPaint: {
        const ctx = getContext("2d")
        ctx.reset()
        const n = Math.max(24, Math.floor(width / 4))
        const bw = width / n
        const mid = height / 2
        const hasPeaks = peaks && peaks.length > 0 && !busy
        for (let i = 0; i < n; ++i) {
            let v
            if (hasPeaks) {
                const j = Math.floor(i * peaks.length / n)
                v = peaks[j]
            } else {
                v = 0.15 + 0.35 * Math.abs(Math.sin(i * 0.35 + phase) * Math.cos(i * 0.11 - phase * 0.5))
            }
            const h = Math.max(1.5, v * (height - 4))
            const shown = hasPeaks ? (i / n <= reveal) : (i / n <= progress)
            ctx.fillStyle = shown ? barColor : dimColor
            ctx.fillRect(i * bw + bw * 0.15, mid - h / 2, Math.max(1, bw * 0.7), h)
        }
    }
}
