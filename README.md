# Echo Kit

**简体中文** | [English](README.en.md)

Echo Kit 把项目的实验、调试和验收入口交给 AI 复用。一次安装，按需使用实验运行、服务管理、认证、浏览器和文档发现。启动、登录、用例和判定规则由项目维护，已有服务可按原有归属继续使用。

## 快速开始

打开你的项目，把下面的指令发给能读写项目文件和运行命令的 AI 编程助手。

```text
请为当前项目接入 Echo Kit。官方仓库 https://github.com/shinnjyuu/echo-kit
请读取仓库的 README.ai.md，检查安装条件，再读取实际执行版本的
echo-kit guide echo-init。优先复用项目已有的配置、脚本和服务。

按项目需要配置能力，先完成一次有实际价值的最小本地验证。
交付时说明改了什么、验证了什么、证据在哪里、还缺什么，以及
后续会话可以怎样复用。操作共享业务环境需要本轮授权。
```

手动安装需要 uv 和 Python 3.11+。接入步骤与授权边界见 [AI 接入指南](README.ai.md)。

```sh
uv tool install shinnjyuu-echo-kit
echo-kit --version
echo-kit guide echo-init
```

## 核心能力

| 任务 | 常用入口 |
| --- | --- |
| 接入现有项目 | `echo-kit workspace init`、`echo-kit workspace check` |
| 找到已有用例 | `echo-kit cases list --query TEXT`、`echo-kit cases show CASE` |
| 运行或对照实验 | `echo-kit lab run CASE`、`echo-kit lab compare CASE --variants baseline candidate` |
| 执行可重复验收 | `echo-kit verify run CASE`，按用例声明准备服务、认证和浏览器 |
| 查看历史证据 | `echo-kit runs list --case CASE`、`echo-kit runs show ID`、`echo-kit runs compare LEFT RIGHT` |

自己验收时，让 AI 准备依赖并提供业务前端地址和检查项。交给 AI 验收时，可以用一次交互完成操作和截图。需要重复、对比或固定断言时，再登记实验。项目的详细用例说明与原始证据按需读取。

## 原生浏览器与视觉验收

默认启动 Kit 管理的本机有头 Chrome，由随包固定版本的 agent-browser 驱动。会话使用独立 profile，保留登录、弹窗和草稿状态，直到导航、刷新或关闭。首次准备需要下载经过校验的运行资产。

下面是 PowerShell 示例。使用同一工作区、环境和 actor，替换项目的 `URL`、服务名和就绪选择器。后续只给 `browser up --url URL` 可在已运行的会话中导航，服务和认证准备参数在首次启动时传入。

```powershell
echo-kit browser up --url URL --service web
'[["get","url"],["snapshot","-c"]]' | echo-kit --json browser exec --batch --compact
echo-kit browser exec -- screenshot --ready-selector "main"
echo-kit browser down
```

`echo-kit browser exec --batch --compact` 通过一次 CLI/IPC 往返顺序执行多个动作，遇错停止，逐步结果可检查。原生 trace 默认关闭。启动或观察时加 `--trace`，或配置 `browser.trace = true`，结束会话时保存压缩的 Chrome/CDP `trace-*.json.gz`。

用 `echo-kit browser observe --url URL --service web` 连续取得当前画面。需要核对原型时，使用 `--reference` 选定 HTML/URL 基准，使用 `--spec` 关联 Markdown 需求，按区域核对尺寸、画面与交互。用页面特有的可见元素确认就绪，交付页面变化时展示关键截图、使用方式和实际检查结果。参阅[快速观察](src/echo_kit/skills/references/visual-observation.md)、[视觉对照](src/echo_kit/skills/references/visual-comparison.md)和[页面交付规则](docs/protocol.md#page-change-handoff)。

保留旧 Docker/Playwright 工作流时，安装 `uv tool install --upgrade "shinnjyuu-echo-kit[playwright]"`，显式选择 `--backend playwright` 或 `browser.backend = "playwright"`。旧端口、镜像或 endpoint 字段不会自动选择兼容模式。兼容模式可继续使用原有 Python helper、`trace.zip` 和只读 noVNC。参阅[浏览器协议](docs/protocol.md#visible-browser)。

## 服务、资源与磁盘

- **服务**。先运行 `echo-kit operations list --unfinished` 和 `echo-kit services status NAME`，再按需使用 `echo-kit services up api web`。满足依赖条件的服务默认并行启动。跨工作区共享受管实例需要兼容的启动配置和显式 `resource_id`。结束且已释放占用的操作自动归档到 `operations/archive/`，仍可通过 `operations show ID` 或无过滤的 `operations list` 查看。[启动](docs/protocol.md#parallel-service-startup) · [共享](docs/protocol.md#shared-service-instances) · [操作记录](docs/protocol.md#shared-operations-local-user)
- **资源**。按需运行 `echo-kit resources status` 或 `echo-kit resources status --all`。报告区分服务引用、当前占用和测不到的指标。内存观测值不等于停止后可释放的空间。[资源用量](docs/protocol.md#resource-usage)
- **磁盘**。先查 `echo-kit resources disk`，用 `echo-kit resources keep UNIT_ID` 保留必要证据，再用 `echo-kit resources clean` 预览。获授权后通过 `echo-kit resources clean --apply PLAN_ID` 执行。运行判定和简报保留，活跃任务和待清理证据受保护。项目可显式登记可重建的缓存目录。[磁盘回收](docs/protocol.md#disk-reclamation)
- **Windows 托盘**。定位现有的受管 Chrome 窗口，或者打开兼容实例的 noVNC。窗口丢失时需确认会话状态。明确请求全部工作区急停时，使用 `echo-kit --json emergency stop --all`，再核对停止结果和待清理操作。[托盘](docs/protocol.md#windows-tray-viewer-080) · [急停](docs/protocol.md#emergency-stop)

## 文档与配置

- **随包指南**。接入读 `echo-kit guide echo-init`，实验读 `echo-kit guide echo-lab`，联调验收读 `echo-kit guide echo-workbench`。默认显示 Skill、核心规则、主题目录和发行说明入口。用 `--topic TOPIC` 读取所需主题，`--full` 展开协议及参考资料。发行说明用 `echo-kit updates notes` 读取。
- **项目文档**。用 `echo-kit docs list` 查看登记入口，`echo-kit docs context PATH` 读目录规则，`echo-kit docs map --query TEXT` 找资料，`echo-kit docs read PATH` 读指定文件。共享文档用相对引用并纳入 Git，个人信息放忽略的私有文档。按需检查 `docs check` 和 `docs check --rules`。[项目文档](docs/project-documents.md)
- **配置与副本**。团队配置放 `echo-kit.toml`，本机差异放 `.echo-kit/local.toml`，凭据走项目的秘密注入与认证通道。较大的项目可用 `includes` 加载模块配置。用 `echo-kit skills export EMPTY_DIR` 导出同包资料，比较后合并项目自有副本。[配置示例](docs/protocol.md#shared-and-local-configuration) · [模块配置](docs/modular-configuration.md)
- **检查更新**。普通命令可转交给兼容的较新稳定版。PyPI 成功检查默认缓存 30 分钟，`ECHO_KIT_UPDATE_CHECK_TTL` 以秒为单位调整，`echo-kit updates check --refresh` 强制检查。`--version`、顶层和子命令 `--help` 以及 `browser exec` 使用本地入口，不查 PyPI。实际运行版本见运行或会话记录。指定本地安装包时用 `--offline`。[更新与旧入口迁移](docs/protocol.md#latest-version-execution)

## 平台范围与进一步阅读

原生浏览器支持 Windows x64 和 Linux x64，有头运行需要可用显示环境。已有验证覆盖 Windows 桌面与 Linux Xvfb，macOS 和 ARM 暂无原生支持。企业 SSO、验证码、角色与租户权限按业务环境单独核实。认证态只能通过受支持的系统凭据库跨命令复用，缺少后端时同一次 Verify 调用仍可使用登录态。托管服务可在命令结束后继续复用，宿主退出后需重新检查存活与未完成工作。

- [AI 接入指南](README.ai.md)与[独立演示](docs/demo.md)
- [公开协议](docs/protocol.md)与[原生浏览器验证](docs/validation-1.0.0.md)
- [示例验证](docs/validation.md)与[多会话协作验证](docs/operations-validation.md)
- [发布维护说明](docs/publishing.md)
