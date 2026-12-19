import QtQuick
import QtQuick.Controls

import "../theme"

Button {
    id: root

    property Theme theme: Theme {}
    property string iconName: "fallback"

    implicitHeight: 48
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus

    background: Rectangle {
        radius: 12
        color: root.highlighted
               ? root.theme.navHighlighted
               : (root.down ? root.theme.navPressed
                            : (root.hovered ? root.theme.navHover : "#00ffffff"))

        Behavior on color {
            ColorAnimation { duration: 120 }
        }
    }

    contentItem: Item {
        anchors.fill: parent

        Row {
            anchors.left: parent.left
            anchors.leftMargin: 18
            anchors.verticalCenter: parent.verticalCenter
            spacing: 15

            Icon {
                anchors.verticalCenter: parent.verticalCenter
                name: root.iconName
                color: root.highlighted ? root.theme.navIconActive : root.theme.navIcon

                Behavior on color {
                    ColorAnimation { duration: 120 }
                }
            }

            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: root.text
                color: root.highlighted ? root.theme.text : root.theme.navInactive
                font.family: root.theme.fontFamily
                font.pixelSize: 18
                font.weight: Font.Normal
                font.letterSpacing: 1

                Behavior on color {
                    ColorAnimation { duration: 120 }
                }
            }
        }
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }
}
