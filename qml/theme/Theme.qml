import QtQuick

// Neutral placeholder theme for the framework stage.
// The final palette, typography, radii and spacing are decided by the project
// owner. These tokens exist so later pages can share one theme object.
QtObject {
    // Surfaces
    readonly property color background: "#f2f2f2"
    readonly property color surface: "#ffffff"
    readonly property color surfaceMuted: "#f7f7f7"
    readonly property color border: "#dcdcdc"
    readonly property color divider: "#e8e8e8"

    // Text
    readonly property color text: "#202020"
    readonly property color secondaryText: "#5c5c5c"
    readonly property color mutedText: "#8a8a8a"

    // Accents and statuses: neutral greys until the real palette is chosen.
    readonly property color accent: "#4a4a4a"
    readonly property color accentText: "#ffffff"
    readonly property color success: "#4d4d4d"
    readonly property color warning: "#6b6b6b"
    readonly property color danger: "#3a3a3a"

    // Typography
    readonly property string fontFamily: "Microsoft YaHei UI"
    readonly property int fontSizeCaption: 12
    readonly property int fontSizeBody: 14
    readonly property int fontSizeSubtitle: 16
    readonly property int fontSizeTitle: 28

    // Shape and spacing
    readonly property int radiusSmall: 6
    readonly property int radiusMedium: 12
    readonly property int spacingXS: 4
    readonly property int spacingS: 8
    readonly property int spacingM: 16
    readonly property int spacingL: 24
    readonly property int spacingXL: 40

    // Window metrics (placeholder until the UI is designed)
    readonly property int windowWidth: 1100
    readonly property int windowHeight: 720
    readonly property int windowMinWidth: 900
    readonly property int windowMinHeight: 600
}
