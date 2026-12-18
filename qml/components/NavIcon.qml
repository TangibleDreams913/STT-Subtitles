import QtQuick


Canvas {
    id: root

    property string kind: "live"
    property color color: "#66666b"

    width: 26
    height: 26
    antialiasing: true

    onKindChanged: requestPaint()
    onColorChanged: requestPaint()

    function roundedRect(ctx, x, y, w, h, r) {
        ctx.beginPath()
        ctx.moveTo(x + r, y)
        ctx.lineTo(x + w - r, y)
        ctx.quadraticCurveTo(x + w, y, x + w, y + r)
        ctx.lineTo(x + w, y + h - r)
        ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h)
        ctx.lineTo(x + r, y + h)
        ctx.quadraticCurveTo(x, y + h, x, y + h - r)
        ctx.lineTo(x, y + r)
        ctx.quadraticCurveTo(x, y, x + r, y)
        ctx.closePath()
    }

    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        ctx.clearRect(0, 0, width, height)
        ctx.strokeStyle = root.color
        ctx.fillStyle = root.color
        ctx.lineWidth = 1.7
        ctx.lineCap = "round"
        ctx.lineJoin = "round"

        var w = width
        var h = height

        if (root.kind === "history") {
            ctx.beginPath()
            ctx.arc(w / 2, h / 2, 8.4, 0.45, Math.PI * 2 - 0.55)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(w - 3.0, 6.1)
            ctx.lineTo(w - 2.7, 9.8)
            ctx.lineTo(6.4, 9.3)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(w / 2, h / 2)
            ctx.lineTo(w / 2, 7.4)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(w / 2, h / 2)
            ctx.lineTo(15.8, 13.8)
            ctx.stroke()
        } else if (root.kind === "settings") {
            var rows = [7.0, 13.0, 19.0]
            var knobs = [16.5, 9.0, 14.0]
            for (var i = 0; i < rows.length; ++i) {
                ctx.beginPath()
                ctx.moveTo(3.5, rows[i])
                ctx.lineTo(w - 3.5, rows[i])
                ctx.stroke()
                ctx.beginPath()
                ctx.arc(knobs[i], rows[i], 2.4, 0, Math.PI * 2)
                ctx.fill()
            }
        } else if (root.kind === "sound") {
            ctx.beginPath()
            ctx.moveTo(3.5, 10.0)
            ctx.lineTo(8.0, 10.0)
            ctx.lineTo(12.5, 5.8)
            ctx.lineTo(12.5, 20.2)
            ctx.lineTo(8.0, 16.0)
            ctx.lineTo(3.5, 16.0)
            ctx.closePath()
            ctx.stroke()
            ctx.beginPath()
            ctx.arc(14.2, 13.0, 4.0, -0.95, 0.95)
            ctx.stroke()
            ctx.beginPath()
            ctx.arc(14.2, 13.0, 7.2, -0.95, 0.95)
            ctx.stroke()
        } else if (root.kind === "language") {
            ctx.beginPath()
            ctx.arc(w / 2, h / 2, 8.7, 0, Math.PI * 2)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(3.4, h / 2)
            ctx.lineTo(w - 3.4, h / 2)
            ctx.stroke()
            ctx.save()
            ctx.translate(w / 2, h / 2)
            ctx.scale(0.45, 1.0)
            ctx.beginPath()
            ctx.arc(0, 0, 8.7, 0, Math.PI * 2)
            ctx.restore()
            ctx.stroke()
        } else if (root.kind === "translate") {
            root.roundedRect(ctx, 3.0, 4.0, 13.0, 10.5, 3.2)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(6.4, 14.5)
            ctx.lineTo(6.4, 17.6)
            ctx.lineTo(10.2, 14.5)
            ctx.stroke()
            root.roundedRect(ctx, 9.5, 9.4, 11.0, 9.0, 3.0)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(17.0, 18.4)
            ctx.lineTo(17.0, 21.2)
            ctx.lineTo(13.8, 18.4)
            ctx.stroke()
        } else if (root.kind === "appearance") {
            ctx.font = "600 12px 'Segoe UI'"
            ctx.textBaseline = "middle"
            ctx.fillText("A", 3.0, 15.0)
            ctx.font = "600 10px 'Segoe UI'"
            ctx.fillText("a", 14.0, 17.2)
        } else {
            root.roundedRect(ctx, 2.8, 4.4, w - 5.6, h - 11.5, 4.2)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(8.2, h - 7.1)
            ctx.lineTo(8.2, h - 3.4)
            ctx.lineTo(12.8, h - 7.1)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(7.2, 9.3)
            ctx.lineTo(w - 7.2, 9.3)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(7.2, 13.0)
            ctx.lineTo(w - 10.5, 13.0)
            ctx.stroke()
        }
    }
}
