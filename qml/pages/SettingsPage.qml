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

            Icon {
                anchors.centerIn: parent
                width: 23
                height: 23
                name: "settings"
                color: root.theme.navIconActive
            }
        }

        Text {
            id: pageTitle
            anchors.left: headerTile.right
            anchors.leftMargin: 14
            anchors.top: headerTile.top
            anchors.topMargin: -3
            text: qsTr("设置")
            color: root.theme.text
            font.family: root.theme.fontFamily
            font.pixelSize: 24
            font.weight: Font.DemiBold
        }

        Text {
            anchors.left: pageTitle.left
            anchors.top: pageTitle.bottom
            anchors.topMargin: 3
            text: qsTr("让字幕更贴合你的使用习惯")
            color: root.theme.secondaryText
            font.family: root.theme.fontFamily
            font.pixelSize: 13
        }

        Column {
            id: rowsColumn
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: headerTile.bottom
            anchors.bottom: parent.bottom
            anchors.leftMargin: 20
            anchors.rightMargin: 20
            anchors.topMargin: 18
            anchors.bottomMargin: 20
            spacing: 12

            Repeater {
                model: [
                    { iconName: "device", title: qsTr("声音来源"), desc: qsTr("选择电脑正在播放声音的设备") },
                    { iconName: "language", title: qsTr("识别语言"), desc: qsTr("自动检测，或指定要识别的语言") },
                    { iconName: "translate", title: qsTr("实时翻译"), desc: qsTr("原文先显示，译文随后补上") },
                    { iconName: "settings", title: qsTr("翻译引擎"), desc: qsTr("优先使用本机模型完成翻译") },
                    { iconName: "appearance", title: qsTr("字幕外观"), desc: qsTr("调整字号、位置、透明度与背景") },
                    { iconName: "subtitle", title: qsTr("悬浮字幕"), desc: qsTr("置顶显示、锁定穿透与显示行数") }
                ]

                delegate: Rectangle {
                    width: rowsColumn.width
                    height: 80
                    radius: 8
                    color: root.theme.highlightedCard
                    border.width: 1
                    border.color: root.theme.borderColor

                    Rectangle {
                        id: itemTile
                        width: 42
                        height: 42
                        radius: 9
                        anchors.left: parent.left
                        anchors.leftMargin: 18
                        anchors.verticalCenter: parent.verticalCenter
                        color: root.theme.highOpacityCard
                        border.width: 1
                        border.color: root.theme.borderColor

                        Icon {
                            anchors.centerIn: parent
                            width: 23
                            height: 23
                            name: modelData.iconName
                            color: root.theme.navIconActive
                        }
                    }

                    Column {
                        anchors.left: itemTile.right
                        anchors.leftMargin: 15
                        anchors.right: soonBadge.left
                        anchors.rightMargin: 16
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 3

                        Text {
                            text: modelData.title
                            color: root.theme.text
                            font.family: root.theme.fontFamily
                            font.pixelSize: 18
                            font.weight: Font.DemiBold
                        }

                        Text {
                            width: parent.width
                            text: modelData.desc
                            color: root.theme.secondaryText
                            font.family: root.theme.fontFamily
                            font.pixelSize: 12
                            elide: Text.ElideRight
                        }
                    }

                    Rectangle {
                        id: soonBadge
                        anchors.right: parent.right
                        anchors.rightMargin: 18
                        anchors.verticalCenter: parent.verticalCenter
                        width: soonText.implicitWidth + 18
                        height: 24
                        radius: 12
                        color: root.theme.card
                        border.width: 1
                        border.color: root.theme.borderColor

                        Text {
                            id: soonText
                            anchors.centerIn: parent
                            text: qsTr("即将开放")
                            color: root.theme.mutedText
                            font.family: root.theme.fontFamily
                            font.pixelSize: 10
                        }
                    }
                }
            }
        }
    }
}
