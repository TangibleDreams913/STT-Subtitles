import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import "../theme"
import "../components"

Item {
    id: root

    property Theme theme: Theme {}

    Rectangle {
        anchors.fill: parent
        anchors.margins: root.theme.pageMargin
        radius: 8
        color: root.theme.card
        border.width: 1
        border.color: root.theme.borderColor

        Rectangle {
            id: headerTile
            width: 40
            height: 40
            radius: 9
            anchors.left: parent.left
            anchors.leftMargin: 20
            anchors.top: parent.top
            anchors.topMargin: 18
            color: root.theme.highOpacityCard
            border.width: 1
            border.color: root.theme.borderColor

            NavIcon {
                anchors.centerIn: parent
                width: 23
                height: 23
                kind: "history"
                color: root.theme.navIconActive
            }
        }

        Text {
            id: pageTitle
            anchors.left: headerTile.right
            anchors.leftMargin: 14
            anchors.top: headerTile.top
            anchors.topMargin: -3
            text: qsTr("历史记录")
            color: root.theme.text
            font.family: root.theme.fontFamily
            font.pixelSize: 24
            font.weight: Font.DemiBold
        }

        Text {
            anchors.left: pageTitle.left
            anchors.top: pageTitle.bottom
            anchors.topMargin: 3
            text: qsTr("随时回看曾经出现过的字幕")
            color: root.theme.secondaryText
            font.family: root.theme.fontFamily
            font.pixelSize: 13
        }

        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: headerTile.bottom
            anchors.bottom: parent.bottom
            anchors.leftMargin: 20
            anchors.rightMargin: 20
            anchors.topMargin: 18
            anchors.bottomMargin: 20
            radius: 8
            color: root.theme.highlightedCard
            border.width: 1
            border.color: root.theme.borderColor

            Column {
                anchors.centerIn: parent
                width: Math.min(parent.width - 100, 480)
                spacing: 12

                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 84
                    height: 84
                    radius: 42
                    color: root.theme.highOpacityCard
                    border.width: 1
                    border.color: root.theme.borderColor

                    NavIcon {
                        anchors.centerIn: parent
                        width: 38
                        height: 38
                        kind: "history"
                        color: root.theme.mutedText
                    }
                }

                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: qsTr("还没有字幕记录")
                    color: root.theme.text
                    font.family: root.theme.fontFamily
                    font.pixelSize: 21
                    font.weight: Font.DemiBold
                }

                Text {
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    text: qsTr("开始实时字幕后，识别出的字幕会自动保存在这里，方便以后回看。")
                    color: root.theme.secondaryText
                    font.family: root.theme.fontFamily
                    font.pixelSize: 14
                    lineHeight: 1.35
                }

                Item { width: 1; height: 8 }

                Column {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: parent.width - 40
                    spacing: 10

                    Repeater {
                        model: [0.92, 0.78, 0.86]

                        delegate: Rectangle {
                            width: parent.width * modelData
                            height: 42
                            radius: 6
                            color: root.theme.highOpacityCard
                            border.width: 1
                            border.color: root.theme.borderColor

                            Rectangle {
                                x: 14
                                y: 12
                                width: 18
                                height: 18
                                radius: 9
                                color: root.theme.borderColor
                            }

                            Rectangle {
                                x: 44
                                y: 14
                                width: parent.width - 96
                                height: 6
                                radius: 3
                                color: root.theme.borderColor
                            }

                            Rectangle {
                                x: 44
                                y: 25
                                width: (parent.width - 96) * 0.56
                                height: 5
                                radius: 2.5
                                color: root.theme.borderColor
                            }
                        }
                    }
                }
            }
        }
    }
}
