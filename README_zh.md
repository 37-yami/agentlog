# agentlog

> [English](README.md) | **中文**

把 CLI 智能体(agent)的对话自动保存到它运行所在的项目目录。

用 CodeBuddy、pi、Claude Code、OpenCode 等多个编码 agent、在不同项目目录下工作时,很容易忘记某次对话发生在哪个目录。而且很多 agent 会把"思考(reasoning)"内容也打印在终端里,看历史记录时非常杂乱。

`agentlog` 在后台监听每个 agent 自己的转写文件(JSONL),为每个对话窗口渲染一份干净的文件,保存到对应的项目目录下。它:

- **只保留 user/assistant 的问答内容**,
- **可选保留思考/推理内容**(默认丢弃),
- 支持多种输出格式(**txt**、**Markdown**、**JSON**),
- 每条消息都带 **北京时间**(`UTC+8`),
- 作为占用极小的**后台守护进程**(无控制台窗口)随登录自动启动,不需要每次手动开启。

## 输出结构

```
agent_logs/<agent>/<最底层三个路径>.<格式>
```

文件名只用项目目录的**最底层三个路径组件**(用 `-` 连接)。因为 agent 已经由所在文件夹体现,而你不太可能在同一项目里同时开两个对话,所以不需要 agent 前缀或时间戳。

示例:在 `/path/to/your/project/v2` 下的会话生成 `claude/your-project-v2.txt`。

### 输出格式

| 格式 | 扩展名 | 说明 |
|------|--------|------|
| txt | `.txt` | 纯文本格式,简洁紧凑 |
| Markdown | `.md` | Markdown 格式,结构清晰,适合阅读 |
| JSON | `.json` | JSON 格式,便于程序处理 |

### 思考内容

默认不输出思考/推理内容。开启后,文件会保存到 `_thinking` 子文件夹:

```
agent_logs/<agent>/<文件>.md          # 无思考内容
agent_logs/<agent>/_thinking/<文件>.md  # 包含思考内容
```

每个文件开头是元信息,然后是对话内容(默认 Markdown 格式):

````markdown
# Agent Conversation Log

- **Agent:** claude
- **Path:** `/path/to/your/project/v2`
- **Session:** `<session-id>`
- **Start (Beijing):** 2026-08-17 11:50:03
- **Messages:** 12

---

## [2026-08-17 11:50:15] User

怎么实现 ...

## [2026-08-17 11:50:31] Assistant

可以这样 ...
````

## 环境要求

- Python 3.8+(已在 3.13 测试),**仅用标准库**——不需要 `pip install`。
- **Windows**:开机自启使用个人 **启动文件夹** 里的快捷方式(无需管理员权限)。
- **Linux / WSL** 优先使用 systemd 用户服务。缺少 systemd 的容器支持打开交互式终端时自动启动。

## 安装与使用

```bash
# 1. 克隆/复制本目录到任意位置
git clone <仓库地址> agentlog
cd agentlog

# 2. 先做一次手动扫描(快速测试)
python agentlog.py once

# 3. 启动后台守护进程 + 启用开机自启
python agentlog.py install
```

完成。守护进程每 5 秒轮询一次,空闲 CPU ≈ 0。

> **为什么用启动文件夹快捷方式,而不是注册表 `Run` 键?**
> 部分机器装有开机启动管理软件(如联想的"智能服务"),会在几秒内把
> `Run` 键里未知的新启动项悄悄挪进禁用列表。`shell:startup` 里的 `.lnk`
> 不会被这样清理。只有当启动文件夹不可写时,`install` 才会回退到注册表
> `Run` 键。

> **Linux/WSL**:同样的命令(`python3 agentlog.py once/install/...`)。
Linux 上运行一次 `python3 agentlog.py install`，再用 `python3 agentlog.py status` 查看启动方式。

- **systemd** 安装用户服务并尝试开启 linger。启用 linger 后，系统启动时即可运行。否则可能需要登录。
- **AutoDL 等容器** 若 systemd 不可用，安装命令会在 `~/.bashrc` 和 Bash 登录配置文件中加入启动命令。使用 Zsh 时也会配置 `~/.zshrc`。开机后首次打开交互式终端就会启动守护，之后打开新终端也会检查守护状态。执行 `uninstall` 可移除这些配置。
- **无人登录时启动** 若实例支持每次开机执行脚本，把安装时输出的绝对路径启动命令添加到该脚本。仅使用终端启动方式时，打开终端前代理不可用。

## 命令

| 命令 | 说明 |
| --- | --- |
| `python agentlog.py run` | 前台轮询循环(守护进程内部使用) |
| `python agentlog.py once` | 只扫描一次后退出(用于测试) |
| `python agentlog.py start` | 立即在后台启动守护进程 |
| `python agentlog.py stop` | 停止后台守护进程 |
| `python agentlog.py status` | 查看守护进程/开机自启/代理的状态 |
| `python agentlog.py install` | 启用开机自启 + 立即启动 |
| `python agentlog.py uninstall` | 停止并移除自启项 |
| `python agentlog.py route` | 查看如何把各 agent 的 API 指向本地路由代理 |
| `python agentlog.py gui-shortcut` | 生成 GUI 双击启动快捷方式(仓库内 + 桌面,Windows) |
| `python agentlog.py build-icon <图片>` | 用任意图片重新生成托盘/窗口/快捷方式用的 `agentlog.ico` |

### 命令行参数

```bash
# 同时生成多种格式
python agentlog.py once -f txt md json

# 包含思考内容
python agentlog.py once -t

# 组合使用
python agentlog.py once -f txt md -t
```

| 参数 | 说明 |
|------|------|
| `-f, --format` | 输出格式,可多选: `txt` `md` `json`(默认: md) |
| `-t, --include-thinking` | 包含思考/推理内容(默认: 不包含) |

## 图形界面(GUI)

安装可选的 Qt 桌面界面后，原有快捷方式和启动命令会自动打开新版：

```bash
python -m pip install -r requirements-gui.txt
python agentlog_gui.py
```

Qt 界面采用左侧导航、中央归档列表、右侧详情与内容预览。没有安装 Qt 时，
仍可使用标准库版本；也可通过 `python agentlog_gui.py --classic` 显式启动经典界面。

界面提供**中 / 英双语**:在「偏好设置 → 界面语言」切换(中文 / English),
重启界面后生效;默认跟随系统语言。

在「偏好设置 → 外观与背景」中，可以预览并应用以下选项：

- **整窗壁纸**：同一张图片贯穿侧栏、标题栏、内容区和状态栏；窗口控制区随背景融合。
- **通透面板**：导航、列表、统计卡片和详情面板使用可调的半透明底色，并按图片取色。
- **低模糊**：默认保留图片细节，可独立调整模糊、背景遮罩和面板浓度。
- **明暗模式**：支持自动、浅色、深色；自动模式按图片或纯色的亮度选择文字与面板配色。
- **常用纯色**：雾白、暖砂、鼠尾草、雾蓝、石墨、深海、松林、暮紫，直接点击即可选择。
- **收藏颜色**：自定义颜色自动加入收藏，最多保留 12 个；右键可移除收藏。
- **图片适配**：填满窗口或完整显示。图片失效时会回退并提示。

外观、模式和收藏色在点击「应用外观」后保存到 `agentlog_gui.json`，重启后恢复。
取消只丢弃本次修改。旧版高模糊、高浓度设置会在首次使用时自动调低；新版保存后的
手动选择不会再次被重置。标题栏支持拖动、双击最大化，窗口边缘支持调整大小。

搜索支持输入后自动筛选，`Ctrl+F` 聚焦搜索框，`F5` 刷新当前资料。
会话和扫描在后台运行，文件筛选不会重复解析全部会话。

### 单实例 GUI

GUI 保证同时只有一个实例运行。如果已有一个实例在运行(包括最小化到托盘的状态),再次启动会自动恢复已有窗口。

### 双击即可运行

不想开命令行,可以生成一个**双击就能打开、且没有黑色控制台窗口**的快捷方式:

```bash
python agentlog.py gui-shortcut
```

它会在仓库目录里生成 `agentlog-gui.lnk`,并在桌面生成 `agentlog 界面.lnk`。双击任意一个即可启动 GUI(内部用 `pythonw` 运行,无控制台)。图标用的是仓库里的 `agentlog.ico`。

### 更换图标

托盘、窗口标题栏和快捷方式的图标都来自仓库里的 `agentlog.ico`。想换成自己的图(比如一张二次元头像),用 Pillow(仅构建时用,运行时不依赖)即可重新生成:

```bash
python agentlog.py build-icon /path/to/your-image.jpg
```

生成后重新跑一次 `gui-shortcut` 让快捷方式也用上新图标。

## 单实例运行

`agentlog` 保证同一时刻只有一个守护进程。运行 `start` 或 `install` 时若发现
已在运行,会提示你选择:**重开**(结束旧进程并启动新的)还是**取消**本次运行。
在非交互式环境(如管道 / 无终端)下会跳过提示并保留现有进程。底层使用 Windows
命名互斥体(named mutex)做硬保证,因此即使并发触发(比如登录启动项与手动
`start` 同时发生)也绝不会出现两个 daemon。

## 添加 / 调整 agent

不需要改代码。复制示例并按需修改 glob 或 parser:

```bash
cp agents.example.json agents.json   # 可选;按需编辑
```

`agents.json` 会覆盖或新增内置 `DEFAULT_AGENTS` 里的条目。每条配置:

```json
{
  "name": "custom-cli",
  "parser": "generic",
  "globs": ["~/.custom-cli/sessions/**/*.jsonl"]
}
```

`parser` 可以是 `codebuddy`、`pi`、`claude`、`opencode`、`codex` 或 `generic`(最后一个是通用兜底解析器,适用于 `message/role/content` 结构的 JSONL,方便接入 mimo、自定义 CLI 等新 agent)。

> **opencode 说明**:新版本 opencode 把会话存进 SQLite 数据库(默认在
> `~/.local/share/opencode/opencode.db`),而不是 JSONL 文件。`agentlog` 会直接
> 读取这个数据库来抓取对话,无需任何额外配置。抓取时只保留 `text` 类型的内容
> (user / assistant 的回答),自动丢弃 `reasoning`(思考)与 `tool`(工具调用)部分。

## 如何丢弃思考内容

每个解析器只保留 `user`/`assistant` 消息,此外还会:

- 完全跳过 `reasoning`/`thinking` 事件,
- 跳过 `tool_use` / `tool_result`(以及 pi 的 `toolResult`)块,
- 丢弃工具调用前紧邻的 assistant 叙述(即"自言自语"的思考行),
- 忽略 `subagents/` 目录(那是子 agent 的内部对话,不是独立会话)。

## 清理小会话(手动)

消息数 **≤ 5** 且最后一条消息早于 **24 小时**的对话组可以手动清理:导出文件
会被删除,且通过 state 标记阻止后续扫描重新生成(直到该对话出现新消息才会
重新导出)。**不会自动执行**,由你确认后才删除:

- **GUI**:文件列表"搜索"按钮右边的 **"清理小会话"** 按钮——先弹窗列出
  将删除的文件及数量,确认后执行;
- **命令行**:`python agentlog.py prune`

两类目标会被清理:

1. 源数据仍在、但符合"≤N 条且超过 24 小时"的对话组(24 小时门槛保证正在
   进行的对话绝不会被误删);
2. **孤儿文件**——源会话数据已经不在(比如项目被删除)的遗留导出,按文件
   头部的消息数和文件年龄判定。

两个门槛都可以修改(`agentlog/config.py`,或用环境变量覆盖):

| 配置 | 默认 | 环境变量 |
|---|---|---|
| `MIN_MESSAGES` | `5` | `AGENTLOG_MIN_MSGS` |
| `PRUNE_AFTER_HOURS` | `24` | `AGENTLOG_PRUNE_HOURS` |

清理动作记录在 `agentlog.log` 中(`[prune]` 前缀)。

预览和执行结果都会显示保留原因，例如：“已清理 8 份归档；另有 3 份小会话因未满
24 小时而保留。”即使没有可清理文件，也会显示这个反馈。消息数统计提问和回答合计，
不是对话轮数。自定义闲置小时数会按实际选择的值显示。

消息数超阈值、缺少时间、源数据读取失败以及删除失败会分别统计；失败的文件不会被
当作已删除。JSON 导出也支持清理；有可靠消息日期时，按最后一条消息判定，避免刚复制的旧记录漏清。
后台扫描与手动清理共享状态锁，清理标记不会被旧状态覆盖；新消息出现后仍可重新导出。

```bash
python agentlog.py prune --dry-run   # 只查看数量和保留原因，不删除
```

## 运行日志

运行日志与聊天归档分开，保存到仓库根目录的 `agentlog.log`，包含北京时间、级别、进程 ID、
归档更新、清理汇总、代理状态和异常堆栈。不会写入完整问答或鉴权头。
日志达到 2 MiB 后轮转，最多保留 3 份备份；旧窗口占用文件时会保留写入并稍后重试轮转。
无控制台进程的标准输出另存到 `agentlog.console.log`，避免长期占用运行日志导致 Windows 无法轮转。

- Qt 界面：左下服务菜单或托盘菜单 → **查看运行日志**，可只读查看、刷新或打开日志文件。
- 经典界面：底部的 **运行日志** 按钮。
- 命令行：`python agentlog.py logs --lines 100`。

日志、轮转文件和运行锁均不会提交到 Git。

## 本地桌面 Agent / IDE

后台扫描现在同时支持 WorkBuddy 和 Codex 的本地会话：

| 软件 | 读取来源 | 支持情况 |
|---|---|---|
| WorkBuddy | `~/.workbuddy/projects/**/*.jsonl` | 自动采集问答；可用 `WORKBUDDY_HOME` 指定根目录 |
| Codex CLI、桌面端、IDE 扩展 | `~/.codex/sessions`、`archived_sessions` | 共用 Codex 会话解析；可用 `CODEX_HOME` 指定根目录 |
| TRAE | 检测本地 `ModularData/ai-agent/database.db` | 本机版本为非标准 / 可能加密的格式，暂不直接采集 |

接入不需要修改这些软件的登录或模型配置。WorkBuddy 导出到 `agent_logs/workbuddy/`，
Codex 导出到 `agent_logs/codex/`。对话资料库、会话记录的筛选仍统一选择 `codex`，
Agent 列区分显示 `Codex CLI`、`Codex IDE`；两份副本都贡献独有消息时显示 `Codex CLI + IDE`。
归档另外保存 `Client` 字段，Agent 和存储目录仍为 `codex`。CodeBuddy 与 WorkBuddy 保持独立。
当 `source: vscode` 等 IDE 标记与 `originator: codex-tui` 等 CLI 标记冲突时，无法可靠
判断实际使用的界面，保留 `codex`；来源未知时也不猜测。用户确认后，可在未纳入版本管理的
`agents.json` 的 Codex 条目中增加按会话 ID 指定的标签：
`"client_overrides": {"<会话ID>": "Codex CLI"}`（也可为 `Codex IDE`）。
保留条目原有的 `name`、`parser`、`globs`，修改后重启后台和界面。
仅存在云端、未写入这些本地文件的对话无法自动读取。
CLI 与 IDE 同步的同一 Codex 会话按会话 ID 去重，重复或冲突的消息以 CLI 为准，
IDE 独有的后续对话仍保留。这个规则同时用于后台归档、会话列表和每日视图。
来源标签说明会话文件的来源；共用同一文件时，无法据此准确判断每条消息当时使用的界面。

**ChatGPT 桌面客户端的聊天不等于 Codex IDE 会话。** 桌面端侧栏中的 ChatGPT 聊天 / Work
历史目前尚未接入 agentlog；读到三份 Codex 本地文件不代表其他 ChatGPT 历史已被扫描。
[OpenAI 产品说明](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex)
介绍了这些历史的区别。符合条件的账号可通过
[官方数据导出](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data)
获取聊天文件；项目目前尚未实现该导出文件的自动导入。
本地 API 路由只记录明确发送到它的请求，安装路由不会自动记录已登录的 ChatGPT 桌面聊天。

TRAE 在每日视图中会明确提示当前存储暂不支持，不能将“检测到安装”视为“成功采集”。
若某软件允许配置自定义 API，可选择使用下文的通用路由记录接入后的新对话。

## 每日对话与导出

打开 GUI 左侧的 **每日对话**，默认显示今天。可用日期选择器、前一天 / 后一天 / 今天
切换日期，再展开 **Agent → 会话**，阅读当天的完整问答，也可以搜索项目和消息内容。
标准库经典界面也提供“每日对话”标签页，支持手动输入 `YYYY-MM-DD`。

批量导出时，先点击桌面界面的 **多选**，会自动切到 **导出选中项**。
在列表空白处按住鼠标拖框，或用 **Shift 连选**、**Ctrl 增减选择**，支持跨 Agent 选择。
已选数量和右侧预览会显示实际导出范围；选中 Agent 分组会包含该分组当前可见的会话，
父分组与子会话重复选择只导出一次。搜索保留仍可见的选中项，隐藏项不参与导出。
选好后点击 **导出**，合并保存为 Markdown、TXT 或 JSON；切换日期会清空批量选择。
经典界面也支持 Ctrl / Shift 多选后导出。
Markdown 目录固定为日期 → Agent → 会话 → 消息；正文标题自动降到消息下级，代码块内容保持原样。

- 按消息的实际时间归入北京时间（UTC+8）日期，不按文件修改时间或会话开始日期筛选。
- 跨天会话只显示所选日期的消息；没有时间戳的消息不会猜测日期，会在读取提示中说明。
- 优先使用路由捕获的问答内容，本地日志补入未经过代理的对话（例如 OpenCode 免费模型、CodeBuddy 积分会话和接入前历史）。
  匹配到同一问答时去重，并用原生会话的分组和消息时间保持跨天日期准确；重复短提问按时间就近匹配。
- 支持导出全天、某个 Agent 或某段会话，格式为 Markdown、TXT、JSON。
- 导出保留日期、Agent、项目、来源、提问和回答；不自动生成总结，也不导出推理或工具载荷。
- 每日视图直接读取原始会话，即使某个短会话没有生成归档文件，也可以在这里回顾。
- 选中会话后可查看“本日片段”时间范围，用“会话日期”切换同一会话的其他日期；源文件保持完整，不会被切碎或改写。
- 双击会话或点击“打开完整记录”进入完整归档；“原始记录”打开 JSONL 等原始文件。OpenCode 原文存于 SQLite，“原始记录”打开数据库所在目录。
- 每段会话会标明本地采集或路由优先，避免把“代理已启动”误认为“所有软件已经接入代理”。

命令行也可以查看和导出：

```bash
python agentlog.py daily
python agentlog.py daily --date 2026-12-03 --agent codex
python agentlog.py daily --date 2026-12-03 --output exports/daily/2026-12-03.md
python agentlog.py daily --date 2026-12-03 -f json --output exports/daily/2026-12-03.json
```

更新代码后重启后台进程；已经打开的 GUI 需要退出后重新启动，才能看到新入口。

## 本地路由代理

### 是否需要 Magpie？

**不需要。Magpie 不是依赖，也不需要安装它才能使用 agentlog。**

本文提到的 Magpie 是可选的本地模型网关：[yetone/magpie](https://github.com/yetone/magpie)。
安装、模型接入和网关配置请参考它的仓库文档；agentlog 不会自动安装或内置 Magpie。

- **只读取本地日志**：受支持的 CLI / IDE 直接采集现有 JSONL / SQLite，不需要改 API 地址，适用于 CodeBuddy 自带积分等情况。
- **直连模型 API**：把 CLI 的 base URL 指向 agentlog，由 agentlog 转发到原 API。
  例如 OpenAI 兼容接口可用 `http://127.0.0.1:8765/my-cli/api.example.com/v1`，保留原有 API 密钥和模型名。
- **已有网关**：可以选择串接 Magpie、其他本地网关或远端转发服务。只有使用该网关的用户才需要填写它的地址和端口。
  例如 OpenCode → agentlog → 可选网关 → 模型 API。网关还需支持 CLI 所用协议，agentlog 不负责协议转换。

下文所有 Magpie 地址都是示例，不代表固定端口或必须组件。机器专属配置存放在本地忽略的 `routes.json` 或用户自己的 CLI 配置中，仓库不会携带你的密钥。
后台代理启动只代表可以接收请求；还需要把对应 CLI 的地址指向它，才能记录未来的 API 对话。
没有经过代理的调用继续由本地日志补漏；路由不能追溯采集接入前的网络请求。

守护进程启动时会在 `127.0.0.1:8765` 启动 HTTP 反向代理。代理按 **API 协议**
识别问答，支持任意 agent 名称，不需要为每个 CLI 编写解析器：

| 协议 | 采集端点 | 传输方式 |
|---|---|---|
| Anthropic | `.../messages` | JSON / SSE |
| OpenAI Chat Completions | `.../chat/completions` | JSON / SSE |
| OpenAI Responses | `.../responses` | JSON / SSE |
| Gemini | `...:generateContent`、`...:streamGenerateContent` | JSON / SSE |

支持带自定义前缀、查询参数的 API 路径。请求正文、鉴权和响应字节原样转发；
采集时排除工具调用和推理内容，保留没有 tools 的简短对话。失败的 HTTP 请求只转发，
不记为问答。其他 HTTP 接口透传但不采集。暂不支持 WebSocket、私有协议或应用层加密，
这些情况需要使用 HTTP/SSE 或原生日志采集。

**安装仓库不会自动截获设备上所有 CLI 的请求。** 每个 CLI 至少要满足一个条件：
已有可读取的本地会话日志，或可以把 API base URL 配成此代理。路由只能记录接入后的
新请求；原生日志采集还能补录历史。

```bash
python agentlog.py route   # 查看接入说明
python agentlog.py status  # 检查后台进程和代理
```

内置 `/claude` → Anthropic、`/codex` → OpenAI、`/gemini` → Google。其他提供商可使用：

```text
http://127.0.0.1:8765/<任意agent名>/<提供商主机>/<API路径>
# Chat Completions base URL 示例：
http://127.0.0.1:8765/my-cli/api.openai.com/v1
```

agent 名称使用字母、数字、`_` 和 `-`，也是导出文件夹名称。
主机路由默认使用 HTTPS，`localhost` / `127.0.0.1` 使用 HTTP。

### 串接已有网关

可以串接已有的 Magpie 等 HTTP 网关。复制 `routes.example.json` 为 `routes.json`，
填写实际网关地址，例如：

```json
{
  "routes": {
    "my-cli": {"upstream": "http://127.0.0.1:8045"},
    "custom-cli": {"upstream": "https://relay.example.com/api"}
  }
}
```

`8045` 只是示例端口，请替换成网关的真实端口。然后把 CLI 的 base URL 设为
`http://127.0.0.1:8765/my-cli/v1`，保留原有的鉴权和模型设置。
`/my-cli/v1/responses` 会转到网关的 `/v1/responses`。
`upstream` 的路径前缀会加到 API 路径前面，注意 `/v1` 只出现一次。
命名路由优先于默认上游和主机路由，修改后下一次请求生效，无需重启，也不需要在
`agents.json` 中注册。代理不转换模型或协议，上游需要支持 CLI 使用的协议。

### Codex 与项目路径

Codex 已有专用的原生日志解析器，读取 `session_meta`、`response_item` 和旧版
`event_msg`，不需要修改 API 或登录配置。默认扫描 `~/.codex/sessions`、
`~/.codex/archived_sessions`，支持 `CODEX_HOME` 自定义目录，也兼容
`~/.config/codex/sessions`。GUI 和后台采集使用同一份 agent 注册配置。

如果确实要让 Codex 走 API 代理，可以修改 `config.toml` 中**当前 provider** 的
`base_url = "http://127.0.0.1:8765/codex/v1"`，使用 `wire_api = "responses"`，
并设 `supports_websockets = false`。若原本使用自定义 provider / 网关，先在
`routes.json` 中添加指向原上游的 `codex` 路由，保留原有鉴权配置。
订阅登录或不能通过此 HTTP 代理的传输方式，建议直接使用原生日志采集。

项目路径按以下顺序确定：

1. 请求头 `X-Agentlog-Cwd`（非 ASCII 路径需 URL 编码）。
2. 请求的 `cwd` / `metadata.cwd`，再尝试提示词中的 `<cwd>` 等目录声明。
3. `routes.<agent>.cwd` 可选兜底值。
4. 无法确定时归入 `(unknown)`。

路由中的固定 `cwd` 只适合单项目使用。CLI 跨项目运行时，应每次请求携带实际目录，
或直接使用原生日志。

原始问答写到 `capture/<agent>/<YYYYMMDD>.jsonl`，下一轮扫描导出到
`agent_logs/<agent>/`。capture 按 `(agent, 项目路径)` 跨天合并，并合入本地日志中未经过代理的问答；
匹配的重复项以路由内容为准。已覆盖项目使用这一份完整归档，避免再生成一份重复的原生导出。
删除对应 capture 数据即可恢复仅本地采集。
接入代理的 CLI 需要守护进程持续运行；可用 `AGENTLOG_PROXY=0` 关闭代理，
用 `AGENTLOG_PROXY_PORT` 修改端口。

协议参考：[OpenAI 流式响应](https://developers.openai.com/api/docs/guides/streaming-responses)、
[Codex provider 配置](https://developers.openai.com/codex/config-reference)、
[Gemini generateContent](https://ai.google.dev/api/generate-content)。

### 解析兼容说明

CodeBuddy / WorkBuddy 会以 `user` 角色保存本地命令提示、模型切换通知、工具重试和后台任务通知。
这些有明确标记的内部消息会被过滤，正常英文提问和回答仍保留。
OpenCode 同时兼容旧 `message/part`、内嵌 `content` 的 `session_message`，以及正文独立存于
`session_part` 的新版格式。工具步骤不作为最终回答；若会话确实因报错或限额而没有最终回复，不会编造回复。

## 文件说明

```
agentlog.py / agentlog_gui.py   # 薄入口(保持快捷方式/命令兼容)
agentlog/                       # 核心包
  config.py                     # 路径/开关/可变运行选项(set_options)
  timeutil.py  extract.py       # 时间与路径工具 / 内容抽取与标题
  parsers/                      # 各 agent 解析器(codebuddy/pi/claude/opencode/codex/generic)
  opencode_db.py  capture.py    # opencode SQLite 摄取 / 本地代理捕获摄取
  export.py  daemon.py          # 渲染与导出 / 扫描编排与守护循环
  winapi.py  cli.py             # Windows/POSIX 平台集成 / 命令行
  gui/                          # 图形界面(app 主窗口 / tray 托盘 / sessions 数据层)
agentlog_proxy.py               # 本地路由代理(HTTP 转发 + Q/A 捕获)
tests/                          # 回归测试(纯标准库 unittest)
agentlog.ico  agents.example.json
agent_logs/                     # 生成的导出文件
capture/                        # 本地代理捕获的原始问答(按 agent/日期分文件)
```

## 开发与测试

```bash
python -m unittest discover tests   # 运行回归测试(Windows/Linux 通用)
```

新增 agent 只需在 `agentlog/parsers/` 添加解析器并在 `parsers/__init__.py`
注册,或直接通过 `agents.json` 调整 glob(见上文"添加 / 调整 agent")。

## 许可证

MIT — 见 [LICENSE](LICENSE)。
