# TrioRelay

**把一次编程任务交给三个角色，逐轮实施、检查和验收。**

TrioRelay is a Windows desktop coordinator for implementation, independent review and acceptance. Try the simulated workflow without accounts or model calls. Live runs require a compatible external bridge.

![本机模拟完成后的任务时间线](docs/demo.png)

## 先跑一次本机模拟

在 Windows x64 上安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，下载并解压源码，双击 **start.cmd**。首次启动需要联网下载 Python 3.12 和依赖。安装后，演示使用内置样例，不读取你的项目、不调用模型。看到三个阶段都完成，说明本机流程已经跑通。

已有 Python 3.12 的用户也可以在源码目录打开 PowerShell 运行

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe studio.py --demo
~~~

省略 --demo 可直接打开新建任务页。界面语言为中文。

## 一轮任务怎么走

1. Codex 根据目标实施并测试，Gemini 独立检查，Claude 验收。
2. 验收通过即结束。仍有可执行的修复项时，带着反馈进入下一轮，直到达到轮数上限。需要用户决定时停止。
3. 中断后可从任务历史恢复。已保存派单回执时继续读取结果。回执未知时先核实外部任务状态，避免重复派发。

## 连接真实模型

仓库包含调度器和调用适配器。实际派单需要自备兼容的 Agent Bridge、已配置的三个工作端及相应额度。仅安装 Python 依赖即可运行模拟。请在 PowerShell 中将示例路径替换为可信程序的绝对路径。

~~~powershell
$env:TRIORELAY_BRIDGE = 'C:\Tools\agent-bridge.exe'
.\.venv\Scripts\python.exe studio.py
~~~

选择「实际派单」，指定一个允许三个工作端访问的项目，写清修改范围和验收条件，核对确认框后启动。建议先用无敏感信息的测试项目。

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
