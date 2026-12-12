import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

Rectangle {
    id: cb
    property string code
    property string lang
    property bool copied: false

    Kirigami.Theme.colorSet: Kirigami.Theme.View
    Kirigami.Theme.inherit: false
    // Red accent instead of the desktop scheme's blue focus/highlight.
    Kirigami.Theme.highlightColor: Theme.accent
    Kirigami.Theme.focusColor: Theme.accent
    Kirigami.Theme.hoverColor: Theme.accentHover
    implicitHeight: col.implicitHeight
    radius: Kirigami.Units.smallSpacing * 2
    color: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.06)
    border.width: 1
    border.color: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.15)
    clip: true

    ColumnLayout {
        id: col
        width: parent.width
        spacing: 0
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Kirigami.Units.largeSpacing
            QQC2.Label {
                text: cb.lang.length > 0 ? cb.lang : qsTr("code")
                font: Kirigami.Theme.smallFont
                opacity: 0.7
                Layout.fillWidth: true
            }
            QQC2.ToolButton {
                icon.name: cb.copied ? "checkmark" : "edit-copy"
                text: cb.copied ? qsTr("Copied") : qsTr("Copy")
                font: Kirigami.Theme.smallFont
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: { backend.copyText(cb.code); cb.copied = true; t.restart() }
                Timer { id: t; interval: 1500; onTriggered: cb.copied = false }
            }
        }
        Kirigami.Separator { Layout.fillWidth: true; opacity: 0.5 }
        TextEdit {
            Layout.fillWidth: true
            text: cb.code
            readOnly: true
            selectByMouse: true
            wrapMode: TextEdit.WrapAnywhere
            textFormat: TextEdit.PlainText
            font: Kirigami.Theme.fixedWidthFont
            color: Kirigami.Theme.textColor
            selectedTextColor: Kirigami.Theme.highlightedTextColor
            selectionColor: Theme.accent
            padding: Kirigami.Units.largeSpacing
        }
    }
}
