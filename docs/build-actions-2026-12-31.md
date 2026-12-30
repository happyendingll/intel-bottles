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
