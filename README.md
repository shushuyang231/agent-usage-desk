# Agent Usage Desk

[源码公开 · MITNC-1.0（MIT + NO CLAUDE）](LICENSE)　·　[第三方许可](THIRD_PARTY.txt)　·　[插画授权](#插画版权与非商业授权)

**在一扇 Windows 窗口里查看 Codex、Google Antigravity、Claude Code、DeepSeek Harness 和 OpenCode 的本机用量。**

Agent Usage Desk 从兼容的本地会话记录统计 token，按模型、项目和会话查看趋势，并按标准 API 单价估算同等用量的美元成本。适合回答「今天用了多少」「哪个项目占得最多」和「如果按 API 单价计，大概值多少钱」。

![花月主题的用量总览（演示数据）](docs/dashboard.png)

## 下载并打开

1. 下载 [v0.7.4-beta.1 预发行版](https://github.com/shushuyang231/agent-usage-desk/releases/tag/v0.7.4-beta.1) 或 [最新正式版](https://github.com/shushuyang231/agent-usage-desk/releases/latest) 的 Windows x64 便携程序。
2. 双击启动。程序会在独立窗口打开，并自动扫描本机已有的用量记录。首次扫描的耗时取决于记录数量。
3. 选择一个来源或 **全部**，再用日期、模型和项目缩小范围。点击 **管理来源** 可以设置 Claude Code、DeepSeek Harness 和 OpenCode 的显示方式。

需要 Windows 10 / 11 x64、.NET Framework 4.8 或更新的 4.x 版本，以及 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。这个版本采用便携单文件分发，当前没有数字签名。日常打开和刷新无需登录或提供 API Key。升级时先关闭旧版窗口，再打开新版。索引重建期间仍可查看上次已保存的报表。

## v0.7.4-beta.1 预发行版

可与 v0.7.3 同时打开。预发行版有独立的索引和设置，首次启动会重新扫描本机记录。对比两版时请统一日期、来源、倍率与自定义单价。

- **Antigravity CLI**　选择顶部的 Antigravity，按客户端筛选 CLI、桌面 / IDE 或 ACP。读取 `~/.gemini/antigravity-cli/conversations/*.db` 的兼容用量字段。多个目录有同名会话时，按主库和 WAL 更新时间选一个副本。客户端按所选数据库的目录判断，无法拆分同一份共享会话内的跨端操作。旧版加密 .pb 不在支持范围。
- **OpenCode**　默认使用 `%USERPROFILE%\.local\share\opencode\opencode.db`，支持 `XDG_DATA_HOME`、`OPENCODE_DB` 和 `--opencode-db` 指定文件。对照 [OpenCode 存储说明](https://opencode.ai/docs/troubleshooting/) 检查实际位置。读取新旧助手消息，优先 `session_message`，按消息 ID 去重。按记录中的非缓存输入、读写缓存和输出估算，单独给出的推理量计入输出，已包含推理的可核对总量不再重复添加。不叠加会话汇总或记录的 cost。
- **Codex 存档**　当数据目录仍可正常扫描时，默认保留原日志已移除的会话统计。管理来源中的「Codex 历史记录」可关闭后续保留、清除存档，或从同机正式版 v0.7.3 索引只读补入未命中的会话。相同会话恢复时以原日志为准。该导入入口仅在使用默认状态目录、未指定 `--codex-root` 且检测到正式版索引时提供。关闭保留不会自动清除旧存档。
- **Codex 累计差额**　核对连续累计计数、请求记录和最后一次用量。分叉、压缩边界和不一致的计数不强行推算。缺少逐次明细的可核对差额只在发现日显示为「Codex 累计差额」，计入 Token，不估价、不新增调用次数。跨日差额的实际日期无法还原。
- **计价**　Antigravity 仅提供模型 ID 1437 时可回退到 Gemini 4 Carbon。参考 [Carbon 记录样例](https://discuss.ai.google.dev/t/urgent-carbon-cache-reuse-collapses-to-7-3-in-app-2-33-0-windows-telemetry/202081)。[OpenAI 说明](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan)中，ChatGPT 登录的自动安全审查免费。若确认本机所有 `codex-auto-review` 记录均符合条件，可手动将四项费率设为 0。

## v0.7.3 更新

- **蝶听**用青绿与浅金搭配，耳机网纹、蝶翼和花叶贯穿总览与侧栏。
- **暮葵**用夜棕、铜金和暖白搭配落日山线与向日葵线稿，图表使用陶红、松绿、琥珀和灰紫。
- 为原有插画主题补绘侧栏线稿和章节图标，统一 Windows 标题栏、数据卡片、图例与筛选控件。插画按窗口尺寸与显示缩放比例渲染。
- 主题选择面板展示八套界面的实际预览。窄窗口下，模型与项目筛选并排显示。

## v0.7.1 更新

- **补齐 Claude Fable 5.2 与 5.1 的单价。** 按 [Anthropic 标准费率](https://platform.claude.com/docs/en/about-claude/pricing) 估算，缓存写入采用 5 分钟费率。使用 v0.7.0 也可以在 **管理单价 → 立即检查更新** 获取第 2 版价格表，补算历史记录。
- **多来源布局更紧凑。** 每个来源的文件读取情况和扫描时间直接显示在占比条下方。趋势图按可用高度重绘，窄窗口里两张卡片上下排列。

## v0.7.0 更新

- **补算 GPT-6.3 Astra。** 按[官方标准文本费率](https://developers.openai.com/api/docs/models/gpt-6.3-astra)估算。单次输入超过 272,000 Token 时，整次请求按长上下文档计价。首次升级会从仍可读取的日志重建索引。
- **价格表可独立更新。** 应用运行时默认每 24 小时检查一次本仓库的 [prices.json](prices.json)。在筛选栏点击 **管理单价**，可立即检查更新、查看上次检查结果或关闭每日检查。新模型需要先由维护者加入价格表。
- **支持自定义单价。** 在 **管理单价** 中选择模型，按每百万 Token 的美元价填写后点击 **保存并重算**。可为缺价模型补价，也可以填写中转站的实际报价。填 0 表示免费，留空沿用价格表。自定义项覆盖该模型所有历史日期、来源和上下文档位。选择 **恢复默认** 可清除该模型的自定义项。
- **费用跟随价格表重算。** 价格变化后直接用索引重算，无需再次扫描日志。费用明细标出自定义项，趋势图、明细表和导出金额采用相同口径。

## v0.6.0 更新

- **记账折页图标。** Windows 便携版、应用窗口和经典主题使用新的品牌图标。
- **日期菜单适配小窗口。** 日期选项在筛选栏内展开，给下方内容留出空间。
- **新增两个可选来源。** 可读取 Claude Code 和 DeepSeek Harness 的本机用量日志。

## 数据来源与日期

在筛选栏点「管理来源」可把 Claude Code 或 DeepSeek Harness 设为自动、显示或隐藏。自动模式在扫描到会话文件后启用入口，隐藏的来源也从「全部」和导出中排除。日期选项在筛选栏下方展开，小窗口里仍可滚动查看。

| 来源 | 本机记录 |
| --- | --- |
| Claude Code | `CLAUDE_CONFIG_DIR` 或 `%USERPROFILE%\.claude` 下的 `projects/**/*.jsonl` |
| DeepSeek Harness | `DSH_HOME` 或 `%USERPROFILE%\.dsh` 下 `sessions/` 中的 JSONL 与 Zstandard 会话日志，优先读取同一会话的最新代次 |

这两路读取已有用量字段。DeepSeek Harness 当前覆盖 JSONL 存储，SQLite 存储与账户账单暂不在读取范围内。没有匹配费率的模型仍会计入 Token 总量。[Claude Code 会话记录](https://code.claude.com/docs/en/how-claude-code-works) · [DeepSeek Harness 会话存储](https://github.com/deepseek-ai/deepseek-harness/tree/da0d984/packages/session/session-persistence-jsonl)

## v0.5.0 更新

- **点击金额查看费用明细。** 总览、模型、项目和会话的金额都可展开。明细列出记录中识别出的模型、对应计价模型、适用上下文档位，以及非缓存输入、缓存读取、缓存写入和输出的 Token、每百万单价与小计。
- **缺价可以逐项检查。** 详情区分整款模型缺价和某类 Token 缺价，有日期区间的费率标明适用日期，并可打开供应商的定价页。
- **重建索引时保留旧报表。** 新索引完整写入后才切换。重建遇到文件读取失败时，可检查来源并点击刷新重试。
- **新增「今天」「昨天」「本周」筛选。** 本周从周一开始。来源面板显示各自的上次扫描时间，并区分目录缺失、读取失败和当前筛选内没有用量。
- **公开 Windows 构建与测试。** GitHub Actions 用合成记录测试索引升级、去重和计价，并启动经典版 EXE 检查窗口交互及退出。工作流产物和正式发行附件各提供 SHA-256 校验值。[构建和测试记录](https://github.com/shushuyang231/agent-usage-desk/actions/workflows/windows.yml)

## v0.4.1 更新

相比上一个公开版本 v0.2.0，这次新增了五套插画主题，也改进了模型分组与估价。

- **六套界面可切换。** 经典主题配合星弦、花月、花窗、晴巷和风绫五套插画设计。每套都有相应的构图、控件配色和图表样式。
- **主题选择显示实际界面缩略图。** 切换时保留当前视图和筛选，重启后恢复上次选择。Windows 11 的窗口标题栏也会适配插画主题。
- **同一模型的思考档位合并。** 例如 Gemini 3.8 Flash 的 High 和 Medium 合为一组，模型明细、筛选和导出使用同一分组口径。
- **补算可确认的 Antigravity 编排用量。** 当日志明确给出底层模型时，按 Gemini 4 Argon 或 Gemini 4 Hydrogen 的标准 API 费率估算规划与执行用量。
- **缺价提示列出模型名。** 缺价用量仍计入 token 总数，估算金额汇总已有费率的部分。

## 界面能看什么

| 视图 | 可以查看的内容 |
| --- | --- |
| 总览 | 总 token、API 估算、缓存读取占比、活跃会话、逐日趋势和来源占比 |
| 模型 | 各模型的 token 构成、费用估算和最近使用日期。同一模型的思考档位合并展示 |
| 项目 | 按工作目录汇总，点项目名可查看该项目的趋势 |
| 会话 | 按标题或会话标识查看单次会话在所选日期范围内的累计用量 |

趋势图可在 **Token** 和 **估算 USD** 之间切换，长日期范围按周汇总。悬停或聚焦图表后按左右方向键，可查看对应日期的数值。表格支持搜索、排序和分页，**导出 CSV** 会导出当前筛选与搜索范围的全部明细。

## 界面主题

v0.7.3 Windows 便携版内置经典主题和七套插画主题。点击侧栏的 **界面主题** 可以预览和切换。

![主题选择面板，缩略图使用演示数据](docs/theme-gallery.png)

## 工作原理

1. **读取本机记录。** Codex 适配器读取 `CODEX_HOME` 或 `%USERPROFILE%\.codex` 下的活动及归档会话日志，支持普通和 Zstandard 压缩的 JSONL。Antigravity 适配器以只读方式从 `GEMINI_CLI_HOME` 或 `%USERPROFILE%\.gemini` 下的兼容会话数据库提取计量元数据，包含桌面版。项目来自记录中的工作目录或工作区。
2. **处理增量并建立索引。** 应用区分累计计数和当次计数，并合并重复的计量记录。SQLite 索引缓存按日期、来源、模型、项目和会话聚合的结果，刷新时优先处理新增和变化的文件。
3. **在本机显示。** 独立窗口使用 WebView2 加载看板，本地服务绑定在 `127.0.0.1` 的随机端口，使用每次启动新生成的随机路径。图表、样式和价格表随程序打包。本地用量不会上传。价格更新只下载公开的 JSON 数据。

数据范围取决于本机日志和存档。日志与索引均已清理、跨设备或只存在于服务端的用量无法恢复。日期按 Windows 本地时区显示。请求时间缺失时，应用用会话或文件时间近似归档，并在看板上标明。

## 费用怎样估算

每条计量记录分别按非缓存输入、缓存读取、缓存写入和输出的适用标准费率折算。输出包含日志记录的推理 token。同一模型的思考档位在展示时合并，费用仍按原始计量记录计算后加总。支持分档的模型按单次输入量选择适用档位。估算优先采用本机自定义单价，其余项目使用有效的新版价格缓存或内置价格表。

在 **管理单价 → 中转倍率** 中为来源设定倍率，或为某来源的指定模型单独设置。模型设置优先，两者不叠乘。倍率在自定义单价之后生效，适用于该范围的全部历史。留空并保存可移除倍率。相同来源同一模型下的不同渠道无法自动区分。

点击金额可逐项核对。小计以 Token 数乘每百万 Token 单价后除以 1,000,000。日期分段使用日志的 Windows 本地日期。未注明生效区间的价格适用于全部历史记录。面板里的价格表日期代表整张表最后一次更新的日期。

- **金额带 `*`** 表示只有部分 token 有对应价格。价格覆盖率按 token 数计算。
- **金额显示 `—`** 表示所选范围没有可计价用量。缺价 token 会保留在总量中，界面会列出对应模型名。
- **API 估算** 表示用量按标准文本费率的等价金额。订阅实付、加速档、按小时计费的缓存存储以及单独计费的工具调用都在该估算范围之外。

Antigravity 的 Orchestrator 路由在逐次生成记录的技术标识与显示名称都能确认模型时，按对应规划或执行模型的公开费率折算。参见 [Google Antigravity 的模型文档](https://antigravity.google/docs/models#orchestrator)。

参考 [OpenAI API 定价](https://developers.openai.com/api/docs/pricing)、[Gemini API 定价](https://ai.google.dev/gemini-api/docs/pricing) 和 [Claude API 定价](https://platform.claude.com/docs/en/about-claude/pricing)。

## 价格更新与离线使用

应用通过 HTTPS 从本仓库的 `main` 分支读取 `prices.json`，先尝试 `raw.githubusercontent.com`，失败时尝试 `api.github.com`。请求不携带本机模型名、用量、路径或自定义单价。无法联网、格式无效或版本回退时继续使用本地价格。检查失败后可以手动重试。要从首次启动起禁用价格联网检查，可以使用 `--offline` 参数。

维护价格表时，保留原有模型，递增 `revision` 并更新 `updated`。模型键使用归一化名称，`rates` 依次对应非缓存输入、缓存读取、短时缓存写入和输出，`null` 表示缺价。可用 `threshold` 和 `long` 设置长上下文档，或用 `change` 和 `after` 设置切换日期与新费率。提交前运行测试，推送到 main 后兼容版本即可同步。

## 本地数据

原应用的计量记录由本工具以只读方式访问。索引、价格缓存（`price-cache.json`）、自动检查设置及自定义价格（`price-settings.json`）和 WebView2 配置保存在 `%LOCALAPPDATA%\AgentUsageDeskBeta`。本地索引可能包含工作目录、模型、会话标识、OpenCode 会话标题和用量。Codex 存档不保存对话正文。看板还会从已存在的标题索引读取会话标题。分享导出的 CSV 前，可检查其中的项目名及会话名。

## 从源码构建

在 Windows x64 上安装 Python 3.10 和 .NET Framework 4.8，打开 PowerShell，在仓库根目录运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:Path = "$(Resolve-Path '.venv\Scripts');$env:Path"
.\build-windows.ps1 -Name 'Agent-Usage-Desk-windows-x64'
```

脚本下载固定版本的官方 WebView2 SDK，使用 Windows 自带的 .NET Framework 编译器编译 WinForms 窗口，再用 PyInstaller 生成 `dist\` 下的便携 EXE。构建需要联网下载依赖。已有 SDK 包时可通过 `-WebViewPackage` 指定本地文件。

使用仓库源码直接构建时可运行经典主题。插画主题读取 Git 忽略目录 `ui/local-art/` 下的授权素材，文件名为 `starlight.png`、`flowers.png`、`garden.jpg`、`daylight.jpg`、`ribbon.jpg`、`sonata.jpg` 和 `dusk.jpg`。界面缩略图位于该目录的 `previews/` 子目录。

运行 `python -m unittest discover -s tests -v` 可检查读取、计价和索引升级。Windows 上可用 Node.js 24 运行 `node tests/smoke-windows.mjs <EXE 路径>` 验证便携包。可在 PowerShell 中用 `Get-FileHash -Algorithm SHA256 <EXE 路径>` 对照同一次发行或构建的 `SHA256SUMS.txt`。

| 文件 | 职责 |
| --- | --- |
| `readers.py` | 读取 Codex、Antigravity、Claude Code 和 DeepSeek Harness 的计量记录 |
| `opencode_reader.py` | 读取 OpenCode 本地 SQLite 消息计量记录 |
| `engine.py` | 增量索引、按本地日期聚合和快照 |
| `prices.json`、`pricing.py` | 标准文本 API 价格、模型归一和缺价计数 |
| `price_updates.py` | 价格检查、缓存和本地覆盖 |
| `app.py`、`DeskWindow.cs` | 本地服务、独立窗口和启动退出 |
| `ui/` | HTML、CSS、原生 JavaScript 和 Canvas 图表 |

Antigravity 适配器参考了 [ccusage](https://github.com/ryoppippi/ccusage) v20.0.51 的 MIT 代码。第三方声明见 [THIRD_PARTY.txt](THIRD_PARTY.txt)。

## 软件与源码许可

© 2026 Sun Shengyao (shushuyang231)。Agent Usage Desk 公开源码，原创程序、源代码及配套文档采用 [MIT + NO CLAUDE License（MITNC-1.0）](LICENSE)。

- 除第 2 条定义的排除对象外，遵守许可条款的个人与组织可以使用、修改、分发和商用本项目的原创内容。复制或再分发时请附带完整许可，衍生作品和再许可须保留第 2 条限制。
- 第 2 条排除 Anthropic, PBC、相关关联方、代表其行事的人员以及条款规定的系统等。独立用户为自身目的选用工具的条件见第 2(c) 条。看板仍支持本地 Claude Code 用量统计。
- 第三方组件遵循[各自的许可](THIRD_PARTY.txt)。水月雨的立绘、原图及预览图中所含插画独立授权。需要商用时，请使用不含这些素材的经典版构建，或另行取得权利人授权。

完整条款以 [LICENSE](LICENSE) 为准。由于许可限定了使用主体，本项目采用“源码公开”（source-available）的表述。参见[上游协议](https://github.com/the-shop/mitnc/blob/c60939f0d38bcd3368c16680de33d2cf96adb87a/LICENSE)和 [OSI 开源定义第 5 条](https://opensource.org/osd#5)。

## 插画版权与非商业授权

星弦、花月、花窗、晴巷、风绫、蝶听和暮葵七套主题所用的立绘与图像，**© 成都水月雨科技有限公司（MOONDROP／水月雨）版权所有**。

本项目已获授权将上述立绘与图像用于非商业用途。版权与授权说明也显示在应用主题选择面板底部。
