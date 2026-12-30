# Intel bottle 构建复盘 · 2026-12-31

截至北京时间 12 月 31 日 02:37，按 [a8257734](https://github.com/happyendingll/intel-bottles/commit/a8257734) 上线后实际发生的运行统计。最新检查点为 [intel-bottles 6b519164](https://github.com/happyendingll/intel-bottles/commit/6b519164)、[候选 db92ac6](https://github.com/happyendingll/homebrew-core/commit/db92ac6cb4af87fbabf136475eac486e47804f6e) 和 [稳定 fb0193c](https://github.com/happyendingll/homebrew-core/commit/fb0193c19dc53e3107ef9e4e3f3d67717ad1b966)。该检查点只含复盘与本地预演。后续操作见[执行日志](build-actions-2026-12-31.md)。

**构建成功率提高，稳定分支的交付落后。** 优先恢复仍可复用的 52 份产物，解决 Rust 阻塞和发布任务拿不到机器的问题。先保持现有编译预算。

## 统计口径与结果

按 GitHub Actions Jobs API 的最新尝试统计 `build bottles` 中由同步触发的分包任务，包括一次手动同步后的自动构建。以实际进入 `Build and bottle` 且返回成功或失败的任务为分母。该步骤含下载、安装及打包。独立手动构建、预热、LLVM 专项和恢复任务分开看。两期任务组合和观察时长不同，成功率变化不能全部归因于策略。

| 指标 | 上线前，12 月 12–18 日 UTC | 上线后至检查点 |
|---|---:|---:|
| 有分包任务的轮次 | 6 | 7 |
| 创建的分包任务 | 1,084 | 617 |
| 执行构建步骤并返回结果 | 929 | 560 |
| 构建步骤成功 | 838（90.2%） | 539（96.3%） |
| 构建与上传步骤均成功 | 835 | 537 |
| 分包任务累计运行分钟 | 22,824 | 7,311 |
| 每次构建成功摊销的任务分钟 | 27.2 | 13.6 |

分钟数按已分配 runner 的分包任务开始至结束时间求和，包含失败尝试，不含同步、计划、发布及汇总，不是账单。优化后每轮完成量下降，不能把总时长下降直接当成等量工作的节省。

## 七份计划如何交付

日期按 [自动报告](https://github.com/happyendingll/intel-bottles/issues/2) 中的 UTC 预算日。下表每个数字按任务次计，重复尝试分别计数。

| 预算日 / 运行 | 计划 | 构建成功 / 实际执行 | 构建并上传成功 | 写入候选 | 稳定发布 |
|---|---:|---:|---:|---:|---|
| [12-19](https://github.com/happyendingll/intel-bottles/actions/runs/50524656029) | 79 | 75/78 | 73 | 73 | 成功 |
| [12-20](https://github.com/happyendingll/intel-bottles/actions/runs/50664254692) | 48 | 47/48 | 47 | 47 | 成功 |
| [12-21](https://github.com/happyendingll/intel-bottles/actions/runs/50911194285) | 110 | 102/109 | 102 | 102 | 第 5 批发布未获 runner，跳过 |
| [12-23](https://github.com/happyendingll/intel-bottles/actions/runs/51228144196) | 110 | 83/84 | 83 | 83 | 第 1 批写入成功，但整批状态异常，跳过 |
| [12-24](https://github.com/happyendingll/intel-bottles/actions/runs/51658885902) | 110 | 73/76 | 73 | 0 | 第 1 批发布未获 runner |
| [12-25](https://github.com/happyendingll/intel-bottles/actions/runs/51840161207) | 110 | 107/110 | 107 | 107 | 第 4 批只有 awscli，零产物 |
| [12-29](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318) | 110 | 52/55 | 52 | 0 | 第 1 批发布未获 runner |
| 合计 | 677 | 539/560 | 537 | 412 | 2/7 轮通过 |

677 次计划中，60 次因前序批次中断未创建任务，54 次未拿到 runner，3 次未进入构建步骤，21 次构建步骤失败，2 次上传失败，125 次上传后未在当轮入库，412 次写入候选。按计划计算，**候选交付率为 60.9%**。最后三份计划仅 107/330（32.4%）写入候选。

另有 4 轮同步失败，没有产生计划。11 次定时同步中 7 次成功，另一次手动同步成功。8 次成功同步中，[12 月 27 日的计划任务](https://github.com/happyendingll/intel-bottles/actions/runs/52156303360/job/161278689432) 也没拿到 runner。逐一检查 4 次同步、1 次计划和 3 次发布的 GitHub 注释，均为托管 runner 多次尝试仍未接单。脚本内的 retry 在任务启动前不起作用。

## 客户端实际可见的结果

- 对照各批次 manifest 提交及 [Release](https://github.com/happyendingll/intel-bottles/releases) 资产，412 条记录对应 408 个不同包，412 条的文件名、上传状态和 SHA-256 与 GitHub 元数据相符。全部 3,269 份当前 manifest 也通过了同一检查。未逐包下载或做 Intel Mac 安装测试。
- 412 条中 216 条的包名和摘要仍出现在当前稳定分支。其余 196 条包括 12 月 22 日以后入库的 190 条及此前已不再匹配稳定配方的 6 条。190 条中仍有 141 条匹配最新候选。旧版本会被更新替代，因此不能把 216/412 当成安装成功率。
- 最后一次稳定发布来自 [12 月 22 日手动运行](https://github.com/happyendingll/intel-bottles/actions/runs/51070736104/job/157699143576)，该轮新增构建为零。12 月 25 日改写历史保留了文件内容。当前 candidate.txt 与远端候选提交一致。最近失败的依据指向 runner 调度和批次门槛。
- 在临时检出上执行 [promote_stable.py](../scripts/promote_stable.py) 的无发布预演。候选有 2,617 个自建 bottle，按现有规则可保留 226 个旧叶子包，合计 2,843 个。稳定分支当前有 3,041 个。直接晋级将新增 72 个、失去 270 个、净减少 198 个，受影响的包括 rust、node、libngtcp2、lz4、rsync。这里统计的是自建 bottle 引用，缺失时仍可能使用上游 bottle 或源码。预演未计入未来恢复和补编。

## 建议执行顺序

1. **先保住 52 份产物。** [运行 52412307318 的 wave0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318) 共约 1 GiB，最早于北京时间 **2027-01-05 08:07** 到期。计划里的 52 个配方摘要均与候选一致，来源提交也指向同一个候选。48 个在当前队列，另有 4 个依赖。先把[恢复流程](../.github/workflows/recover-bottles.yml)的自动晋级改为显式选择，默认只入候选，再按原流程校验来源、版本、依赖、压缩包和 SHA-256。现有流程成功后会连带更新稳定分支，不能当成只补传资产。后续同步会改变可恢复性。旧批 [51658885902](https://github.com/happyendingll/intel-bottles/actions/runs/51658885902) 的 73 个包均在下轮入库，72 个同版本，1 个不同版本，不必再恢复。
2. **优先补 Rust。** [最新计划](https://github.com/happyendingll/intel-bottles/issues/2#issuecomment-8171873095) 共 652 个待更新根包，选中 105 个根包和 5 个额外依赖。其余 547 个中，230 个超预算，199 个依赖阻塞，110 个未到期，4 个校验暂停，2 个手动，1 个冷却，1 个平台不符。按 plan.json 的首个阻塞原因，163 个指向 [Rust 1.101.0](https://github.com/happyendingll/intel-bottles/issues/23)，其中包括 node、deno、maturin 和 ruby@3.4。另有 22 个指向 node、9 个指向 maturin。先补 Rust 再重算依赖，无法保证一次解除全部阻塞。LLVM 专项已成功，不需要重跑。手动构建同样要避免未经覆盖检查自动晋级。
3. **保护发布和同步任务。** 以 Ubuntu 任务检查没有 runner 且没有步骤的失败，为同步和计划设置有限次重试。发布优先复用同一批产物，校验候选提交及已落库记录，避免重复上传。优先给同步、计划和发布配置独立 Intel Mac 资源。当前全局 INTEL_RUNNER_LABELS 会同时影响常规构建，不能单独为发布保留机器。
4. **分开判断批次完成与晋级。** 12 月 23 日已有 83 个包写入，但整批状态异常。12 月 26 日已有 107 个包写入，最后一个 awscli 失败让后续晋级跳过。持久记录每批已验证的候选提交和清单，单独检查关键依赖、丢失列表、保留期限与覆盖变化。禁止把零产物批次标成成功。每次发布前复算覆盖差异，出现关键依赖回退时保留稳定分支。
5. **等发布恢复再调预算。** 最早一批仍有 150 个包从 12 月 19 日排队，按 UTC 日期 1 月 2 日会达到 14 天。该数包含本来就不能保留的包。建议每日报告增加稳定分支最后发布时间、预演丢失清单、未入库产物及到期时间、前十阻塞依赖。连续几轮发布成功后再按实耗和积压调整 110 个任务的上限。

## 需要单独处理的失败

| 类别 | 日志证据与建议 |
|---|---|
| 网络误判 | [frei0r](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/job/162130313038)、nvtop 和 cloud-sql-proxy 出现 RubyGems 连接或 DNS 错误，[dolt](https://github.com/happyendingll/intel-bottles/actions/runs/51658885902/job/159688485093) 为 Go 代理读取超时。扩展 [build_outcomes.py](../scripts/build_outcomes.py) 中的网络识别，避免按配方错误冷却。dolt 已在新一批 52 份中。 |
| awscli | [两次安装中的不同错误](https://github.com/happyendingll/intel-bottles/actions/runs/51840161207/job/160425178017) 先是 Python 3.15 缺 pip，重试后预装的 aws 和 aws_completer 链接冲突。仅在一次性 runner 上隔离已确认的预装链接，验证 Python 和 pip，再单包复测。 |
| 可重现的构建错误 | [OpenSearch](https://github.com/happyendingll/intel-bottles/actions/runs/51840161207/job/160269490583) 3 次缺 darwin-tar Gradle 目标，[ffmpeg-full](https://github.com/happyendingll/intel-bottles/actions/runs/51840161207/job/160363922593) 2 次遇到 Vulkan 类型不完整，[acl2](https://github.com/happyendingll/intel-bottles/actions/runs/51228144196/job/158235314291) 2 次缺 certdep 文件。分别验证上游目标、补丁和构建顺序，避免连续盲重试。 |
| 校验异常 | [bqlog](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/job/162130309981) 等失败需要比对上游归档和配方。保留 SHA-256 检查。当前失败文件中有 7 个校验条目，不能与计划生成时阻塞的 4 个混为一谈。 |

## 附录 · 52 份待复核产物

按 [12 月 29 日计划](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318) 和 GitHub 产物元数据列出。时间均为 2027 年 1 月 5 日北京时间。配方匹配仅用于预筛，实际恢复仍须运行完整校验。下载链接需 GitHub 权限，过期后不可用。

| 包与计划版本 | 用途 | 到期时间 | 产物大小 |
|---|---|---:|---:|
| [`bareos-client` 26.0.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18099307955) | 更新 | 08:07:25 | 1.36 MiB |
| [`autoconf-archive` 2026.12.26](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18098618247) | 更新 | 08:08:07 | 0.92 MiB |
| [`apr` 1.7.6](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18099277383) | 额外依赖 | 08:09:43 | 0.40 MiB |
| [`azcopy` 10.34.4](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18100350764) | 更新 | 08:11:42 | 16.44 MiB |
| [`bitbucket-cli` 0.47.1](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18098924946) | 更新 | 08:12:08 | 6.06 MiB |
| [`aqua` 2.66.7](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18100132330) | 更新 | 08:12:52 | 9.40 MiB |
| [`bind` 9.20.32](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18099897991) | 更新 | 08:14:23 | 2.36 MiB |
| [`bosh-cli` 7.11.5](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18100765886) | 更新 | 08:14:47 | 16.96 MiB |
| [`chisel-tunnel` 1.13.1](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18100726437) | 更新 | 08:17:03 | 4.59 MiB |
| [`cadical` 3.1.1](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18099204381) | 更新 | 08:17:31 | 1.75 MiB |
| [`copa` 0.16.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18100436593) | 更新 | 08:21:25 | 10.82 MiB |
| [`croaring` 5.8.2](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18100496939) | 更新 | 08:23:32 | 0.25 MiB |
| [`chainloop-cli` 1.143.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18100002361) | 更新 | 08:23:42 | 38.74 MiB |
| [`conduit` 0.23.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18100372811) | 更新 | 08:24:49 | 56.31 MiB |
| [`cozypkg` 1.8.1](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18100901322) | 更新 | 08:25:22 | 9.74 MiB |
| [`debianutils` 5.25](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18099748677) | 更新 | 08:30:43 | 0.02 MiB |
| [`ethereum` 1.17.12](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18101467007) | 更新 | 08:34:30 | 119.87 MiB |
| [`dolt` 2.9.1](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18101003714) | 更新 | 08:37:59 | 41.45 MiB |
| [`exploitdb` 2026-12-28](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18101656689) | 更新 | 08:38:07 | 306.24 MiB |
| [`fabric-ai` 1.4.686](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18102740014) | 更新 | 08:38:09 | 32.52 MiB |
| [`doltgres` 1.6.1](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18101671749) | 更新 | 08:38:26 | 48.39 MiB |
| [`gcli` 2.14.1](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18101413149) | 更新 | 08:46:08 | 0.20 MiB |
| [`ghorg` 1.11.19](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18103095170) | 更新 | 08:48:00 | 6.92 MiB |
| [`gsoap` 2.8.149](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18102735893) | 更新 | 08:50:14 | 2.14 MiB |
| [`glooctl` 1.22.11](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18102717022) | 更新 | 08:52:21 | 40.41 MiB |
| [`grype` 0.124.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18101718990) | 更新 | 08:52:36 | 29.79 MiB |
| [`gitlab-runner` 19.7.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18102192050) | 更新 | 08:54:13 | 34.67 MiB |
| [`jasper` 4.3.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18102971674) | 额外依赖 | 08:55:41 | 0.49 MiB |
| [`headscale-cli` 0.29.9](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18102518828) | 更新 | 08:56:51 | 18.48 MiB |
| [`incus` 7.8](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18103500712) | 更新 | 08:57:47 | 9.55 MiB |
| [`lazyjournal` 0.8.9](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18101443380) | 更新 | 08:58:23 | 3.52 MiB |
| [`kosli-cli` 2.66.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18103835509) | 更新 | 09:01:38 | 26.73 MiB |
| [`libogg` 1.3.6](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18101603436) | 额外依赖 | 09:01:50 | 0.05 MiB |
| [`libksba` 1.9.3](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18104300542) | 更新 | 09:09:07 | 0.20 MiB |
| [`libsodium` 1.0.23](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18104020912) | 额外依赖 | 09:12:03 | 0.51 MiB |
| [`libtorrent-rakshasa` 0.16.32](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18102984028) | 更新 | 09:12:06 | 0.70 MiB |
| [`mac` 13.73](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18102893786) | 更新 | 09:14:21 | 0.14 MiB |
| [`massdriver` 2.9.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18104460412) | 更新 | 09:15:57 | 10.84 MiB |
| [`lz4` 1.12.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18102419382) | 更新 | 09:16:26 | 0.37 MiB |
| [`livekit` 1.14.1](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18102584849) | 更新 | 09:16:53 | 19.74 MiB |
| [`mtools` 4.0.51](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18104412125) | 更新 | 09:18:10 | 0.18 MiB |
| [`nanoarrow` 0.10.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18104785249) | 更新 | 09:19:29 | 0.37 MiB |
| [`mihomo` 1.19.36](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18103392495) | 更新 | 09:20:24 | 23.00 MiB |
| [`mimalloc` 3.7.3](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18104467137) | 更新 | 09:28:27 | 0.51 MiB |
| [`oh-my-posh` 33.6.1](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18103944682) | 更新 | 09:29:06 | 5.51 MiB |
| [`officecli` 1.0.167](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18105715414) | 更新 | 09:38:41 | 6.25 MiB |
| [`ortp` 5.5.52](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18104567587) | 更新 | 09:39:33 | 0.42 MiB |
| [`scalingo` 1.55.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18104779691) | 更新 | 09:47:48 | 8.70 MiB |
| [`tele` 2.1.10](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18104959755) | 更新 | 10:01:12 | 10.87 MiB |
| [`vale` 3.33.2](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18107840020) | 更新 | 10:09:23 | 12.82 MiB |
| [`yaz` 5.39.1](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18105449621) | 更新 | 10:16:34 | 2.24 MiB |
| [`yeet` 0.14.0](https://github.com/happyendingll/intel-bottles/actions/runs/52412307318/artifacts/18108140877) | 更新 | 10:18:51 | 12.25 MiB |
