# Complete Mark · Codex 对话状态

在对话标题前显示状态，不归档、不删除，也不把状态写入额外的数据库。重新打开、提问或查阅对话不会自动重置标记。

| 状态 | 标题示例 | 插件技能 | 自然语言示例 |
| --- | --- | --- | --- |
| 已完成 | ✅ 角色移动系统 | `$complete-mark:done` | 把当前对话标记为完成 |
| 已废弃 | 🚫 旧版同步方案 | `$complete-mark:drop` | 把当前对话标记为废弃 |
| 未完成 | 角色移动系统 | `$complete-mark:undone` | 取消当前对话的状态标记 |

## 0.2.0：本地指令（实验性）

在**已信任**插件 Hook 的本地 Codex 中，单独发送 `$done`、`$drop` 或 `$undone`。完整技能名和上表中的整句中文也能匹配。命中后由同步 `UserPromptSubmit` 脚本调用本机 `codex.exe app-server` 读写标题，再用 `continue: false` 结束本轮。无需模型生成回复，也不需要额外常驻程序。标题是唯一的状态来源，打开旧对话不会自动更改状态。

- 推荐直接输入纯文本命令，不附带其他文字、文件或图片。选择器生成的本插件 Markdown 链接可匹配；如果客户端只给 Hook 一个空文本和独立的技能引用，就不能判断指令，会走原有模型流程。
- 信任 Hook 表示**每次提交**都会把提示文本交给本机脚本做匹配，普通消息也有启动开销。脚本不保存提示语，不读取历史消息，不主动发起模型请求。非匹配输入照常交给 Codex，原有技能仍可能由模型执行。
- 识别到指令但标题为空、读写出错时脚本也会停止该轮，不要求模型补救。若 Hook 未受信任、未能启动或超时，Codex 可能继续请求模型。此设计不是“禁止所有模型调用”的保证。
- 可能显示 Hook 已停止或需要重新打开对话才能看到侧栏新标题。已验证本地 app-server，未验证不同桌面版本是否即时刷新。仅适用于本地对话。

## 安装与升级

Windows 需要 PATH 中的 Python 3（`python`）、支持插件与 Hook 的 `codex.exe`。如需原有模型技能，还需要 `read_thread` 和 `set_thread_title` 桌面工具。在本项目根目录打开 PowerShell。已添加该本地市场的用户跳过第一条，从第二条升级：

```powershell
codex plugin marketplace add "$PWD"
codex plugin add complete-mark@complete-mark-local
codex plugin list --marketplace complete-mark-local --json
```

保留这个本地市场目录。安装后在本机运行 `codex.exe`，输入 `/hooks`，查找 `complete-mark@complete-mark-local` 的 `UserPromptSubmit`。先审阅 [Hook 配置](plugins/complete-mark/hooks/hooks.json) 和 [脚本](plugins/complete-mark/hooks/mark.py)，确认接受后只信任该项。升级后可能需要重新审阅。重新打开桌面应用，在有标题的本地测试对话里发送纯文本 `$done`。要关闭此功能，在 `/hooks` 中禁用该项。

`install-short.ps1` 是旧版独立技能安装方式，**不含 Hook，仍需模型**。不要和插件重复安装。

## 行为和限制

- 仅修改当前对话。使用对话 ID，不凭标题或最近活动猜测。无法读取 ID 或标题时停止。
- 标题开头的 ✅ 和 🚫 是保留标记。切换时替换前缀，重复操作不叠加。手动删去前缀即取消状态；手动输入同样的前缀也算标记。正文中的符号不变。
- 写入前复查原题，写入后重新读取确认。这不是原子操作，执行期间请勿同时手动改名。
- 没有修改客户端或添加原生右键菜单。提到「废弃旧方案」或「功能已完成」不应触发改名。

## 卸载插件模式

```powershell
codex plugin remove complete-mark@complete-mark-local
codex plugin marketplace remove complete-mark-local
```

卸载不会重命名对话。若不想保留前缀，在卸载前对相应对话使用取消标记，或事后手动编辑标题。

## 验证

- `python tests/test_mark.py`：状态互转、正文保留、误触发、ID 不符和并发改名保护。
- `python tests/hook_probe.py`：在临时配置中仅信任测试插件的 Hook；用本地回环模拟模型服务并统计 POST。检查明确指令、选择器链接、重复标记、空标题、同名对话以及普通消息对照。无需真实模型服务，不改变用户的 Hook 信任设置。此测试会执行当前工作区的插件代码，先审阅再运行。

在 Windows 使用 Python 3 和 PATH 中的 `codex.exe` 运行 `python tests/smoke.py`。测试在临时 `CODEX_HOME` 中安装插件，检查三个技能的注册名，并通过本地 app-server 创建两个无消息的测试对话，验证同名对话独立及标题写入、回读。临时目录中的 PATH 别名警告不影响该测试。测试不调用模型，不验证自然语言路由或桌面侧栏刷新。

手动验收：新建测试对话，依次执行完成、再次完成、废弃、取消；确认只有一个前缀且最后恢复原标题。再说「请解释如何废弃旧方案」，确认标题不变。
