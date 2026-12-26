import QtQuick
import AiGUi 1.0

// Thin crimson busy wave for one sidebar chat. Its shape comes from the chat's own random
// profile (see Sidebar.waveProfile), and streamed response tokens of that chat inject energy
// that briefly boosts and ripples the wave. With no tokens yet it plays its default random wave.
//
// Look (approved preview): a crimson core (#E04050) with a brighter inner highlight (#FF6B7A)
// and a soft outer crimson halo (#C62E3A), followed by a 4-layer motion trail of time-lagged
// echoes with decreasing alpha and growing softness. All layers fade smoothly to zero alpha at
// both the left and right edges (Tukey envelope over the outer 30% on each side), with a gentle
// amplitude taper, so the ends never look square-clipped.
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

    // Design constants of the approved preview.
    readonly property color coreColor: "#E04050"
    readonly property color highlightColor: "#FF6B7A"
    readonly property color haloColor: "#C62E3A"
    // 4-layer trail: [time lag in seconds, alpha, extra softness px, colour mix toward core]
    readonly property var trailLayers: [
        [0.0672, 0.50, 0.20, 0.048],
        [0.1344, 0.34, 0.50, 0.121],
        [0.2016, 0.21, 0.90, 0.217],
        [0.2688, 0.12, 1.40, 0.338]
    ]
    readonly property real edgeFade: 0.30   // fraction of the width faded at each end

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
        return sampleAt(u, clock)
    }

    // Same as sample(), evaluated at animation time t (used for the time-lagged trail echoes).
    function sampleAt(u, t) {
        const p = profile
        const ph = p.phase0 + t * p.speed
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

    // Horizontal alpha envelope: flat in the middle, cosine taper to 0 over edgeFade at each end.
    function edgeEnvelope(u) {
        const a = edgeFade
        if (u <= 0 || u >= 1)
            return 0
        if (u < a)
            return 0.5 * (1 + Math.cos(Math.PI * (u / a - 1)))
        if (u > 1 - a)
            return 0.5 * (1 + Math.cos(Math.PI * ((u - 1) / a + 1)))
        return 1
    }

    // Gentle amplitude taper toward the ends.
    function amplitudeEnvelope(u) {
        return 0.30 + 0.70 * Math.sqrt(edgeEnvelope(u))
    }

    function rgba(c, a) {
        return "rgba(" + Math.round(c.r * 255) + "," + Math.round(c.g * 255) + ","
               + Math.round(c.b * 255) + "," + Math.max(0, Math.min(1, a)).toFixed(3) + ")"
    }

    function mix(c1, c2, f) {
        return Qt.rgba(c1.r + (c2.r - c1.r) * f, c1.g + (c2.g - c1.g) * f, c1.b + (c2.b - c1.b) * f, 1)
    }

    function tracePath(ctx, t, amp) {
        const mid = height / 2
        const step = Math.max(0.5, width / 96)
        ctx.beginPath()
        let first = true
        for (let x = 0; x <= width + 0.001; x += step) {
            const u = Math.min(1, x / width)
            const y = mid + sampleAt(u, t) * amp * amplitudeEnvelope(u)
            if (first) {
                ctx.moveTo(x, y)
                first = false
            } else {
                ctx.lineTo(x, y)
            }
        }
    }

    onPaint: {
        const ctx = getContext("2d")
        ctx.reset()
        if (!visible || width <= 0 || height <= 0)
            return
        const amp = amplitude()
        const e = energy
        ctx.lineCap = "round"
        ctx.lineJoin = "round"

        // Motion trail: oldest, softest echo first.
        for (let i = trailLayers.length - 1; i >= 0; i--) {
            const lag = trailLayers[i][0]
            const al = trailLayers[i][1]
            const soft = trailLayers[i][2]
            const col = mix(haloColor, coreColor, trailLayers[i][3])
            tracePath(ctx, clock - lag, amp)
            ctx.strokeStyle = rgba(col, al * (0.85 + 0.25 * e))
            ctx.lineWidth = 1.5 + soft * 1.2
            ctx.stroke()
            if (soft > 0.3) {
                // soft halo around the older echoes
                ctx.strokeStyle = rgba(col, al * 0.35 * (0.85 + 0.25 * e))
                ctx.lineWidth = 1.5 + soft * 3.0
                ctx.stroke()
            }
        }

        tracePath(ctx, clock, amp)
        // Soft outer halo.
        ctx.strokeStyle = rgba(haloColor, 0.16 + 0.07 * e)
        ctx.lineWidth = 5.0
        ctx.stroke()
        ctx.strokeStyle = rgba(haloColor, 0.26 + 0.11 * e)
        ctx.lineWidth = 3.0
        ctx.stroke()
        // Crimson core.
        ctx.strokeStyle = rgba(coreColor, 0.98)
        ctx.lineWidth = 1.45
        ctx.stroke()
        // Brighter inner highlight.
        ctx.strokeStyle = rgba(highlightColor, 0.55 + 0.25 * e)
        ctx.lineWidth = 0.6
        ctx.stroke()

        // Smooth horizontal fade-out of every layer together to fully transparent at both ends.
        ctx.globalCompositeOperation = "destination-in"
        const mask = ctx.createLinearGradient(0, 0, width, 0)
        const stops = 24
        for (let i = 0; i <= stops; i++) {
            const u = i / stops
            const a = edgeEnvelope(u)
            mask.addColorStop(u, "rgba(0,0,0," + a.toFixed(4) + ")")
        }
        ctx.fillStyle = mask
        ctx.fillRect(0, 0, width, height)
        ctx.globalCompositeOperation = "source-over"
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
