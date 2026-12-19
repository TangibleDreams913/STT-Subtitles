import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import "theme"
import "components"

ApplicationWindow {
    id: root

    width: theme.windowWidth
    height: theme.windowHeight
    minimumWidth: theme.windowMinWidth
    minimumHeight: theme.windowMinHeight
    visible: true
    title: qsTr("STT Subtitles")
    color: theme.backgroundTop

    property Theme theme: Theme {}
    property int currentTab: 0
    readonly property bool sidecarReady: worker.sidecarState === "ready"
    readonly property string currentTitle: currentTab >= 0 && currentTab < navModel.count
                                           ? navModel.get(currentTab).title : ""

    function stateLabel(state) {
        if (state === "ready")
            return qsTr("语音识别已就绪")
        if (state === "starting")
            return qsTr("正在准备语音识别…")
        if (state === "failed")
            return qsTr("语音识别暂不可用")
        return qsTr("语音识别未启动")
    }

    function pageSource(tab) {
        if (tab === 1)
            return "pages/HistoryPage.qml"
        if (tab === 2)
            return "pages/SettingsPage.qml"
        return "pages/LivePage.qml"
    }

    Component.onCompleted: {
        var args = Qt.application.arguments || []
        var i = args.indexOf("--ui-tab")
        if (i >= 0 && i + 1 < args.length) {
            var tab = parseInt(args[i + 1])
            if (tab >= 0 && tab < navModel.count)
                currentTab = tab
        }
    }

    ListModel {
        id: navModel
        ListElement { title: "实时字幕"; iconName: "subtitle" }
        ListElement { title: "历史记录"; iconName: "history" }
        ListElement { title: "设置"; iconName: "settings" }
    }

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: root.theme.backgroundTop }
            GradientStop { position: 1.0; color: root.theme.backgroundBottom }
        }
    }

    Row {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            id: sidebar
            width: root.theme.sidebarWidth
            height: parent.height
            color: root.theme.bar

            Rectangle {
                width: 1
                height: parent.height
                anchors.right: parent.right
                color: root.theme.barBorderColor
            }

            Column {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.leftMargin: 15
                anchors.rightMargin: 15
                anchors.topMargin: 18
                spacing: 0

                Item {
                    width: parent.width
                    height: 64

                    Rectangle {
                        width: 38
                        height: 38
                        radius: 10
                        color: root.theme.accent
                        anchors.left: parent.left
                        anchors.leftMargin: 6
                        anchors.verticalCenter: parent.verticalCenter

                        Text {
                            anchors.centerIn: parent
                            text: "ST"
                            color: root.theme.accentText
                            font.family: root.theme.fontFamily
                            font.pixelSize: 13
                            font.bold: true
                        }
                    }

                    Column {
                        anchors.left: parent.left
                        anchors.leftMargin: 58
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 2

                        Text {
                            text: "STT Subtitles"
                            color: root.theme.text
                            font.family: root.theme.fontFamily
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                        }

                        Text {
                            text: qsTr("本地实时字幕")
                            color: root.theme.mutedText
                            font.family: root.theme.fontFamily
                            font.pixelSize: 11
                            font.letterSpacing: 1
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: 1
                    color: root.theme.barBorderColor
                }

                Item { width: 1; height: 16 }

                Column {
                    id: navColumn
                    width: parent.width
                    spacing: 8

                    Repeater {
                        model: navModel

                        delegate: SidebarButton {
                            width: navColumn.width
                            height: 48
                            text: model.title
                            iconName: model.iconName
                            theme: root.theme
                            highlighted: root.currentTab === index
                            onClicked: root.currentTab = index
                        }
                    }
                }
            }

            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.leftMargin: 20
                anchors.rightMargin: 20
                anchors.bottomMargin: 58
                height: 1
                color: root.theme.barBorderColor
            }

            Column {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.leftMargin: 22
                anchors.rightMargin: 18
                anchors.bottomMargin: 20
                spacing: 7

                Row {
                    spacing: 8

                    Rectangle {
                        width: 8
                        height: 8
                        radius: 4
                        anchors.verticalCenter: parent.verticalCenter
                        color: root.sidecarReady
                               ? root.theme.success
                               : (worker.sidecarState === "failed" ? root.theme.danger : root.theme.warning)
                    }

                    Text {
                        text: root.stateLabel(worker.sidecarState)
                        color: root.theme.secondaryText
                        font.family: root.theme.fontFamily
                        font.pixelSize: 12
                    }
                }

            }
        }

        Column {
            width: parent.width - sidebar.width
            height: parent.height
            spacing: 0

            Rectangle {
                id: topbar
                width: parent.width
                height: root.theme.topbarHeight
                color: root.theme.bar

                Text {
                    anchors.left: parent.left
                    anchors.leftMargin: root.theme.spacingL
                    anchors.verticalCenter: parent.verticalCenter
                    text: root.currentTitle
                    color: root.theme.text
                    font.family: root.theme.fontFamily
                    font.pixelSize: root.theme.topbarTitleSize
                    font.weight: Font.DemiBold
                    font.letterSpacing: 4
                }

                Rectangle {
                    width: parent.width
                    height: 1
                    anchors.bottom: parent.bottom
                    color: root.theme.barBorderColor
                }
            }

            Item {
                width: parent.width
                height: parent.height - topbar.height

                Loader {
                    id: pageLoader
                    anchors.fill: parent
                    asynchronous: true
                    source: root.pageSource(root.currentTab)
                    opacity: status === Loader.Ready ? 1.0 : 0.0

                    Behavior on opacity {
                        NumberAnimation { duration: 140; easing.type: Easing.OutCubic }
                    }
                }

                Text {
                    anchors.centerIn: parent
                    visible: pageLoader.status === Loader.Loading
                    text: qsTr("正在加载页面…")
                    color: root.theme.mutedText
                    font.family: root.theme.fontFamily
                    font.pixelSize: 13
                }
            }
        }
    }
}
