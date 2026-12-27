#!/usr/bin/env python3
"""根据镜头切片目录批量生成混剪短视频。

脚本会读取每个切片目录里的 scenes.json，构建 clip 素材池，然后生成两类混剪：

1. 固定同一个来源的开头和结尾，中间随机组合。
2. 固定某个来源的开头，后续主体片段从全素材池自由组合。

所有输出都会统一成抖音竖屏规格：1080x1920。
"""

import argparse
import math
import random
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from video_tools import (
    concat_clips_normalized,
    fast_concat_clips,
    probe_duration,
    read_json,
    recommended_worker_count,
    seconds_to_timecode,
    slugify,
    write_csv,
    write_json,
)

MANIFEST_FIELDS = [
    "file",
    "strategy",
    "duration",
    "duration_timecode",
    "base_source",
    "clip_count",
    "sources",
    "clips",
]


def log(message):
    print(message, flush=True)


def expand_sources(paths):
    """既支持传入具体切片目录，也支持传入包含多个切片目录的父目录。"""
    expanded = []
    for path in paths:
        source = path.expanduser().resolve()
        if (source / "scenes.json").exists():
            expanded.append(source)
            continue

        child_sources = sorted(child for child in source.iterdir() if (child / "scenes.json").exists()) if source.is_dir() else []
        if child_sources:
            expanded.extend(child_sources)
            continue

        raise ValueError(f"{source} 不是切片目录，也没有包含切片子目录。")
    return expanded


def load_source(source_dir, min_clip_duration, drop_last_shorter_than):
    """从一个切片目录中读取 clip 元数据。"""
    scenes_path = source_dir / "scenes.json"
    if not scenes_path.exists():
        raise ValueError(f"{scenes_path} 不存在，请先跑切片。")

    scenes = read_json(scenes_path)
    source_name = source_dir.name
    source_meta_path = source_dir / "source_meta.json"
    if source_meta_path.exists():
        source_meta = read_json(source_meta_path)
        source_name = source_meta.get("name") or source_name
    items = []
    for scene in scenes:
        # scenes.json 里可能保存的是当时生成机器上的绝对路径。
        # 如果目录被移动过，就退回到当前目录下的 clips/shot_XXX.mp4。
        clip_path = Path(scene["video"])
        if not clip_path.exists():
            clip_path = source_dir / f"shot_{scene['index']:03d}.mp4"
        if not clip_path.exists():
            continue

        role = "middle"
        if scene["index"] == 1:
            role = "open"
        elif scene["index"] == len(scenes):
            role = "close"

        # 太短的片段在混剪里通常像闪一下的错误镜头。
        # 结尾残片尤其容易破坏观感，所以单独给一个过滤阈值。
        duration = float(scene["duration"])
        if duration < min_clip_duration:
            continue
        if role == "close" and duration < drop_last_shorter_than:
            continue

        items.append(
            {
                "path": clip_path.resolve(),
                "source_dir": source_dir,
                "source": source_name,
                "source_id": str(source_dir.resolve()),
                "shot": scene["index"],
                "role": role,
                "duration": duration,
                "keyframe": scene.get("keyframe", ""),
            }
        )

    if len(items) < 2:
        raise ValueError(f"过滤后可用切片不足 2 个（目录：{source_dir}）。")
    return items


def load_usable_sources(sources, min_clip_duration, drop_last_shorter_than, min_sources):
    source_clips = {}
    skipped = []
    for source in sources:
        try:
            source_clips[source] = load_source(source, min_clip_duration, drop_last_shorter_than)
        except ValueError as error:
            skipped.append((source, str(error)))

    for source, reason in skipped:
        log(f"warning: 跳过素材目录《{source.name}》：{reason}")

    if len(source_clips) < min_sources:
        raise ValueError(
            f"过滤后只剩 {len(source_clips)} 个可用素材目录，"
            f"少于设置的最少来源数 {min_sources}。"
        )
    return source_clips


def clip_id(clip):
    try:
        return str(clip["path"].relative_to(Path.cwd()))
    except ValueError:
        return str(clip["path"])


def sequence_key(sequence):
    """生成稳定的序列标识，用来避免重复产出同一条混剪。"""
    return tuple(clip_id(clip) for clip in sequence)


def sequence_duration(sequence):
    return round(sum(clip["duration"] for clip in sequence), 3)


def source_ratio_ok(sequence, max_source_ratio):
    if not sequence:
        return False
    counts = Counter(clip["source_id"] for clip in sequence)
    return max(counts.values()) / len(sequence) <= max_source_ratio


def has_enough_sources(sequence, min_sources):
    return len({clip["source_id"] for clip in sequence}) >= min_sources


def pick_unique(rng, pool, count, blocked):
    """从素材池里挑片段，尽量避开已经固定在序列里的 clip。"""
    candidates = [clip for clip in pool if clip_id(clip) not in blocked]
    if len(candidates) < count:
        candidates = list(pool)
    rng.shuffle(candidates)
    return candidates[:count]


def constrained_pick(rng, pool, count, fixed, min_duration, max_duration, min_sources, max_source_ratio):
    """按时长和来源约束逐步选片，避免完全依赖随机碰运气。"""
    blocked = {clip_id(clip) for clip in fixed}
    candidates = [clip for clip in pool if clip_id(clip) not in blocked]
    if len(candidates) < count:
        return None

    total_slots = len(fixed) + count
    source_cap = math.floor(max_source_ratio * total_slots + 1e-9)
    selected = []
    while len(selected) < count:
        remaining_count = count - len(selected) - 1
        viable = []
        for candidate in candidates:
            tentative = [*fixed, *selected, candidate]
            counts = Counter(clip["source_id"] for clip in tentative)
            if max(counts.values()) > source_cap:
                continue

            remaining = [clip for clip in candidates if clip_id(clip) != clip_id(candidate)]
            current_sources = set(counts)
            available_new_sources = {
                clip["source_id"] for clip in remaining if clip["source_id"] not in current_sources
            }
            if len(current_sources) + min(remaining_count, len(available_new_sources)) < min_sources:
                continue

            current_duration = sequence_duration(tentative)
            remaining_durations = sorted(clip["duration"] for clip in remaining)
            min_possible = current_duration + sum(remaining_durations[:remaining_count])
            max_possible = current_duration + sum(remaining_durations[-remaining_count:]) if remaining_count else current_duration
            if min_possible > max_duration or max_possible < min_duration:
                continue
            viable.append(candidate)

        if not viable:
            return None

        unseen_sources = {
            clip["source_id"] for clip in viable
        } - {clip["source_id"] for clip in [*fixed, *selected]}
        preferred = [clip for clip in viable if clip["source_id"] in unseen_sources] if unseen_sources else viable
        chosen = rng.choice(preferred)
        selected.append(chosen)
        candidates = [clip for clip in candidates if clip_id(clip) != clip_id(chosen)]

    rng.shuffle(selected)
    return selected


def build_sequence(
    rng,
    strategy,
    base_clips,
    all_middle,
    all_after_open,
    middle_count,
    body_count,
    constraints=None,
):
    """先生成一个候选组合，后面再统一做质量和约束检查。"""
    open_clip = next((clip for clip in base_clips if clip["role"] == "open"), base_clips[0])
    close_clip = next((clip for clip in reversed(base_clips) if clip["role"] == "close"), base_clips[-1])
    blocked = {clip_id(open_clip)}

    if strategy == 1:
        blocked.add(clip_id(close_clip))
        if constraints:
            middle = constrained_pick(
                rng,
                all_middle,
                middle_count,
                [open_clip, close_clip],
                constraints.min_duration,
                constraints.max_duration,
                constraints.min_sources,
                constraints.max_source_ratio,
            )
            if middle is None:
                return None
        else:
            middle = pick_unique(rng, all_middle, middle_count, blocked)
        return [open_clip, *middle, close_clip]

    if constraints:
        body = constrained_pick(
            rng,
            all_after_open,
            body_count,
            [open_clip],
            constraints.min_duration,
            constraints.max_duration,
            constraints.min_sources,
            constraints.max_source_ratio,
        )
        if body is None:
            return None
    else:
        body = pick_unique(rng, all_after_open, body_count, blocked)
    return [open_clip, *body]


def sequence_rejection_reason(sequence, seen, min_duration, max_duration, min_sources, max_source_ratio):
    """返回候选组合不合格的首要原因；合格时返回空字符串。"""
    if sequence is None:
        return "no_candidate"
    key = sequence_key(sequence)
    duration = sequence_duration(sequence)
    if key in seen:
        return "duplicate_sequence"
    if len(key) != len(set(key)):
        return "duplicate_clip"
    if duration < min_duration:
        return "too_short"
    if duration > max_duration:
        return "too_long"
    if not has_enough_sources(sequence, min_sources):
        return "not_enough_sources"
    if not source_ratio_ok(sequence, max_source_ratio):
        return "source_ratio"
    return ""


def rejection_summary(rejections):
    labels = {
        "too_short": "时长不足",
        "too_long": "时长超出",
        "not_enough_sources": "来源数不足",
        "source_ratio": "单来源占比过高",
        "duplicate_clip": "片段重复",
        "duplicate_sequence": "方案重复",
        "no_candidate": "当前基础素材下无可行选择",
    }
    return "、".join(
        f"{labels.get(reason, reason)} {count} 次"
        for reason, count in rejections.most_common()
    )


def render_mix(sequence, output_path, work_dir, encoder, quality, progress_callback=None):
    list_path = work_dir / f"{output_path.stem}.txt"
    try:
        # 切片已默认完成 1080x1920 归一化，优先尝试 Stream Copy 秒级拼接 (-c copy)
        fast_concat_clips(
            [clip["path"] for clip in sequence],
            output_path,
            list_path,
            progress_callback,
        )
    except Exception as err:
        log(f"warning: 极速流复制拼接未通过 ({err})，降级使用重编码归一化拼接...")
        concat_clips_normalized(
            [clip["path"] for clip in sequence],
            output_path,
            list_path,
            1080,
            1920,
            encoder,
            quality,
            progress_callback,
        )
    return list_path


def manifest_row(output_path, strategy, source_name, sequence):
    duration = probe_duration(output_path)
    sources = Counter(clip["source"] for clip in sequence)
    return {
        "file": str(output_path),
        "strategy": strategy,
        "duration": round(duration, 3),
        "duration_timecode": seconds_to_timecode(duration),
        "base_source": source_name,
        "clip_count": len(sequence),
        "sources": dict(sources),
        "clips": [
            {
                "id": clip_id(clip),
                "source": clip["source"],
                "source_id": clip["source_id"],
                "shot": clip["shot"],
                "role": clip["role"],
                "duration": clip["duration"],
                "keyframe": clip["keyframe"],
            }
            for clip in sequence
        ],
    }


def csv_row(item):
    return {
        "file": item["file"],
        "strategy": item["strategy"],
        "duration": item["duration"],
        "duration_timecode": item["duration_timecode"],
        "base_source": item["base_source"],
        "clip_count": item["clip_count"],
        "sources": "; ".join(f"{source}:{count}" for source, count in item["sources"].items()),
        "clips": " -> ".join(clip["id"] for clip in item["clips"]),
    }


def validate_mix_args(args):
    numeric_values = {
        "min_duration": args.min_duration,
        "max_duration": args.max_duration,
        "min_clip_duration": args.min_clip_duration,
        "drop_last_shorter_than": args.drop_last_shorter_than,
        "max_source_ratio": args.max_source_ratio,
    }
    for name, value in numeric_values.items():
        if not math.isfinite(value):
            raise ValueError(f"参数 {name} 必须是有限数字。")
    if getattr(args, "auto_mix_count", 0) < 0:
        raise ValueError("智能混剪条数不能为负数。")
    if not getattr(args, "auto_mix_count", 0):
        strategies = enabled_strategies(args)
        if not strategies:
            raise ValueError("请至少启用一种混剪策略。")
        for strategy in strategies:
            if strategy_target(args, strategy) <= 0:
                strategy_name = "固定首尾" if strategy == 1 else "固定开头"
                raise ValueError(f"{strategy_name}策略的生成条数必须大于 0。")
        if 1 in strategies and args.middle_count <= 0:
            raise ValueError("固定首尾策略的中间片段数必须大于 0。")
        if 2 in strategies and args.body_count <= 0:
            raise ValueError("固定开头策略的主体片段数必须大于 0。")
    if args.min_duration <= 0 or args.max_duration <= 0:
        raise ValueError("最短和最长成片时长必须大于 0。")
    if args.min_duration > args.max_duration:
        raise ValueError("最短成片时长不能大于最长成片时长。")
    if args.min_clip_duration < 0 or args.drop_last_shorter_than < 0:
        raise ValueError("切片时长阈值不能为负数。")
    if args.min_sources <= 0:
        raise ValueError("最少来源数必须大于 0。")
    if not 0 < args.max_source_ratio <= 1:
        raise ValueError("单一来源最高占比必须大于 0 且不超过 1。")
    if args.max_attempts <= 0:
        raise ValueError("方案尝试次数必须大于 0。")


def enabled_strategies(args):
    enabled = []
    if getattr(args, "strategy1_enabled", True):
        enabled.append(1)
    if getattr(args, "strategy2_enabled", True):
        enabled.append(2)
    return enabled


def strategy_target(args, strategy):
    value = getattr(args, f"strategy{strategy}_count", None)
    return args.per_strategy if value is None else value


def validate_generation_feasibility(source_clips, all_middle, all_after_open, args):
    """在随机选片前排除数学上或素材数量上必然无解的参数。"""
    all_checks = [
        (1, args.middle_count + 2, args.middle_count, all_middle, 2),
        (2, args.body_count + 1, args.body_count, all_after_open, 1),
    ]
    strategies = enabled_strategies(args)
    checks = [check for check in all_checks if check[0] in strategies]
    available_sources = len(source_clips)
    errors = {}

    for strategy, slots, pick_count, pool, fixed_source_count in checks:
        strategy_errors = []
        if len(pool) < pick_count:
            strategy_errors.append(f"需要选择 {pick_count} 个片段，但素材池只有 {len(pool)} 个")
            errors[strategy] = strategy_errors
            continue
        max_distinct_sources = min(available_sources, pick_count + 1)
        if args.min_sources > max_distinct_sources:
            strategy_errors.append(
                f"当前结构最多只能容纳 {max_distinct_sources} 个来源，"
                f"无法满足至少 {args.min_sources} 个来源"
            )

        source_cap = math.floor(args.max_source_ratio * slots + 1e-9)
        if source_cap < fixed_source_count:
            strategy_errors.append(
                f"固定片段已占同一来源 {fixed_source_count}/{slots}，"
                f"超过单来源占比上限 {args.max_source_ratio:g}"
            )
        elif source_cap * available_sources < slots:
            strategy_errors.append(
                f"在单来源占比上限 {args.max_source_ratio:g} 下，"
                f"{available_sources} 个来源不足以填满 {slots} 个片段位置"
            )

        duration_possible = False
        for base_clips in source_clips.values():
            open_clip = next((clip for clip in base_clips if clip["role"] == "open"), base_clips[0])
            close_clip = next((clip for clip in reversed(base_clips) if clip["role"] == "close"), base_clips[-1])
            fixed = [open_clip, close_clip] if strategy == 1 else [open_clip]
            blocked = {clip_id(clip) for clip in fixed}
            durations = sorted(clip["duration"] for clip in pool if clip_id(clip) not in blocked)
            if len(durations) < pick_count:
                continue
            fixed_duration = sum(clip["duration"] for clip in fixed)
            shortest = fixed_duration + sum(durations[:pick_count])
            longest = fixed_duration + sum(durations[-pick_count:])
            if shortest <= args.max_duration and longest >= args.min_duration:
                duration_possible = True
                break
        if not duration_possible:
            strategy_errors.append(
                f"按当前片段数量组合后，时长无法落在 "
                f"{args.min_duration:g}–{args.max_duration:g} 秒"
            )
        if strategy_errors:
            errors[strategy] = strategy_errors

    if len(errors) == len(checks):
        details = "；".join(
            f"策略 {strategy}：{'，'.join(dict.fromkeys(reasons))}"
            for strategy, reasons in errors.items()
        )
        raise ValueError(f"混剪参数与当前素材不匹配：{details}。")
    return errors


def clean_previous_outputs(output_dir):
    for pattern in (
        "strategy1_fixed_open_close_*.mp4",
        "strategy2_fixed_open_free_body_*.mp4",
    ):
        for path in output_dir.glob(pattern):
            path.unlink()
    for file_name in ("manifest.json", "manifest.csv", "preview.html"):
        path = output_dir / file_name
        if path.exists():
            path.unlink()
    concat_lists = output_dir / "_concat_lists"
    if concat_lists.is_dir():
        shutil.rmtree(concat_lists)


def clean_stale_staging_dirs(output_dir):
    for path in output_dir.glob(".mix-staging-*"):
        if path.is_dir():
            shutil.rmtree(path)


def smart_sequence(rng, strategy, base, pool, args):
    fixed = [base[0], base[-1]] if strategy == 1 else [base[0]]
    duration = sum(c["duration"] for c in fixed)
    if duration >= args.max_duration:
        return None
    blocked = {c["path"] for c in fixed}
    groups = {}
    for clip in pool:
        if clip["path"] not in blocked:
            groups.setdefault(clip["source_id"], []).append(clip)
    for group in groups.values():
        rng.shuffle(group)

    # 优先补足用得少的来源，保留最近一次满足全部条件的前缀。
    counts = Counter(c["source_id"] for c in fixed)
    target = rng.uniform(args.min_duration, args.max_duration)
    body = []
    valid = 0
    while groups:
        source = min(groups, key=lambda key: (counts[key], rng.random()))
        clip = groups[source].pop()
        if not groups[source]:
            del groups[source]
        if round(duration + clip["duration"], 3) > args.max_duration:
            continue
        body.append(clip)
        duration += clip["duration"]
        counts[source] += 1
        if (round(duration, 3) >= args.min_duration and len(counts) >= args.min_sources
                and max(counts.values()) / (len(fixed) + len(body)) <= args.max_source_ratio):
            valid = len(body)
            if duration >= target:
                break
    if valid:
        return [fixed[0], *body[:valid], *fixed[1:]]
    return None


def plan_smart(rng, bases, middle, after_open, args):
    plans = {1: [], 2: []}
    seen = set()
    # 目标条数很大、素材不足时，连续多轮没有新方案就停止。
    last_success = -1
    stall_limit = max(2 * len(bases), args.max_attempts)
    for attempt in range(args.auto_mix_count * args.max_attempts):
        if attempt - last_success > stall_limit:
            break
        strategy = 1 + attempt % 2
        base = bases[(attempt // 2) % len(bases)]
        pool = middle if strategy == 1 else after_open
        sequence = smart_sequence(rng, strategy, base, pool, args)
        if sequence_rejection_reason(sequence, seen, args.min_duration, args.max_duration,
                                     args.min_sources, args.max_source_ratio):
            continue
        seen.add(sequence_key(sequence))
        last_success = attempt
        plans[strategy].append(sequence)
        if len(seen) == args.auto_mix_count:
            break
    if len(seen) < args.auto_mix_count:
        log(f"warning: 智能混剪只找到 {len(seen)}/{args.auto_mix_count} 条符合条件的组合。")
    return plans


def mix_from_args(args):
    validate_mix_args(args)
    automatic = getattr(args, "auto_mix_count", 0)
    strategies = [] if automatic else enabled_strategies(args)
    requested_by_strategy = {
        strategy: strategy_target(args, strategy)
        for strategy in strategies
    }
    requested_total = automatic or sum(requested_by_strategy.values())
    log(f"mix_requested: {requested_total}")
    if not automatic:
        log(f"strategy1_requested: {requested_by_strategy.get(1, 0)}")
        log(f"strategy2_requested: {requested_by_strategy.get(2, 0)}")
    rng = random.Random(args.seed)
    sources = expand_sources(args.sources)
    log(f"混剪素材目录：{len(sources)} 个")
    source_clips = load_usable_sources(
        sources,
        args.min_clip_duration,
        args.drop_last_shorter_than,
        args.min_sources,
    )
    source_name_counts = Counter(clips[0]["source"] for clips in source_clips.values())
    for source_dir, clips in source_clips.items():
        source_name = clips[0]["source"]
        if source_name_counts[source_name] > 1:
            suffix = source_dir.name.rsplit("_", 1)[-1]
            for clip in clips:
                clip["source"] = f"{source_name} [{suffix}]"

    all_middle = [clip for clips in source_clips.values() for clip in clips if clip["role"] == "middle"]
    all_after_open = [clip for clips in source_clips.values() for clip in clips if clip["role"] != "open"]
    log(f"可用素材目录：{len(source_clips)} 个")
    log(f"可用切片素材：{sum(len(clips) for clips in source_clips.values())} 个")
    infeasible_strategies = {} if automatic else validate_generation_feasibility(
        source_clips,
        all_middle,
        all_after_open,
        args,
    )

    output_dir = args.output.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    clean_stale_staging_dirs(output_dir)

    import concurrent.futures

    # 串行选组合：共享 seen 集合和随机种子，保证去重和结果可复现
    seen = set()
    base_items = list(source_clips.items())
    jobs = []
    plans = plan_smart(rng, list(source_clips.values()), all_middle, all_after_open, args) if automatic else {}
    for strategy in strategies:
        strategy_name = "固定首尾" if strategy == 1 else "固定开头"
        if strategy in infeasible_strategies:
            reason = "，".join(infeasible_strategies[strategy])
            log(f"warning: 跳过“{strategy_name}”策略：{reason}。")
            continue
        created = 0
        attempts = 0
        rejections = Counter()
        target_count = requested_by_strategy[strategy]
        attempt_limit = target_count * args.max_attempts
        log(f"正在生成“{strategy_name}”混剪方案，目标 {target_count} 条")
        while created < target_count and attempts < attempt_limit:
            source, base_clips = base_items[attempts % len(base_items)]
            attempts += 1
            sequence = build_sequence(
                rng,
                strategy,
                base_clips,
                all_middle,
                all_after_open,
                args.middle_count,
                args.body_count,
                args,
            )
            reason = sequence_rejection_reason(
                sequence,
                seen,
                args.min_duration,
                args.max_duration,
                args.min_sources,
                args.max_source_ratio,
            )
            if reason:
                rejections[reason] += 1
                continue
            created += 1
            seen.add(sequence_key(sequence))
            plans.setdefault(strategy, []).append(sequence)

        if created < target_count:
            log(f"warning: “{strategy_name}”策略只生成了 {created}/{target_count} 条。")
            if rejections:
                log(f"warning: 未通过条件的主要原因：{rejection_summary(rejections)}。")

    for strategy, sequences in plans.items():
        target_count = len(sequences) if automatic else requested_by_strategy[strategy]
        for created, sequence in enumerate(sequences, 1):
            source_name = sequence[0]["source"]
            source_file_name = slugify(source_name)
            label = "strategy1_fixed_open_close" if strategy == 1 else "strategy2_fixed_open_free_body"
            output_path = output_dir / f"{label}_{created:02d}_{source_file_name}.mp4"
            jobs.append((strategy, created, target_count, source_name, sequence, output_path))

    if not jobs:
        raise ValueError(
            "没有找到可用混剪方案，请根据上方统计放宽成片时长、最少来源数或单来源占比。"
        )
    log(f"方案生成完成，共 {len(jobs)} 条，开始并行渲染")

    manifest = []
    staged_outputs = []
    with tempfile.TemporaryDirectory(prefix=".mix-staging-", dir=output_dir) as tmp:
        work_dir = Path(tmp)
        job_indexes = {job[-1]: index for index, job in enumerate(jobs, start=1)}

        def render_job(job):
            strategy, created, per_strategy, source_name, sequence, output_path = job
            strategy_name = "固定首尾" if strategy == 1 else "固定开头"
            staged_path = work_dir / output_path.name
            job_index = job_indexes[output_path]
            log(f"正在导出“{strategy_name}”混剪：{created}/{per_strategy}，来源《{source_name}》")
            render_mix(
                sequence,
                staged_path,
                work_dir,
                args.encoder,
                args.quality,
                lambda percent: log(f"mix_progress: {job_index}/{len(jobs)} {percent}"),
            )
            row = manifest_row(staged_path, strategy, source_name, sequence)
            row["file"] = str(output_path)
            log(f"混剪导出完成：{output_path.name}")
            return row, staged_path, output_path

        workers = recommended_worker_count(args.encoder, args.quality, len(jobs))
        log(f"混剪渲染并行度：{workers}")
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            rendered = list(executor.map(render_job, jobs))

        manifest = [item[0] for item in rendered]
        staged_outputs = [(item[1], item[2]) for item in rendered]
        clean_previous_outputs(output_dir)
        for staged_path, output_path in staged_outputs:
            staged_path.replace(output_path)

    write_json(output_dir / "manifest.json", manifest)
    write_csv(output_dir / "manifest.csv", MANIFEST_FIELDS, [csv_row(item) for item in manifest])
    log(f"mix_generated: {len(manifest)}")
    generated_by_strategy = Counter(job[0] for job in jobs)
    log(f"strategy1_generated: {generated_by_strategy.get(1, 0)}")
    log(f"strategy2_generated: {generated_by_strategy.get(2, 0)}")
    log(f"混剪输出目录：{output_dir}")
    log(f"混剪完成：共 {len(manifest)} 条视频")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Generate mixed videos from shot clips.")
    parser.add_argument("sources", nargs="+", type=Path, help="Shot directories, or a parent directory of shot dirs.")
    parser.add_argument("-o", "--output", type=Path, default=Path("mixed_videos"))
    parser.add_argument("--auto-mix-count", type=int, default=0)
    parser.add_argument("--per-strategy", type=int, default=8, help="Videos per strategy.")
    parser.add_argument("--strategy1-enabled", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--strategy2-enabled", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--strategy1-count", type=int)
    parser.add_argument("--strategy2-count", type=int)
    parser.add_argument("--middle-count", type=int, default=3, help="Middle clips for strategy 1.")
    parser.add_argument("--body-count", type=int, default=4, help="Clips after opening for strategy 2.")
    parser.add_argument("--min-duration", type=float, default=16.0)
    parser.add_argument("--max-duration", type=float, default=32.0)
    parser.add_argument("--min-clip-duration", type=float, default=1.2)
    parser.add_argument("--drop-last-shorter-than", type=float, default=1.2)
    parser.add_argument("--min-sources", type=int, default=2)
    parser.add_argument("--max-source-ratio", type=float, default=0.75)
    parser.add_argument("--max-attempts", type=int, default=100)
    parser.add_argument("--encoder", default="auto", choices=["auto", "libx264", "h264_videotoolbox", "h264_nvenc", "h264_qsv", "h264_amf"])
    parser.add_argument("--quality", default="balanced", choices=["fast", "balanced", "quality"])
    parser.add_argument("--seed", type=int, default=20260626)
    from delivery import add_output_options
    add_output_options(parser)
    return parser.parse_args(argv)


def main():
    from delivery import Delivery, work_area

    args = parse_args()
    delivery = Delivery(args.output, args)
    with work_area(args) as work:
        args.output = Path(work)
        mix_from_args(args)
        delivery.results(args.output)


if __name__ == "__main__":
    main()
