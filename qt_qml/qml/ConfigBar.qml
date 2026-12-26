import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 设置页底部常驻的配置管理条（对应 qt_web/web/js/pages/settings.js:1366-1372
   的 config-footer）：导入配置 / 导出配置 / 恢复全部默认设置，切页签不消失。

   危险操作与老 Web 的 confirmReset 一致，弹模态确认框（ConfirmDialog）：
   - 恢复全部默认设置：弹框确认后才 reset_defaults{confirmed:true}；
   - 导入配置：先 pick_file 选 YAML，选完弹框确认后才
     import_config{path, confirmed:true}；
   - 导出配置：直接 export_config{}（后端弹原生另存为；取消返回 cancelled）。
   取消/关闭按钮/Esc 不执行动作；动作失败时错误落在本条的 statusText
   （Theme.danger），不静默。 */
Rectangle {
    id: root

    objectName: "configBar"
    implicitHeight: 52
    radius: Theme.rCard
    color: Theme.cardFill
    border.width: 1
    border.color: Theme.cardStroke

    /* 供守门/探针读取 */
    property string statusText: ""
    property string statusKind: ""          // "" | "ok" | "err"
    property string pendingAction: ""       // "" | "import" | "reset"
    property string pendingImportPath: ""
    property string lastExportPath: ""
    readonly property bool confirmOpen: confirmDialog.opened
    readonly property string confirmTitle: confirmDialog.headingText
    readonly property string confirmMessage: confirmDialog.messageText
    readonly property string confirmAcceptLabel: confirmDialog.confirmText
    readonly property string confirmKind: root.pendingAction

    function setStatus(text, kind) {
        root.statusText = String(text || "")
        root.statusKind = String(kind || "")
    }

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    function clearPending() {
        root.pendingAction = ""
        root.pendingImportPath = ""
    }

    /* 打开确认框（此时不执行任何动作，等用户点确认） */
    function openConfirm(kind, path) {
        root.pendingAction = String(kind || "")
        root.pendingImportPath = String(path || "")
        root.setStatus("", "")
        if (kind === "reset") {
            confirmDialog.openConfirm(
                "恢复全部默认设置",
                "将用 defaults.yaml 完整覆盖当前 config.yaml。正在进行的录音和扫描会停止，模型文件不会删除。",
                "确认恢复")
        } else {
            confirmDialog.openConfirm(
                "导入配置",
                "导入内容将完整覆盖当前配置，并立即生效。当前录音和扫描会停止。是否继续？",
                "确认导入")
        }
    }

    /* 弹窗点确认后执行对应的待办动作 */
    function runPending() {
        var kind = root.pendingAction
        var path = root.pendingImportPath
        root.clearPending()
        if (kind === "reset")
            return root.resetNow()
        if (kind === "import" && path !== "")
            return root.importFrom(path)
        return false
    }

    /* 实际执行导入（弹窗确认后；探针也可直接验证这一层） */
    function importFrom(path) {
        var res = root.callAction("import_config", { path: path, confirmed: true })
        if (!res || !res.ok) {
            root.setStatus((res && res.error) || "导入配置失败", "err")
            return false
        }
        root.setStatus("已导入并应用配置", "ok")
        return true
    }

    /* 实际执行恢复默认（弹窗确认后） */
    function resetNow() {
        var res = root.callAction("reset_defaults", { confirmed: true })
        if (!res || !res.ok) {
            root.setStatus((res && res.error) || "恢复默认失败", "err")
            return false
        }
        root.setStatus("已恢复全部默认配置", "ok")
        return true
    }

    /* 实际执行导出；path 为空时由后端弹原生另存为对话框 */
    function exportTo(path) {
        var res = root.callAction("export_config", path ? { path: path } : {})
        if (res && res.cancelled)
            return false
        if (!res || !res.ok) {
            root.setStatus((res && res.error) || "导出配置失败", "err")
            return false
        }
        var saved = String((res && res.path) || path || "")
        root.lastExportPath = saved
        root.setStatus("已导出当前配置", "ok")
        return true
    }

    function onImportClicked() {
        var picked = root.callAction("pick_file", { filter: "配置文件 (*.yaml *.yml)" })
        if (!picked || !picked.ok) {
            if (picked && String(picked.error || "") === "未选择")
                return
            root.setStatus((picked && picked.error) || "选择配置文件失败", "err")
            return
        }
        var path = String(picked.path || "")
        if (path === "")
            return
        root.openConfirm("import", path)
    }

    function onExportClicked() {
        root.exportTo("")
    }

    function onResetClicked() {
        root.openConfirm("reset", "")
    }

    ConfirmDialog {
        id: confirmDialog
        onConfirmed: root.runPending()
        onCancelled: root.clearPending()
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 16
        anchors.rightMargin: 12
        spacing: 8

        Text {
            Layout.alignment: Qt.AlignVCenter
            text: "\uE713"
            font.family: Theme.fontIcons
            font.pixelSize: 14
            color: Theme.accent
        }

        Text {
            Layout.alignment: Qt.AlignVCenter
            text: "配置管理"
            font.family: Theme.fontText
            font.pixelSize: 13
            font.weight: Font.DemiBold
            color: Theme.textSecondary
        }

        Text {
            objectName: "configStatus"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.leftMargin: 4
            Layout.alignment: Qt.AlignVCenter
            text: root.statusText
            font.family: Theme.fontText
            font.pixelSize: 12
            color: root.statusKind === "ok" ? Theme.success
                : root.statusKind === "err" ? Theme.danger
                : Theme.textSecondary
            elide: Text.ElideRight
            maximumLineCount: 1
        }

        Btn {
            objectName: "configImportBtn"
            Layout.alignment: Qt.AlignVCenter
            glyph: "\uE8B5"
            text: "导入配置"
            fontSize: 12
            onClicked: root.onImportClicked()
        }

        Btn {
            objectName: "configExportBtn"
            Layout.alignment: Qt.AlignVCenter
            glyph: "\uEDE1"
            text: "导出配置"
            fontSize: 12
            onClicked: root.onExportClicked()
        }

        Btn {
            objectName: "configResetBtn"
            Layout.alignment: Qt.AlignVCenter
            glyph: "\uE777"
            text: "恢复全部默认设置"
            fontSize: 12
            onClicked: root.onResetClicked()
        }
    }
}
