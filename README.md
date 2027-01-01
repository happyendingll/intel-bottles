# intel-bottles

[中文说明](#中文说明) · [English documentation](#english-documentation)

## 中文说明

为 **Intel（x86_64）macOS 15 Sequoia** 构建 Homebrew bottle。客户端仍使用
`homebrew-core` fork 的 `main` 分支，安装方式见[下方说明](#intel-mac-使用方式)。

### 每天检查，按需编译

```mermaid
flowchart TD
  U[官方 homebrew-core] --> S[每天同步]
  M[manifest] --> S
  S --> C[候选分支 intel-candidate]
  C --> P[检查平台、版本、依赖、冷却和预算]
  P --> B[分批编译]
  B -->|成功| V[校验并上传 Release，更新候选分支和清单]
  B -->|失败| F[分类记录，下轮重新评估]
  V --> M
  V --> D[核对各批发布结果和候选提交]
  D -->|通过| A[客户端分支 main]
  P --> R[构建报告]
  D --> R
  F --> R
```

[同步](.github/workflows/sync-fork.yml)在北京时间每天 22 时 23 分计划启动。
GitHub 可能延迟调度。同步成功后进入[构建计划](.github/workflows/build-bottles.yml)。
如果同步后的计划因剩余预算不足而一个任务都没选中，调度器会在 `refresh-state.json` 中记录当日预算和候选提交。
每天北京时间 **08:30**，Ubuntu 任务检查该记录。只有已跨过 UTC 预算日、候选提交未变且没有更新的预算预留时，
才启用 Intel 机器按最新依赖重新规划。预留预算时再次核对并清除补跑记录。
已有部分任务入选、仅因冷却或版本检查而空跑、补跑本身未选中任务，都不会触发这项补偿。
所有会写入仓库或发布资产的工作流共用 `intel-bottles-writer` 并发组。
可选预热与旧资产清理均需手动启动。每日重型包检查继续单独在 Ubuntu 上运行。

| 分级 | 例子 | 默认节奏 |
|---|---|---|
| 核心依赖 | OpenSSL、curl、Git、Python、SQLite | 每日 |
| 常用工具 | Node、Go、Docker、gh、uv、Vim | 每 3 天一个时段 |
| 普通包 | 其余可维护的工具 | 每 7 天一个时段，按包名分摊 |
| 专项 | LLVM、GCC、GHC、Rust、Swift | 单独更新需手动触发。作为缺失依赖时可按下方规则补编 |

具体名单和阈值见 [refresh-policy.json](refresh-policy.json)。家族名包含其 `@版本` 变体。
每个 UTC 日自动计划最多 **110 个任务**，预计总计 **3,000 runner 分钟**。
初始耗时取第 138 至 144 轮和第 146 轮共 1,176 个成功任务的分包中位数，覆盖 746 个包。
普通包无历史记录时按 24 分钟估算，后续按成功任务耗时平滑更新。每批最多并行 5 个任务。
时间预算只约束选包估算，排队、编译波动、同步和发布都会影响实际耗时。

- 每轮按候选分支重算缺失依赖。至少两个到期且可调度的根包共用同一个缺失依赖时，优先为它预留预算，受影响的根包越多越靠前。其余任务中核心包优先，普通包逾期一周后提升到常用工具级别。推迟的任务保留原排队日期。
- `auto_blocker_minutes` 按完整包名允许专项工具链自动补编。至少一个到期且可调度的普通或常用工具、核心包需要它时才触发。Rust 至少按 150 分钟、GHC、LLVM、GCC 和 Swift 各至少按 350 分钟计入预算。版本变体（如 `llvm@22`）不自动继承此许可。排除名单、平台限制、校验暂停和冷却仍然有效。
- 例如 Rust 修订后缺少 `libgit2@1.9`，计划会先构建该库，下一批构建 Rust，随后才构建需要 Rust 的 Node 等包。上游已提供可用 bottle 时跳过对应任务。预算或批次不足时留待后续计划重算。Actions 计划和汇总报告记录优先补编的依赖及到期下游数量，同一根包可能依赖多项，不能将这些数量相加。
- 到期的包可提前带上其缺失依赖。已装瓶依赖只展开运行时依赖。新依赖同样计入预算，每轮只调度一次。
- 每次最多处理 5 层依赖，更长的依赖链分轮推进。在上一批发布成功后再开始下一批。自动任务发现依赖还缺 bottle 时暂缓，不在多个根包内重复编译。循环依赖和超深依赖见报告。
- 手动运行 **build bottles** 并填写空格分隔的 Formula 名称，可优先处理安全修复、重型包或复测冷却中的包。显式指定时绕过节奏、预算与冷却，仍校验平台和哈希。留空沿用日常策略。手动运行默认勾选 `candidate_only`，只写入候选分支。

### 候选分支与稳定分支

1. `sync fork` 将上游配方和仍然匹配的 bottle 放到 `intel-candidate`。
   只有原配方正文完全一致、旧块能与清单逐字核对时才直接复用。其他匹配版本交回
   Homebrew 合并。版本落后的项目写入 [targets.txt](targets.txt)。
2. 构建和按批发布都核对 `candidate.txt` 记录的提交。每个任务的 JSON 和压缩包分目录校验，
   通过后才写入滚动 Release、候选分支和 [manifest](manifest/)。
   Release 达到 900 个资产的安全阈值或已有同名文件时切换新编号，避免覆盖客户端仍在使用的文件。
3. 零产物批次会阻止后续批次。Ubuntu 发布任务核对候选提交和清单，比较稳定分支的自建 bottle 覆盖。
   批次未完成、覆盖净减少，或每日、常用、专项和受保护的包丢失时，只允许补入缺失的 bottle。
   补入要求配方除 bottle 块外完全一致、运行依赖文件未变。没有符合条件的包时保持原提交。
   [backfill stable bottles](.github/workflows/backfill-stable.yml) 可单独执行同样的增量补入。
4. 对仍在等待的叶子包，只有稳定分支已有与旧清单匹配的完整 Formula 和 bottle、
   没有识别到下游依赖、运行时依赖文件未变且未超过 14 天时，才考虑保留整个旧配方。
   核心包、被禁用的包和涉及共享依赖变化的包不做这种保留。未能保留时，客户端可能回退到源码构建。
   已在旧策略中失去 bottle 块的历史版本不会自动复原。

### 故障处理和恢复

| 情况 | 自动处理 |
|---|---|
| 编译错误、工具链不兼容、构建超时 | 同一配方按 1、3、7、30 天冷却，后续最多 30 天 |
| SHA256 不一致、明确不支持当前平台 | 暂停相同配方，等待版本、配方或构建环境变更 |
| 任务取消、没有分到 runner、网络或上传异常 | 单独报告，保留更新需求，不增加包失败次数 |
| 发布未完成 | 暂停后续批次，保留可用的构建产物供复核 |

- [refresh-state.json](refresh-state.json) 保存排队日期、UTC 预算和耗时估算。
  [build-failures.json](build-failures.json) 按目标版本、配方 SHA256 和环境标识记录失败。
  修改工具链或构建补丁后可调整 `refresh-policy.json` 的 `environment`，让旧记录失效。
  在候选清单确认成功后移除失败记录。
- **[recover published bottles](.github/workflows/recover-bottles.yml)** 用原构建的数字 run ID 和
  `wave0` 至 `wave4` 中的一个批次恢复发布。仅接受本仓库 `main` 的已结束构建，产物保留 7 天。
  如有多个批次需要恢复，按依赖顺序执行。版本、配方、相关依赖或公共构建文件变化时会跳过或拒绝发布。
  恢复只写候选。勾选 `exact_snapshot` 可用 Ubuntu 校验和发布已有产物，要求原计划、批次、版本、配方摘要和整个候选提交一致，且只支持标准的单标签 bottle 块。候选已变化时改用默认的 Intel 路径重新核对依赖。
- [调度重试](.github/workflows/retry-unassigned.yml) 检查首次失败的运行。只有 GitHub 明确报告托管机器未接单、任务没有执行步骤时，才尝试重跑同步、计划或恢复任务。发布任务未接单时，优先使用未过期的原批次产物。
- **[audit and clean obsolete bottle assets](.github/workflows/cleanup-bottles.yml)** 默认只读。
  手动勾选删除后，仍需核对两个分支和当前清单。仅清理创建超过 14 天且无引用的 bottle，
  保留 Release 本身。
- **[generate prewarm catalog](.github/workflows/generate-catalog.yml)** 只更新推荐清单。
  **[warm optional bottles](.github/workflows/warm-bottles.yml)** 独立手动选择，默认 10 个，最多 100 个，
  单任务限时 60 分钟。详见[候选筛选规则](docs/catalog-generation.md)。
- 自动构建将结果写入 Actions Summary 和原有报告 Issue。可在 `pipeline-context` 产物中查看
  `plan.json`，其中包含本轮选择、暂缓原因和预留预算。

### Intel Mac 使用方式

不要把自定义 Core 环境变量全局 `export`。在 `~/.zshrc`（使用 Bash 时为 `~/.bashrc`）中
定义一个只影响单次命令的中转函数：

```sh
brew-intel() {
  HOMEBREW_NO_INSTALL_FROM_API=1 \
  HOMEBREW_CORE_GIT_REMOTE=https://github.com/happyendingll/homebrew-core \
    command brew "$@"
}
```

重新打开终端或执行 `source ~/.zshrc` 后，两个入口各自负责一类包：

```sh
brew upgrade --cask          # 官方 Homebrew API、官方 Cask 定义和原厂软件下载地址
brew-intel upgrade --formula # 自定义 homebrew-core fork 和本项目的 Intel bottle
```

`HOMEBREW_CORE_GIT_REMOTE` 只改变 `homebrew/core` 的 Git remote，不会把 Cask 指向本项目；
但 [Homebrew 官方文档](https://docs.brew.sh/Installation#default-tap-cloning)明确说明，
`HOMEBREW_NO_INSTALL_FROM_API=1` 会让 Formula 和 Cask 改用本地 `homebrew/core`、
`homebrew/cask` checkout，而不是默认 API。如果把它全局导出，普通 Cask 命令也会离开默认的
快速 JSON API 路径，可能增加 Git checkout 占用，并让 `brew update` 变慢。

通过 `brew-intel` 函数按命令临时设置变量，可以把这种本地 Git 模式限制在需要自定义 Core
的 Formula 操作中；函数返回后环境不会残留，普通 `brew` 的 Cask 安装和更新继续使用
Homebrew 默认 API，安装文件仍从官方 Cask 定义指定的软件厂商地址下载。

可以再定义一个完整更新函数，把 Cask 和 Formula 按各自入口顺序更新：

```sh
brew-update-all() {
  brew update &&
    brew upgrade --cask &&
    brew cleanup &&
    brew-intel update &&
    brew-intel upgrade --formula &&
    brew-intel cleanup
}
```

以后执行一次即可：

```sh
brew-update-all
```

这里不需要 `brew upgrade --cask --all`：
[Homebrew `upgrade` 文档](https://docs.brew.sh/Manpage#upgrade-options-installed_formula-installed_cask-)
规定，`--cask` 后不指定名称时本身就表示升级所有 outdated Cask；
`brew-intel upgrade --formula` 同理会升级所有过期且未固定的 Formula。

---

## English documentation

Prebuilt Homebrew **bottles for Intel (x86_64) macOS**, built on GitHub Actions and consumed
through a fork of `homebrew-core`.

## Refresh policy

Clients follow the fork's stable `main`. Daily sync writes only to `intel-candidate`.
Scheduled builds check platform support, version-specific cooldowns, transitive
dependencies and a UTC budget of 110 jobs and 3,000 estimated runner minutes.
If a post-sync plan selects no jobs because the remaining budget is insufficient,
the 00:30 UTC check can replan once on the next budget day. A changed candidate
or a newer reservation invalidates that request. The check shares the writer
lock and uses the normal budget and stable coverage checks.
Initial estimates use per-package medians from successful jobs in runs 138–144 and 146.
The scheduler spreads regular tools over seven days, common tools over three,
and checks critical packages daily. The planner prioritizes missing dependencies
shared by multiple eligible, due roots. Standalone toolchain updates remain
manual. Exact names in `auto_blocker_minutes` may be pulled in by a due root,
with the configured minimum cost charged against the same daily budget.
Exclusions, platform restrictions, checksum holds and cooldowns still apply.
See [refresh-policy.json](refresh-policy.json) for the lists and thresholds.

Each wave publishes verified assets to the candidate before downstream jobs run.
The final job checks the recorded revision, manifests and stable coverage.
Incomplete waves, a net decrease or loss of protected packages limit publication
to missing bottles on identical recipes with unchanged runtime dependencies. Eligible leaf packages may retain their entire previous Formula for up to
14 days when runtime dependencies remain unchanged. Source builds remain possible
when a previous version cannot be retained safely.

Run **build bottles** with explicit roots to bypass timing and retry limits.
Use **recover published bottles** with a trusted run ID and wave to verify and
publish compatible artifacts within seven days. Recovery only updates the
candidate. Manual builds default to candidate only. Use `exact_snapshot` for
Ubuntu recovery when the full candidate commit still matches the Intel build.
Use **backfill stable bottles** to add compatible missing bottles independently. Catalog generation, prewarming and
cleanup are independent manual workflows. Cleanup defaults to audit only.

## Runner assignment

Hosted jobs default to `macos-15-intel`. [GitHub plans to retire the image on
November 29, 2027](https://github.com/actions/runner-images/issues/15456).
To prepare for a migration, use disposable macOS 15 Intel VMs in an isolated
runner group. These jobs overwrite Homebrew checkouts and uninstall packages.
Never attach a personal workstation or a persistent shared runner.

- To move a specific build, edit `assign` in [runners.json](runners.json).
  The `selfhosted` profile requires the extra `intel-bottles-ephemeral` label.
- Set `INTEL_CONTROL_RUNNER_LABELS` to reserve separate disposable Intel machines
  for sync, planning and Homebrew publication. This takes priority over the global
  setting for those jobs. Compilation keeps its own runner selection.
- To migrate all default Intel jobs including sync, planning and publication,
  set the repository variable `INTEL_RUNNER_LABELS` to a JSON array such as
  `["self-hosted","macOS","X64","intel-bottles-ephemeral"]`. Leave it unset
  to use GitHub-hosted Intel runners. Configure Xcode on the disposable image
  before scheduling Swift builds. No self-hosted runner is registered by this repo.

## Setup

1. Fork `homebrew-core` to the same owner with default branch `main`.
2. Create `FORK_TOKEN` with contents write access to that fork.
3. Run **sync fork** to create the initial candidate, revision and refresh
   queue. A successful sync starts the budgeted build. Manual builds and recovery
   expect this initialization to have completed.
4. Run local checks with `python3 -m unittest discover -s tests`. The test suite
   uses temporary Git remotes and mocks for destructive Homebrew operations.

## Client setup (the Intel Mac)

Keep the default `brew` path for official casks and scope the custom Core settings to a shell
function (for example in `~/.zshrc`):

```sh
brew-intel() {
  HOMEBREW_NO_INSTALL_FROM_API=1 \
  HOMEBREW_CORE_GIT_REMOTE=https://github.com/happyendingll/homebrew-core \
    command brew "$@"
}

brew-update-all() {
  brew update &&
    brew upgrade --cask &&
    brew cleanup &&
    brew-intel update &&
    brew-intel upgrade --formula &&
    brew-intel cleanup
}
```

Run `brew-update-all` for a combined update. Normal `brew` commands retain Homebrew's fast API
and official cask definitions; `brew-intel` temporarily enables the local Core checkout and
custom `homebrew-core` fork. This avoids globally forcing cask metadata onto the larger, slower
Git-checkout path. Cask application downloads still use the vendor URLs in official cask
definitions. See Homebrew's documentation for
[`HOMEBREW_NO_INSTALL_FROM_API`](https://docs.brew.sh/Installation#default-tap-cloning) and
[`brew upgrade`](https://docs.brew.sh/Manpage#upgrade-options-installed_formula-installed_cask-).

### Verify

```sh
brew-intel info --json=v2 tmux | jq '.formulae[0].bottle.stable.files' # expect "sequoia"
brew-intel reinstall tmux 2>&1 | grep -E 'Pouring|Building'           # expect "Pouring"
jq .poured_from_bottle /usr/local/Cellar/tmux/*/INSTALL_RECEIPT.json
```

## Known limits

- `qtwebengine` has previously exceeded the hosted runner's job limit.
  Exclusions live in [exclude.txt](exclude.txt).
- Each Homebrew bottle block has one `root_url`. This project targets the
  `sequoia` Intel tag and does not promise support for other macOS versions.
- Timing estimates exclude infrastructure delays. The daily report distinguishes
  deferred jobs, package errors and failed publication from completed updates.
