pragma Singleton
import QtQuick

// Shared metrics for inputs, comboboxes and modal padding (dark-only UI).
QtObject {
    readonly property int inputHeight: 44
    readonly property int inputPaddingH: 16
    readonly property int inputPaddingV: 11
    readonly property int chatAreaMinHeight: 60
    readonly property int modalPadding: 22
    readonly property int sectionSpacing: 14
    // App-wide accent. Muted crimson on the dark theme; white text stays readable.
    readonly property color accent: "#C62E3A"
    readonly property color accentHover: "#A82631"
    readonly property color accentSoft: Qt.rgba(0.776, 0.180, 0.227, 0.16)
    readonly property int titleSpacing: 16
}
