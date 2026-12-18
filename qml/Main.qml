import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import "theme"

ApplicationWindow {
    id: root

    width: theme.windowWidth
    height: theme.windowHeight
    minimumWidth: theme.windowMinWidth
    minimumHeight: theme.windowMinHeight
    visible: true
    title: qsTr("STT Subtitles")
    color: theme.background

    property Theme theme: Theme {}
    readonly property bool sidecarReady: worker.sidecarState === "ready"

    function stateLabel(state) {
        if (state === "ready")
            return qsTr("本地引擎已连接")
        if (state === "starting")
            return qsTr("正在连接本地引擎…")
        if (state === "failed")
            return qsTr("本地引擎连接失败")
        return qsTr("本地引擎未启动")
    }

    Rectangle {
        anchors.centerIn: parent
        width: Math.min(parent.width - 2 * theme.spacingXL, 720)
        height: cardColumn.implicitHeight + 2 * theme.spacingXL
        radius: theme.radiusMedium
        color: theme.surface
        border.width: 1
        border.color: theme.border

        ColumnLayout {
            id: cardColumn
            anchors.fill: parent
            anchors.margins: theme.spacingXL
            spacing: theme.spacingM

            RowLayout {
                Layout.fillWidth: true
                spacing: theme.spacingM

                Rectangle {
                    width: 30
                    height: 30
                    radius: theme.radiusSmall
                    color: theme.accent

                    Text {
                        anchors.centerIn: parent
                        text: "ST"
                        color: theme.accentText
                        font.family: theme.fontFamily
                        font.pixelSize: theme.fontSizeCaption
                        font.bold: true
                    }
                }

                Text {
                    text: "STT Subtitles"
                    color: theme.text
                    font.family: theme.fontFamily
                    font.pixelSize: theme.fontSizeTitle
                    font.weight: Font.DemiBold
                }

                Item { Layout.fillWidth: true }

                Text {
                    text: qsTr("框架骨架")
                    color: theme.mutedText
                    font.family: theme.fontFamily
                    font.pixelSize: theme.fontSizeCaption
                }
            }

            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: theme.divider
            }

            Text {
                Layout.fillWidth: true
                text: qsTr("界面与配色待设计。当前仅验证桌面壳、主题占位与本地引擎连接。")
                color: theme.secondaryText
                font.family: theme.fontFamily
                font.pixelSize: theme.fontSizeBody
                wrapMode: Text.WordWrap
                lineHeight: 1.4
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.topMargin: theme.spacingS
                implicitHeight: statusColumn.implicitHeight + 2 * theme.spacingM
                radius: theme.radiusSmall
                color: theme.surfaceMuted
                border.width: 1
                border.color: theme.border

                ColumnLayout {
                    id: statusColumn
                    anchors.fill: parent
                    anchors.margins: theme.spacingM
                    spacing: theme.spacingS

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: theme.spacingS

                        Rectangle {
                            width: 8
                            height: 8
                            radius: 4
                            color: root.sidecarReady
                                   ? theme.success
                                   : (worker.sidecarState === "failed" ? theme.danger : theme.warning)
                        }

                        Text {
                            text: root.stateLabel(worker.sidecarState)
                            color: theme.text
                            font.family: theme.fontFamily
                            font.pixelSize: theme.fontSizeSubtitle
                            font.weight: Font.Medium
                        }

                        Item { Layout.fillWidth: true }

                        Text {
                            visible: root.sidecarReady
                            text: qsTr("worker %1 · 协议 v%2")
                                      .arg(worker.workerVersion)
                                      .arg(worker.protocolVersion)
                            color: theme.mutedText
                            font.family: theme.fontFamily
                            font.pixelSize: theme.fontSizeCaption
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        visible: root.sidecarReady
                        text: worker.lastPong
                        color: theme.secondaryText
                        font.family: theme.fontFamily
                        font.pixelSize: theme.fontSizeCaption
                        wrapMode: Text.WrapAnywhere
                    }

                    Text {
                        Layout.fillWidth: true
                        visible: worker.sidecarState === "failed"
                        text: worker.lastError
                        color: theme.text
                        font.family: theme.fontFamily
                        font.pixelSize: theme.fontSizeBody
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Text {
                Layout.fillWidth: true
                Layout.topMargin: theme.spacingS
                text: qsTr("后续：任务队列 · 识别 · 翻译 · 字幕编辑 · 导出")
                color: theme.mutedText
                font.family: theme.fontFamily
                font.pixelSize: theme.fontSizeCaption
                horizontalAlignment: Text.AlignHCenter
            }
        }
    }
}
