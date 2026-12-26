import QtQuick
import AiGUi 1.0

// Thin crimson busy wave for one sidebar chat. Its shape comes from the chat's own random
// profile (see Sidebar.waveProfile), and streamed response tokens of that chat inject energy
// that briefly boosts and ripples the wave. With no tokens yet it plays its default random wave.
Canvas {
    id: wave
    objectName: "chatBusyIndicator"
    property string chatId: ""
    property bool active: false
    property var profile: ({ "phase0": 0, "phase2": 0, "freq1": 1.5, "freq2": 3.0, "weight2": 0.25,
                             "speed": 4.19, "harmSpeed": 1.0, "ampScale": 0.95, "envDepth": 0.08,
                             "envPhase": 0, "pulseFreq": 3.2 })
    // Seconds of animation time; frozen while the wave is hidden.
    property real clock: 0
    // Token energy in [0, 1]; decays exponentially between chunks.
    property real energy: 0
    property bool tokensSeen: false
    property int pulseCount: 0
    readonly property real decayTau: 0.7

    antialiasing: true
    onClockChanged: requestPaint()
    onEnergyChanged: requestPaint()
    onProfileChanged: requestPaint()
    onVisibleChanged: requestPaint()
    onActiveChanged: if (!active) resetTokens()

    function resetTokens() {
        energy = 0
        tokensSeen = false
    }

    // A streamed chunk of this chat's response arrived.
    function inject(chars) {
        if (!active)
            return
        tokensSeen = true
        pulseCount += 1
        const boost = 0.22 + 0.5 * Math.min(1, Math.max(0, chars) / 60)
        energy = Math.min(1, energy + boost)
    }

    // Vertical offset of the wave at horizontal position u (0..1), in units of the amplitude.
    function sample(u) {
        const p = profile
        const ph = p.phase0 + clock * p.speed
        let s = Math.sin(u * Math.PI * 2 * p.freq1 + ph)
        s += p.weight2 * Math.sin(u * Math.PI * 2 * p.freq2 - ph * p.harmSpeed + p.phase2)
        let norm = 1 + p.weight2
        if (energy > 0.001) {
            // Traveling ripple and a faster harmonic, both scaled by the current token energy.
            s += energy * 0.45 * Math.sin(u * Math.PI * 2 * p.pulseFreq - ph * 1.9 + p.phase2)
            s += energy * 0.25 * Math.sin(u * Math.PI * 2 * (p.freq1 + p.freq2) + ph * 2.3)
            norm += energy * 0.7
        }
        const env = 1 - p.envDepth * (0.5 - 0.5 * Math.cos(u * Math.PI * 2 + p.envPhase))
        return s / norm * env
    }

    // Sampled waveform (y offsets from the middle, px) for tests and debugging.
    function waveform(samples) {
        const n = samples || 24
        const amp = amplitude()
        const out = []
        for (let i = 0; i <= n; i++)
            out.push(sample(i / n) * amp)
        return out
    }

    function amplitude() {
        const base = (height / 2 - 1.5) * profile.ampScale
        return Math.min(height / 2 - 1.0, base * (1 + 0.3 * energy))
    }

    onPaint: {
        const ctx = getContext("2d")
        ctx.reset()
        if (!visible || width <= 0)
            return
        ctx.strokeStyle = "#E04050"
        ctx.lineWidth = 1.5
        ctx.lineCap = "round"
        ctx.lineJoin = "round"
        const mid = height / 2
        const amp = amplitude()
        ctx.beginPath()
        for (let x = 0; x <= width; x += 1) {
            const y = mid + sample(x / width) * amp
            if (x === 0)
                ctx.moveTo(x + 0.75, y)
            else
                ctx.lineTo(x, y)
        }
        ctx.stroke()
    }

    Timer {
        interval: 33
        repeat: true
        running: wave.visible && wave.active
        onTriggered: {
            const dt = interval / 1000
            wave.clock += dt
            if (wave.energy > 0) {
                const e = wave.energy * Math.exp(-dt / wave.decayTau)
                wave.energy = e < 0.004 ? 0 : e
            }
        }
    }

    Connections {
        target: backend
        function onChatTokenPulse(cid, chars) {
            if (String(cid) === wave.chatId)
                wave.inject(chars)
        }
        function onBusyChatIdsChanged() {
            if (backend.busyChatIds.indexOf(wave.chatId) < 0)
                wave.resetTokens()
        }
    }
}
