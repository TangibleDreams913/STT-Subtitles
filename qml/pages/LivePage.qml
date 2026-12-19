import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import "../theme"
import "../components"

Item {
    id: root

    property Theme theme: Theme {}

    function serviceText(state) {
        if (state === "ready")
            return qsTr("语音识别已就绪")
        if (state === "starting")
            return qsTr("正在准备语音识别…")
        if (state === "failed")
            return qsTr("语音识别暂不可用")
        return qsTr("语音识别未启动")
    }

    Row {
        id: cardsRow
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: stepsBar.top
        anchors.leftMargin: root.theme.pageMargin
        anchors.rightMargin: root.theme.pageMargin
        anchors.topMargin: root.theme.pageMargin
        anchors.bottomMargin: 16
        spacing: 20

        Rectangle {
            id: sourceCard
            width: (parent.width - parent.spacing) / 2
            height: parent.height
            radius: 8
            color: root.theme.card
            border.width: 1
            border.color: root.theme.borderColor

            Rectangle {
                id: sourceIconTile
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
                    name: "subtitle"
                    color: root.theme.navIconActive
                }
            }

            Text {
                id: sourceTitle
                anchors.left: sourceIconTile.right
                anchors.leftMargin: 14
                anchors.top: sourceIconTile.top
                anchors.topMargin: -3
                text: qsTr("实时字幕")
                color: root.theme.text
                font.family: root.theme.fontFamily
                font.pixelSize: 24
                font.weight: Font.DemiBold
            }

            Text {
                anchors.left: sourceTitle.left
                anchors.top: sourceTitle.bottom
                anchors.topMargin: 3
                text: qsTr("把正在播放的声音变成字幕")
                color: root.theme.secondaryText
                font.family: root.theme.fontFamily
                font.pixelSize: 13
            }

            Rectangle {
                anchors.right: parent.right
                anchors.rightMargin: 20
                anchors.verticalCenter: sourceIconTile.verticalCenter
                width: statusRow.implicitWidth + 24
                height: 28
                radius: 14
                color: root.theme.highlightedCard
                border.width: 1
                border.color: root.theme.borderColor

                Row {
                    id: statusRow
                    anchors.centerIn: parent
                    spacing: 7

                    Rectangle {
                        width: 7
                        height: 7
                        radius: 3.5
                        anchors.verticalCenter: parent.verticalCenter
                        color: worker.sidecarState === "ready"
                               ? root.theme.success
                               : (worker.sidecarState === "failed" ? root.theme.danger : root.theme.warning)
                    }

                    Text {
                        text: root.serviceText(worker.sidecarState)
                        color: root.theme.secondaryText
                        font.family: root.theme.fontFamily
                        font.pixelSize: 11
                    }
                }
            }

            Rectangle {
                id: sourcePanel
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: sourceIconTile.bottom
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
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - 56
                    spacing: 14

                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: 112
                        height: 112
                        radius: 56
                        color: root.theme.highOpacityCard
                        border.width: 1
                        border.color: root.theme.borderColor

                        Icon {
                            anchors.centerIn: parent
                            width: parent.width * 0.8
                            height: parent.height * 0.8
                            name: "voiceprint"
                            color: root.theme.accent
                        }
                    }

                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: qsTr("让字幕跟上此刻的声音")
                        color: root.theme.text
                        font.family: root.theme.fontFamily
                        font.pixelSize: 22
                        font.weight: Font.DemiBold
                    }

                    Text {
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: qsTr("在电脑上播放视频、网课或会议，字幕会跟随声音出现在右侧")
                        color: root.theme.secondaryText
                        font.family: root.theme.fontFamily
                        font.pixelSize: 14
                        lineHeight: 1.35
                    }

                    Row {
                        anchors.horizontalCenter: parent.horizontalCenter
                        spacing: 8

                        Repeater {
                            model: [qsTr("系统声音"), qsTr("自动识别语言"), qsTr("本地处理")]

                            delegate: Rectangle {
                                height: 26
                                width: chipText.implicitWidth + 22
                                radius: 13
                                color: root.theme.card
                                border.width: 1
                                border.color: root.theme.borderColor

                                Text {
                                    id: chipText
                                    anchors.centerIn: parent
                                    text: modelData
                                    color: root.theme.secondaryText
                                    font.family: root.theme.fontFamily
                                    font.pixelSize: 11
                                }
                            }
                        }
                    }
                }
            }
        }

        Rectangle {
            id: previewCard
            width: (parent.width - parent.spacing) / 2
            height: parent.height
            radius: 8
            color: root.theme.card
            border.width: 1
            border.color: root.theme.borderColor

            Rectangle {
                id: previewIconTile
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
                    name: "subtitle"
                    color: root.theme.navIconActive
                }
            }

            Text {
                id: previewTitle
                anchors.left: previewIconTile.right
                anchors.leftMargin: 14
                anchors.top: previewIconTile.top
                anchors.topMargin: -3
                text: qsTr("字幕预览")
                color: root.theme.text
                font.family: root.theme.fontFamily
                font.pixelSize: 24
                font.weight: Font.DemiBold
            }

            Text {
                anchors.left: previewTitle.left
                anchors.top: previewTitle.bottom
                anchors.topMargin: 3
                text: qsTr("原文会逐句显示在这里")
                color: root.theme.secondaryText
                font.family: root.theme.fontFamily
                font.pixelSize: 13
            }

            Rectangle {
                id: previewPanel
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: previewIconTile.bottom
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
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.leftMargin: 22
                    anchors.rightMargin: 22
                    anchors.topMargin: 22
                    spacing: 12

                    Row {
                        spacing: 8

                        Rectangle {
                            width: 7
                            height: 7
                            radius: 3.5
                            anchors.verticalCenter: parent.verticalCenter
                            color: root.theme.mutedText
                        }

                        Text {
                            text: qsTr("等待声音")
                            color: root.theme.secondaryText
                            font.family: root.theme.fontFamily
                            font.pixelSize: 12
                            font.letterSpacing: 1
                        }
                    }

                    Rectangle {
                        width: 40
                        height: 3
                        radius: 2
                        color: root.theme.accent
                    }

                    Text {
                        width: parent.width
                        text: qsTr("字幕会在这里随声音出现")
                        color: root.theme.text
                        font.family: root.theme.fontFamily
                        font.pixelSize: 22
                        font.weight: Font.DemiBold
                        wrapMode: Text.WordWrap
                    }

                    Text {
                        width: parent.width
                        text: qsTr("开始字幕后，每一句话都会逐句显示，并自动保存在历史记录中")
                        color: root.theme.secondaryText
                        font.family: root.theme.fontFamily
                        font.pixelSize: 14
                        wrapMode: Text.WordWrap
                        lineHeight: 1.35
                    }

                    Item { width: 1; height: 4 }

                    Rectangle { width: parent.width - 30; height: 14; radius: 7; color: root.theme.card }
                    Rectangle { width: parent.width - 90; height: 14; radius: 7; color: root.theme.card }
                    Rectangle { width: parent.width - 140; height: 14; radius: 7; color: root.theme.card }
                }

                Text {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.leftMargin: 22
                    anchors.rightMargin: 22
                    anchors.bottomMargin: 20
                    text: qsTr("语音只在本机处理，不会上传云端")
                    color: root.theme.mutedText
                    font.family: root.theme.fontFamily
                    font.pixelSize: 11
                }
            }
        }
    }

    Rectangle {
        id: stepsBar
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: root.theme.pageMargin
        anchors.rightMargin: root.theme.pageMargin
        anchors.bottomMargin: root.theme.pageMargin
        height: 44
        radius: 8
        color: root.theme.card
        border.width: 1
        border.color: root.theme.borderColor

        Row {
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: parent.left
            anchors.leftMargin: 18
            spacing: 26

            Repeater {
                model: [
                    { num: "01", label: qsTr("播放你想看的内容") },
                    { num: "02", label: qsTr("字幕随声音出现") },
                    { num: "03", label: qsTr("在历史记录中回看") }
                ]

                delegate: Row {
                    spacing: 8
                    anchors.verticalCenter: parent.verticalCenter

                    Text {
                        text: modelData.num
                        color: root.theme.mutedText
                        font.family: root.theme.fontFamily
                        font.pixelSize: 11
                        font.letterSpacing: 1
                        anchors.verticalCenter: parent.verticalCenter
                    }

                    Text {
                        text: modelData.label
                        color: root.theme.secondaryText
                        font.family: root.theme.fontFamily
                        font.pixelSize: 12
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
            }
        }

        Text {
            anchors.right: parent.right
            anchors.rightMargin: 18
            anchors.verticalCenter: parent.verticalCenter
            text: qsTr("实时识别 · 本地运行")
            color: root.theme.mutedText
            font.family: root.theme.fontFamily
            font.pixelSize: 11
        }
    }
}
