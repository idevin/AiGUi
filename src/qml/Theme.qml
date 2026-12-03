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
    readonly property int titleSpacing: 16
}
