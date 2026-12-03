# 2.0.5（2026-11-20）

- 修复推理模型“思考占满输出额度、没有正文”：问答固定 2000 tokens 的硬编码已移除，基础额度改为可配置，推理模型自动额外获得一份思考余量（默认 4000 → 8000）；仍只返回思考时自动加倍重试一次，再失败且厂商支持时关闭思考再试，三层都失败才报错。
- AI 设置新增「回答长度 → 单次输出上限」（默认 4000，范围 256–131072），问答、分析与报告共用；报告在该值基础上再乘 1.5，避免长报告被截断。
- 报错信息改为说明实际发送的额度与可在哪里调整，不再只提示“请调大或换模型”。

# 2.0.4（2026-11-19）

- 聊天分析新增历史记录：每次分析自动保存，左侧「历史分析」可随时点开查看当时的完整结果，其中的统计、事件、待办与引用仍可跳转到原始消息。对同一条记录点「重新分析」会原地更新，不会堆积重复条目。
- 修复知识库已建立却提示“请先建立索引”：提问中没有可检索词语时（如「今日消息总结」），现在会改用所选范围内最新的聊天记录作答并说明原因；错误提示也区分为索引为空、所选会话无内容、时间范围内无内容三种情况，不再统一归咎于“没有索引”。
- 修复提问失败后留下的空对话无法打开：对话改为在检索与模型回答成功后才创建；已存在的空对话可以正常打开并可直接继续提问。
- 修复 AI 页面切换标签导致结果丢失：聊天分析、智能报告等子页面在访问后保持挂载，切换标签或跳转原文再返回都不会清空已生成的内容。

# 2.0.3（2026-11-18）

- 引用可点击并精确回到原文：聊天分析的「原始消息依据」、重要事件、待办线索、观点与分歧、知识库检索结果、报告预览，以及模型回答正文里的「片段 N」，点击后会打开对应会话、按真实消息翻到所在页、滚动并短暂高亮该条消息。引用同时带上会话名、消息 ID 与时间，旧索引里缺少定位信息的条目保持为普通文字，不会变成死链。
- 聊天内的引用消息（回复卡片）也可点击：按被引用消息的 server id 反查真实行，再跳到该消息所在页；消息已删除或不在当前归档时给出明确提示，而不是跳到第一页。
- 时间选择改为一个范围控件：分析页移除「今天 / 本周 / 近一月 / 自定义」分段按钮，助手、知识库、报告与消息预览统一使用同一个可选起止时间（精确到分钟、北京时间）的日历控件；起止倒置会被拦截。
- 未选择任何时间范围时按「全部时间」分析，不再默认只看最近一周。超长历史会按时间切片抽样，避免一次顺序扫描只读到最早的几年而误判“最近没有消息”。
- 修复时间处理：新增统一时间模块，日界线、周起点、「今天/本周」、报告生成时间与提示词中的时间全部按北京时间（UTC+8），消除原先用 UTC 换算导致的 8 小时偏移；提示词现在会明确给出当前时间、本次范围与「片段时间为北京时间」的规则，模型不再自行推算或改写日期。
- 模型提示词与系统说明补上时间约束：范围外消息不得引用、相对说法以当前北京时间为准、引用时间保持原值。
- 新增 11 项后端与 1 项端到端界面测试，覆盖北京时间边界、全部时间语义、超长历史切片、引用锚点完整性、按消息定位与引用反查；全量回归 435 项通过。

# 2.0.2（2026-11-18）

- 修复缓存迁移不彻底：AI 知识库（实测 840MB）原先固定在程序数据目录（通常在 C 盘），用「存储管理 → 迁移缓存」搬到其他盘后仍会留在 C 盘。现在 AI 目录跟随缓存磁盘，首次打开 AI 功能时自动搬移，复制后校验大小再删除原目录；迁移失败时继续读取原位置，不会让知识库看起来被清空。
- 存储管理新增 AI 目录占用统计，迁移后 C 盘还剩多少一目了然。
- 新增 3 项测试覆盖迁移成功、目标盘不可用时回退、缓存未迁移时路径稳定。

# 2.0.1（2026-11-18）

- 补齐服务商能力清单：新增商汤 SenseNova 预设，内含日日新 6.8 / 6.7、大装置兼容模式与 TokenPlan 渠道模型；小米 MiMo 预设升级到 v2.6 三款（Pro / Flash / Pro UltraSpeed），并标注语音、嵌入、文生图等非对话型号，不再被误选为问答模型。
- 新增厂商目录模块，随程序展示每家的接口地址、认证方式、必填字段、参数取值范围、默认值与已知限制；设置页可就地展开「接口规范」查看，模型选择改为可点选型号芯片并显示上下文长度、输出上限与输入模态。
- 按端点而非仅按厂商决定输出长度参数：商汤开放平台用 `max_tokens`，大装置兼容模式用 `max_completion_tokens`，此前混用会直接 400；保存与请求都按实际地址取值。
- 识别商汤思考字段 `message.reasoning`，与 MiMo 的 `reasoning_content` 并存，推理模型的回答不再被误判为空。
- 思考模式按厂商规则处理：MiMo 深度思考开启时会强制 `temperature=1.0` / `top_p=0.95`，程序不再发送无效参数；连接检测主动关闭思考，用一个短请求即可判定连通，避免思考吃光预算造成“连不上”的假象。
- 密钥与接口地址不匹配会在请求前拦截并说明原因：MiMo 的 `tp-`（Token Plan）与 `sk-`（按量付费）分属不同集群地址，保存时会自动纠正到匹配的那一个并提示；自建网关不受该规则限制。
- 非对话模型（语音识别、语音合成、文生图、文本向量、重排序）在检测与保存时给出明确原因，而不是返回 400/404。
- 已下线的模型名自动升级：`mimo-v2-flash` / `mimo-v2.5*` 迁移到 v2.6 对应型号，`sensenova-6.7-flash` 迁移到 6.8 Flash Lite，旧配置无需手工修改。
- 错误提示细化到字段级：解析上游返回的 `message` / `code` / `param`，400/422 会指出被拒绝的字段，401 会区分密钥无效、过期与权限不足。
- 修复大知识库关键词检索慢：两字中文（如「预算」「合同」「你好」）无法命中 trigram 索引，会退化为全表扫描，在 633MB / 16.4 万片段的真实库上单次要 3.2–3.4 秒。现为时间列补齐索引，检索降为约 0.13 秒；命中计数超过 2000 或超时即停止并显示「至少 N 个相关片段」，不再为精确计数再扫一遍全表。已有知识库会在后台自动补建索引，不阻塞打开页面。
- 新增 15 项测试覆盖商汤协议、端点参数切换、MiMo 采样参数省略、密钥族不匹配、非对话模型拦截、已下线型号迁移与短词检索；AI 测试 61 项、全量回归 416 项通过。

# 2.0.0（2026-11-17）

- 升级为 Moect AI：新增「AI 分析」入口，包含本地 AI 助手、知识库、聊天分析、智能报告与 AI 设置，原版会话、朋友圈、表情包、收藏和任务功能保持不变。
- 预置 DeepSeek、小米 MiMo、OpenRouter 三个云端服务商，一键带入官方地址、认证方式与输出长度参数；本地 Ollama 作为离线备选。支持多模型管理、连接检测（含延迟与失败原因）与即时切换；API 密钥由 Windows 当前用户凭据加密保存，云端默认关闭且需显式授权。
- 修复分析数据范围：未选择会话时正确覆盖全部聊天记录；按时段抽样并返回真实消息总数与时间跨度；引用改用联系人/群名称而非内部会话 ID；起止时间倒置会被拒绝。
- 重做分析页：固定范围/时间/目标工具栏，分组概览、活跃度、成员、话题、话题变化、事件、待办、观点、模型归纳与原始依据，支持折叠；新增骨架加载、空态、错误重试与“结果对应旧范围”提示。
- 改进范围选择器（全选、日期预设、起止校验）与模型设置页（厂商卡片、密钥留空保持原值、测试防重复提交、切换与删除反馈）。
- 提升话题词质量：过滤含虚词的碎片与跨词拼接，结果不再出现“的日”“布会物”一类噪声。
- 新增本地聊天知识库：批量与增量索引、会话级断点、暂停、继续与重建，FTS5 trigram 关键词检索与可选语义检索，知识库按归档身份隔离。
- 新增针对全部记录、单个或多个会话的多轮问答，回答基于真实消息并附来源片段；新增活跃度、成员参与、话题、观点、事件与待办分析，以及可预览导出的日报、周报与专题报告。
- AI 索引与模型调用在独立后台线程与请求池中运行，不阻塞原版界面与任务队列；AI 模块异常时原版功能继续可用。
- 修复大历史下索引疑似卡死：状态轮询与 AI 调用曾以相反顺序获取两把锁，索引运行时会互相等待；现已改为同向获取，关闭流程也不再嵌套加锁。
- 修复连接微信慢：密钥提取在已取得全部凭据后仍会执行约 17 秒的 4.0.x 兼容扫描，且遗留的 `migrate/unspportmsg.db` 让“凭据齐全”永远不成立，导致每次重连都重新扫描内存；现在只在该库仍需解密时才回退兼容路径，并按会话实际使用的数据库判断是否齐全。
- 解密数据库改为直读源文件（失败才回退快照）、复用 AES 密钥调度、按 4MB 块读写：2.91GB / 26 个库从 48.9 秒降到约 18.6 秒，输出与旧实现逐字节一致。
- 修复连接微信后知识库被清零：知识库目录原以快照路径做哈希，而每次连接都会生成新的 snapshot_xxx，重连后便打开了一个空库。现以稳定的 wxid 作为标识，并自动接管此前按快照或账号目录算法建立的旧库（仅限同一账号的快照，不会串号）。
- 连接进度改为阶段化展示「读取凭据 → 整理数据库 → 加载会话」，每阶段显示自身百分比与已用时，连接弹窗与任务列表同步可见，不再只有一个停在 0% 的数字。
- 解密阶段的进度改为按字节推进（每 4MB 上报一次），单个 700MB 数据库不会再让进度条长时间停在 0%；字节进度与完成库数取较大值，进度只增不减。
- 修复小米 MiMo 等推理模型“连不上”：连接检测原来只给 16 token，思考过程就把预算耗尽导致正文为空并报错；现将检测预算提高到 256，并能识别“仅返回思考内容”这一情况给出准确提示。MiMo v2.6 Pro 实测检测 1.6–2.7 秒通过。
- 索引改为后台清空旧库、整个任务复用一个归档句柄、批内 `executemany` 写入、批次间让出 GIL，并维护 O(1) 计数；30 万条消息约 6.7 秒完成，索引期间状态轮询 p95 约 0.1ms。
- 知识库状态改走只读连接（WAL），启动时不再重跑建表脚本；知识库页仅在需要时读取时间跨度，避免每 2 秒全表扫描。
- AI 页会话目录改为独立接口并行加载，跳过逐会话头像与消息表探测；页面先渲染、目录后填充。
- 索引进度改为“会话 x/y · 已处理 N 条消息”，完成后自动刷新计数。
- 新增 37 项 AI 独立测试，覆盖隐私授权、密钥保护、索引断点、检索、范围筛选、引用命名、MiMo 协议差异、并发轮询与计数一致性；全量 341 项回归与 243 个子测试通过，桌面冒烟 24 步（含索引中切页、分析真实执行与原版会话页）通过。

# 1.3.0（2026-11-15）

- 新增收藏导出（测试），支持类型、日期、关键词筛选，预览及 HTML、Markdown、JSON 与可用附件导出。
- 重做软件入门、朋友圈和表情包教程；从旧版升级后首次展示新版入门教程，恢复图片读取前可查看操作指引并选择不再提示。
- 优化数据库凭据缓存校验、图片读取提示、语音候选匹配与表情缓存读取，支持官方骰子和猜拳结果的预览与导出。
- 完善群邀请、撤回、拍一拍等系统消息识别，改善已解散或缺少联系人信息的历史群聊读取。
- 新增 1 / 3 / 5 / 10 / 20 GB / 不限制六档缓存上限，默认不限制；启动 10 秒后检查，空闲时从最旧的过期快照与缓存开始清理，保留当前快照、读取凭据及导出文件。
- 优化设置、关于、朋友圈及表情包页面的自适应布局和字体，会话预览刷新接入重新连接并整理，调整侧栏项目链接。

# 1.2.8（2026-11-10）

- 预置微信 109 种内置表情，覆盖会话预览、引用、转发及朋友圈正文；会话和朋友圈 HTML 导出保存对应图标，朋友圈评论也支持，离线查看时保留原始文字与搜索。
- 改善大量历史附件下的图片采样，目录扫描超时后保留已经找到的可用样本。
- 新增当前账号配置派生图片密钥的路径，继续使用完整 AES 校验并保留原有搜索回退。
- 修复首个图片目录为空或没有 V2 图片时的采样遗漏，为配置搜索的跨内存块回查预留时间。
- 感谢 [Irk2wd](https://github.com/Irk2wd) 提交的 [PR #9](https://github.com/mofan6/Moect/pull/9)。

# 1.2.7（2026-11-07）

- 会话与朋友圈新增可取消的后台“恢复图片读取”，使用当前账号近期缓存交叉验证，恢复后自动刷新预览。
- 会话手动重试补查同账号缓存与附件，聊天表情复用表情包已有的本地缓存和解码逻辑。
- 朋友圈图片导出补充近期样本，区分未缓存、缺少图片密钥、文件损坏及格式限制，并在资源明细中记录具体原因。
- 恢复任务与退出登录、账号切换、存储迁移及软件更新互相协调，未通过完整验证的图片与表情密钥不会保存。

# 1.2.6（2026-11-07）

- 修复补查本地保留会话时，部分消息缺少类型名称导致连接微信失败的问题。
- 修复图片预览“重试读取”未重新获取解密材料的问题；结合近期缓存样本严格校验图片密钥，改善新旧图片共存时的识别。
- 补齐多种原图、高清图和缩略图命名的查找；原图不可用时显示、导出已缓存的可用缩略图，并保留原图状态说明。

# 1.2.5（2026-11-06）

- 会话增加好友、群聊、公众号 / 服务号和其他会话分类，支持按分类选择和批量导出。
- 会话预览按需读取本机可解码的图片、表情与语音，图片支持放大查看。
- HTML 图片支持原页放大、缩放与切换，补充任意页码输入跳转，表情优先显示主图。
- 新增 Excel 导出，保留大整数消息 ID，支持长消息分段与大记录量分表。
- 新增可选 ZIP 和 AES-256 加密 ZIP，首次默认关闭，偏好与受 Windows 保护的密码可记忆。
- 增加导出体积、媒体分类占用与明确范围的源数据库体积统计。
- 增加缓存迁移、占用统计、过期快照与可再生成缓存清理，以及缓存位置失效后的恢复入口。
- 连接失败细分阶段和原因，可导出脱敏诊断信息；手动选择支持数据根目录、账号目录及 db_storage。
- 支持不限会话数量的排队导出、已删除好友的本地保留记录、打印与 PDF 保存、中文及特殊字符路径。
- HTML 图片打开时自动适应窗口，支持鼠标位置锚定缩放、拖动及图片切换。
- 新增圆形扩散亮暗切换，统一更新、公告和主题按钮的尺寸、间距及悬浮动效。
- 设置页采用独立分区卡片，优化窗口默认尺寸、最小宽度、弹窗和导出设置布局。
- 修复部分文本消息识别错误及引用正文预览重复，改善 SILK 语音转码、任务生命周期、缓存读写与异常恢复。

[完整更新说明](docs/release-1.2.5.md)

# 1.2.0（2026-11-02）

- **朋友圈导出**：支持我的朋友圈、公共朋友圈和指定账号，按昵称、微信号或 UID 选择账号，可按时间范围预览与导出 HTML、JSON。
- **朋友圈离线相册**：图片采用九宫格排布，支持本地视频；点赞、评论可展开或收起，展示可用的昵称和头像，点击点赞头像可查看姓名。导出后仍可按时间、作者和关键词筛选。
- **批量导出表情包**：按收藏、自定义表情与已安装专辑选择分类，保存图片及动画，并生成离线索引和资源明细；支持尝试缓存已有下载地址对应的表情资源。
- **语音离线播放**：导出时在本机将 SILK 语音转换为可直接播放的 WAV，随聊天归档一同保存。
- **公告与在线更新**：启动联网检查公告和新版本。公告支持 Markdown、图片、链接，阅读两秒后确认并记住已读状态；新版本通过下载图标右上角的主题色圆点提示，点击后查看详情、下载并更新重启。安装版与便携版分别使用对应的更新包。

## 使用体验

- **八种主题色**：鸢尾紫、晴空蓝、青瓷青、松叶绿、暖杏橙、蔷薇粉、朱砂红、雾山灰，搭配浅色与深色模式，选择自动记忆。新导出的聊天、转发、朋友圈和表情包 HTML 跟随导出时的主题。
- **动画新手教程**：首次启动展示入门教程，朋友圈和表情包也有独立的首次使用教程；设置和对应页面保留重播入口。
- **账号状态管理**：首次启动手动连接，之后可自动重新连接并整理上次账号。新增退出登录入口，会话和概览回到初始状态，任务与导出文件保留；演示模式可直接返回先前账号。
- **任务分类与批量管理**：支持全部、会话、朋友圈、表情包分类，多选删除记录或清空当前分类；导出文件与进行中的任务保留。
- **更顺手的时间筛选**：软件和新导出的离线 HTML 使用一致的日历、小时及分钟选择方式，确认后应用。
- **更方便的 HTML 阅读**：默认定位最新聊天记录，底部数字页码可直接跳转，每组最多十页；系统提示以居中小字展示，图片、动画表情和语音采用更简洁的消息样式。
- **更清晰的归档命名**：新导出文件夹按昵称、UID 和时间命名。
- **窗口与浏览偏好记忆**：记住窗口尺寸、位置、最大化状态及会话排序；侧栏更加紧凑，滚动条跟随主题色。

# 1.1.5 (2026-10-31)

- 修复微信数据库中 TEXT 类型字段包含非 UTF-8 二进制摘要时，联系人及头像读取失败的问题。二进制内容保留原始字节，正常文字仍按 UTF-8 解码。
- 接通导出内容设置：系统消息、快速导出、图片/表情、视频、语音、文件元数据及头像。
- 跳过操作在复制、下载、解密和转码前执行，并覆盖引用与合并转发；六种导出格式均保留消息及已有元数据。
- 在聊天归档、资源明细与任务中分别显示主动跳过状态，不将其计作资源错误。
- 短消息气泡随内容自适应，修复预览长链接溢出；HTML 顶栏支持折叠/展开并保留筛选条件。
- 便携包移除使用说明、修复说明文件，相关文档保留在项目源码中。

# Moect 1.1.0 · 首次公开发布（2026-10-31）

- HTML 归档入口直接打开聊天记录，批量导出在聊天页顶部切换会话。
- 新增中文一键安装器：按当前用户安装、创建桌面/开始菜单入口、检测 WebView2，缺失时通过 Microsoft 官方引导程序安装。
- 发布紫色主题项目首页、四张原创宣传图、使用与构建指南。
- 保留媒体、合并转发、时间筛选、任务管理、鸿蒙字体和已有数据兼容逻辑。
- 发布前完成静态检查、前端构建及两级打包；未执行真实微信导出或安装流程测试。

# Moect 1.1.0 · branding and cards (2026-10-31)

- Rename application/UI/export identities and Windows executable metadata to Moect; use the user-owned GitHub project in the sidebar/About buttons.
- Preserve existing account state/media keys and historical file paths; use the Moect default export folder for new exports.
- Add compact native-style link/article/mini-program, file and location cards with local thumbnails/source icons; add amount/status transfer cards without payment-action credentials.
- Keep static-only post-change verification at the user's request.

# 1.1.0 (2026-10-31)

- Hide duplicate image/emoji attachment filenames; preserve click-to-open media and on-disk originals.
- Parse bounded recordinfo/dataitem forwards with source names, timestamps, nested records and available attachments; create linked offline HTML pages plus complete JSON/TXT copies. Preserve forward details in all supported formats and expand them in the desktop preview.
- Add offline HTML time-range filtering/reset and bounded chunk caching/time indexes.
- Open session previews by row click/keyboard, preserving independent export actions and batch selection.
- Centralize version 1.1.0 for state/export metadata and the About view; update package versions and Windows EXE version resources.
- Static Python/JS/TS checks and builds only after implementation, per the user's request.

# 1.0.1

- Fix `argument 1: OverflowError: int too long to convert` at `OpenProcessToken`: all process/token APIs now use explicit pointer-width signatures and thread-local Windows error handling.
- Keep missing debug privilege as a normal boolean result; ordinary same-user process reads can continue without it.
- Add four native ABI regression tests using only this process and synthetic data.
- Restore DWM native rounded corners/shadow by preserving the native frame capabilities while handling `WM_NCCALCSIZE` for the custom QCE title bar.
- Preserve native edge resizing and the monitor work area when maximized. Windows uses square corners while maximized and rounded corners after restoring.

# 1.0.0

Initial desktop integration of the QCE interface and WeChatMsg 4.x backend.

## 1.0.1 same-version correction (2026-10-31)

- WebView2 per-monitor rendering, embedded HarmonyOS Sans SC, 14px sidebar.
- Supplied Violet Conversation icon and matching purple themes.
- Contact/profile avatars, portable local media, link and mini-program metadata.
- QCE task/overview rows, conversation names, file/folder actions and record deletion.

## 1.0.1 native window and media correction (2026-10-31)

Native WebView2 drag regions and resize gutter; ChatName2Id/MessageResourceInfo joins; PKCS#7 AES and independent XOR; WXGF image decoding, GIF/CDN handling, H.264/AAC normalization and structured replies. Static-only review/build at user request; re-export is required.

## 1.0.1 strict image-key and XOR correction (2026-10-31)

Validate the full AES segment, PKCS#7 and declared plaintext length before accepting cached/scanned keys. Prioritize mutable private memory and share scan time across processes. Recover and validate independent XOR tails; bound WXGF HEVC candidate decoding; validate JPEG pixels and GIF frames. Prefer HD originals, preserve decrypted WXGF with a PNG preview, expose credential-free failure diagnostics and export-stage progress. Static checks/build only; no live or synthetic decryption tests were run.

## 1.0.1 JPEG trailer and emoticon recovery correction (2026-10-31)

Handle valid JPEGs with trailing WeChat cache metadata by walking raster boundaries before full image verification. Support the observed emoticon CDN host, retry failed inherited proxy connections directly, and keep TLS validation. Add same-account emoticon.db metadata, business/emoticon caches and alternate emoji URL fields. Reuse strictly validated CDN AES decoding for local/remote encrypted resources and preserve GIF animation. Add credential-free network diagnostics. Existing failed resources were diagnosed read-only; the changed application receives static checks/build, without an end-to-end export/UI test at the user's request.
