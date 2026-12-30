"""Weave plan schema (the JSON stored in the studio's ``plan`` widget).

A plan is deliberately a plain JSON document so it can be produced by hand, by
a script, or by the on-node studio UI.  ``normalize_plan`` is the single place
that validates it and fills defaults; every other module consumes its output.
"""

from __future__ import annotations

import json

from . import grid

PLAN_VERSION = 1

MODE_TEXT = "text_only"
MODE_FIRST = "first_frame"
MODE_FIRST_LAST = "first_last"
MODE_SUBJECT = "subject_ref"
MODE_REWRITE = "video_rewrite"
MODE_SUBJECT_REWRITE = "subject_video_rewrite"

MODES = (MODE_TEXT, MODE_FIRST, MODE_FIRST_LAST, MODE_SUBJECT, MODE_REWRITE, MODE_SUBJECT_REWRITE)
PLAN_MODES = ("mixed",) + MODES

SUBJECT_MODES = (MODE_SUBJECT, MODE_REWRITE, MODE_SUBJECT_REWRITE)
REWRITE_MODES = (MODE_REWRITE, MODE_SUBJECT_REWRITE)
STILL_MODES = (MODE_FIRST, MODE_FIRST_LAST)

MODE_TITLES = {
    MODE_TEXT: "纯文成片",
    MODE_FIRST: "首帧引航",
    MODE_FIRST_LAST: "首尾定框",
    MODE_SUBJECT: "主体参考",
    MODE_REWRITE: "视频改写",
    MODE_SUBJECT_REWRITE: "参考改写",
    "mixed": "混合编排",
}

MAX_IMAGES = 9
MAX_VIDEOS = 3
MAX_AUDIOS = 3
MAX_SEGMENT_SECONDS = 15.0
MIN_SEGMENT_SECONDS = 0.2
AUDIO_POLICIES = ("generate", "source", "mute")
REF_IMAGE_SIZES = ("match", "max")


class PlanError(ValueError):
    """User-facing plan validation error (shown verbatim in the node report)."""


def empty_segment(mode: str = MODE_TEXT) -> dict:
    return {
        "mode": mode,
        "seconds": 5.0,
        "prompt": "",
        "first": "",
        "last": "",
        "refs": {"images": [], "videos": [], "video_audios": [], "audios": []},
        "source": {"file": "", "start": 0.0, "end": 0.0, "audio": "generate"},
        "link": True,
        "slack": None,
        "seed": None,
        "note": "",
    }


def empty_plan() -> dict:
    return {
        "v": PLAN_VERSION,
        "title": "",
        "mode": MODE_TEXT,
        "shared": {
            "prompt": "",
            "ref_image_size": "match",
            "images": [],
            "videos": [],
            "video_audios": [],
            "audios": [],
        },
        "segments": [empty_segment()],
    }


def parse_plan_text(text) -> dict:
    """Parse the ``plan`` widget string; empty text yields an empty plan."""
    if text is None:
        return empty_plan()
    if isinstance(text, dict):
        return text
    s = str(text).strip()
    if not s:
        return empty_plan()
    try:
        data = json.loads(s)
    except Exception as exc:
        raise PlanError(f"计划 JSON 解析失败：{exc}") from exc
    if not isinstance(data, dict):
        raise PlanError("计划 JSON 顶层必须是对象")
    return data


def _name_of(item) -> str:
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        return str(item.get("name", "") or "").strip()
    return ""


def _names(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, dict)):
        value = [value]
    out = []
    for item in value:
        nm = _name_of(item)
        if nm:
            out.append(nm)
    return out


def _num(value, default=None):
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int_or_none(value):
    if value is None or value == "":
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _bool(value, default=True):
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in ("0", "false", "no", "off", "")
    return bool(value)


def _norm_refs(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    return {
        "images": _names(raw.get("images")),
        "videos": _names(raw.get("videos")),
        "video_audios": _names(raw.get("video_audios")),
        "audios": _names(raw.get("audios")),
    }


def _norm_source(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    policy = str(raw.get("audio", "generate") or "generate").strip().lower()
    if policy not in AUDIO_POLICIES:
        policy = "generate"
    return {
        "file": _name_of(raw.get("file", raw.get("video", ""))),
        "start": max(0.0, _num(raw.get("start"), 0.0) or 0.0),
        "end": max(0.0, _num(raw.get("end"), 0.0) or 0.0),
        "audio": policy,
    }


def _norm_shared(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    ref_size = str(raw.get("ref_image_size", "match") or "match").strip().lower()
    if ref_size not in REF_IMAGE_SIZES:
        ref_size = "match"
    return {
        "prompt": str(raw.get("prompt", "") or ""),
        "ref_image_size": ref_size,
        "images": _names(raw.get("images")),
        "videos": _names(raw.get("videos")),
        "video_audios": _names(raw.get("video_audios")),
        "audios": _names(raw.get("audios")),
    }


def normalize_plan(raw: dict, external_segments: list[dict] | None = None) -> dict:
    """Validate a plan and return a canonical copy with defaults filled in."""
    raw = raw if isinstance(raw, dict) else {}
    warnings: list[str] = []

    plan_mode = str(raw.get("mode", MODE_TEXT) or MODE_TEXT).strip().lower()
    if plan_mode not in PLAN_MODES:
        raise PlanError(f"未知的编排模式：{plan_mode!r}（可选：{', '.join(PLAN_MODES)}）")

    shared = _norm_shared(raw.get("shared"))
    for key, cap, label in (("images", MAX_IMAGES, "参考图"), ("videos", MAX_VIDEOS, "参考视频"),
                            ("audios", MAX_AUDIOS, "参考音频")):
        if len(shared[key]) > cap:
            raise PlanError(f"公共参数里的{label}有 {len(shared[key])} 个，超过上限 {cap}")

    raw_segments = raw.get("segments")
    if external_segments is not None:
        # Shot cards / decks take over the timeline, so an empty plan list is fine.
        if not isinstance(raw_segments, list):
            raw_segments = []
    else:
        if raw_segments is None:
            raw_segments = [empty_segment()]
        if not isinstance(raw_segments, list) or not raw_segments:
            raise PlanError("计划里至少需要 1 个镜头（segments 为空）")

    segments: list[dict] = []
    for i, rseg in enumerate(raw_segments, start=1):
        if not isinstance(rseg, dict):
            raise PlanError(f"第 {i} 镜的数据不是对象")
        if plan_mode == "mixed":
            mode = str(rseg.get("mode", MODE_TEXT) or MODE_TEXT).strip().lower()
            if mode not in MODES:
                raise PlanError(f"第 {i} 镜：未知镜头模式 {mode!r}")
        else:
            mode = plan_mode
        seconds = _num(rseg.get("seconds"), 5.0)
        if seconds is None:
            seconds = 5.0
        seconds = max(MIN_SEGMENT_SECONDS, min(MAX_SEGMENT_SECONDS, float(seconds)))
        if _num(rseg.get("seconds"), 5.0) and float(_num(rseg.get("seconds"), 5.0)) > MAX_SEGMENT_SECONDS:
            warnings.append(f"第 {i} 镜秒数被压到上限 {MAX_SEGMENT_SECONDS}s（H3 单次区间约 5–15s）")
        slack = rseg.get("slack")
        seg = {
            "index": i,
            "mode": mode,
            "seconds": float(seconds),
            "prompt": str(rseg.get("prompt", "") or ""),
            "first": _name_of(rseg.get("first", rseg.get("first_frame", ""))),
            "last": _name_of(rseg.get("last", rseg.get("last_frame", ""))),
            "refs": _norm_refs(rseg.get("refs")),
            "source": _norm_source(rseg.get("source")),
            "link": _bool(rseg.get("link"), True),
            "slack": None if slack is None or slack == "" else min(1.0, max(0.0, _num(slack, 0.0) or 0.0)),
            "seed": _int_or_none(rseg.get("seed")),
            "note": str(rseg.get("note", "") or ""),
            "assets": rseg.get("assets"),
        }
        segments.append(seg)

    if external_segments is not None:
        segments = []
        for i, item in enumerate(external_segments, start=1):
            seg = dict(item)
            seg["index"] = i
            segments.append(seg)

    for seg in segments:
        _validate_segment(seg, warnings, shared)

    return {
        "v": PLAN_VERSION,
        "title": str(raw.get("title", "") or ""),
        "mode": plan_mode,
        "shared": shared,
        "segments": segments,
        "warnings": warnings,
    }


def _validate_segment(seg: dict, warnings: list[str], shared: dict | None = None) -> None:
    i = seg.get("index", "?")
    mode = seg["mode"]
    if seg.get("assets"):
        # Assets handed over by external cards are already IMAGE/AUDIO tensors.
        return
    if mode == MODE_FIRST and not seg["first"]:
        raise PlanError(f"第 {i} 镜是「首帧引航」：必须指定首帧图 first")
    if mode == MODE_FIRST_LAST and not (seg["first"] or seg["last"]):
        raise PlanError(f"第 {i} 镜是「首尾定框」：首帧 first 和尾帧 last 至少要有一个")
    if mode in REWRITE_MODES and not seg["source"]["file"]:
        raise PlanError(f"第 {i} 镜是改写模式：必须指定源视频 source.file")
    if mode in (MODE_FIRST, MODE_FIRST_LAST) and (seg["refs"]["images"] or seg["refs"]["videos"] or seg["refs"]["audios"]):
        warnings.append(f"第 {i} 镜：定帧类模式不会使用参考素材（refs），已忽略")
    shared = shared or {}
    has_shared = any(shared.get(k) for k in ("images", "videos", "audios"))
    has_own = any(seg["refs"].get(k) for k in ("images", "videos", "audios"))
    if mode == MODE_SUBJECT and not has_shared and not has_own:
        warnings.append(f"第 {i} 镜：主体参考模式没有挂任何参考素材（公共或镜头），将仅按提示词生成")


def effective_prompt(shared: dict, seg: dict) -> str:
    """Shared prompt block is prepended to every segment prompt."""
    parts = [str(shared.get("prompt", "") or "").strip(), str(seg.get("prompt", "") or "").strip()]
    return "\n\n".join(p for p in parts if p)


def effective_seed(base_seed: int, seg: dict) -> int:
    if seg.get("seed") is not None and int(seg["seed"]) >= 0:
        return int(seg["seed"])
    return int(base_seed) + int(seg.get("index", 1)) - 1


def describe_seconds(frames: int, fps: float) -> str:
    return f"{grid.aligned_seconds(frames, fps):.2f}s"
