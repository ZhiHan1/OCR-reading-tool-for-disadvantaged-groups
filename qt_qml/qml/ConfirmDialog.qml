import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* Win11 Fluent 风格的模态确认框（对应老 Web 设置页 settings.js:31-47 的
   confirmReset / A.modal.open）：用于「恢复全部默认设置」「导入配置」等
   会整份覆盖配置的危险操作。

   - modal + Overlay.modal 半透明遮罩，打开期间底层不可点；
   - 只有点「确认」按钮才发 confirmed()；「取消」/ 右上角关闭按钮 / Esc 都算取消
     （发 cancelled()），点遮罩不关闭，避免误触；
   - 本组件不碰后端，动作由调用方在 confirmed / cancelled 里执行。 */
Popup {
    id: dlg

    objectName: "confirmDialog"
    parent: Overlay.overlay
    modal: true
    focus: true
    padding: 24
    closePolicy: Popup.CloseOnEscape
    width: Math.min(440, (parent ? parent.width : 480) - 48)
    height: body.implicitHeight + 48
    x: Math.round(((parent ? parent.width : width) - width) / 2)
    y: Math.round(((parent ? parent.height : height) - height) / 2)

    property string headingText: "请确认"
    property string messageText: ""
    property string confirmText: "确认"
    property bool _accepted: false

    signal confirmed()
    signal cancelled()

    function openConfirm(title, message, confirmLabel) {
        dlg.headingText = String(title || "请确认")
        dlg.messageText = String(message || "")
        dlg.confirmText = String(confirmLabel || "确认")
        dlg._accepted = false
        dlg.open()
    }

    function accept() {
        dlg._accepted = true
        dlg.close()
        dlg.confirmed()
    }

    function reject() {
        dlg.close()
    }

    onClosed: {
        if (!_accepted)
            dlg.cancelled()
        _accepted = false
    }

    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 120 }
    }
    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1; to: 0; duration: 90 }
    }

    Overlay.modal: Rectangle {
        color: Theme.dark ? Qt.rgba(0, 0, 0, 0.48) : Qt.rgba(0, 0, 0, 0.30)
    }

    background: Rectangle {
        radius: Theme.rCard
        color: Theme.dialogFill
        border.width: 1
        border.color: Theme.dialogStroke
    }

    contentItem: ColumnLayout {
        id: body
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Text {
                objectName: "confirmDialogTitle"
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter
                text: dlg.headingText
                font.family: Theme.fontDisplay
                font.pixelSize: 16
                font.weight: Font.DemiBold
                color: Theme.textPrimary
                wrapMode: Text.Wrap
                maximumLineCount: 2
                elide: Text.ElideRight
            }

            IconBtn {
                objectName: "confirmCloseBtn"
                Layout.alignment: Qt.AlignTop | Qt.AlignRight
                glyph: "\uE8BB"
                tip: "关闭"
                onClicked: dlg.reject()
            }
        }

        Text {
            objectName: "confirmDialogMessage"
            Layout.fillWidth: true
            text: dlg.messageText
            font.family: Theme.fontText
            font.pixelSize: 13
            color: Theme.textSecondary
            wrapMode: Text.Wrap
            lineHeight: 1.35
            textFormat: Text.PlainText
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 8
            spacing: 8

            Item { Layout.fillWidth: true }

            Btn {
                id: cancelBtn
                objectName: "confirmCancelBtn"
                Layout.alignment: Qt.AlignVCenter
                text: "取消"
                fontSize: 13
                onClicked: dlg.reject()
            }

            Btn {
                objectName: "confirmOkBtn"
                Layout.alignment: Qt.AlignVCenter
                glyph: "\uE7BA"
                text: dlg.confirmText
                tone: "warn"
                fontSize: 13
                onClicked: dlg.accept()
            }
        }
    }

    onOpened: cancelBtn.forceActiveFocus()
}
