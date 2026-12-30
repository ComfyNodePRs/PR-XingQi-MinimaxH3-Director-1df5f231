"""Execution engine behind the XingQiHanTu-Director studio node.

The engine turns a validated plan into finished frames + audio by driving the
stock ComfyUI MiniMax H3 nodes (conditioning, sigma shift, sampling, AV decode)
segment by segment.  It owns caching, continuity between segments, optional
source-video rewriting and the report.
"""

from __future__ import annotations

import gc
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field

import torch
import torch.nn.functional as F

import comfy.model_management
import comfy.sample
import nodes as comfy_nodes

from . import grid, media
from . import resolution as res_mod
from .cache import SegmentCache
from .schema import (
    MODE_FIRST,
    MODE_FIRST_LAST,
    MODE_REWRITE,
    MODE_SUBJECT,
    MODE_SUBJECT_REWRITE,
    MODE_TEXT,
    MODE_TITLES,
    PlanError,
    REWRITE_MODES,
    STILL_MODES,
    SUBJECT_MODES,
    effective_prompt,
    effective_seed,
)

LOG = logging.getLogger("XingQi.H3")
SCHEMA_KEY = "xq-h3-director-v1"
AUDIO_SR = 32000


class WeaveError(RuntimeError):
    """Runtime failure with a message meant to be shown to the user."""


def _official():
    try:
        import comfy_extras.nodes_minimax_h3 as h3
        return h3
    except Exception as exc:  # pragma: no cover
        raise WeaveError(
            "当前 ComfyUI 缺少官方 MiniMax H3 节点（comfy_extras.nodes_minimax_h3）。"
            "请把 ComfyUI 升级到内置 MiniMax H3 支持的版本后重启。"
        ) from exc


def _audio_nodes():
    try:
        import comfy_extras.nodes_audio as na
        return na
    except Exception as exc:  # pragma: no cover
        raise WeaveError("当前 ComfyUI 缺少官方音频解码节点（comfy_extras.nodes_audio）") from exc


def release_vram() -> None:
    """Unload models and flush the CUDA cache."""
    gc.collect()
    try:
        comfy.model_management.unload_all_models()
    except Exception:
        pass
    try:
        comfy.model_management.soft_empty_cache()
    except Exception:
        pass
    gc.collect()


def parse_run_list(text) -> tuple[int, ...]:
    """Parse '2,4' / '2-4' / '1 3' into a sorted tuple of 1-based indexes."""
    s = str(text or "").strip()
    if not s:
        return ()
    out: set[int] = set()
    for tok in re.split(r"[,，;；\s]+", s):
        if not tok:
            continue
        m = re.fullmatch(r"(\d+)\s*[-~–—]\s*(\d+)", tok)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > b:
                a, b = b, a
            out.update(range(a, b + 1))
            continue
        if tok.isdigit():
            out.add(int(tok))
            continue
        raise PlanError(f"运行列表无法识别：{tok!r}（示例：2 或 2,4 或 2-4）")
    return tuple(sorted(x for x in out if x > 0))


def _tsig(t) -> list | None:
    if not isinstance(t, torch.Tensor):
        return None
    flat = t.detach().float().reshape(-1)
    step = max(1, flat.numel() // 4096)
    sample = flat[::step][:4096]
    return [list(t.shape), round(float(sample.sum()), 3), round(float(sample.abs().max()), 5)]


@dataclass
class WeaveOptions:
    width: int = 864
    height: int = 480
    fps: float = 24.0            # output frame rate (24 = H3 native)
    resolution: str = res_mod.DEFAULT_RESOLUTION
    aspect: str = res_mod.DEFAULT_ASPECT
    seed: int = 0
    steps: int = 25
    cfg: float = 1.0
    sampler: str = "res_multistep"
    scheduler: str = "simple"
    shift_video: float = 12.0
    shift_audio: float = 3.0
    ref_edge: int = 1024
    continuity: str = "anchor"      # "anchor" (pinned seam) | "slack" (loosened seam)
    context: int = 22
    slack: float = 0.0
    keep_tail: bool = True
    run_mode: str = "all"           # "all" = whole film in one run | "segment" = step-by-step
    run_list: str = ""
    release_between: bool = True
    release_before_decode: bool = False
    cache_name: str = ""
    cache_on: bool = True
    sigmas: object = None           # list[float] | None
    node_id: str = "0"


@dataclass
class WeaveResult:
    images: torch.Tensor
    audio: dict
    fps: float
    frame_count: int
    source_frames: torch.Tensor
    storyboard: torch.Tensor
    report: str


class WeaveEngine:
    def __init__(self, model, video_vae, audio_vae, clip, opts: WeaveOptions, progress=None):
        self.model = model
        self.video_vae = video_vae
        self.audio_vae = audio_vae
        self.clip = clip
        self.opts = opts
        self.w = grid.snap_dim(opts.width)
        self.h = grid.snap_dim(opts.height)
        self.fps = float(opts.fps) if opts.fps and float(opts.fps) > 0 else 24.0
        self.native_fps = float(grid.DEFAULT_FPS)
        self._progress = progress
        self._shifted_models: dict[tuple[float, float], object] = {}
        self._cache = SegmentCache(opts.cache_name, opts.node_id) if opts.cache_on else None
        self._total = 1
        self._done = 0

    # ------------------------------------------------------------------ utils
    def _tick(self, n: int = 1) -> None:
        self._done += n
        if self._progress is not None:
            try:
                self._progress(min(self._done, self._total), self._total)
            except Exception:
                pass

    def _model_sig(self) -> str:
        m = self.model
        inner = getattr(m, "model", m)
        cls = type(inner).__name__
        try:
            dtype = str(m.model_dtype())
        except Exception:
            dtype = ""
        name = getattr(m, "model_name", "") or getattr(inner, "model_name", "") or ""
        return f"{name}:{cls}:{dtype}"

    def _shifted(self, sv: float, sa: float):
        key = (round(float(sv), 4), round(float(sa), 4))
        if key not in self._shifted_models:
            h3 = _official()
            self._shifted_models[key] = h3.MiniMaxH3SigmaShift.execute(self.model, key[0], key[1])[0]
        return self._shifted_models[key]

    # ------------------------------------------------------------ plan -> spec
    def _spec_for(self, seg: dict, shared: dict, ctx: int, seconds: float | None = None) -> dict:
        o = self.opts
        mode = seg["mode"]
        secs = float(seconds) if seconds is not None else float(seg["seconds"])
        desired = grid.frames_for_seconds(secs, self.native_fps)
        spec = {
            "index": seg["index"],
            "seg": seg,
            "shared": shared,
            "mode": mode,
            "seconds": secs,
            "desired": desired,
            "ctx": 0,
            "anchor": 0,
            "slack": 0.0,
            "sample": desired,
            "linked": False,
            "prompt": effective_prompt(shared, seg),
        }
        assets = seg.get("assets") or {}
        has_still = bool(seg.get("first") or seg.get("last")
                         or assets.get("first") is not None or assets.get("last") is not None)
        want_link = bool(seg.get("link", True)) and seg["index"] > 1
        if want_link and mode in STILL_MODES and has_still:
            raise PlanError(
                f"第 {seg['index']} 镜：自带首/尾帧的镜头不能再接续上一镜，"
                "请关闭该镜的「接续」或清空首/尾帧"
            )
        if want_link:
            slack = seg.get("slack")
            if slack is None:
                slack = o.slack
            slack = 0.0 if o.continuity == "anchor" else float(slack)
            spec["linked"] = True
            spec["slack"] = slack
            spec["ctx"] = ctx
            spec["anchor"] = grid.anchor_frames(ctx, slack)
            spec["sample"] = grid.snap_frames(desired + ctx)
        return spec

    def _asset_stamps(self, spec: dict) -> dict:
        seg = spec["seg"]
        shared = spec["shared"]
        assets = seg.get("assets") or {}
        mode = spec["mode"]
        if assets:
            return {
                "a_first": _tsig(assets.get("first")),
                "a_last": _tsig(assets.get("last")),
                "a_img": [_tsig(t) for t in (assets.get("images") or [])],
                "a_vid": [_tsig(t) for t in (assets.get("videos") or [])],
                "a_va": [_tsig(a["waveform"]) if a else None for a in (assets.get("video_audios") or [])],
                "a_aud": [_tsig(a["waveform"]) if a else None for a in (assets.get("audios") or [])],
            }
        out = {
            "first": media.file_stamp(seg.get("first", "")) if mode in STILL_MODES else "",
            "last": media.file_stamp(seg.get("last", "")) if mode in STILL_MODES else "",
        }
        if mode in SUBJECT_MODES:
            imgs = list(shared["images"]) + list(seg["refs"]["images"])
            vids = list(shared["videos"]) + list(seg["refs"]["videos"])
            va = list(shared["video_audios"]) + list(seg["refs"]["video_audios"])
            auds = list(shared["audios"]) + list(seg["refs"]["audios"])
            out["imgs"] = [media.file_stamp(n) for n in imgs]
            out["vids"] = [media.file_stamp(n) for n in vids]
            out["vaud"] = [media.file_stamp(n) if n else "" for n in va[: len(vids)]]
            out["auds"] = [media.file_stamp(n) for n in auds]
            out["refsize"] = shared["ref_image_size"]
        if mode in REWRITE_MODES:
            s = seg["source"]
            out["src"] = [media.file_stamp(s["file"]), round(s["start"], 3), round(s["end"], 3), s["audio"]]
        return out

    def _key_for(self, spec: dict, prev_key: str) -> str:
        o = self.opts
        payload = {
            "k": SCHEMA_KEY,
            "mode": spec["mode"],
            "w": self.w,
            "h": self.h,
            "fps": round(self.native_fps, 4),
            "seed": int(spec["seed"]),
            "steps": int(o.steps),
            "cfg": round(float(o.cfg), 4),
            "sampler": o.sampler,
            "scheduler": o.scheduler,
            "sv": round(float(o.shift_video), 4),
            "sa": round(float(o.shift_audio), 4),
            "desired": spec["desired"],
            "sample": spec["sample"],
            "ctx": spec["ctx"],
            "anchor": spec["anchor"],
            "linked": spec["linked"],
            "keep_tail": bool(o.keep_tail),
            "prompt": spec["prompt"],
            "sigmas": [round(float(v), 5) for v in o.sigmas] if o.sigmas is not None else None,
            "model": self._model_sig(),
            "ref_edge": int(o.ref_edge),
            "assets": self._asset_stamps(spec),
            "prev": prev_key if spec["linked"] else "",
        }
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
        return hashlib.sha1(blob).hexdigest()[:24]

    # -------------------------------------------------------------- assets io
    def _still(self, seg: dict, assets: dict, key: str):
        if assets.get(key) is not None:
            return assets[key]
        name = seg.get(key)
        if not name:
            return None
        return media.load_image(name, edge=0)

    def _collect_refs(self, spec: dict) -> dict:
        seg = spec["seg"]
        shared = spec["shared"]
        mode = spec["mode"]
        o = self.opts
        assets = seg.get("assets") or {}
        idx = spec["index"]
        images: list = []
        videos: list = []
        vaud: list = []
        auds: list = []

        if assets:
            images = list(assets.get("images") or [])
            videos = list(assets.get("videos") or [])
            vaud = list(assets.get("video_audios") or [])
            auds = list(assets.get("audios") or [])
        else:
            for nm in list(shared["images"]) + list(seg["refs"]["images"]):
                images.append(media.load_image(nm, edge=o.ref_edge))
            for nm in list(shared["videos"]) + list(seg["refs"]["videos"]):
                videos.append(media.load_ref_video(nm, fps=self.native_fps, edge=o.ref_edge))
            for nm in list(shared["video_audios"]) + list(seg["refs"]["video_audios"]):
                vaud.append(media.load_ref_audio(nm) if nm else None)
            for nm in list(shared["audios"]) + list(seg["refs"]["audios"]):
                auds.append(media.load_ref_audio(nm))

        if mode in REWRITE_MODES:
            src = seg["source"]
            if not src["file"]:
                raise WeaveError(f"第 {idx} 镜：改写模式需要源视频文件")
            end = src["end"] if src["end"] > src["start"] + 0.1 else src["start"] + float(spec["seconds"])
            span = end - src["start"]
            if span > 15.5:
                raise WeaveError(f"第 {idx} 镜：源视频窗口 {span:.1f}s 超过 15s 上限，请缩短 source.end-start")
            frames = spec.get("_src_frames")
            if frames is None:
                frames = media.load_video_frames(src["file"], fps=self.native_fps, start=src["start"], end=end, edge=o.ref_edge)
                spec["_src_frames"] = frames
            videos = [frames] + videos
            vaud = [""] + vaud

        if len(images) > 9:
            raise WeaveError(f"第 {idx} 镜：参考图共 {len(images)} 张，超过上限 9 张（公共 + 镜头）")
        if len(videos) > 3:
            raise WeaveError(f"第 {idx} 镜：参考视频共 {len(videos)} 段，超过上限 3 段（改写模式的源视频占第 1 段）")
        if len(auds) > 3:
            raise WeaveError(f"第 {idx} 镜：参考音频共 {len(auds)} 条，超过上限 3 条")
        while len(vaud) < len(videos):
            vaud.append(None)

        ref_images = {f"ref_image_{j}": t for j, t in enumerate(images, start=1)}
        ref_videos = {f"ref_video_{j}": t for j, t in enumerate(videos, start=1)}
        ref_va = {}
        for j, a in enumerate(vaud[: len(videos)], start=1):
            if a:
                ref_va[f"ref_video_audio_{j}"] = a
        ref_auds = {f"ref_audio_{j}": a for j, a in enumerate(auds, start=1)}
        return {
            "ref_image_size": shared["ref_image_size"] if mode in SUBJECT_MODES else "match",
            "images": ref_images,
            "videos": ref_videos,
            "video_audios": ref_va,
            "audios": ref_auds,
            "counts": (len(images), len(videos), len(auds)),
        }

    # --------------------------------------------------------------- execution
    def _generate(self, spec: dict, prev_tail: dict | None):
        h3 = _official()
        o = self.opts
        seg = spec["seg"]
        mode = spec["mode"]
        assets = seg.get("assets") or {}
        W, H, fps = self.w, self.h, self.native_fps
        idx = spec["index"]
        prompt = spec["prompt"]
        if not prompt.strip():
            raise WeaveError(f"第 {idx} 镜提示词为空：请在计划里为该镜填写 prompt（或填写公共提示词）")
        sample_frames = int(spec["sample"])

        # 纯文成片（t2va）与首帧/首尾定框共用官方 MiniMaxH3ImageToVideo（fl2va），
        # 只有主体参考/改写类才走 MiniMaxH3ReferenceToVideo（ref2va）。
        if mode in STILL_MODES or mode == MODE_TEXT:
            first = self._still(seg, assets, "first")
            last = self._still(seg, assets, "last")
            if first is not None and first.shape[0] > 1:
                first = first[:1]
            if last is not None and last.shape[0] > 1:
                last = last[:1]
            out = h3.MiniMaxH3ImageToVideo.execute(self.clip, self.video_vae, prompt, W, H, sample_frames, first, last)
            cond, latent = out[0], out[1]
        else:
            refs = self._collect_refs(spec)
            out = h3.MiniMaxH3ReferenceToVideo.execute(
                clip=self.clip,
                prompt=prompt,
                width=W,
                height=H,
                length=sample_frames,
                ref_image_size=refs["ref_image_size"],
                vae=self.video_vae,
                audio_vae=self.audio_vae,
                ref_images=refs["images"],
                ref_videos=refs["videos"],
                ref_video_audios=refs["video_audios"],
                ref_audios=refs["audios"],
            )
            cond, latent = out[0], out[1]

        if spec["linked"] and spec["anchor"] > 0:
            if prev_tail is None:
                raise WeaveError(f"第 {idx} 镜需要接续上一镜，但上一镜没有可用结果")
            a = int(spec["anchor"])
            tail_frames = prev_tail["frames"][-a:].to(torch.float32)
            kwargs = {
                "positive": cond,
                "latent": latent,
                "frame_idx": 0,
                "vae": self.video_vae,
                "audio_vae": self.audio_vae,
                "image": tail_frames,
            }
            if a >= 5:
                kwargs["audio"] = self._tail_audio(prev_tail["audio"], a)
            cond = h3.MiniMaxH3AddGuide.execute(**kwargs)[0]

        model = self._shifted(o.shift_video, o.shift_audio)
        if abs(float(o.cfg) - 1.0) > 1e-6:
            neg = comfy_nodes.ConditioningZeroOut().zero_out(cond)[0]
        else:
            neg = cond

        seed = int(spec["seed"]) % (2 ** 63 - 1)
        noise = comfy.sample.prepare_noise(latent["samples"], seed)
        sig_t = None
        if o.sigmas is not None:
            sig_t = torch.tensor([float(v) for v in o.sigmas], dtype=torch.float32)

        def _cb(step, x0, x, total_steps=None):
            self._tick(1)

        samples = comfy.sample.sample(
            model,
            noise,
            int(o.steps),
            float(o.cfg),
            o.sampler,
            o.scheduler,
            cond,
            neg,
            latent_image=latent["samples"],
            denoise=1.0,
            callback=_cb,
            disable_pbar=True,
            seed=seed,
            sigmas=sig_t,
        )
        lat = {"samples": samples}

        if o.release_before_decode:
            release_vram()
        images = comfy_nodes.VAEDecode().decode(self.video_vae, lat)[0]
        aud = _audio_nodes().VAEDecodeAudio.execute(self.audio_vae, lat)[0]
        wav = aud["waveform"].detach().float().cpu()
        sr = int(aud.get("sample_rate", AUDIO_SR))
        images = images.detach().float().cpu().clamp(0.0, 1.0)
        wav = wav.reshape(1, -1, wav.shape[-1]) if wav.ndim == 2 else wav

        images, wav = self._trim(spec, images, wav, sr)

        if mode in REWRITE_MODES:
            policy = seg["source"]["audio"]
            if policy == "source":
                src = seg["source"]
                need = int(round(images.shape[0] / fps * sr))
                src_wav = media.decode_audio(src["file"], sr=sr, start=src["start"], duration=images.shape[0] / fps)
                wav = media.fit_audio_length(src_wav, need)
            elif policy == "mute":
                wav = torch.zeros_like(wav)

        if o.release_between:
            release_vram()
        return images, wav, sr

    def _tail_audio(self, prev_audio: dict, frames: int) -> dict:
        wav = prev_audio["waveform"]
        sr = int(prev_audio["sample_rate"])
        n = int(round(frames / self.native_fps * sr))
        cut = wav[..., max(0, wav.shape[-1] - n):]
        return {"waveform": cut.contiguous(), "sample_rate": sr}

    def _trim(self, spec: dict, images: torch.Tensor, wav: torch.Tensor, sr: int):
        fps = self.native_fps
        if spec["linked"] and spec["ctx"] > 0:
            cut = int(spec["ctx"])
            images = images[cut:]
            wav = wav[..., int(round(cut / fps * sr)):]
        keep_extra = spec["linked"] and bool(self.opts.keep_tail)
        if not keep_extra and images.shape[0] > spec["desired"]:
            images = images[: spec["desired"]]
            wav = wav[..., : int(round(spec["desired"] / fps * sr))]
        wav = media.fit_audio_length(wav, int(round(images.shape[0] / fps * sr)))
        return images.contiguous(), wav.contiguous()

    def _source_for(self, spec: dict, images: torch.Tensor) -> torch.Tensor:
        if spec["mode"] not in REWRITE_MODES:
            return images
        seg = spec["seg"]
        src = seg["source"]
        try:
            frames = spec.get("_src_frames")
            if frames is None:
                end = src["end"] if src["end"] > src["start"] + 0.1 else src["start"] + float(spec["seconds"])
                frames = media.load_video_frames(src["file"], fps=self.native_fps, start=src["start"], end=end, edge=self.opts.ref_edge)
                spec["_src_frames"] = frames
            frames = media.stretch_frames(frames, self.w, self.h)
            return media.resample_batch(frames, int(images.shape[0]))
        except Exception as exc:
            LOG.warning("source frames unavailable for segment %s: %s", spec["index"], exc)
            return images

    def _storyboard(self, firsts: list[torch.Tensor], height: int = 192) -> torch.Tensor:
        thumbs = []
        for f in firsts:
            h, w = int(f.shape[1]), int(f.shape[2])
            nw = max(16, int(round(w * height / h / 32)) * 32)
            x = f[:1, :, :, :3].permute(0, 3, 1, 2)
            x = F.interpolate(x, size=(height, nw), mode="bilinear", align_corners=False)
            thumbs.append(x.permute(0, 2, 3, 1).clamp(0.0, 1.0))
        return torch.cat(thumbs, dim=2)

    # --------------------------------------------------------------------- run
    def _prev_missing_message(self, spec: dict) -> str:
        i = spec["index"]
        prev = i - 1
        if self.opts.run_mode == "segment":
            return (
                f"第 {i} 镜要接续第 {prev} 镜，但第 {prev} 镜还没有生成。"
                f"请先在「run_list」里填 {prev} 生成第 {prev} 镜（或把 {prev},{i} 一起填上），"
                f"也可以关闭第 {i} 镜的「接续上一镜」。"
            )
        return (
            f"第 {i} 镜要接续第 {prev} 镜，但第 {prev} 镜既没运行也没有可用缓存。"
            "请把上一镜一起选入运行列表，或先完整运行一次。"
        )

    def run(self, plan: dict) -> WeaveResult:
        t0 = time.time()
        o = self.opts
        fps = self.fps
        native = self.native_fps
        shared = plan["shared"]
        segs = plan["segments"]
        warns = list(plan.get("warnings") or [])
        ctx = grid.nearest_clip_length(o.context)
        run_set = parse_run_list(o.run_list)
        segment_mode = (o.run_mode == "segment")

        specs: list[dict] = []
        prev_key = ""
        for seg in segs:
            spec = self._spec_for(seg, shared, ctx)
            spec["seed"] = effective_seed(o.seed, seg)
            spec["key"] = self._key_for(spec, prev_key)
            prev_key = spec["key"]
            specs.append(spec)

        def _selected(index: int) -> bool:
            if segment_mode:
                return index in run_set
            return (not run_set) or (index in run_set)

        active = [s for s in specs if _selected(s["index"])]
        self._total = max(1, sum(max(1, int(o.steps)) for s in active))
        self._done = 0

        lines: list[str] = []
        lines.append("XingQiHanTu-Director 运行报告")
        res_label = o.resolution or res_mod.DEFAULT_RESOLUTION
        asp_label = o.aspect or res_mod.DEFAULT_ASPECT
        fps_note = "" if abs(fps - native) < 1e-6 else "（由 24fps 原生帧重采样）"
        lines.append(
            f"画布 {self.w}×{self.h}（分辨率 {res_label} · 比例 {asp_label}）· 输出 {fps:g} fps{fps_note} · "
            f"{int(o.steps)} 步 · {o.sampler}/{o.scheduler} · "
            f"cfg {o.cfg:g} · shift 视频 {o.shift_video:g}/音频 {o.shift_audio:g}"
        )
        total_secs = sum(float(s["seconds"]) for s in specs)
        lines.append(
            "总时长 = 各镜设定时长相加：%s = %g s（每镜按 17k+5 帧网格对齐，成片通常略长）"
            % (" + ".join("%g" % float(s["seconds"]) for s in specs), total_secs)
        )
        lines.append(
            f"基础种子 {o.seed} · 接续方式 {('锚定续拍' if o.continuity == 'anchor' else '松锚重织')} · "
            f"上下文 {ctx} 帧 · 接缝松弛 {o.slack:g} · 保尾 {('开' if o.keep_tail else '关')}"
        )
        if segment_mode:
            run_label = "分段生成 · 本次生成第 %s 镜" % ",".join(map(str, run_set)) if run_set else "分段生成 · 不生成新镜头，只拼接已缓存镜头"
        else:
            run_label = "一次性生成整片（全部镜头）" if not run_set else "按镜重跑 · 第 %s 镜（其余用缓存）" % ",".join(map(str, run_set))
        lines.append(f"生成方式 {run_label} · 缓存目录 {self._cache.dir if self._cache else '关闭'}")
        for w in warns:
            lines.append(f"  ⚠ {w}")
        lines.append("—— 镜头明细 ——")

        results: list[dict | None] = []
        prev_tail = None
        for spec in specs:
            i = spec["index"]
            selected = _selected(i)
            t_seg = time.time()
            images = wav = None
            sr = 0
            status = ""
            if selected:
                hit = self._cache.load(spec["key"]) if (segment_mode and self._cache is not None) else None
                if hit is not None:
                    images, wav, sr = hit["images"], hit["wav"], hit["sr"]
                    status = "用缓存（已生成过，不重复占用显存）"
                else:
                    if spec["linked"] and prev_tail is None:
                        raise WeaveError(self._prev_missing_message(spec))
                    images, wav, sr = self._generate(spec, prev_tail)
                    if self._cache is not None:
                        try:
                            self._cache.save(spec["key"], images, wav, sr, meta={"index": i, "mode": spec["mode"]})
                        except Exception as exc:
                            LOG.warning("cache save failed: %s", exc)
                    status = "新生成"
            else:
                hit = self._cache.load(spec["key"]) if self._cache is not None else None
                if hit is not None:
                    images, wav, sr = hit["images"], hit["wav"], hit["sr"]
                    status = "用缓存"
                else:
                    status = "未生成（不在本次列表且无缓存）"

            if images is None:
                lines.append(f"  · 第 {i} 镜 [{MODE_TITLES[spec['mode']]}] 设定 {spec['seconds']:.2f}s · {status}")
                results.append(None)
                prev_tail = None
                continue

            src = self._source_for(spec, images)
            results.append({"images": images, "wav": wav, "sr": sr, "source": src})
            prev_tail = {"frames": images, "audio": media.audio_payload(wav, sr)}
            dur = images.shape[0] / native
            extra = int(images.shape[0] - spec["desired"])
            tail_note = f"（含接续余量 +{extra} 帧）" if extra > 0 else ""
            link_note = ""
            if spec["linked"]:
                link_note = f" · 接续：上下文 {spec['ctx']} 帧 / 实际锚定 {spec['anchor']} 帧"
            lines.append(
                f"  · 第 {i} 镜 [{MODE_TITLES[spec['mode']]}] 设定 {spec['seconds']:.2f}s · {spec['desired']}→{images.shape[0]} 帧 {dur:.2f}s{tail_note}"
                f"{link_note} · seed {spec['seed']} · {status} · {time.time() - t_seg:.1f}s"
            )

        alive = [r for r in results if r is not None]
        if not alive:
            if segment_mode:
                if run_set:
                    raise WeaveError(
                        "分段生成：第 %s 镜没有生成成功，也没有可用缓存，没有可输出的内容。" % ",".join(map(str, run_set))
                    )
                raise WeaveError(
                    "分段生成模式下还没有任何已生成的分段缓存：请先在「run_list」里填 1 后运行，生成第 1 镜。"
                )
            raise WeaveError("没有任何镜头被运行或命中缓存，没有可输出的内容。")

        sr = int(alive[0]["sr"])
        parts_img = []
        parts_wav = []
        for r in alive:
            parts_img.append(r["images"])
            need = int(round(r["images"].shape[0] / native * sr))
            parts_wav.append(media.fit_audio_length(r["wav"], need))
        images_cat = torch.cat(parts_img, dim=0).contiguous()
        wav_cat = torch.cat(parts_wav, dim=-1).contiguous()
        sources_cat = torch.cat([r["source"] for r in alive], dim=0).contiguous()
        boards = self._storyboard([r["images"][:1] for r in alive])
        native_frames = int(images_cat.shape[0])
        resampled = abs(fps - native) > 1e-6
        if resampled:
            out_n = max(1, int(round(native_frames * fps / native)))
            images_cat = media.resample_frames(images_cat, out_n)
            sources_cat = media.resample_frames(sources_cat, out_n)
        total_frames = int(images_cat.shape[0])

        missing = [s["index"] for s, r in zip(specs, results) if r is None]
        lines.append("—— 汇总 ——")
        if missing:
            lines.append(
                "分段进度：已就绪 %d/%d 镜（还缺第 %s 镜）· 当前输出是已生成部分的自动拼接；补齐缺失镜头后再运行，会自动拼接成完整长视频"
                % (len(alive), len(specs), "、".join(map(str, missing)))
            )
        else:
            lines.append("全部 %d 镜已就绪 · 已自动按镜头顺序拼接为完整长视频" % len(specs))
        dur_s = total_frames / fps
        resample_note = f"（{native_frames} 帧@24fps 原生帧重采样）" if resampled else ""
        lines.append(
            f"成片 {total_frames} 帧 · {dur_s:.2f}s @ {fps:g} fps{resample_note} · 音频 {wav_cat.shape[-1] / sr:.2f}s / {sr} Hz"
        )
        lines.append(f"总耗时 {time.time() - t0:.1f}s")
        report = "\n".join(lines)
        return WeaveResult(
            images=images_cat,
            audio=media.audio_payload(wav_cat, sr),
            fps=float(fps),
            frame_count=total_frames,
            source_frames=sources_cat,
            storyboard=boards,
            report=report,
        )
