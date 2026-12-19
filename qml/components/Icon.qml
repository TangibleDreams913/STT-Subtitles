import QtQuick
import Qt5Compat.GraphicalEffects


Item {
    id: root

    property string name: "fallback"
    property color color: "#ff66666b"

    width: 26
    height: 26

    Image {
        id: iconImage
        anchors.fill: parent
        source: "qrc:/icons/" + root.name + ".svg"
        sourceSize: Qt.size(root.width, root.height)
        fillMode: Image.PreserveAspectFit
        smooth: true
        visible: false
    }

    ColorOverlay {
        anchors.fill: iconImage
        source: iconImage
        color: root.color
    }
}
