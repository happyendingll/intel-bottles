# Intel bottle 执行日志 · 2026-12-31

时间均为北京时间。基线见[两周复盘及 52 个产物明细](build-review-2026-12-31.md)。原始运行的成功、失败和取消记录保留，后续补救单独统计。

## 已执行的保护措施

| 时间 | 操作 | 返回结果 |
|---|---|---|
| 02:48 | [恢复与手动构建隔离](https://github.com/happyendingll/intel-bottles/commit/31dbabc9) | 恢复只写候选。手动构建默认只写候选，58 项测试通过。 |
| 02:55 | [发布保护与调度重试](https://github.com/happyendingll/intel-bottles/commit/a37c3830) | 63 项测试通过。原方案整批发布会从 3,041 降到 2,843，失去 270 个、新增 72 个。首次预演仅允许补入 35 个。 |
| 02:59 前 | 下载[原始 wave0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318) | 52 份约 1 GiB。核对外层 ZIP 摘要、内层 tar.gz 摘要和源码提交，52/52 通过。 |
| 03:01 | [编译修复](https://github.com/happyendingll/intel-bottles/commit/e7be55d1) | 65 项测试通过。FFmpeg 及 OpenSearch 对应源码的替换测试通过。实际编译另行统计。 |
| 03:03 | [同一提交的 Ubuntu 恢复](https://github.com/happyendingll/intel-bottles/commit/aea48afe) | 66 项测试通过。核对来源、原始计划、批次、候选提交、配方摘要、版本、架构、标签及实物 SHA-256，52/52 通过。生成的配方由 Homebrew 自带 Ruby 检查语法，52/52 通过。 |
| 03:06 | [第一次稳定分支补入](https://github.com/happyendingll/homebrew-core/commit/0578d79b40cc153fa1f9371c4aa27f5dcc3a6e14) | 仅修改 35 个配方。回读远端为 3,041 → 3,076，新增 35、丢失 0。清单、配方和 Release 元数据校验 35/35 通过。 |

## 调度与执行路径

- [原恢复任务](https://github.com/happyendingll/intel-bottles/actions/runs/52816785332)等待 Intel runner 超过 14 分钟。为保持原始提交不变，撤下尚未启动的 [Rust 请求](https://github.com/happyendingll/intel-bottles/actions/runs/52816826612)，安排在恢复后重新提交。
- [补入](https://github.com/happyendingll/intel-bottles/actions/runs/52817894608)和[同提交恢复](https://github.com/happyendingll/intel-bottles/actions/runs/52819222963)切到 Ubuntu 后仍未分配机器。四次请求均在相关任务未开始时主动撤下。未将这些取消计为编译失败。
- 改用本地隔离检出执行仓库发布脚本。补入使用 `promote_stable.py --additions-only --publish`。恢复前检查没有其他活动写任务、两个仓库的提交未移动、原运行来自本仓库 main。使用 `publish.sh` 的同提交路径，保留同名资产保护、标准单标签配方限制和普通快进推送。本机没有编译 Intel 包，也未改动本机 Homebrew。
- 每日预算保持 110 个任务和预计 3,000 runner 分钟。当前没有注册自托管 Intel 机器。调度重试仅针对有 GitHub 未接单注释且无执行步骤的首次失败。自动批次具备原始计划时优先用 Ubuntu 恢复。失败后不循环重跑。

## 复测范围

- `ffmpeg-full` 仅在固定源码摘要下应用 [FFmpeg 上游修复](https://github.com/FFmpeg/FFmpeg/commit/8538c65284488a4d6fb16e1a2f1624269b98e7bc)，解决 Vulkan 头文件变化。
- `opensearch` 仅在 3.10.1 的固定提交下尝试恢复 [上游移除的打包目标](https://github.com/opensearch-project/OpenSearch/commit/df27dfdf0267c88e61b43417092127b4bff7c406)。能生成 Gradle 目标并不保证全部依赖支持 Intel。
- `acl2` 8.7 尝试串行构建，验证认证依赖文件生成的先后顺序。仅在 GitHub 托管 Intel 环境为 `awscli` 隔离已知预装链接并检查 Python 的 pip。
- `dolt` 和 `frei0r` 的原始失败日志按更新后的规则识别为网络异常。校验不符的包保持暂停，不调整源文件的预期哈希。

## 恢复和发布回执

| 时间 | 操作 | 回读结果 |
|---|---|---|
| 03:08–03:30 | [bottles-9](https://github.com/happyendingll/intel-bottles/releases/tag/bottles-9) 上传 | 原有 682 个，新增 52 个，合计 734 个。新增资产共 1,059,033,212 字节，全部为 uploaded，GitHub SHA-256 与本地备份、清单和配方一致。 |
| 03:30 | [候选提交 948c6e0](https://github.com/happyendingll/homebrew-core/commit/948c6e07c9e06fb4e8e27bf9c4da25f71974418e) | 2,617 → 2,669，新增 52、丢失 0。 |
| 03:31 | [清单提交 8e082002](https://github.com/happyendingll/intel-bottles/commit/8e082002e6940702dc4de604134988bbfe5887c2) | 替换 48 个旧版本清单，新增 4 个依赖清单。3,273/3,273 份与 Release 元数据相符。待更新根包 652 → 604，失败记录 14 → 12。保留原始生成的 targets.txt，下次同步刷新。 |
| 03:31 | [第二次稳定分支补入](https://github.com/happyendingll/homebrew-core/commit/0b7c0b04d7f2f3528558770bd034feb6cf29bbcf) | 3,076 → 3,090，增加 14 个。两次共增加 49 个，原有 3,041 个全部保留。49 个新增配方、清单和资产摘要全部匹配。 |
| 03:32 | 对最新提交再次预演 | 无进一步可安全补入的包。完整切换会失去 261 个、新增 51 个，净减少 210 个。发布保护保持现状，保护名单含 ghc@9.12、libngtcp2、node、pnpm、rsync、ruby@3.4 和 rust。 |

[逐包回执和完整差异](logs/2026-12-31-recovery.json)记录来源 ID、版本、资产 ID、文件名、大小、校验值和两次补入清单。52 个恢复包中有 10 个在本次直接补入稳定分支。其余 42 个保留在候选，不能把 52 和 49 相加作为用户新增可用包数。覆盖统计按自建 bottle 引用计，未在 Intel Mac 逐包试装。

## 候选编译跟踪

- 03:31 提交 [Rust 1.101.0](https://github.com/happyendingll/intel-bottles/actions/runs/52824123814)，只写候选。上一份计划中 163 个根包首先被 Rust 阻塞，解除数量需等待实际构建和下一次重新规划。
- 03:31 提交 [awscli、ffmpeg-full、acl2、opensearch](https://github.com/happyendingll/intel-bottles/actions/runs/52824193122)，排在 Rust 后面，只写候选。显式复测绕过自动预算和冷却，仍执行校验。
- 03:32 检查时 Rust 计划任务等待分配机器，复测等待共享写入队列。上述两次调用不计为编译成功。以对应运行中 Build and bottle、Upload bottles、Record manifest 及最终汇总为准。
- 03:49 回读 [Rust 计划任务](https://github.com/happyendingll/intel-bottles/actions/runs/52824123814/job/163517044636)仍为 `queued`，标签为 `macos-15-intel`，runner_id 为空、执行步骤数为 0、检查注释数为 0。四包复测为 `pending`。尚无新的编译结果，未重复派发。重试判断兼容 GitHub 返回 0 或 null，仍要求未分配机器、无执行步骤、明确的未接单错误注释和首次运行失败。67 项测试通过。

## 17:17 依赖自动补编预演

上午成功入库的 Rust 1.101.0 在同步后变为 1.101.0_1，新增的依赖是 `libgit2@1.9`。上次[自动计划](https://github.com/happyendingll/intel-bottles/actions/runs/52884585745)中 198 个包首先被 Rust 阻塞。调整后，日常计划按已到期的下游数量优先安排缺失依赖，专项工具链仅在列入自动补编名单且有实际下游需求时参与。

用[候选快照 ec4bca7](https://github.com/happyendingll/homebrew-core/commit/ec4bca75cef33bd90061b7c441741f551613b5bc)和[预算及清单 c2a27d2f](https://github.com/happyendingll/intel-bottles/commit/c2a27d2f)在本机隔离目录中模拟 Intel Sequoia，显式按 sequoia 标签检查 bottle。依赖图共 1,246 个配方。12 月 31 日 UTC 预算已预留 110 个任务，重复规划新增 0 个。以 2027 年 1 月 1 日 UTC 预演，假设前一批已成功入库，得到以下计划。

| 批次 | 任务数 | 部分任务 |
|---|---:|---|
| wave0 | 19 | libgit2@1.9、ghc |
| wave1 | 4 | rust 1.101.0_1 |
| wave2 | 41 | node、maturin、ruby |
| wave3 | 17 | rpds-py、pnpm |
| wave4 | 8 | autobrr、cfn-lint |

预计共 89 个任务、2,999 分钟。原先被 Rust 阻塞的 198 个包中有 54 个入选。五批均通过模拟依赖先后顺序及去重检查，74 项单元及集成测试通过。此次没有实际启动编译或更改预算记录。下次成功同步后以 Intel runner 解析的最新依赖图、可用预算和实际发布结果为准。
