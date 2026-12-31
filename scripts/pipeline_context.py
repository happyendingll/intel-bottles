#!/usr/bin/env python3
"""Carry a bottle-pipeline baseline across workflows and render its final report."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


REPO = Path(__file__).resolve().parent.parent


def read_list(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]


def manifest_versions(manifest_dir: Path) -> dict[str, str]:
    versions: dict[str, str] = {}
    # Active manifests live directly under manifest/. Never include archive/.
    for path in sorted(manifest_dir.glob("*.bottle.json")):
        data = json.loads(path.read_text())
        for full_name, payload in data.items():
            name = full_name.split("/")[-1]
            version = (payload.get("formula") or {}).get("pkg_version")
            if version:
                versions[name] = str(version)
    return versions


def run_entry(run_id: str, run_url: str) -> dict[str, str]:
    return {"id": str(run_id), "url": run_url}


def create_context(args: argparse.Namespace) -> None:
    context = {
        "schema": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "baseline_manifests": manifest_versions(args.manifest_dir),
        "baseline_prewarm_failures": sorted(read_list(args.failures_file)),
        "targets": sorted(read_list(args.targets_file)),
        "runs": {args.stage: run_entry(args.run_id, args.run_url)},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(context, indent=2, sort_keys=True) + "\n")


def stamp_context(args: argparse.Namespace) -> None:
    context = json.loads(args.context.read_text())
    if context.get("schema") != 1:
        raise SystemExit(f"unsupported pipeline context schema in {args.context}")
    context.setdefault("runs", {})[args.stage] = run_entry(args.run_id, args.run_url)
    args.context.write_text(json.dumps(context, indent=2, sort_keys=True) + "\n")


def conclude_context(args: argparse.Namespace) -> None:
    context = json.loads(args.context.read_text())
    if context.get("schema") != 1:
        raise SystemExit(f"unsupported pipeline context schema in {args.context}")
    entry = context.setdefault("runs", {}).setdefault(args.stage, {})
    entry["conclusion"] = args.conclusion
    args.context.write_text(json.dumps(context, indent=2, sort_keys=True) + "\n")


def bullets(items: list[str], empty: str) -> list[str]:
    return [f"- {item}" for item in items] if items else [f"- {empty}"]


REASONS = {
    "published": "已写入候选清单", "infrastructure": "环境或上传异常",
    "cancelled": "已取消", "network": "网络异常", "unpublished": "尚未发布",
    "dependency": "等待依赖", "not run": "未运行", "build": "构建失败",
    "timeout": "构建超时", "toolchain": "工具链不兼容", "checksum": "校验失败",
    "platform": "平台不兼容", "unclassified": "缺少诊断信息",
    "not due": "未到更新日", "manual": "需手动构建", "budget": "预算不足",
    "blocked": "依赖阻塞", "cooldown": "冷却中", "excluded": "策略排除",
    "depth or cycle": "依赖过深或存在循环", "disabled": "配方已禁用",
    "unresolved": "无法解析配方",
}


def describe(reason: str) -> str:
    if reason.startswith("blocked by "):
        return f"等待依赖 {reason.removeprefix('blocked by ')}"
    return REASONS.get(reason, reason)


def render_report(args: argparse.Namespace) -> None:
    context: dict[str, Any] = json.loads(args.context.read_text())
    baseline = {
        str(name): str(version)
        for name, version in context.get("baseline_manifests", {}).items()
    }
    final = manifest_versions(args.manifest_dir)
    targets = set(map(str, context.get("targets", [])))

    updated = [
        f"`{name}`：`{baseline[name]}` → `{final[name]}`"
        for name in sorted(baseline.keys() & final.keys())
        if baseline[name] != final[name]
    ]
    added = [
        f"`{name}`：`{final[name]}`"
        for name in sorted(final.keys() - baseline.keys())
    ]
    deferred = context.get("refresh", {}).get("deferred", {})
    pending = [
        f"`{name}`（当前 manifest：`{final.get(name, '缺失')}`）"
        + (f" · {describe(deferred[name])}" if name in deferred else "")
        for name in sorted(targets)
        if final.get(name) == baseline.get(name)
    ]
    baseline_failures = set(map(str, context.get("baseline_prewarm_failures", [])))
    final_failures = set(read_list(args.failures_file))
    new_failures = [f"`{name}`" for name in sorted(final_failures - baseline_failures)]

    runs = context.get("runs", {})
    run_labels = [
        ("sync fork", "sync"),
        ("build bottles", "build"),
        ("generate catalog", "catalog"),
        ("warm bottles", "warm"),
    ]
    run_links = []
    run_conclusions = []
    for label, key in run_labels:
        entry = runs.get(key) or {}
        if entry.get("url"):
            conclusion = entry.get("conclusion")
            suffix = f" · {conclusion}" if conclusion else ""
            run_links.append(f"[{label}]({entry['url']}){suffix}")
        if entry.get("conclusion"):
            run_conclusions.append(str(entry["conclusion"]))

    build_results = getattr(args, "build_results", "")
    stage = "build" if build_results else "warm"
    refresh = context.get("refresh", {})
    issues = refresh.get("issues", {})
    summary = []
    if refresh:
        reserved = refresh.get("reserved")
        if reserved:
            summary.append(f"- UTC {reserved['day']} 已预留 {reserved['jobs']} 个任务，预计消耗 {reserved['minutes']} runner 分钟。")
        for reason, count in refresh.get("counts", {}).items():
            summary.append(f"- {describe(reason)} {count} 个")
        for reason, count in sorted(Counter(v.split(" by ")[0] for v in deferred.values()).items()):
            summary.append(f"- 暂缓 {count} 个，原因是{describe(reason)}")
    prioritized = refresh.get("blockers", {})
    if prioritized:
        summary.append("- 优先补编的依赖（按到期下游数量列出前十个，下游可能重叠） " + "、".join(
            f"`{name}` {item['consumers']} 个 · wave{item['wave']} · {describe(item['result'])}"
            for name, item in sorted(prioritized.items(), key=lambda pair: -pair[1]["consumers"])[:10]))
    blockers = Counter(reason.removeprefix("blocked by ") for reason in deferred.values()
                       if reason.startswith("blocked by "))
    if blockers:
        summary.append("- 前十项依赖阻塞（按首个原因） " + "、".join(
            f"`{name}` {count}" for name, count in blockers.most_common(10)))
    for wave, details in refresh.get("artifacts", {}).items():
        summary.append(f"- `{wave}` 待恢复 {details['count']} 份，最早到期 {details['expires_at']}，"
                       f"源运行 `{details['run']}`。恢复前须复核候选提交。")
    coverage_path = getattr(args, "coverage", None)
    coverage = json.loads(coverage_path.read_text()) if coverage_path and coverage_path.exists() else {}
    if coverage:
        summary.extend([
            f"- 上次稳定提交 `{coverage['previous'][:10]}`，时间 {coverage['previous_time']}。",
            f"- 完整候选覆盖 {coverage['before']} → {coverage['proposed']}，"
            f"将失去 {len(coverage['lost'])} 个，其中重点包 {len(coverage['critical'])} 个。",
            f"- 实际结果 `{coverage['result']}`，安全补入 {len(coverage.get('backfilled', []))} 个，"
            f"稳定提交 `{coverage.get('commit', coverage['previous'])[:10]}`。",
        ])
        if coverage["critical"]:
            summary.append("- 需保护 " + "、".join(coverage["critical"]))
    results = {}
    for item in (build_results or args.warm_results or "").split(","):
        name, separator, result = item.partition("=")
        if separator and name and result:
            results[name] = result
    degraded = any(result not in {"success", "skipped"} for result in results.values())
    degraded = degraded or bool(issues) or any(result != "success" for result in run_conclusions)
    missed_promotion = bool(build_results and results.get("promote") != "success")
    degraded = degraded or missed_promotion
    pipeline_status = "已完成汇总（部分环节失败或取消，详见下表）" if degraded else "已完成"
    review_items = [f"`{name}` · {describe(reason)}" for name, reason in sorted(issues.items())]
    if coverage.get("mode") in {"backfill", "held"}:
        pipeline_status = "完整晋级暂缓，已执行稳定分支覆盖检查"
        review_items.insert(0, "完整候选会影响现有覆盖或有未发布批次。丢失清单见 Actions 覆盖检查。")
    if missed_promotion:
        review_items.insert(0, "稳定分支更新未确认，清单变更仅代表候选结果。")
    for label, key in run_labels:
        conclusion = (runs.get(key) or {}).get("conclusion")
        if conclusion and conclusion != "success":
            review_items.append(f"`{label}`：`{conclusion}`")
    for name, result in results.items():
        if result not in {"success", "skipped"}:
            review_items.append(f"`{stage} {name}`：`{result}`")

    report_date = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    lines = [
        f"## Intel bottle 闭环报告 · {report_date}",
        "",
        f"**链路状态：{pipeline_status}**",
        "",
        f"链路：{' → '.join(run_links) if run_links else '无运行链接'}",
        "",
        "| 项目 | 数量 |",
        "|---|---:|",
        f"| 候选清单版本已更新 | {len(updated)} |",
        f"| 新增到维护集合 | {len(added)} |",
        f"| targets 中仍待更新 | {len(pending)} |",
        *([f"| 本轮新增预热失败/超时 | {len(new_failures)} |"] if stage == "warm" else []),
        f"| 当前有效 manifest 总数 | {len(final)} |",
        "",
        *summary,
        "",
        f"### {stage.title()} 任务状态",
        "",
        "| Wave | 结果 |",
        "|---|---|",
        *(
            [f"| `{name}` | `{result}` |" for name, result in results.items()]
            if results
            else ["| - | 未提供（手动报告） |"]
        ),
        "",
        "### 需要人工复查",
        "",
        *bullets(review_items, "本轮没有失败或取消的链路环节。"),
        "",
        "### 已更新 Formula",
        "",
        *bullets(updated, "本轮没有已维护 Formula 完成版本替换。"),
        "",
        "### 新增 Formula",
        "",
        *bullets(added, "本轮没有新增 Formula 进入维护集合。"),
        "",
        "### 仍待更新",
        "",
        *(["<details><summary>查看全部等待项和原因</summary>", ""] if len(pending) > 20 else []),
        *bullets(pending, "targets 中没有遗留的旧版本 manifest。"),
        *(["", "</details>"] if len(pending) > 20 else []),
        "",
        *(["### 新增预热失败或超时", "", *bullets(new_failures, "本轮没有新增预热隔离项。"), ""]
          if stage == "warm" else []),
        "_报告对比本轮开始与结束时的 manifest，稳定分支发布结果见 promote 行。_",
        "",
    ]
    args.output.write_text("\n".join(lines))
    print("\n".join(lines))


def add_run_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--stage", required=True, choices=["sync", "build", "catalog", "warm"])
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-url", required=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create")
    create.add_argument("--output", type=Path, required=True)
    create.add_argument("--manifest-dir", type=Path, default=REPO / "manifest")
    create.add_argument("--failures-file", type=Path, default=REPO / "prewarm-failures.txt")
    create.add_argument("--targets-file", type=Path, default=REPO / "targets.txt")
    add_run_arguments(create)
    create.set_defaults(func=create_context)

    stamp = subparsers.add_parser("stamp")
    stamp.add_argument("context", type=Path)
    add_run_arguments(stamp)
    stamp.set_defaults(func=stamp_context)

    conclude = subparsers.add_parser("conclude")
    conclude.add_argument("context", type=Path)
    conclude.add_argument("--stage", required=True, choices=["sync", "build", "catalog", "warm"])
    conclude.add_argument("--conclusion", required=True)
    conclude.set_defaults(func=conclude_context)

    report = subparsers.add_parser("report")
    report.add_argument("context", type=Path)
    report.add_argument("--output", type=Path, required=True)
    report.add_argument("--manifest-dir", type=Path, default=REPO / "manifest")
    report.add_argument("--failures-file", type=Path, default=REPO / "prewarm-failures.txt")
    report.add_argument("--warm-results", default="")
    report.add_argument("--build-results", default="")
    report.add_argument("--coverage", type=Path)
    report.set_defaults(func=render_report)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
