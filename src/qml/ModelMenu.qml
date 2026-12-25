import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Header model icon dropdown: installed models (check on the current one) + model actions.
QQC2.Menu {
    id: menu
    objectName: "modelMenu"
    property bool previewOpen: false
    signal infoRequested()
    signal pullRequested()
    signal settingsRequested()

    property var previewLoaded: null
    readonly property var loaded: previewLoaded !== null ? previewLoaded : (backend.loadedModels || [])
    function isLoaded(name) {
        for (let i = 0; i < loaded.length; ++i) {
            const n = String(loaded[i])
            if (n === name || n === name + ":latest" || n + ":latest" === name)
                return true
        }
        return false
    }

    background: Panel { kind: "menu"; implicitWidth: 270 }
    // The desktop style sets the side paddings to 4, so set each side explicitly.
    leftPadding: 6
    rightPadding: 6
    topPadding: 6
    bottomPadding: 6

    onAboutToShow: backend.refreshModelMenu()
    onOpened: if (previewOpen) { /* kept open for screenshots */ }
    onClosed: if (previewOpen) previewOpen = false

    component RowIcon: Image {
        Layout.preferredWidth: 22
        Layout.preferredHeight: 22
        sourceSize.width: 48
        sourceSize.height: 48
        fillMode: Image.PreserveAspectFit
        smooth: true
    }

    Instantiator {
        model: backend.models
        delegate: QQC2.MenuItem {
            id: modelItem
            required property string modelData
            objectName: "modelMenuItem"
            readonly property bool current: modelData === backend.currentModel
            text: modelData
            hoverEnabled: true
            enabled: !backend.busy || current
            leftPadding: 10
            rightPadding: 10
            background: Rectangle {
                radius: 8
                color: modelItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                     : modelItem.hovered ? Theme.popupHover : "transparent"
            }
            contentItem: RowLayout {
                spacing: 12
                Item {
                    Layout.preferredWidth: 22
                    Layout.preferredHeight: 22
                    RowIcon {
                        anchors.fill: parent
                        visible: modelItem.current
                        source: (typeof modelCheckIconPath !== "undefined") ? modelCheckIconPath : ""
                    }
                }
                QQC2.Label {
                    text: modelItem.text
                    color: Theme.popupText
                    font.weight: modelItem.current ? Font.DemiBold : Font.Normal
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                    verticalAlignment: Text.AlignVCenter
                }
                Rectangle {
                    visible: menu.isLoaded(modelItem.modelData)
                    Layout.preferredWidth: 7
                    Layout.preferredHeight: 7
                    radius: 3.5
                    color: "#5fd38a"
                }
            }
            onTriggered: backend.currentModel = modelItem.modelData
        }
        onObjectAdded: (index, object) => menu.insertItem(index, object)
        onObjectRemoved: (index, object) => menu.removeItem(object)
    }

    QQC2.MenuSeparator {
        padding: 4
        contentItem: Rectangle { implicitHeight: 1; color: Qt.rgba(1, 1, 1, 0.14) }
    }

    component ActionItem: QQC2.MenuItem {
        id: act
        property url iconSource
        hoverEnabled: true
        leftPadding: 10
        rightPadding: 10
        background: Rectangle {
            radius: 8
            color: act.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                 : act.hovered && act.enabled ? Theme.popupHover : "transparent"
        }
        contentItem: RowLayout {
            spacing: 12
            opacity: act.enabled ? 1 : 0.45
            RowIcon { source: act.iconSource }
            QQC2.Label {
                text: act.text
                color: Theme.popupText
                elide: Text.ElideRight
                Layout.fillWidth: true
                verticalAlignment: Text.AlignVCenter
            }
        }
    }

    ActionItem {
        objectName: "modelInfoItem"
        text: qsTr("Model info")
        iconSource: (typeof modelInfoIconPath !== "undefined") ? modelInfoIconPath : ""
        onTriggered: menu.infoRequested()
    }
    ActionItem {
        id: unloadItem
        objectName: "modelUnloadItem"
        readonly property bool loadedNow: menu.isLoaded(backend.currentModel || "")
        text: loadedNow ? qsTr("Unload from memory") : qsTr("Unload from memory (not loaded)")
        enabled: loadedNow && !backend.busy
        iconSource: (typeof modelUnloadIconPath !== "undefined") ? modelUnloadIconPath : ""
        onTriggered: backend.unloadCurrentModel()
    }
    ActionItem {
        objectName: "modelPullItem"
        text: backend.pullState.active ? qsTr("Pulling %1…").arg(backend.pullState.model) : qsTr("Pull model…")
        iconSource: (typeof modelPullIconPath !== "undefined") ? modelPullIconPath : ""
        onTriggered: menu.pullRequested()
    }
    ActionItem {
        objectName: "modelSettingsItem"
        text: qsTr("Model settings")
        iconSource: (typeof modelSettingsIconPath !== "undefined") ? modelSettingsIconPath : ""
        onTriggered: menu.settingsRequested()
    }
}
