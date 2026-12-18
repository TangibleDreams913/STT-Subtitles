import QtQuick


Canvas {
    id: root

    property color color: "#4a4a4a"

    width: 104
    height: 58
    antialiasing: true

    onColorChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        ctx.clearRect(0, 0, width, height)
        ctx.strokeStyle = root.color
        ctx.lineWidth = 5
        ctx.lineCap = "round"

        var amplitudes = [0.22, 0.42, 0.64, 0.38, 0.86, 1.0, 0.62, 0.40, 0.72, 0.34, 0.20]
        var gap = width / (amplitudes.length + 1)
        for (var i = 0; i < amplitudes.length; ++i) {
            var half = amplitudes[i] * height * 0.5
            var x = gap * (i + 1)
            ctx.beginPath()
            ctx.moveTo(x, height / 2 - half * 0.55)
            ctx.lineTo(x, height / 2 + half * 0.55)
            ctx.stroke()
        }
    }
}
