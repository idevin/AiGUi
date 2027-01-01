import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import AiGUi 1.0

// Chat Library: every file referenced by one chat, with filters, search, sorting and
// type-specific actions. Dark Bento look, crimson accent, selectable text.
QQC2.Popup {
    id: lib
    objectName: "libraryPanel"
    property string chatId: ""
    property string filter: "all"
    property string query: ""
    property string sortMode: "newest"
    property var selected: null
    property string playingPath: ""
    property string confirmMode: ""     // "remove" | "delete"
    property var confirmItem: null

    modal: true
    focus: true
    parent: QQC2.Overlay.overlay
    anchors.centerIn: parent
    closePolicy: QQC2.Popup.CloseOnEscape | QQC2.Popup.CloseOnPressOutside
    padding: 0
    width: Math.min(1040, (parent ? parent.width : 1040) - 48)
    height: Math.min(760, (parent ? parent.height : 760) - 48)
    background: Panel { kind: "dialog" }
    QQC2.Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.6) }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 140 } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: 100 } }

    readonly property color textMain: "#fcfcfc"
    readonly property color textDim: "#b4b4bc"

    function openFor(cid) {
        chatId = cid || backend.currentChatId || ""
        filter = "all"
        query = ""
        searchField.text = ""
        selected = null
        backend.loadLibrary(chatId)
        open()
        refreshTimer.start()
    }
    onClosed: {
        refreshTimer.stop()
        if (playingPath.length > 0) {
            backend.libraryPlay(playingPath)
            playingPath = ""
        }
    }

    Timer {
        id: refreshTimer
        interval: 2500
        repeat: true
        onTriggered: backend.refreshLibrary()
    }
    Connections {
        target: backend
        function onStemsPlayingChanged() { lib.playingPath = backend.libraryPlaying() }
        function onLibraryJumpRequested() { lib.close() }
    }

    readonly property var allItems: (backend.library && backend.library.items) ? backend.library.items : []
    readonly property var shownItems: {
        const q = query.trim().toLowerCase()
        const out = []
        for (let i = 0; i < allItems.length; ++i) {
            const it = allItems[i]
            if (filter !== "all" && it.filter !== filter)
                continue
            if (q.length > 0 && (it.name + " " + it.path + " " + it.origin).toLowerCase().indexOf(q) < 0)
                continue
            out.push(it)
        }
        const mode = sortMode
        out.sort(function(a, b) {
            if (mode === "name")
                return a.name.localeCompare(b.name)
            if (mode === "size")
                return b.size - a.size
            if (mode === "type") {
                const t = a.typeLabel.localeCompare(b.typeLabel)
                return t !== 0 ? t : a.name.localeCompare(b.name)
            }
            if (b.mtime !== a.mtime)
                return b.mtime - a.mtime
            return b.order - a.order
        })
        return out
    }
    function countFor(f) {
        if (f === "all")
            return allItems.length
        let n = 0
        for (let i = 0; i < allItems.length; ++i)
            if (allItems[i].filter === f)
                n++
        return n
    }

    function actionsFor(it) {
        if (!it)
            return []
        const a = []
        const missing = !!it.missing
        a.push({ id: "open", text: qsTr("Open"), enabled: !missing })
        if (!missing && it.type === "image") {
            a.push({ id: "preview", text: qsTr("Preview"), enabled: true })
            a.push({ id: "useimage", text: qsTr("Use as input for image/video"), enabled: true })
        }
        if (!missing && it.type === "video") {
            a.push({ id: "restyle", text: qsTr("Restyle (V2V)"), enabled: true })
            a.push({ id: "extract", text: qsTr("Extract audio"), enabled: true })
        }
        if (!missing && it.type === "audio") {
            a.push({ id: "play", text: lib.playingPath === it.path ? qsTr("Pause") : qsTr("Play"), enabled: true })
            a.push({ id: "analyze", text: qsTr("Analyze"), enabled: true })
            a.push({ id: "stems", text: qsTr("Split into stems"), enabled: true })
            a.push({ id: "remix", text: qsTr("Remix"), enabled: true })
        }
        if (!missing && it.type === "document") {
            a.push({ id: "translate", text: qsTr("Translate"), enabled: true })
            if (it.previewable)
                a.push({ id: "textpreview", text: qsTr("Text preview"), enabled: true })
        }
        if (!missing && it.type === "folder")
            a.push({ id: "index", text: qsTr("Index / ask about folder"), enabled: true })
        a.push({ id: "folder", text: qsTr("Show in folder"), enabled: true })
        a.push({ id: "copy", text: qsTr("Copy path"), enabled: true })
        a.push({ id: "jump", text: qsTr("Jump to message"), enabled: true })
        a.push({ id: "sep" })
        a.push({ id: "remove", text: qsTr("Remove from library"), enabled: true })
        if (it.type !== "folder")
            a.push({ id: "delete", text: qsTr("Delete file…"), enabled: !missing, danger: true })
        return a
    }

    function runAction(id, it) {
        if (!it)
            return
        switch (id) {
        case "open": backend.libraryOpen(it.path); break
        case "preview": lightbox.show(it); break
        case "useimage": lib.stageAndClose(it.path, ""); break
        case "restyle": lib.stageAndClose(it.path, qsTr("Restyle this video: ")); break
        case "extract": backend.libraryExtractAudio(it.path); lib.close(); break
        case "play":
            backend.libraryPlay(it.path)
            lib.playingPath = backend.libraryPlaying()
            break
        case "analyze": lib.stageAndClose(it.path, qsTr("Analyze this audio")); break
        case "stems": lib.stageAndClose(it.path, qsTr("Split into stems")); break
        case "remix": lib.stageAndClose(it.path, qsTr("Make a remix of this track")); break
        case "translate": lib.stageAndClose(it.path, qsTr("Translate this document to English")); break
        case "textpreview": textPreview.show(it); break
        case "index": lib.stageAndClose(it.path, ""); break
        case "folder": backend.libraryShowInFolder(it.path); break
        case "copy": backend.libraryCopyPath(it.path); break
        case "jump": backend.libraryJump(lib.chatId, it.path); break
        case "remove": confirmBox.ask("remove", it); break
        case "delete": confirmBox.ask("delete", it); break
        }
    }
    function stageAndClose(path, prompt) {
        backend.libraryStage(chatId, path, prompt)
        close()
    }
    function openMenu(it, anchor, x, y) {
        selected = it
        itemMenu.item = it
        itemMenu.popup(anchor, x, y)
    }

    component LibButton: QQC2.AbstractButton {
        id: lb
        property bool primary: false
        property bool danger: false
        property bool active: false
        implicitHeight: 32
        implicitWidth: lbl.implicitWidth + 24
        hoverEnabled: true
        background: Rectangle {
            radius: 10
            color: lb.primary ? (lb.down ? Theme.accentHover : Theme.accent)
                 : lb.active ? Theme.accentSoft
                 : lb.down ? Qt.rgba(0.776, 0.180, 0.227, 0.45)
                 : lb.hovered ? Theme.hover : Theme.chip
            border.width: 1
            border.color: lb.active || lb.primary ? Theme.accent : Theme.hairlineStrong
        }
        contentItem: Text {
            id: lbl
            text: lb.text
            color: lb.danger ? Theme.danger : lib.textMain
            font.family: Theme.bodyFamily
            font.pixelSize: 13
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
    }

    component Chip: QQC2.AbstractButton {
        id: chip
        objectName: "libraryChip_" + value
        property string value
        property int count: 0
        readonly property bool on: lib.filter === value
        padding: 0
        leftPadding: 14
        rightPadding: 14
        topPadding: 6
        bottomPadding: 6
        implicitWidth: Math.ceil(chipLabel.implicitWidth + chipCount.implicitWidth + 6) + leftPadding + rightPadding
        implicitHeight: Math.max(30, Math.ceil(Math.max(chipLabel.implicitHeight, chipCount.implicitHeight)) + topPadding + bottomPadding)
        width: implicitWidth
        height: chip.implicitHeight
        hoverEnabled: true
        onClicked: lib.filter = value
        Accessible.name: chip.text + " " + chip.count
        background: Rectangle {
            radius: height / 2
            color: chip.on ? Theme.accent : chip.hovered ? Theme.hover : Theme.chip
            border.width: 1
            border.color: chip.on ? Theme.accent : Theme.hairlineStrong
        }
        contentItem: Item {
            implicitWidth: chipRow.implicitWidth
            implicitHeight: chipRow.implicitHeight
            RowLayout {
                id: chipRow
                anchors.centerIn: parent
                width: implicitWidth
                height: implicitHeight
                spacing: 6
                Text {
                    id: chipLabel
                    text: chip.text
                    color: lib.textMain
                    font.family: Theme.bodyFamily
                    font.pixelSize: 13
                    Layout.alignment: Qt.AlignVCenter
                    Layout.preferredWidth: Math.ceil(implicitWidth)
                    Layout.preferredHeight: Math.ceil(implicitHeight)
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                Text {
                    id: chipCount
                    text: String(chip.count)
                    color: chip.on ? "#ffe3e5" : "#a8a8b0"
                    font.family: Theme.bodyFamily
                    font.pixelSize: 11
                    Layout.alignment: Qt.AlignVCenter
                    Layout.preferredWidth: Math.ceil(implicitWidth)
                    Layout.preferredHeight: Math.ceil(implicitHeight)
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }
    }

    component TypeGlyph: Item {
        property string kind: "other"
        property string badge: ""
        Rectangle {
            anchors.centerIn: parent
            width: Math.min(parent.width, parent.height) * 0.62
            height: width
            radius: width / 2
            color: Theme.accentSoft
            border.width: 1
            border.color: Qt.rgba(0.776, 0.180, 0.227, 0.55)
            Text {
                anchors.centerIn: parent
                text: kind === "audio" ? "♪" : kind === "folder" ? "▰" : kind === "document" ? "▤" : kind === "video" ? "▶" : "◆"
                color: "#ff8a92"
                font.pixelSize: parent.width * 0.42
            }
        }
    }

    contentItem: Item {
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 22
            spacing: 14

            // Header
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                Rectangle {
                    id: libraryHeaderIcon
                    Layout.preferredWidth: 40
                    Layout.preferredHeight: 40
                    Layout.alignment: Qt.AlignVCenter
                    Layout.minimumWidth: 40
                    Layout.minimumHeight: 40
                    radius: 12
                    color: Theme.accentSoft
                    Image {
                        anchors.centerIn: parent
                        width: 24
                        height: 24
                        source: (typeof libraryMenuIconPath !== "undefined") ? libraryMenuIconPath : ""
                        sourceSize.width: 48
                        sourceSize.height: 48
                    }
                }
                ColumnLayout {
                    id: libraryHeaderText
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignVCenter
                    spacing: 2
                    Text {
                        objectName: "libraryTitle"
                        Layout.fillWidth: true
                        Layout.alignment: Qt.AlignVCenter
                        verticalAlignment: Text.AlignVCenter
                        text: qsTr("Library")
                        color: lib.textMain
                        font.family: Theme.bodyFamily
                        font.pixelSize: 20
                        font.weight: Font.DemiBold
                    }
                    Text {
                        objectName: "librarySubtitle"
                        Layout.fillWidth: true
                        Layout.alignment: Qt.AlignVCenter
                        verticalAlignment: Text.AlignVCenter
                        text: {
                            const l = backend.library || {}
                            const t = l.title || qsTr("Untitled")
                            const n = l.count || 0
                            return t + "  ·  " + (n === 1 ? qsTr("1 file") : qsTr("%1 files").arg(n))
                                   + (l.totalSizeText ? "  ·  " + l.totalSizeText : "")
                        }
                        elide: Text.ElideRight
                        color: lib.textDim
                        font.family: Theme.bodyFamily
                        font.pixelSize: 13
                        textFormat: Text.PlainText
                    }
                }
                LibButton {
                    objectName: "libraryCloseButton"
                    Layout.alignment: Qt.AlignVCenter
                    text: "×"
                    implicitWidth: 32
                    onClicked: lib.close()
                }
            }

            // Filters, search, sort. The strip extends 4 px past the content on both sides and
            // has the same inner padding, so the first chip lines up with the header and search
            // field and its rounded border is never cut off.
            Item {
                Layout.fillWidth: true
                implicitHeight: filterRow.implicitHeight + 8
                Flickable {
                    id: filterScroll
                    objectName: "libraryFilterScroll"
                    anchors.fill: parent
                    anchors.leftMargin: -4
                    anchors.rightMargin: -4
                    contentWidth: filterRow.implicitWidth + 8
                    contentHeight: height
                    clip: true
                    interactive: contentWidth > width
                    flickableDirection: Flickable.HorizontalFlick
                    boundsBehavior: Flickable.StopAtBounds

                    Row {
                        id: filterRow
                        x: 4
                        y: 4
                        spacing: 8
                        height: implicitHeight
                        Chip { text: qsTr("All"); value: "all"; count: lib.countFor("all") }
                        Chip { text: qsTr("Images"); value: "images"; count: lib.countFor("images") }
                        Chip { text: qsTr("Video"); value: "video"; count: lib.countFor("video") }
                        Chip { text: qsTr("Audio"); value: "audio"; count: lib.countFor("audio") }
                        Chip { text: qsTr("Documents"); value: "documents"; count: lib.countFor("documents") }
                        Chip { text: qsTr("Folders"); value: "folders"; count: lib.countFor("folders") }
                        Chip { text: qsTr("Other"); value: "other"; count: lib.countFor("other") }
                    }
                    WheelHandler {
                        enabled: filterScroll.contentWidth > filterScroll.width
                        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                        onWheel: function(event) {
                            const px = event.pixelDelta.x !== 0 ? event.pixelDelta.x : event.pixelDelta.y
                            const delta = px !== 0 ? px
                                        : (event.angleDelta.x !== 0 ? event.angleDelta.x : event.angleDelta.y) / 2
                            const maxX = Math.max(0, filterScroll.contentWidth - filterScroll.width)
                            filterScroll.contentX = Math.max(0, Math.min(maxX, filterScroll.contentX - delta))
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                AppTextField {
                    id: searchField
                    objectName: "librarySearch"
                    Layout.fillWidth: true
                    implicitHeight: 36
                    placeholderText: qsTr("Search files…")
                    onTextChanged: lib.query = text
                }
                AppComboBox {
                    id: sortBox
                    objectName: "librarySort"
                    Layout.preferredWidth: 170
                    implicitHeight: 36
                    model: [qsTr("Newest first"), qsTr("Name"), qsTr("Size"), qsTr("Type")]
                    onActivated: lib.sortMode = ["newest", "name", "size", "type"][currentIndex]
                }
            }

            // Items
            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true
                GridView {
                    id: grid
                    objectName: "libraryGrid"
                    anchors.fill: parent
                    clip: true
                    readonly property int cols: Math.max(1, Math.floor(width / 230))
                    cellWidth: Math.floor(width / cols)
                    cellHeight: 236
                    model: lib.shownItems
                    boundsBehavior: Flickable.StopAtBounds
                    QQC2.ScrollBar.vertical: QQC2.ScrollBar { policy: QQC2.ScrollBar.AlwaysOff }
                    delegate: Item {
                        id: cell
                        required property var modelData
                        required property int index
                        width: grid.cellWidth
                        height: grid.cellHeight
                        readonly property var it: modelData
                        readonly property bool visual: (it.type === "image" || it.type === "video") && !it.missing

                        Rectangle {
                            id: cardRect
                            anchors.fill: parent
                            anchors.margins: 6
                            radius: 16
                            color: cardHover.hovered ? Theme.cardRaised : Theme.card
                            border.width: 1
                            border.color: cardHover.hovered ? Qt.rgba(0.776, 0.180, 0.227, 0.55) : Theme.hairline
                            Behavior on color { ColorAnimation { duration: 120 } }

                            Rectangle {
                                id: thumbBox
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 8
                                height: 118
                                radius: 11
                                color: Theme.cardInset
                                clip: true
                                Image {
                                    anchors.fill: parent
                                    anchors.margins: 0
                                    visible: cell.visual && (cell.it.thumb || "").length > 0
                                    source: cell.visual ? (cell.it.thumb || "") : ""
                                    fillMode: Image.PreserveAspectCrop
                                    asynchronous: true
                                    smooth: true
                                }
                                TypeGlyph {
                                    anchors.fill: parent
                                    visible: !(cell.visual && (cell.it.thumb || "").length > 0)
                                    kind: cell.it.type
                                }
                                Rectangle {
                                    visible: cell.it.type === "video" && cell.visual
                                    anchors.centerIn: parent
                                    width: 38
                                    height: 38
                                    radius: 19
                                    color: Qt.rgba(0, 0, 0, 0.55)
                                    border.width: 1
                                    border.color: Qt.rgba(1, 1, 1, 0.35)
                                    Text { anchors.centerIn: parent; anchors.horizontalCenterOffset: 1; text: "▶"; color: "#fcfcfc"; font.pixelSize: 16 }
                                }
                                // Audio play/pause on the tile
                                QQC2.AbstractButton {
                                    visible: cell.it.type === "audio" && !cell.it.missing
                                    anchors.centerIn: parent
                                    width: 42
                                    height: 42
                                    z: 3
                                    onClicked: lib.runAction("play", cell.it)
                                    background: Rectangle {
                                        radius: 21
                                        color: parent.down ? Theme.accentHover : Theme.accent
                                    }
                                    contentItem: Text {
                                        text: lib.playingPath === cell.it.path ? "❚❚" : "▶"
                                        color: "#fcfcfc"
                                        font.pixelSize: 15
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                }
                                Rectangle {
                                    anchors.left: parent.left
                                    anchors.top: parent.top
                                    anchors.margins: 6
                                    height: 18
                                    width: badgeText.implicitWidth + 12
                                    radius: 6
                                    color: Qt.rgba(0, 0, 0, 0.62)
                                    Text {
                                        id: badgeText
                                        anchors.centerIn: parent
                                        text: cell.it.badge
                                        color: "#fcfcfc"
                                        font.family: Theme.bodyFamily
                                        font.pixelSize: 10
                                        font.weight: Font.DemiBold
                                    }
                                }
                                Rectangle {
                                    visible: !!cell.it.missing
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    anchors.rightMargin: 38
                                    anchors.topMargin: 6
                                    height: 18
                                    width: missText.implicitWidth + 12
                                    radius: 6
                                    color: Qt.rgba(0.776, 0.180, 0.227, 0.85)
                                    Text {
                                        id: missText
                                        anchors.centerIn: parent
                                        text: qsTr("Missing")
                                        color: "#fcfcfc"
                                        font.family: Theme.bodyFamily
                                        font.pixelSize: 10
                                        font.weight: Font.DemiBold
                                    }
                                }
                            }

                            Text {
                                id: nameText
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: thumbBox.bottom
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                anchors.topMargin: 8
                                text: cell.it.name
                                elide: Text.ElideMiddle
                                color: cell.it.missing ? lib.textDim : lib.textMain
                                font.family: Theme.bodyFamily
                                font.pixelSize: 13
                                font.weight: Font.Medium
                                textFormat: Text.PlainText
                            }
                            Text {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: nameText.bottom
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                anchors.topMargin: 3
                                text: cell.it.origin
                                elide: Text.ElideRight
                                color: lib.textDim
                                font.family: Theme.bodyFamily
                                font.pixelSize: 11
                                textFormat: Text.PlainText
                            }
                            Text {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                anchors.bottomMargin: 9
                                text: {
                                    const bits = []
                                    if (cell.it.sizeText) bits.push(cell.it.sizeText)
                                    if (cell.it.dateText) bits.push(cell.it.dateText)
                                    return bits.join("  ·  ")
                                }
                                elide: Text.ElideRight
                                color: lib.textDim
                                opacity: 0.85
                                font.family: Theme.bodyFamily
                                font.pixelSize: 11
                                textFormat: Text.PlainText
                            }
                            QQC2.AbstractButton {
                                id: moreItem
                                objectName: "libraryItemMenuButton"
                                anchors.right: parent.right
                                anchors.rightMargin: 12
                                anchors.top: parent.top
                                anchors.topMargin: 12
                                width: 26
                                height: 26
                                z: 3
                                text: "⋯"
                                hoverEnabled: true
                                onClicked: lib.openMenu(cell.it, moreItem, 0, moreItem.height)
                                background: Rectangle {
                                    radius: 8
                                    color: moreItem.hovered || moreItem.down ? Qt.rgba(0.776, 0.180, 0.227, 0.75) : Qt.rgba(0, 0, 0, 0.55)
                                    border.width: 1
                                    border.color: Qt.rgba(1, 1, 1, 0.18)
                                }
                                contentItem: Text {
                                    text: moreItem.text
                                    color: lib.textMain
                                    font.pixelSize: 16
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                            }
                        }
                        HoverHandler { id: cardHover }
                        TapHandler {
                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                            onTapped: function(ev) {
                                if (ev.button === Qt.RightButton)
                                    lib.openMenu(cell.it, cell, ev.position.x, ev.position.y)
                            }
                            onDoubleTapped: function(ev) {
                                if (ev.button !== Qt.LeftButton || cell.it.missing)
                                    return
                                if (cell.it.type === "image")
                                    lightbox.show(cell.it)
                                else
                                    backend.libraryOpen(cell.it.path)
                            }
                        }
                        QQC2.ToolTip.visible: cardHover.hovered && !itemMenu.opened
                        QQC2.ToolTip.delay: 700
                        QQC2.ToolTip.text: cell.it.path
                    }
                }
                ColumnLayout {
                    anchors.centerIn: parent
                    visible: lib.shownItems.length === 0
                    spacing: 6
                    Text {
                        text: lib.allItems.length === 0 ? qsTr("No files in this chat yet") : qsTr("Nothing matches")
                        color: lib.textMain
                        font.family: Theme.bodyFamily
                        font.pixelSize: 16
                        Layout.alignment: Qt.AlignHCenter
                    }
                    Text {
                        text: lib.allItems.length === 0
                              ? qsTr("Attachments and generated images, videos, music, stems and documents appear here.")
                              : qsTr("Try another filter or search.")
                        color: lib.textDim
                        font.family: Theme.bodyFamily
                        font.pixelSize: 13
                        Layout.alignment: Qt.AlignHCenter
                    }
                }
            }
        }

        // Item actions menu
        QQC2.Menu {
            id: itemMenu
            objectName: "libraryItemMenu"
            property var item: null
            leftPadding: 6
            rightPadding: 6
            topPadding: 6
            bottomPadding: 6
            width: 250
            background: Panel { kind: "menu" }
            Repeater {
                model: lib.actionsFor(itemMenu.item)
                delegate: QQC2.MenuItem {
                    id: act
                    required property var modelData
                    readonly property bool sep: modelData.id === "sep"
                    height: sep ? 9 : implicitHeight
                    enabled: !sep && modelData.enabled !== false
                    leftPadding: 12
                    rightPadding: 12
                    hoverEnabled: true
                    text: sep ? "" : modelData.text
                    background: Rectangle {
                        visible: !act.sep
                        radius: 8
                        color: act.down ? Qt.rgba(0.776, 0.180, 0.227, 0.58)
                             : act.hovered ? Theme.popupHover : "transparent"
                    }
                    contentItem: Item {
                        Rectangle {
                            visible: act.sep
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width
                            height: 1
                            color: Qt.rgba(1, 1, 1, 0.12)
                        }
                        Text {
                            visible: !act.sep
                            anchors.fill: parent
                            text: act.text
                            color: act.modelData.danger ? "#ff6b73" : Theme.popupText
                            opacity: act.enabled ? 1 : 0.45
                            verticalAlignment: Text.AlignVCenter
                            font.family: Theme.bodyFamily
                        }
                    }
                    onTriggered: lib.runAction(modelData.id, itemMenu.item)
                }
            }
        }

        // Image lightbox
        Rectangle {
            id: lightbox
            objectName: "libraryLightbox"
            anchors.fill: parent
            radius: 26
            color: Qt.rgba(0.04, 0.04, 0.05, 0.94)
            visible: false
            property var item: null
            function show(it) { item = it; visible = true; forceActiveFocus() }
            Keys.onEscapePressed: visible = false
            Image {
                anchors.fill: parent
                anchors.margins: 56
                source: lightbox.item ? lightbox.item.url : ""
                fillMode: Image.PreserveAspectFit
                smooth: true
                asynchronous: true
            }
            Text {
                anchors.left: parent.left
                anchors.bottom: parent.bottom
                anchors.margins: 20
                text: lightbox.item ? lightbox.item.name : ""
                color: "#fcfcfc"
                font.family: Theme.bodyFamily
                textFormat: Text.PlainText
            }
            Row {
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 16
                spacing: 8
                LibButton {
                    text: qsTr("Use as input")
                    visible: lightbox.item && !lightbox.item.missing
                    onClicked: { const it = lightbox.item; lightbox.visible = false; lib.stageAndClose(it.path, "") }
                }
                LibButton { text: qsTr("Open"); onClicked: if (lightbox.item) backend.libraryOpen(lightbox.item.path) }
                LibButton { text: "×"; implicitWidth: 32; onClicked: lightbox.visible = false }
            }
            TapHandler { onTapped: lightbox.visible = false }
            MouseArea { anchors.fill: parent; acceptedButtons: Qt.NoButton; onWheel: (w) => w.accepted = true }
        }

        // Text preview for txt/md
        Rectangle {
            id: textPreview
            objectName: "libraryTextPreview"
            anchors.fill: parent
            anchors.margins: 28
            radius: 20
            color: Theme.cardRaised
            border.width: 1
            border.color: Theme.hairlineStrong
            visible: false
            property var item: null
            function show(it) {
                item = it
                body.text = backend.libraryTextPreview(it.path)
                visible = true
            }
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        Layout.fillWidth: true
                        text: textPreview.item ? textPreview.item.name : ""
                        color: "#fcfcfc"
                        elide: Text.ElideMiddle
                        font.family: Theme.bodyFamily
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                        textFormat: Text.PlainText
                    }
                    LibButton { text: "×"; implicitWidth: 32; onClicked: textPreview.visible = false }
                }
                Flickable {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentWidth: width
                    contentHeight: body.implicitHeight
                    boundsBehavior: Flickable.StopAtBounds
                    TextEdit {
                        id: body
                        width: parent.width
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.Wrap
                        color: "#fcfcfc"
                        selectionColor: Theme.accent
                        selectedTextColor: "#ffffff"
                        font.family: Theme.bodyFamily
                        font.pixelSize: 13
                        textFormat: TextEdit.PlainText
                    }
                }
            }
        }

        // Confirmation for remove / delete
        Rectangle {
            id: confirmShade
            anchors.fill: parent
            radius: 26
            color: Qt.rgba(0, 0, 0, 0.55)
            visible: confirmBox.visible
        }
        Rectangle {
            id: confirmBox
            objectName: "libraryConfirm"
            anchors.centerIn: parent
            width: Math.min(440, parent.width - 40)
            height: confirmCol.implicitHeight + 44
            radius: 22
            color: Theme.cardRaised
            border.width: 1
            border.color: Theme.hairlineStrong
            visible: false
            property string mode: ""
            property var item: null
            function ask(mode, it) { confirmBox.mode = mode; confirmBox.item = it; visible = true }
            ColumnLayout {
                id: confirmCol
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 22
                spacing: 12
                Text {
                    text: confirmBox.mode === "delete" ? qsTr("Delete file from disk?") : qsTr("Remove from library?")
                    color: "#fcfcfc"
                    font.family: Theme.bodyFamily
                    font.pixelSize: 18
                    font.weight: Font.DemiBold
                }
                Text {
                    Layout.fillWidth: true
                    text: confirmBox.item ? confirmBox.item.name : ""
                    elide: Text.ElideMiddle
                    color: "#fcfcfc"
                    font.family: Theme.bodyFamily
                    textFormat: Text.PlainText
                }
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: confirmBox.mode === "delete"
                          ? qsTr("The file will be permanently deleted from disk and removed from this chat's library.")
                          : qsTr("The file is removed from this chat's library. The file itself stays on disk.")
                    color: lib.textDim
                    font.family: Theme.bodyFamily
                    font.pixelSize: 13
                }
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 10
                    Item { Layout.fillWidth: true }
                    LibButton { text: qsTr("Cancel"); onClicked: confirmBox.visible = false }
                    LibButton {
                        objectName: "libraryConfirmButton"
                        text: confirmBox.mode === "delete" ? qsTr("Delete file") : qsTr("Remove")
                        primary: true
                        danger: confirmBox.mode === "delete"
                        onClicked: {
                            const it = confirmBox.item
                            confirmBox.visible = false
                            if (!it)
                                return
                            if (confirmBox.mode === "delete")
                                backend.libraryDeleteFile(lib.chatId, it.path)
                            else
                                backend.libraryRemove(lib.chatId, it.path)
                        }
                    }
                }
            }
        }
    }
}
