"""GUI localization: Chinese source strings are the keys, English is a
lookup table. `tr(text)` returns the translated string for the active
language; unknown strings pass through unchanged.

The language persists in agentlog_gui.json ("lang": "zh" | "en") and
defaults to the system locale.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
GUI_CFG = os.path.join(HERE, "agentlog_gui.json")

LANG = "zh"

EN = {
    "清理结果": "Cleanup result",
    "运行日志": "Runtime log",
    "查看运行日志": "View runtime log",
    "打开日志文件": "Open log file",
    "暂无运行日志。": "No runtime log entries yet.",
    "关闭": "Close",
    "打开完整记录": "Open full conversation",
    "原始记录": "Original source",
    "会话日期": "Conversation dates",
    "选中一段对话，可打开完整记录及查看其他日期片段。": "Select a conversation to open its full record or view another day's segment.",
    "双击打开完整记录": "Double-click to open the full conversation",
    "API 路由优先，本地日志补漏": "API capture preferred, native logs fill gaps",
    "本地日志采集": "Native transcript capture",
    "本日片段：": "This day's segment: ",
    "当天无回答记录": "No assistant reply recorded on this date",
    "完整归档暂未生成，请先立即扫描。": "No full archive yet. Run Scan now first.",
    "每日对话": "Daily conversations",
    "选择日期，回顾当天与各个 Agent 的对话。": "Choose a date to review conversations with each agent.",
    "选择日期": "Select date",
    "前一天": "Previous day",
    "后一天": "Next day",
    "今天": "Today",
    "搜索当天的项目或对话内容…": "Search this day's projects or messages…",
    "导出全天": "Export whole day",
    "导出选中项": "Export selection",
    "多选": "Multi-select",
    "在空白处拖框，Shift 连选，Ctrl 增减选择。": "Drag a box from empty space; Shift selects a range, Ctrl toggles items.",
    "已选：": "Selected: ",
    "当前预览包含全部选中会话。": "The preview includes all selected conversations.",
    " 段对话": " conversations",
    "导出": "Export",
    "按北京时间查看当天的实际消息。": "View actual messages by Beijing calendar date.",
    "对话": "Conversations",
    "选择一个 Agent 或一段对话，查看当天的完整问答。": "Select an agent or conversation to read that day's messages.",
    "正在读取所选日期的对话…": "Loading conversations for the selected date…",
    "日期：": "Date: ",
    " 段对话  ·  ": " conversations  ·  ",
    " 次提问  ·  ": " questions  ·  ",
    " 条消息（北京时间）": " messages (Beijing time)",
    "：本地会话已接入": ": local transcripts connected",
    "：当前本地存储暂不支持直接采集": ": this local storage format is not supported yet",
    "部分来源读取失败：": "Sources with read errors: ",
    "所选日期没有匹配的对话记录。": "No matching conversations for this date.",
    "请先选择有记录的日期或对话。": "Choose a date or conversation with messages first.",
    "导出当天对话": "Export daily conversations",
    "已导出：": "Exported: ",
    # ---- appearance / presets ----
    "雾白": "Mist White",
    "暖砂": "Warm Sand",
    "鼠尾草": "Sage",
    "雾蓝": "Mist Blue",
    "石墨": "Graphite",
    "深海": "Deep Sea",
    "松林": "Pine Forest",
    "暮紫": "Dusk Violet",
    # ---- window chrome ----
    "agentlog  ·  对话归档": "agentlog  ·  Conversation Archive",
    "最小化": "Minimize",
    "最大化 / 还原": "Maximize / Restore",
    "关闭到托盘": "Close to tray",
    # ---- appearance dialog ----
    "外观与背景": "Appearance & Background",
    "让图片与内容自然共存": "Let the image and the content coexist naturally",
    "背景贯穿整窗，文字和面板随明暗模式一起变化。":
        "The background spans the window; text and panels follow the "
        "light/dark mode.",
    "agentlog  ·  工作空间": "agentlog  ·  Workspace",
    "项目讨论与实现记录": "Project discussions and implementation notes",
    "claude  ·  Markdown  ·  32 条消息": "claude  ·  Markdown  ·  32 messages",
    "自动 · 跟随图片 / 纯色背景": "Auto · follows image / solid background",
    "浅色 · 深色文字": "Light · dark text",
    "深色 · 浅色文字": "Dark · light text",
    "明暗模式": "Light / dark mode",
    "图片适配": "Image fit",
    "填满窗口": "Fill window",
    "完整显示": "Fit whole image",
    "背景遮罩": "Background dim",
    "图片模糊": "Image blur",
    "面板浓度": "Panel opacity",
    "低模糊保留图片细节；画面复杂时，可适当提高面板浓度。\n自定义颜色会加入收藏，点击应用后随设置保存。":
        "Low blur keeps image detail; raise panel opacity for busy "
        "pictures.\nCustom colors are bookmarked and saved when applied.",
    "应用外观": "Apply appearance",
    "取消": "Cancel",
    "我的收藏色 · 右键移除": "My colors · right-click to remove",
    " · 右键移除收藏": " · right-click to remove",
    "移除这个收藏色": "Remove this saved color",
    "常用纯色": "Common solid colors",
    "纯色背景 · 可直接选择下方预设":
        "Solid background · pick a preset below",
    "选择背景图片": "Choose background image",
    "自定义颜色": "Custom color",
    "恢复默认": "Reset to default",
    "图片 (*.png *.jpg *.jpeg *.webp *.bmp)":
        "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
    "图片不存在或无法读取": "Image missing or unreadable",
    "无法读取图片，请重新选择。": "Cannot read the image, pick another one.",
    "无法读取图片": "Cannot read image",
    "请选择有效的图片文件。": "Please choose a valid image file.",
    "自动选择：": "Auto selection: ",
    "当前模式：": "Current mode: ",
    "深色模式 · 浅色文字": "Dark mode · light text",
    "浅色模式 · 深色文字": "Light mode · dark text",
    # ---- main window ----
    "agentlog - 对话记录守护": "agentlog - Conversation Guard",
    "  让每次对话，都有迹可循。": "  Every conversation, on the record.",
    "  工作空间": "  Workspace",
    "  快捷访问": "  Quick access",
    "  导出文件夹": "  Exports folder",
    "工作空间   /   对话资料库": "Workspace   /   Conversation Library",
    "工作空间   /   ": "Workspace   /   ",
    "对话资料库": "Conversation Library",
    "所有 Agent 的工作记录，汇集于此。":
        "Every agent's work records, gathered here.",
    "会话记录": "Session Records",
    "按项目回顾对话，接续每一段工作。":
        "Review conversations per project and pick up each piece of work.",
    "偏好设置": "Preferences",
    "调整归档方式，布置你的本地工作空间。":
        "Tune archiving and arrange your local workspace.",
    "●  正在检查": "●  Checking",
    "守护服务控制": "Daemon control",
    "自动记录 · 本地保存": "Automatic capture · stored locally",
    # ---- library page ----
    "刷新": "Refresh",
    "立即扫描": "Scan now",
    "就绪，所有归档均保存在本地。": "Ready; all archives stay on this machine.",
    "Ctrl+F 搜索    ·    F5 刷新": "Ctrl+F search    ·    F5 refresh",
    "搜索文件名、项目或 Agent…": "Search file name, project or agent…",
    "搜索归档或会话": "Search archives or sessions",
    "全部 Agent": "All agents",
    "全部格式": "All formats",
    "全部内容": "All content",
    "选择、思考内容筛选与清理": "Selection, thinking filter and pruning",
    "正在准备资料库…": "Preparing the library…",
    "删除选中": "Delete selected",
    "删除选中文件…": "Delete selected files…",
    "详情": "Details",
    "本地文件": "Local file",
    "选择一份归档": "Pick an archive",
    "选择一个会话": "Pick a session",
    "在左侧列表中选择文件，即可查看信息与内容预览。":
        "Select a file on the left to see its info and a preview.",
    "选择列表中的记录，查看详细信息。\n双击可直接打开完整文件。":
        "Select a record to see details.\nDouble-click opens the full file.",
    "内容预览": "Content preview",
    "对话内容将在这里显示": "The conversation shows up here",
    "打开完整文件": "Open full file",
    "打开所在文件夹": "Open containing folder",
    "归档文件": "Archive files",
    "接入 Agent": "Connected agents",
    "最近归档": "Recent archives",
    "对话文件": "File",
    "格式": "Format",
    "消息": "Messages",
    "更新时间": "Updated",
    "会话标题": "Session title",
    "最后更新": "Last update",
    "归档详情": "Archive details",
    "归档偏好": "Archive preferences",
    "用于手动扫描。后台守护进程沿用它启动时的配置。":
        "Used by manual scans. The background daemon keeps the settings it "
        "started with.",
    "输出格式": "Output formats",
    "纯文本": "Plain text",
    "包含思考与推理内容": "Include thinking / reasoning content",
    "自定义外观": "Custom appearance",
    "整窗背景 · 通透面板 · 自动 / 浅色 / 深色模式 · 常用纯色与收藏":
        "Window background · translucent panels · auto / light / dark · "
        "presets and saved colors",
    "守护服务": "Daemon",
    "正在读取运行状态…": "Reading daemon status…",
    "启动守护": "Start daemon",
    "停止": "Stop",
    "停止守护": "Stop daemon",
    "重启": "Restart",
    "重启守护": "Restart daemon",
    "登录系统后自动启动守护服务": "Start the daemon automatically at logon",
    "本地存储": "Local storage",
    "打开目录": "Open folder",
    "所有归档均保留在本机。双击文件可在默认应用中阅读。":
        "Archives stay on this machine. Double-click a file to read it in "
        "its default app.",
    "正在刷新本地归档…": "Refreshing local archives…",
    "已更新 · ": "Updated · ",
    " 份本地归档": " local archives",
    " 份归档": " archives",
    " 个会话": " sessions",
    "  ·  已选 ": "  ·  selected ",
    " 项": " items",
    "正在读取会话记录…\n您可以继续浏览归档文件。":
        "Reading session records…\nYou can keep browsing the archives.",
    "正在读取会话记录…": "Reading session records…",
    "没有找到匹配的归档\n换一个关键词，或点击「立即扫描」开始归档。":
        "No matching archives\nTry another keyword, or press \"Scan now\".",
    "暂无匹配的会话\n试试其他项目名称或 Agent。":
        "No matching sessions\nTry another project name or agent.",
    "暂无记录": "No records yet",
    "原背景图片无法读取，已显示默认背景。可在偏好设置中重新选择。":
        "The background image is unreadable; showing the default. Pick a new "
        "one in Preferences.",
    "后台操作尚未完成，请稍候。您可以继续浏览归档。":
        "A background task is still running. You can keep browsing.",
    "正在扫描并归档，您可以继续浏览…":
        "Scanning and archiving; keep browsing…",
    "正在归档…": "Archiving…",
    "全选当前文件": "Select all shown",
    "取消选择": "Clear selection",
    "思考内容筛选": "Thinking filter",
    "不含思考内容": "Without thinking",
    "含思考内容": "With thinking",
    "含思考内容  ·  ": "With thinking  ·  ",
    "清理小会话…": "Prune tiny conversations…",
    "清理小会话": "Prune tiny conversations",
    "清理长期闲置的小会话归档": "Prune long-idle tiny archives",
    "只删除符合条件的导出文件，源会话保留。清理后不会自动重新生成。":
        "Only matching export files are removed; source sessions stay. "
        "Pruned files are not regenerated.",
    "消息数不超过": "At most",
    "已闲置（小时）": "Idle for (hours)",
    "查找可清理文件": "Find prunable files",
    "消息数     ": "Messages   ",
    "\n消息数     ": "\nMessages  ",
    "\n文件大小  ": "\nFile size ",
    "\n更新时间  ": "\nUpdated   ",
    "\n思考内容  ": "\nThinking  ",
    "\n开始时间  ": "\nStarted   ",
    "\n最后更新  ": "\nUpdated   ",
    "\n\n项目\n": "\n\nProject\n",
    "\n\n项目路径\n": "\n\nProject path\n",
    "思考内容：": "Thinking: ",
    "未知": "unknown",
    "包含": "included",
    "不包含": "excluded",
    "未命名会话": "Unnamed session",
    "删除归档文件": "Delete archive files",
    "确定删除选中的 ": "Delete the selected ",
    " 份本地归档吗？\n源会话不会改动。此操作无法撤销。":
        " local archives?\nSource sessions are untouched. This cannot be "
        "undone.",
    "部分文件未删除": "Some files were not deleted",
    "文件或目录不存在，请刷新后重试。":
        "File or folder missing; refresh and retry.",
    "无法打开": "Cannot open",
    "系统未能打开这个文件或目录。": "The system could not open this file or folder.",
    "请选择输出格式": "Choose output formats",
    "请在偏好设置中至少保留一种输出格式。":
        "Keep at least one output format in Preferences.",
    "至少保留一种输出格式，已保留 Markdown。":
        "At least one format is required; Markdown kept.",
    "扫描完成，本地归档已更新。": "Scan finished; local archives updated.",
    "没有符合条件的小会话归档。": "No tiny archives match the rule.",
    "确认清理": "Confirm prune",
    "将删除 ": "This will delete ",
    " 份归档，且不会自动重新生成。\n\n":
        " archives; they will not be regenerated.\n\n",
    "设置未能保存": "Settings could not be saved",
    "尚未找到此会话的归档文件，请先扫描，或查看对应项目目录。":
        "No archive found for this session yet; scan first or check the "
        "project folder.",
    # ---- tray / status ----
    "agentlog · 本地对话归档": "agentlog · local conversation archive",
    "打开 agentlog": "Open agentlog",
    "导出目录": "Exports folder",
    "退出界面": "Quit UI",
    "打开偏好设置": "Open preferences",
    "●  守护运行中": "●  Daemon running",
    "○  守护已停止": "○  Daemon stopped",
    "代理连接正常 · 自动归档": "Proxy OK · auto-archiving",
    "代理连接正常": "Proxy OK",
    "代理未连接，请检查服务": "Proxy not connected; check the service",
    "代理未连接": "Proxy not connected",
    "启动后自动记录对话": "Recording conversations since start",
    "进程 ": "process ",
    "服务已停止，手动扫描仍可使用。":
        "Daemon stopped; manual scans still work.",
    "操作尚未完成，请稍后退出；可先最小化窗口。":
        "A task is still running; minimize the window or wait before "
        "quitting.",
    "失败：": "Failed: ",
    "操作未完成": "Operation not finished",
    "暂时无法读取文件：": "Cannot read the file right now: ",
    "\n\n… 其余内容请打开文件查看": "\n\n… open the file for the rest",
    # ---- language switch ----
    "界面语言": "Interface language",
    "中文": "Chinese",
    "English": "English",
    "切换后重启界面生效。": "Takes effect after restarting the UI.",
}


def tr(text):
    """Translate a Chinese source string for the active language."""
    if LANG == "zh" or not text:
        return text
    return EN.get(text, text)


def detect_lang():
    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.WinDLL("kernel32")
            lang_id = kernel32.GetUserDefaultUILanguage()
            return "zh" if (lang_id & 0xFF) == 0x04 else "en"
        except Exception:
            pass
    return "zh" if sys.stdout and getattr(sys.stdout, "encoding", "") \
        .lower().startswith("utf") and os.environ.get("LANG", "") \
        .lower().startswith("zh") else "en"


def load_lang():
    global LANG
    try:
        with open(GUI_CFG, encoding="utf-8") as fh:
            LANG = json.load(fh).get("lang") or detect_lang()
    except (OSError, ValueError):
        LANG = detect_lang()
    return LANG


def save_lang(lang):
    global LANG
    LANG = lang
    try:
        cfg = {}
        if os.path.exists(GUI_CFG):
            with open(GUI_CFG, encoding="utf-8") as fh:
                cfg = json.load(fh)
        if cfg.get("lang") == lang:
            return
        cfg["lang"] = lang
        with open(GUI_CFG, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
    except (OSError, ValueError):
        pass
