import QtQuick

AnimeIconButton {
    objectName: "newChatButton"
    text: qsTr("New chat")
    iconSource: (typeof newChatIconPath !== "undefined") ? newChatIconPath : ""
    hoverRotation: 90
    glyphScale: 0.78
}
