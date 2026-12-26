import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Processing plan proposed by the model. Nothing runs until the user clicks "Run".
// The plan is applied locally with ffmpeg/scipy and writes a new file
// (the source is never overwritten).
Rectangle {
    id: card
    property var plan: ({})
    property string uid: ""
    readonly property string st: plan.state || ""
    readonly property bool canRun: (st === "proposed" || st === "failed") && !backend.planRunning

    implicitHeight: col.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Kirigami.Units.largeSpacing
    color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.05)
    border.width: 1
    border.color: st === "done" ? Kirigami.Theme.positiveTextColor
                : st === "failed" ? Kirigami.Theme.negativeTextColor
                : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.2)
    Behavior on border.color { ColorAnimation { duration: Kirigami.Units.longDuration } }

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            Kirigami.Icon { source: "media-playlist-play"; implicitWidth: Kirigami.Units.iconSizes.smallMedium; implicitHeight: implicitWidth }
            QQC2.Label { text: qsTr("Processing plan"); font.weight: Font.DemiBold
                color: Kirigami.Theme.textColor }
            QQC2.Label {
                color: Kirigami.Theme.textColor
                text: card.st === "proposed" ? qsTr("waiting for your confirmation")
                    : card.st === "running" ? qsTr("running…")
                    : card.st === "done" ? qsTr("done")
                    : card.st === "failed" ? qsTr("failed")
                    : card.st === "rejected" ? qsTr("rejected") : ""
                opacity: 0.6
                font: Theme.smallFont
            }
            Item { Layout.fillWidth: true }
            QQC2.Label {
                color: Kirigami.Theme.textColor
                visible: card.plan.via === "text"
                text: qsTr("parsed from text")
                font: Theme.smallFont; opacity: 0.5
            }
            QQC2.Label {
                color: Kirigami.Theme.textColor
                visible: card.st === "done" && (card.plan.backend || "") === "dsp"
                text: qsTr("applied locally")
                font: Theme.smallFont; opacity: 0.5
            }
        }

        Repeater {
            model: card.plan.steps || []
            delegate: RowLayout {
                id: stepRow
                required property var modelData
                required property int index
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing
                opacity: 0
                Component.onCompleted: appear.start()
                NumberAnimation { id: appear; target: stepRow; property: "opacity"; to: modelData.state === "skipped" ? 0.5 : 1; duration: 300 + stepRow.index * 90; easing.type: Easing.OutCubic }

                Item {
                    Layout.alignment: Qt.AlignTop
                    implicitWidth: Kirigami.Units.iconSizes.smallMedium
                    implicitHeight: implicitWidth
                    QQC2.BusyIndicator { anchors.fill: parent; running: stepRow.modelData.state === "running"; visible: running }
                    Kirigami.Icon {
                        anchors.fill: parent
                        visible: stepRow.modelData.state !== "running"
                        source: stepRow.modelData.state === "ok" ? "checkmark"
                              : stepRow.modelData.state === "error" ? "dialog-error"
                              : stepRow.modelData.state === "skipped" ? "media-skip-forward" : "go-next"
                        color: stepRow.modelData.state === "ok" ? Kirigami.Theme.positiveTextColor
                             : stepRow.modelData.state === "error" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                        scale: stepRow.modelData.state === "ok" ? 1 : 0.85
                        Behavior on scale { NumberAnimation { duration: 250; easing.type: Easing.OutBack } }
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    TextEdit {
                        objectName: "planStepLabel"
                        text: stepRow.modelData.label || stepRow.modelData.tool || ""
                        color: Kirigami.Theme.textColor
                        Layout.fillWidth: true
                        wrapMode: TextEdit.Wrap
                        readOnly: true
                        selectByMouse: true
                        selectByKeyboard: true
                        persistentSelection: true
                        activeFocusOnPress: true
                        padding: 0
                        textFormat: TextEdit.PlainText
                        selectionColor: Theme.accent
                        selectedTextColor: "#ffffff"
                        HoverHandler { cursorShape: Qt.IBeamCursor }
                        TapHandler {
                            acceptedButtons: Qt.RightButton
                            onTapped: (eventPoint) => {
                                planTextMenu.target = parent
                                planTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                            }
                        }
                    }
                    TextEdit {
                        objectName: "planStepResult"
                        visible: (stepRow.modelData.result || "").length > 0
                        text: stepRow.modelData.result || ""
                        font: Theme.smallFont
                        color: stepRow.modelData.state === "error" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.disabledTextColor
                        Layout.fillWidth: true
                        wrapMode: TextEdit.Wrap
                        readOnly: true
                        selectByMouse: true
                        selectByKeyboard: true
                        persistentSelection: true
                        activeFocusOnPress: true
                        padding: 0
                        textFormat: TextEdit.PlainText
                        selectionColor: Theme.accent
                        selectedTextColor: "#ffffff"
                        HoverHandler { cursorShape: Qt.IBeamCursor }
                        TapHandler {
                            acceptedButtons: Qt.RightButton
                            onTapped: (eventPoint) => {
                                planTextMenu.target = parent
                                planTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                            }
                        }
                    }
                }
            }
        }

        TextEdit {
            objectName: "planOutput"
            color: Kirigami.Theme.textColor
            visible: card.st === "done" && (card.plan.output || "").length > 0
            text: qsTr("Saved as %1").arg(card.plan.output || "")
            font: Theme.smallFont
            opacity: 0.7
            wrapMode: TextEdit.WrapAnywhere
            Layout.fillWidth: true
            readOnly: true
            selectByMouse: true
            selectByKeyboard: true
            persistentSelection: true
            activeFocusOnPress: true
            padding: 0
            textFormat: TextEdit.PlainText
            selectionColor: Theme.accent
            selectedTextColor: "#ffffff"
            HoverHandler { cursorShape: Qt.IBeamCursor }
            TapHandler {
                acceptedButtons: Qt.RightButton
                onTapped: (eventPoint) => {
                    planTextMenu.target = parent
                    planTextMenu.popup(parent, eventPoint.position.x, eventPoint.position.y)
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: card.st === "proposed" || card.st === "failed"
            Item { Layout.fillWidth: true }
            AppButton {
                visible: card.st === "proposed" || card.st === "failed"
                text: qsTr("Reject")
                icon.name: "dialog-cancel"
                enabled: !backend.planRunning
                onClicked: backend.rejectPlan(card.uid)
            }
            AppButton {
                visible: card.st === "proposed" || card.st === "failed"
                text: card.st === "failed" ? qsTr("Run again") : qsTr("Run")
                icon.name: "media-playback-start"
                primary: true
                enabled: card.canRun
                onClicked: backend.executePlan(card.uid)
            }
        }
    }

    // Right-click menu for the selectable text blocks (same look as the chat message menu).
    QQC2.Menu {
        id: planTextMenu
        objectName: "planTextMenu"
        property var target: null
        leftPadding: 6
        rightPadding: 6
        topPadding: 6
        bottomPadding: 6
        background: Panel { kind: "menu"; implicitWidth: 160 }
        QQC2.MenuItem {
            id: planCopyItem
            objectName: "planCopyItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Copy")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: planCopyItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : planCopyItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: planCopyItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = planTextMenu.target
                if (!t) return
                if (t.selectedText.length > 0) {
                    t.copy()
                } else {
                    t.selectAll()
                    t.copy()
                    t.deselect()
                }
            }
        }
        QQC2.MenuItem {
            id: planSelectAllItem
            objectName: "planSelectAllItem"
            leftPadding: 10
            rightPadding: 12
            text: qsTr("Select All")
            hoverEnabled: true
            background: Rectangle {
                radius: 8
                color: planSelectAllItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : planSelectAllItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: QQC2.Label {
                text: planSelectAllItem.text
                color: Theme.popupText
                leftPadding: 4
                verticalAlignment: Text.AlignVCenter
            }
            onTriggered: {
                const t = planTextMenu.target
                if (!t) return
                t.forceActiveFocus()
                t.selectAll()
            }
        }
    }
}
