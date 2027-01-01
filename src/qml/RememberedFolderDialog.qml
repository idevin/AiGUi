import QtQuick
import QtQuick.Dialogs

// Shared folder dialog: KDE portal, then kdialog, then a fresh Qt Quick fallback.
FolderDialog {
    id: dialog
    property string directoryPurpose: "folders"
    readonly property string dialogMode: "folder"
    property url chosenFolder
    property var fallbackDialog: null
    property url fallbackFolder

    Component {
        id: fallbackComponent
        FolderDialog {
            title: dialog.title
            currentFolder: dialog.fallbackFolder
            onAccepted: {
                var chosen = selectedFolder.toString() || currentFolder.toString()
                backend.finishFallbackDialog(dialog, [chosen], true)
            }
            onRejected: backend.finishFallbackDialog(dialog, [], false)
        }
    }

    function open() {
        backend.openRememberedDialog(dialog, directoryPurpose, "")
    }

    function showDialogFallback(state) {
        if (fallbackDialog) {
            fallbackDialog.destroy()
            fallbackDialog = null
        }
        fallbackFolder = state.folder
        fallbackDialog = fallbackComponent.createObject(dialog)
        if (fallbackDialog) {
            fallbackDialog.open()
            if (!fallbackDialog.visible)
                backend.finishFallbackDialog(dialog, [], false)
        } else {
            backend.finishFallbackDialog(dialog, [], false)
        }
    }

    function deliverDialogResult(urls) {
        chosenFolder = urls[0]
    }
}
