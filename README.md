# XingQiHanTu-Director

An original, plan-driven multi-shot studio for **MiniMax H3** in ComfyUI. One node turns stock H3 nodes
(`MiniMaxH3ImageToVideo`, `MiniMaxH3ReferenceToVideo`, `MiniMaxH3AddGuide`, `MiniMaxH3SigmaShift`) into a
shot-by-shot pipeline with seam continuation, **whole-film or segment-by-segment generation with automatic
stitching**, aspect / resolution presets that strictly define the output canvas, per-shot caching, selective
re-runs and a second-pass polish node.

See [`README_ZH.md`](README_ZH.md) for the Chinese overview and [`docs/使用教程.md`](docs/使用教程.md) for the full illustrated Chinese manual (step-by-step wiring for every node, how to use each mode, segment-by-segment workflow, troubleshooting).

![XingQiHanTu-Director node with the in-node studio panel](docs/images/ui-overview.jpg)

![Pipeline overview](docs/images/pipeline.png)

## Highlights (v1.2.0)

- **Total duration = sum of shot durations** — no separate total-duration field.
- **Aspect & resolution chosen right in the studio panel header**: 8 aspect ratios (1:1, 2:3, 3:2, 3:4, 4:3, 9:16, 16:9, 21:9) × 14 resolution tiers (`0.2 ｜ 608×352` … `2.0 ｜ 1920×1088`, 16:9 base; other ratios keep the pixel area and snap to multiples of 32). Whatever aspect / resolution your input images or videos have, the output video strictly matches the selected canvas.
- **Two generation modes** (`run_mode`):
  - `all` — generate every shot in one run and stitch;
  - `segment` — generate only the shots listed in `run_list` (e.g. `1`, then `2`, then `3`); finished shots are reused from cache, and once every shot is ready the full long video is stitched automatically. Built for low-VRAM machines.
- Frame rate 24 (native) / 25 / 30 / 60 (non-24 fps is resampled from native 24 fps frames, duration unchanged).
- Seam continuation (anchor / slack), per-shot cache, selective re-runs, storyboard, Chinese run report, second-pass polish (`XingQi-H3-SecondPass`), shot cards (`StillCard` / `SubjectCard` / `Deck`), `ConditionBake`.

## Nodes

| Node | Role |
|---|---|
| **XingQiHanTu-Director** | Main studio: 7 orchestration modes, whole-film or segmented generation with auto stitching, aspect/resolution/fps, seam continuation, per-shot cache, storyboard, report |
| **XingQi-H3-SecondPass** | Second pass on finished frames: polish / enlarge+polish / latent-only enlarge |
| **XingQi-H3-ConditionBake** | Bake prompt (+ stills / reference images) into H3 conditioning + AV latent |
| **XingQi-H3-StillCard** | External shot card: prompt + seconds + optional first/last frame |
| **XingQi-H3-SubjectCard** | External shot card: prompt + up to 9 ref images / 3 ref videos / 3 ref audios |
| **XingQi-H3-Deck** | Concatenate shot cards into one deck |

## Install

ComfyUI Manager → *Install from Git URL* → `https://github.com/xingqihantu/XingQi-MinimaxH3-Director`, or clone into
`ComfyUI/custom_nodes/XingQiHanTu-Director`. No extra pip packages are required beyond what ComfyUI already ships.

Requires a ComfyUI build that includes the stock MiniMax H3 nodes (`comfy_extras/nodes_minimax_h3.py`).

## Gallery

| Studio panel (aspect & resolution in the header) | Segmented generation → automatic stitching |
|---|---|
| ![Panel](docs/images/ui-panel-single.png) | ![Segment flow](docs/images/segment-flow.png) |

| 7 orchestration modes | Seam continuation |
|---|---|
| ![Modes](docs/images/modes.png) | ![Continuation](docs/images/continuation.png) |

| Real output: subject reference | Real output: video rewrite + text shot |
|---|---|
| ![Subject reference](docs/images/demo-r2v.jpg) | ![Mixed](docs/images/demo-mixed.jpg) |

## Example workflows

Nine tested API-format workflows live in [`example_workflows/`](example_workflows/README.md) (01–09), including
`08_segment_by_segment.json` for the segment-by-segment workflow.

## License

MIT for the plug-in code. MiniMax H3 model weights follow their own community license.
