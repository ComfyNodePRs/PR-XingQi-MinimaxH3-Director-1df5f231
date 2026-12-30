"""The main studio node: XingQiHanTu-Director."""

from __future__ import annotations

import logging

import comfy.samplers
import comfy.utils

from . import media
from . import resolution as res_mod
from .engine import WeaveEngine, WeaveError, WeaveOptions
from .schema import PlanError, normalize_plan, parse_plan_text

LOG = logging.getLogger("XingQi.H3")

SEP = "｜"

MODE_CHOICES = [
    "mixed ｜ 混合编排（逐镜自选模式）",
    "text_only ｜ 纯文成片",
    "first_frame ｜ 首帧引航",
    "first_last ｜ 首尾定框",
    "subject_ref ｜ 主体参考",
    "video_rewrite ｜ 视频改写",
    "subject_video_rewrite ｜ 参考改写",
]

CONTINUITY_CHOICES = [
    "anchor ｜ 锚定续拍（接缝硬锁定）",
    "slack ｜ 松锚重织（按松弛度放开接缝）",
]

RUN_MODE_CHOICES = [
    "all ｜ 一次性生成整片（全部镜头）",
    "segment ｜ 分段生成（逐段/分批，最后自动拼接）",
]

STILL_CARD_MODES = ("text_only", "first_frame", "first_last")
SUBJECT_CARD_MODES = ("subject_ref",)


def _code(value: str, choices: list[str]) -> str:
    text = str(value or "")
    for item in choices:
        if text == item:
            return item.split(SEP)[0].strip()
    if SEP in text:
        return text.split(SEP)[0].strip()
    return text.strip().split(" ")[0] if text.strip() else ""


def _is_still_mode(mode: str) -> bool:
    return mode in ("text_only", "first_frame", "first_last")


class _Bar:
    """Thin adapter so the engine can report progress into ComfyUI's bar."""

    def __init__(self):
        self._pb = None
        try:
            self._pb = comfy.utils.ProgressBar(1)
        except Exception:
            self._pb = None

    def __call__(self, value: int, total: int) -> None:
        if self._pb is None:
            return
        try:
            self._pb.update_absolute(int(value), int(total))
        except Exception:
            pass


class XingQiH3Studio:
    """XingQiHanTu-Director: plan-driven multi-shot studio for MiniMax H3."""

    CATEGORY = "XingQi/MiniMax H3"
    FUNCTION = "weave"
    RETURN_TYPES = ("IMAGE", "AUDIO", "FLOAT", "INT", "IMAGE", "IMAGE", "STRING")
    RETURN_NAMES = ("frames", "sound", "fps", "frame_total", "timeline_raw", "storyboard", "report")
    OUTPUT_TOOLTIPS = (
        "成片帧序列，直接接 Create Video / Save Video。",
        "与画面同步的原生立体声音轨（32kHz）。",
        "输出帧率（24 为 H3 原生；25/30/60 由原生帧重采样，时长不变）。",
        "成片总帧数。",
        "时间轴原片：改写镜头为源视频画面，其余镜头与成片一致。",
        "分镜板：每个镜头的首帧拼成的一张横条图。",
        "运行报告：参数摘要、逐镜明细、警告与耗时。",
    )
    DESCRIPTION = (
        "XingQiHanTu-Director：把 MiniMax H3 的单段生成组织成一条可编排的时间线。"
        "支持纯文/首帧/首尾/主体参考/视频改写/参考改写/混合编排，带分辨率/比例/帧率设置、"
        "总时长=各镜时长相加、一次性整片或分段生成自动拼接、镜头接续、分段缓存、按镜重跑、分镜板与运行报告。"
        "无论输入图片/视频是什么比例和分辨率，成片都严格输出所选比例与分辨率对应的画布尺寸。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        samplers = list(comfy.samplers.KSampler.SAMPLERS)
        schedulers = list(comfy.samplers.KSampler.SCHEDULERS)
        return {
            "required": {
                "model": ("MODEL", {"tooltip": "H3 UNET。纯文/首帧/首尾 与 定帧镜头卡 用 fl2va；主体参考/改写 与 主体镜头卡 用 ref2va。"}),
                "video_vae": ("VAE", {"tooltip": "H3 视频 VAE（minimax_h3_video_vae_*）。"}),
                "audio_vae": ("VAE", {"tooltip": "H3 音频 VAE（minimax_h3_audio_vae_*）。每个镜头都靠它解码音轨。"}),
                "clip": ("CLIP", {"tooltip": "CLIPLoader 的 type 必须选 minimax（Qwen3-VL）。"}),
                "mode": (MODE_CHOICES, {"default": MODE_CHOICES[0], "tooltip": "编排模式。混合编排时每个镜头在规划面板里单独选；其它模式统一覆盖所有镜头。"}),
                "plan": ("STRING", {"default": "{}", "multiline": False, "tooltip": "织影计划 JSON。由节点内规划面板自动维护，一般不需要手改。"}),
                "resolution": (res_mod.RESOLUTION_CHOICES, {"default": res_mod.DEFAULT_RESOLUTION, "tooltip": "视频分辨率：0.2–2.0 档（每档括号里是 16:9 下的像素尺寸）。选好档位后再配合「视频比例」得到最终画布；面板顶部也能直接选。无论输入素材多大、什么比例，成片都严格输出这个画布尺寸。"}),
                "aspect": (res_mod.ASPECT_CHOICES, {"default": res_mod.DEFAULT_ASPECT, "tooltip": "视频比例：1:1 方形 / 2:3 竖幅照片 / 3:2 照片 / 3:4 竖幅标准 / 4:3 标准 / 9:16 竖幅宽屏 / 16:9 宽屏 / 21:9 超宽屏。宽高都会自动对齐 32 的倍数；面板顶部也能直接选。"}),
                "fps": (res_mod.FPS_CHOICES, {"default": res_mod.FPS_CHOICES[0], "tooltip": "视频帧率。H3 原生 24fps（推荐）；选 25/30/60 时成片由 24fps 原生帧重采样，时长不变、画面更顺滑（不会产生新的动作细节）。"}),
                "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFFFFFFFFFF, "control_after_generate": True, "tooltip": "基础种子。第 N 镜默认用 seed + N - 1，可在单镜里覆盖。"}),
                "steps": ("INT", {"default": 25, "min": 1, "max": 200, "tooltip": "采样步数。草稿 12–16，正式 20–25；接了 sigmas 时由 sigmas 决定步数。"}),
                "cfg": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 30.0, "step": 0.1, "tooltip": "官方默认 1.0（不做无分类器引导）。大于 1 时节点内部用零条件做反面提示。"}),
                "sampler": (samplers, {"default": "res_multistep", "tooltip": "官方模板默认 res_multistep。"}),
                "scheduler": (schedulers, {"default": "simple", "tooltip": "官方模板默认 simple。"}),
                "shift_video": ("FLOAT", {"default": 12.0, "min": 0.01, "max": 100.0, "step": 0.01, "tooltip": "视频流 shift（MiniMaxH3SigmaShift 默认 12）。"}),
                "shift_audio": ("FLOAT", {"default": 3.0, "min": 0.01, "max": 100.0, "step": 0.01, "tooltip": "音频流 shift（MiniMaxH3SigmaShift 默认 3）。"}),
                "ref_edge": ("INT", {"default": 1024, "min": 0, "max": 4096, "step": 32, "tooltip": "参考素材最长边上限（0=不限）。参考图/参考视频/源视频会先缩到这个边长以内再喂给模型。"}),
                "continuity": (CONTINUITY_CHOICES, {"default": CONTINUITY_CHOICES[0], "tooltip": "镜头接续方式。锚定续拍=把上一镜末段钉进本镜；松锚重织=按松弛度减少钉住的帧，给模型更多重画空间。"}),
                "context_frames": (["22", "39", "5", "56"], {"default": "22", "tooltip": "接续上下文帧数（上一镜末尾拿多少帧做锚）。22 帧≈0.92s 是推荐值。"}),
                "seam_slack": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.05, "tooltip": "接缝松弛度：0=钉住全部上下文帧；越大钉得越少；1.0=只钉上一镜最后一帧。仅在「松锚重织」下生效（单镜可覆盖）。"}),
                "keep_tail": ("BOOLEAN", {"default": True, "tooltip": "保留接续余量：开启时接续镜头会比时间轴略长（对齐网格留下的余量，约 0.5s），句尾不被裁掉；关闭则裁齐到该镜秒数。"}),
                "run_mode": (RUN_MODE_CHOICES, {"default": RUN_MODE_CHOICES[0], "tooltip": "生成方式。一次性生成整片 = 一次运行把全部镜头生成完并拼接（省事，但长片吃显存）；分段生成 = 每次只生成「run_list」里填的镜头，已生成的自动复用缓存，全部就绪后自动拼接成完整长视频（低显存电脑推荐）。"}),
                "run_list": ("STRING", {"default": "", "multiline": False, "tooltip": "镜头列表（示例：1 或 2 或 1-3 或 1,3）。分段生成时 = 本次要生成的镜头，留空 = 不生成新镜头、只拼接已有缓存；一次性生成整片时 = 留空全部重新生成，填编号则只重跑这些镜头、其余用缓存。最终总时长始终等于各镜时长相加。"}),
                "release_between": ("BOOLEAN", {"default": True, "tooltip": "每镜结束释放显存（卸载模型+清 CUDA 缓存）。长片更稳，但下一镜要重新加载权重。"}),
                "release_before_decode": ("BOOLEAN", {"default": False, "tooltip": "解码前释放显存。小显存显卡可开。"}),
                "cache_name": ("STRING", {"default": "", "multiline": False, "tooltip": "缓存目录标签：缓存落在 output/xingqi_h3_cache/<标签>_<节点id>/。留空只用节点 id；复制工作流后想隔离缓存就改个名。"}),
            },
            "optional": {
                "sigmas": ("SIGMAS", {"tooltip": "自定义噪声表：接了就用它代替 steps/scheduler。"}),
                "still_cards": ("XQ_CARD_DECK", {"tooltip": "定帧镜头卡 / 镜头叠（纯文、首帧引航、首尾定框）。接入后接管时间轴镜头。"}),
                "subject_cards": ("XQ_CARD_DECK", {"tooltip": "主体镜头卡 / 镜头叠（主体参考）。接入后接管时间轴镜头。"}),
            },
            "hidden": {
                "unique_id": "UNIQUE_ID",
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
            },
        }

    def weave(self, model, video_vae, audio_vae, clip, mode, plan, resolution, aspect, fps, seed, steps, cfg,
              sampler, scheduler, shift_video, shift_audio, ref_edge, continuity, context_frames, seam_slack,
              keep_tail, run_mode, run_list, release_between, release_before_decode, cache_name,
              sigmas=None, still_cards=None, subject_cards=None,
              unique_id=None, prompt=None, extra_pnginfo=None):
        mode_code = _code(mode, MODE_CHOICES)
        cont_code = _code(continuity, CONTINUITY_CHOICES)
        try:
            fps_code = _code(fps, res_mod.FPS_CHOICES)
            try:
                fps_value = float(fps_code)
            except (TypeError, ValueError):
                fps_value = 24.0
            if fps_value <= 0:
                fps_value = 24.0
            run_mode_code = _code(run_mode, RUN_MODE_CHOICES) or "all"
            if run_mode_code not in ("all", "segment"):
                run_mode_code = "all"
            canvas_w, canvas_h = res_mod.dims_for(resolution, aspect)
            try:
                ctx = int(float(context_frames))
            except (TypeError, ValueError):
                ctx = 22

            deck = None
            if still_cards and subject_cards:
                raise PlanError("定帧镜头卡（still_cards）和主体镜头卡（subject_cards）不要同时接，二选一")
            if still_cards:
                deck = list(still_cards)
                for seg in deck:
                    if seg.get("mode") not in STILL_CARD_MODES:
                        raise PlanError("still_cards 口只能接「定帧镜头卡」（纯文/首帧/首尾）")
                if mode_code != "mixed":
                    for seg in deck:
                        if seg.get("mode") != mode_code:
                            raise PlanError(
                                f"接入定帧镜头卡时，节点 mode 要选「混合编排」或与卡片一致的定帧模式；当前是 {mode_code}，卡片是 {seg.get('mode')}"
                            )
            if subject_cards:
                deck = list(subject_cards)
                for seg in deck:
                    if seg.get("mode") not in SUBJECT_CARD_MODES:
                        raise PlanError("subject_cards 口只能接「主体镜头卡」（主体参考）")
                if mode_code not in ("mixed", "subject_ref"):
                    raise PlanError("接入主体镜头卡时，节点 mode 要选「混合编排」或「主体参考」")

            raw = parse_plan_text(plan)
            raw = dict(raw)
            raw["mode"] = mode_code
            nplan = normalize_plan(raw, external_segments=deck)

            opts = WeaveOptions(
                width=int(canvas_w),
                height=int(canvas_h),
                fps=float(fps_value),
                resolution=str(resolution),
                aspect=str(aspect),
                seed=int(seed),
                steps=int(steps),
                cfg=float(cfg),
                sampler=str(sampler),
                scheduler=str(scheduler),
                shift_video=float(shift_video),
                shift_audio=float(shift_audio),
                ref_edge=int(ref_edge),
                continuity=cont_code,
                context=ctx,
                slack=float(seam_slack),
                keep_tail=bool(keep_tail),
                run_mode=run_mode_code,
                run_list=str(run_list),
                release_between=bool(release_between),
                release_before_decode=bool(release_before_decode),
                cache_name=str(cache_name),
                cache_on=True,
                sigmas=[float(v) for v in sigmas] if sigmas is not None else None,
                node_id=str(unique_id or "0"),
            )
            engine = WeaveEngine(model, video_vae, audio_vae, clip, opts, progress=_Bar())
            res = engine.run(nplan)
            return (res.images, res.audio, res.fps, res.frame_count, res.source_frames, res.storyboard, res.report)
        except (PlanError, WeaveError, media.MediaError) as exc:
            raise RuntimeError(f"[XingQiHanTu-Director] {exc}") from None
