# XingQi-MinimaxH3-Director

An original, plan-driven multi-shot studio for **MiniMax H3** in ComfyUI. One node turns stock H3 nodes
(`MiniMaxH3ImageToVideo`, `MiniMaxH3ReferenceToVideo`, `MiniMaxH3AddGuide`, `MiniMaxH3SigmaShift`) into a
shot-by-shot pipeline with seam continuation, per-shot caching, selective re-runs and a second-pass polish node.

See [`README_ZH.md`](README_ZH.md) for the Chinese overview and [`docs/使用教程.md`](docs/使用教程.md) for the full manual (illustrated, 16 screenshots / diagrams / real outputs).

![XingQi-MinimaxH3-Director node with the in-node studio panel](docs/images/ui-overview.jpg)

![Pipeline overview](docs/images/pipeline.png)

## Nodes

| Node | Role |
|---|---|
| **XingQi-MinimaxH3-Director** | Main studio: 7 orchestration modes, seam continuation, per-shot cache, selective runs, storyboard, report |
| **XingQi-H3-SecondPass** | Second pass on finished frames: polish / enlarge+polish / latent-only enlarge |
| **XingQi-H3-ConditionBake** | Bake prompt (+ stills / reference images) into H3 conditioning + AV latent |
| **XingQi-H3-StillCard** | External shot card: prompt + seconds + optional first/last frame |
| **XingQi-H3-SubjectCard** | External shot card: prompt + up to 9 ref images / 3 ref videos / 3 ref audios |
| **XingQi-H3-Deck** | Concatenate shot cards into one deck |

## Install

ComfyUI Manager → *Install from Git URL* → `https://github.com/xingqihantu/XingQi-MinimaxH3-Director`, or clone into
`ComfyUI/custom_nodes/`. No extra pip packages are required beyond what ComfyUI already ships.

Requires a ComfyUI build that includes the stock MiniMax H3 nodes (`comfy_extras/nodes_minimax_h3.py`).

## Gallery

| 7 orchestration modes | In-node studio panel (mixed mode) |
|---|---|
| ![Modes](docs/images/modes.png) | ![Panel](docs/images/ui-panel-mixed.png) |

| Seam continuation | Real output: subject reference | Real output: video rewrite + text shot |
|---|---|---|
| ![Continuation](docs/images/continuation.png) | ![Subject reference](docs/images/demo-r2v.jpg) | ![Mixed](docs/images/demo-mixed.jpg) |

## License

MIT for the plug-in code. MiniMax H3 model weights follow their own community license.
