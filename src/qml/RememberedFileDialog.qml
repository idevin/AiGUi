import QtQuick
import QtQuick.Dialogs

// Shared file dialog: KDE portal, then kdialog, then this Qt Quick fallback.
FileDialog {
    id: dialog
    property string directoryPurpose: "open"
    property string suggestedName: ""
    readonly property string dialogMode: fileMode === FileDialog.SaveFile ? "save" : "open"
    readonly property bool multipleFiles: fileMode === FileDialog.OpenFiles

    function open() {
        if (!visible)
            backend.openRememberedDialog(dialog, directoryPurpose, suggestedName)
    }

    function showDialogFallback(state) {
        if (fileMode === FileDialog.SaveFile) {
            currentFolder = state.folder
            if (state.file) {
                currentFile = state.file
                selectedFile = state.file
            }
        } else {
            currentFiles = []
            currentFolder = state.folder
        }
        visible = true
        if (fileMode !== FileDialog.SaveFile && currentFolder.toString() !== state.folder)
            currentFolder = state.folder
        if (!visible)
            backend.finishFallbackDialog(dialog, [], false)
    }

    function deliverDialogResult(urls) {
        currentFiles = urls
    }

    onAccepted: {
        var urls = []
        for (var i = 0; i < selectedFiles.length; ++i)
            urls.push(selectedFiles[i].toString())
        if (urls.length === 0 && selectedFile.toString())
            urls.push(selectedFile.toString())
        backend.finishFallbackDialog(dialog, urls, true)
    }
    onRejected: backend.finishFallbackDialog(dialog, [], false)
}
