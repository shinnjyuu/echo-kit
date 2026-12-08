# Echo Kit AI 接入指南

为当前项目留下可复用的配置、适配器和使用入口，并完成一次有证据的最小验证。先确认工作区、环境和任务授权，检查项目 README、目录规则、构建与启动方式、测试、登录和现有 Kit 配置。优先复用项目入口和外部实例，配置任务实际需要的能力。

## 安装与选择指南

安装依赖为 uv 和 Python 3.11+。缺少 uv 时按 [uv 官方安装说明](https://docs.astral.sh/uv/getting-started/installation/)安装。必要时可用 `uv python install 3.12` 准备解释器。

```sh
uv tool install shinnjyuu-echo-kit
echo-kit --version
echo-kit guide echo-init
```

无法安装全局工具时，可从 `uvx --from shinnjyuu-echo-kit@latest echo-kit guide echo-init` 开始。接入读 `guide echo-init`，实验读 `guide echo-lab`，联调验收读 `guide echo-workbench`。在实际执行版本变化后再读指南。默认输出包含 Skill、核心规则、主题目录和更新说明入口。需要某项能力时读 `guide NAME --topic TOPIC`，完整阅读用 `--full`。使用 `skills show NAME` 单独读取 Skill，或用 `protocol show` 和 `updates notes` 分别读取协议及发行说明。

普通命令可路由到适用于当前 Python 的较新稳定版。PyPI 成功结果默认缓存 30 分钟，`ECHO_KIT_UPDATE_CHECK_TTL` 可按秒调整，`echo-kit updates check --refresh` 绕过缓存。`--version`、顶层和子命令 `--help`、`runtime info` 和 `browser exec` 使用本地入口，无需联网查询更新。运行或会话记录提供实际执行版本。需要锁定到调用包时使用 `--offline`，例如验证指定安装包。旧项目入口按[迁移说明](docs/updates.md#已有项目迁移)处理，保留项目定制。

## 配置项目与文档

1. 检查已有 `echo-kit.toml` 和 `.echo-kit/local.toml`。需要新工作区时运行 `echo-kit --workspace PATH workspace init`。全局参数置于命令前。
2. 团队启动命令、相对项目路径、依赖和默认就绪规则放共享配置。本机绝对路径、端口避让和个人端点放忽略的 `.echo-kit/local.toml`。先合并共享和本机值，再应用所选环境覆盖。调整端口时核对应用启动参数、就绪检查和消费地址。小项目可保持单一 TOML。按模块维护时用 `includes`，运行 `echo-kit workspace check` 核对来源。[配置示例](docs/protocol.md#shared-and-local-configuration) · [模块配置](docs/modular-configuration.md)
3. 用 `echo-kit docs list` 发现登记入口，再读 `echo-kit docs show shared`。只有任务需要时才显式读 `echo-kit docs show private`。已授权接入、且缺少入口时，`echo-kit docs setup` 补建缺失项并保留既有文件。[项目文档](docs/project-documents.md)
4. 工作区内按 `echo-kit docs context PATH` 读取对应目录链，用 `echo-kit docs map --path DIR` 或 `--query TEXT` 找资料，再用 `echo-kit docs read PATH` 阅读所选文件。根 `AGENTS.md` 记录项目共用约束，模块规则引用独立需求文档。续读未完成的行范围。修改规则后运行 `echo-kit docs check --rules`，改变登记入口时运行 `echo-kit docs check`。
5. 凭据经现有秘密注入和私有认证通道传递。团队文档保留可独立复现的结论和相对引用，个人资料放忽略的私有文件。分享前检查报告、日志和截图里的敏感数据。

## 服务、占用与认证

- 启动前查 `echo-kit operations list --unfinished` 与 `echo-kit services status NAME`。通过一次 `echo-kit services up api web` 启动所需服务及依赖，默认并行启动就绪条件允许的服务，可用 `--jobs 1` 排查串行依赖。共享实例需显式 `resource_id` 和兼容配置。主机或工具退出后，重新确认服务存活和就绪。参阅[启动约定](docs/protocol.md#parallel-service-startup)和[服务生命周期](docs/protocol.md#managed-service-lifetime)。
- 冲突或结果不明时先查 `echo-kit operations show ID`。需要业务清理时用 `echo-kit runs cleanup ID`，确认进程及子进程退出后可用 `echo-kit operations resolve ID --note REASON` 解除失效占用。记录检查依据，远端任务另行核实。完成且无持有资源的操作自动移入 `operations/archive/`，仍能按 ID 或无过滤历史查阅。明确请求所有工作区急停时用 `echo-kit --json emergency stop --all` 并报告结果和待处理 ID。[共享操作](docs/protocol.md#shared-operations-local-user) · [急停](docs/protocol.md#emergency-stop)
- 需要认证时先读 `echo-kit guide echo-init --topic auth`。确认环境、账号、角色和租户。用项目正常入口显式准备身份并优先复用已验证的账号，临时身份记录准确 ID 供清理。系统凭据库不可用时，同一次 Verify 调用仍可使用登录态，跨命令需重新认证。[认证协议](docs/protocol.md#authentication-subprocess)
- 按需用 `echo-kit resources status`、`echo-kit resources disk` 查看资源与磁盘。获授权回收时先用 `resources keep` 保留证据，用 `resources clean` 预览，再执行指定计划。业务任务清理仍使用原运行记录。[磁盘回收](docs/protocol.md#disk-reclamation)

## 原生浏览器与视觉观察

默认使用 Kit 管理的有头本机 Chrome 和固定版本 agent-browser。首次准备需要下载经过校验的资产。先读 `echo-kit guide echo-workbench --topic browser`，确认同一工作区、环境和 actor。下面是 PowerShell 示例，替换 `URL`、服务名与就绪选择器。

```powershell
echo-kit browser up --url URL --service web
echo-kit browser exec -- snapshot -c
'[["get","url"],["snapshot","-c"]]' | echo-kit --json browser exec --batch --compact
echo-kit browser exec -- screenshot --ready-selector "main"
echo-kit browser down
```

使用 `echo-kit browser up --url URL` 在已运行会话中导航，首次启动时传入 `--service` 和 `--auth`。需要更改准备参数时，先检查并结束原会话。`echo-kit browser exec --batch --compact` 用一次 CLI/IPC 往返顺序执行 stdin 中的 JSON 命令数组，失败即停止，检查各步骤结果后再继续。敏感输入通过私有 stdin/IPC。结果不明时先查证据。

原生 trace 默认关闭。启动时加 `--trace`，或配置 `browser.trace = true`，结束会话时保存 Chrome/CDP `trace-*.json.gz`。要连续观察，使用 `echo-kit browser observe --url URL --service web`，保留当前页面状态并使用匹配本次请求的图片。检查与该页面对应的可见标记。页面空白、目标缺失或登录重定向时先读 `page_check` 并查看本次诊断图片。[快速视觉观察](src/echo_kit/skills/references/visual-observation.md)

保留旧 Playwright/Docker 流程时，安装 `uv tool install --upgrade "shinnjyuu-echo-kit[playwright]"`，再显式设置 `browser.backend = "playwright"` 或使用 `--backend playwright`。确认执行环境安装了该 extra，核对适配器实际导入的 Playwright 版本与最小连接。旧 Python 回调、`trace.zip` 和只读 noVNC 按兼容主题使用。Windows 托盘可定位仍存活的所属原生窗口。参阅[浏览器协议](docs/protocol.md#visible-browser)和[托盘规则](docs/protocol.md#windows-tray-viewer-080)。

## 验证与交付

| 目标 | 步骤 |
| --- | --- |
| 人工验收 | 准备必要服务，给出业务地址和简短检查项，报告等待人工确认。 |
| AI 交互验收 | 核对会话、目标身份和可见页面，完成请求的动作和证据采集，再关闭本次拥有的会话。 |
| 可重复实验或验收 | 用 `echo-kit cases list --query TEXT` 和 `echo-kit cases show CASE` 复用既有用例。用 `echo-kit lab run CASE` 做独立实验，或 `echo-kit verify run CASE` 准备已声明的验收依赖。用 `echo-kit runs show ID` 查选中记录。 |

用有意义的 `required_checks` 表达行为断言，遵循正常项目协议。仅检查退出码的命令按其实际覆盖范围报告。需要原型对照时读 `guide echo-workbench --topic visual`，固定 HTML/URL 参考，用选定的 Markdown 需求和当前可见证据逐项核对。[适配器协议](docs/protocol.md#experiment-and-verification-subprocess) · [视觉对照](src/echo_kit/skills/references/visual-comparison.md)

交付时写明已配置能力、实际执行的命令、验证范围、运行 ID、证据位置、仍在运行的资源和待清理事项。区分真实、模拟和混合结果。页面或交互变化应给出关键截图，并简述位置、变化和使用方法。纯后端改动说明行为和验证结果。将可复用入口补充到目标项目已有指引，保留团队内容。[页面交付规则](docs/protocol.md#page-change-handoff)

## 平台与维护

原生后端支持 Windows x64 和 Linux x64。有头运行需要可用显示环境。已有真实验证覆盖 Windows 与 Linux Xvfb，不能外推至其他桌面、宿主或企业认证。macOS 和 ARM 暂无原生支持。真实业务登录、SSO、验证码、角色和租户由项目按目标环境核实。[独立演示](docs/demo.md) · [原生验证](docs/validation-1.0.0.md) · [共享操作验证](docs/operations-validation.md)

维护 Kit 时，用 `uv run pytest` 验证核心，分别记录真实 Docker、示例和平台证据。随包 Skill 与公开协议同步维护，通过版本升级和新包发布交付。发布前在仓库外核对 wheel 实际携带的内容。项目已导出的 Skills 是独立副本，用 `echo-kit skills export EMPTY_DIR` 导出后比较和合并，保留项目修改。[发布维护说明](docs/publishing.md)
