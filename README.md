# TrioRelay

桌面端暂时冻结在 [0.4.0](https://github.com/qi7777777777777-cyber/TrioRelay/releases/tag/v0.4.0)。后续优先在实际项目中完善插件。[0.4.1-preview.3](https://github.com/qi7777777777777-cyber/TrioRelay/releases/tag/v0.4.1-preview.3) 提供两个独立的 Windows x64 ZIP。按需解压 Agents 或 Accounts，双击 Start.cmd。无需安装桌面端。

### 在 Codex 中接入协作摘要

1. 将 Agents 包解压到固定、无空格的目录，例如 `D:/Tools/TrioRelay-Agents`。确认目录下有 `runtime/python.exe`。
2. 复制本仓库的 [codex-template](codex-template) 到本地独立目录，保留隐藏文件。将副本中 `plugins/triorelay-agents/.mcp.json` 和 `plugins/triorelay-agents/hooks/hooks.json` 的 `__AGENTS_ROOT__` 替换成上一步目录，使用正斜杠。
3. 在终端运行 `codex plugin marketplace add <副本目录>` 和 `codex plugin add triorelay-agents@triorelay-local`。如已配置同名市场，先核对原路径，避免覆盖。
4. 在 Codex 的 `/hooks` 中核对 SessionStart、UserPromptSubmit 的命令和路径，再决定是否信任。钩子可在沙箱外执行。只有已绑定原聊天的任务才能按线程恢复，安装 ZIP 本身不会自动注册钩子。

[产品需求](docs/product.md) · [当前进度与验收](docs/progress.md) · [接手约定](AGENTS.md) · [技术沿革](docs/roadmap.md)

从源码启动用 `start.cmd`。开发时运行 `check.cmd` 检查本地回归。线上派单和安装包需要分别验证。

**把一次编程任务交给三个角色，逐轮实施、检查和验收。**

TrioRelay is a Windows desktop coordinator for implementation, independent review and acceptance. Live runs require a compatible external bridge.

![任务收件箱与验收结果](docs/desktop-evidence.png)

以上为测试项目的桌面实拍。模型回复由测试程序模拟，本机运行了真实的 Python 测试。

## 可选的外部协作台账

需要台账时，在「文件」→「运行设置」勾选「启用本机测试验收」和「登记到外部协作台账」，选择已有的标准级任务书。项目工作台、附带 GitHub 授权的任务不使用这个入口。

只选择你信任的本机协作目录。目录应与项目、程序和任务数据分开，包含 `briefs/*.md`、`scripts/precheck.py`、`scripts/accept.py`。任务书前十行应有一行形如 `- 项目：`，后接用反引号包裹的项目绝对路径。确认框显示两个脚本的位置与 SHA256。脚本以当前用户权限执行，请先核实来源。协作脚本、任务书及台账不随软件分发。

每次派单前运行额度预检。拿到首个实施单号后登记「执行中」，在同一单号下先登记「返工」再派修。独立检查、主管和本机测试通过后才登记「验收通过」。未通过的正常终态记作「待交叉验收」。默认工作端名称标明家族，不代表已核实具体模型版本。

在「任务详情 → 运行记录」查看登记回执。若提示「需核查」，先按原单号和登记标识核对协作目录的 `验收记录.md`。恢复时只认匹配的原记录，写入情况不明时不会盲目重写。不要改动正在使用的任务书或脚本。

若登记脚本明确以非零状态退出，恢复时会询问是否重试。先确认验收记录和失败经验均未写入，且拒绝原因已消除。选“否”只核对已有记录。超时和意外中断不会解锁重写。

## 对话式工作区（源码预览）

从聊天确认派单后自动组队。Claude 和 Gemini 独立提名，Codex 比较两份提名，当选主管分配实施、检查和终审工作。组队阶段最多额外调用 4 次，在运行记录中可查看理由和分工。三位成员各负责一个角色，独立检查未通过时主管无法单独放行。未启用本机测试的任务仍需人工验收。暂不支持同时附加 GitHub 授权。项目工作台和未勾选的任务沿用固定分工。

1. 双击 `start.cmd`，打开「新聊天」→「订阅账号」。确认本机可信的 codex.exe 路径，连接主账号。可使用第二账号或点「＋ 添加账号」新建独立的 ChatGPT 配置，每个新增配置有自己的登录目录。点「官方登录」后只在官方页面登录。重新连接相同账号即可查看本应用创建的聊天。
   选择 Claude 或 Gemini 会检查本机已有的 Bridge 账号。连接失败时先到「工具检测」确认 Bridge 的路径。若 Bridge 未返回 Gemini 额度，Windows 版会尝试通过签名有效的 Google Antigravity CLI 查询 Gemini 模型组的额度。查询失败时额度未知，请勿按零余额处理。
2. 在底部选模型。点击「＋」、粘贴截图或拖入 PNG/JPEG 文件，每条最多 4 张。点击缩略图移除。图片会在内存中重新编码，长边最多 2048 像素。Enter 发送，Shift+Enter 换行，生成时点停止按钮请求中断。切换模型仍沿用当前会话。
3. 聊天文本、会话编号、账号标识摘要及图片数量留在本机 SQLite 中，未加密。文字和图片会发送至所选服务，Codex 也可能在其会话记录中保留图片。第二账号使用独立的 account-2 配置目录，登录凭据由 Codex 管理，请勿分享或提交应用数据。配置隔离不等于操作系统用户隔离。额度是查询时的快照，不能用来确认账单。
4. 在原聊天讨论方案，确定后说「按方案执行」。GPT 根据对话拟定任务，核对目录和共享内容后确认派单。点击「继续讨论」可取消。进度显示在原消息下，后续提问会带上最近一次派单的状态。聊天模型和推理档位不会替换团队工作端。Claude、Gemini 可通过已配置的 Bridge 查询工作端状态，不提供直接订阅聊天。对话模式不自动转交项目文件给其他模型。

## 项目工作台（源码预览）

1. 从源码启动后，点左侧「项目工作台」→「本地项目」。取名后添加“实现搜索”和“检查中文搜索”，添加第二项时勾选第一项作为前置任务。
2. 点「开始 / 恢复」。前置任务通过后自动启动下一项。切到另一个项目也可以启动队列。同一项目按顺序写入，重叠的目录不能重复建项目。
3. 「本地项目」需要可信 Git 仓库、已有的 test*.py 和已配置的 Bridge。确认后按队列调用三个角色，每项最多三轮，在临时副本运行 unittest。项目测试具有当前用户权限。角色临时目录及共享区只用于草稿，不能代替操作系统隔离。交付文件保存在原项目，验收记录留在本机。
4. 「暂停后续派单」不保证外部任务停止。重开后从工作台恢复原任务。文件变化时先核查差异，只有确认是原任务写入才接受在途基线。无法确认原任务是否停下时，保留现场，不要核销。确认已停止后可「人工核销」，原任务不会算通过。
5. 修改目标或重试会将关联的下游任务一起排回队列。正在执行的任务须先结束或暂停并安全核销。旧版记录仍可在收件箱查阅。交付区显示各任务验收当时的版本与结果，不代表后续修改过的代码仍然通过。

## 怎样看懂一个任务

- **待处理**优先列出测试失败、需要确认、暂停或意外中断的任务。归档只改变分类，不会把失败改成通过。可以搜索任务目标、编号或状态。
- **运行记录**按时间列出派单、排队、报告和程序通知。阶段条的前三项为模型，第 4 项是本机测试。倒计时表示本步最多还能等多久，不是预计完成时间。
- **验收证据**按轮次查看当时运行的测试、失败用例和退出码。点击「版本与指纹」核对当时的代码版本。演示及没有证据的旧任务不会补造测试结果。
- **代码差异**需在新建实际任务时勾选「记录代码变化」。可选择轮次、文件和本轮或累计范围。绿色加号是新增，红色减号是删除。具体范围和隐私限制见 [路线说明](docs/roadmap.md)。

[运行中的任务](docs/desktop-live.png) · [查看代码差异](docs/desktop-changes.png)

## Windows 安装包 · 0.3 预览版

1. 拿到可信来源的 `TrioRelay-0.3.1-win-x64.msi` 后双击安装。预览包未签名，请先核对发布者提供的 SHA256。遇到安全警告且无法确认来源时请停止安装。
2. 从桌面或开始菜单打开 **TrioRelay**，从「订阅账号」连接官方客户端。成功后重启自动检查上次账号，客户端变更需要重新确认。
3. 想让模型实际工作时，打开左侧 **工具检测**。核对发现的 Agent Bridge 路径，或点击 **浏览** 选择可信的 agent-bridge.exe，再点 **确认并检查**。工具状态由 Bridge 提供，找到文件不保证账号已登录。检查成功后会在本机记住路径和文件指纹，程序更新后需要重新确认。

安装包面向 Windows x64，仅为当前用户安装。升级、卸载前请先暂停任务并关闭应用。卸载入口在 Windows 设置的「已安装的应用」。程序位于 %LOCALAPPDATA%\Programs\TrioRelay，记录和配置在 %LOCALAPPDATA%\TrioRelay，会在卸载后保留。安装包不包含模型服务、Agent Bridge、Git 或用户项目依赖。

## 从源码体验

在 Windows x64 上安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，下载并解压源码，双击 **start.cmd**。首次启动需要联网下载 Python 3.12 和依赖。在新聊天讨论任务，首次派单时选择项目。

已有 Python 3.12 的用户也可以在源码目录打开 PowerShell 运行

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe studio.py --demo
~~~

省略 --demo 可直接打开新建任务页。界面语言为中文。

## 一轮任务怎么走

1. Codex 根据目标实施并测试，Gemini 独立检查，Claude 验收。
2. 实际派单默认需要人工验收。可为可信 Git 项目勾选本机验收，详见 [2.0 设计与边界](docs/roadmap.md)。Windows x64 下测试在临时副本运行，暂停和超时会停止受管子进程。副本无法阻止访问绝对路径或网络，仅限可信项目。只有模型报告完成且本机测试通过，才会自动通过。仍有可执行的修复项时，带着反馈进入下一轮，直到达到轮数上限。需要用户决定时停止。
3. 中断后可从任务历史恢复。每次派单的 30 分钟等待上限跨重启保留。超时后手动核对一次，已完成则继续。已保存的报告和有效测试证据会复用。回执未知时先核实外部任务状态，避免重复派发。

## 连接真实模型

仓库包含调度器和调用适配器。实际派单需要自备兼容的 Agent Bridge、已配置的三个工作端及相应额度。推荐直接使用界面的「工具检测」。缺少模型工具时，先安装对应客户端并登录，确认 Bridge 已配置对应工作端，再点击「重新查找」。可选的环境变量方式如下，界面保存的设置优先。

~~~powershell
$env:TRIORELAY_BRIDGE = 'C:\Tools\agent-bridge.exe'
.\.venv\Scripts\python.exe studio.py
~~~

在聊天中约定修改范围和验收条件，让 GPT 派单，选择允许三个工作端访问的项目并核对确认框。建议先用无敏感信息的测试项目。

桥接程序需支持以下命令，在标准输出返回 UTF-8 JSON，成功时包含 "ok": true。具体参数和异常处理见 [adapter.py](adapter.py) 与 [workflow.py](workflow.py)。

| 命令 | 返回要求 |
| --- | --- |
| call list_agents | coordinator.dispatch_enabled 为 true，agents 数组中 codex、antigravity（Gemini）、claude 可用且额度未耗尽 |
| call dispatch_task --agent … --message … --cwd … --request_id … | task_id |
| call check_task --task_id … | status 为 queued、running 或 completed，其他状态视为失败 |
| call get_result --task_id … --cursor 0 | result_text，分页时还需 has_more 和递增的 next_cursor |

## 数据与权限

- 实派会发送任务及上下文，可能修改文件、消耗额度。暂停只阻止后续派单，已发送的任务可能继续运行。
- 任务和报告以明文保存在 %LOCALAPPDATA%\TrioRelay。不要输入密钥或敏感数据。空间管理只处理本应用登记的可清理项，自动清理默认关闭。
- 可选的 GitHub 推送和回复需另装并登录 gh，按 owner/repo#123 分别填写。权限提示和只读角色约定依赖工作端遵守。请在工作端另行限制文件、网络和账号权限，应用不提供操作系统沙箱。

## 构建 Windows 安装包

使用 uv 管理的独立 CPython 3.12 x64，运行以下 PowerShell 命令。构建脚本使用该版本自带的 msilib，首次构建需下载锁定的依赖。输出位于 dist，重复构建前先移走原有同名产物。

~~~powershell
uv python install 3.12
$python = uv python find --managed-python 3.12
& $python -B build_msi.py
~~~

安装目录包含应用源码、GPL 许可、锁定依赖清单和逐文件 SHA256。第三方软件依各自许可证分发。预览包仅用于本地验证，对外发布前需完成第三方许可、对应源码及签名检查。

## 开发与验证

使用上面的 Python 环境，在仓库根目录运行

~~~powershell
.\.venv\Scripts\python.exe -B -m unittest discover -v
.\.venv\Scripts\python.exe -B crash_probe.py
.\.venv\Scripts\python.exe -B gui_probe.py
~~~

测试使用模拟工作端。恢复测试会在保存回执后退出测试子进程，再启动恢复流程。欢迎提交可复现的问题和带回归测试的改动，请先删去日志中的个人信息。

## License

Copyright (C) 2026 qi7777777777777-cyber. Licensed under [GNU GPL version 3 only](LICENSE) (GPL-3.0-only), without warranty.
