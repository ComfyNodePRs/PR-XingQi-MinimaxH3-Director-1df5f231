# XingQiHanTu-Director

> 星启瀚途 · MiniMax H3 织影台 —— 一个节点搞定「多镜头编排 → 生成 → 接续 → 分段生成 → 自动拼接 → 二采」的原创 ComfyUI 插件。
> 完整图文教程见 [`docs/使用教程.md`](docs/使用教程.md)（含实机截图、原理图、实测成片帧，手把手照着做就能出片）。

![主节点与织影台面板实机截图](docs/images/ui-overview.jpg)

## 这个插件是什么

`XingQiHanTu-Director` 是面向 MiniMax H3 的**多镜头导演台**。它本身不带模型，而是把 ComfyUI 官方自带的 H3 节点（`MiniMaxH3ImageToVideo` / `MiniMaxH3ReferenceToVideo` / `MiniMaxH3AddGuide` / `MiniMaxH3SigmaShift`）串成一条可按镜头编排的流水线：

- 在节点内的「织影台」面板里排镜头：每镜写提示词、填秒数、挂首尾帧或参考素材；
- **总时长 = 各镜时长相加**，不需要另外设置总时长；
- **两种生成方式**：显存够用就「一次性生成整片」；显存不大就「分段生成」——每次只生成 1 个镜头，已生成的自动存盘复用，全部镜头就绪后**自动拼接成完整长视频**；
- **比例 / 分辨率直接在面板顶部选**（8 种比例 × 14 档分辨率：`0.2 ｜ 608×352` … `2.0 ｜ 1920×1088`）。不管上传的图片、视频原本是什么比例和分辨率，**成片都严格按你选的比例和分辨率输出**；
- 帧率 24（原生）/ 25 / 30 / 60 可选；
- 镜头之间可「接续」（把上一镜末段钉进下一镜，或调松弛度放开重绘）；
- 每个镜头单独落盘缓存，改哪镜只重跑哪镜；
- 成片可再接 `XingQi-H3-SecondPass 精修二程` 做二采精修 / 放大。

![节点链路总览](docs/images/pipeline.png)

## 节点一览

| 节点 | 作用 |
|---|---|
| **XingQiHanTu-Director** | 主节点：多镜头导演台（7 种编排模式、一次性整片 / 分段生成自动拼接、比例/分辨率/帧率、接续、缓存、分镜板、运行报告） |
| **XingQi-H3-SecondPass 精修二程** | 成片二采：保持尺寸精修 / 放大后二采 / 仅放大 |
| **XingQi-H3-ConditionBake 条件烘焙** | 辅助节点：把提示词 + 首尾帧 / 参考图烘焙成 H3 条件与空白画布数据 |
| **XingQi-H3-StillCard 定帧镜头卡** | 外部镜头卡：提示词 + 时长 + 可选首帧 / 尾帧（接 `still_cards`） |
| **XingQi-H3-SubjectCard 主体镜头卡** | 外部镜头卡：提示词 + 参考图 ≤9 / 参考视频 ≤3 / 参考音频 ≤3（接 `subject_cards`） |
| **XingQi-H3-Deck 镜头叠** | 把多张镜头卡按 `deck_1…deck_8` 拼成一条镜头叠 |

## 安装

**方式 A：ComfyUI Manager（推荐）**
1. 打开 Manager → 「Install from Git URL」；
2. 填入仓库地址 `https://github.com/xingqihantu/XingQi-MinimaxH3-Director`；
3. 安装后重启 ComfyUI，按 `Ctrl+F5` 强制刷新页面。

**方式 B：手动**
```bash
cd ComfyUI/custom_nodes
git clone https://github.com/xingqihantu/XingQi-MinimaxH3-Director.git XingQiHanTu-Director
# 重启 ComfyUI
```
无需额外 pip 依赖（只用 ComfyUI 自带的 torch / numpy / Pillow / PyAV）。

## 前置要求

- ComfyUI 已内置官方 MiniMax H3 节点（`comfy_extras/nodes_minimax_h3.py`）。本插件实机验证版本为 ComfyUI 0.50.0。
- H3 模型文件按官方放置：UNET 放 `models/diffusion_models/`，CLIP（type 选 `minimax`）放 `models/text_encoders/`，视频 VAE 与音频 VAE 放 `models/vae/`。
- UNET 选择：**纯文 / 首帧 / 首尾**（以及定帧镜头卡）用 `fl2va`；**主体参考 / 视频改写 / 参考改写**（以及主体镜头卡）用 `ref2va`。

## 30 秒上手

1. 新建工作流：`UNETLoader`（fl2va）→ `CLIPLoader`（type=minimax）→ 两个 `VAELoader`（视频 VAE、音频 VAE）。
2. 添加 **XingQiHanTu-Director**，把 `model / video_vae / audio_vae / clip` 接上。
3. 在节点下方「织影台」面板顶部选好「比例」「分辨率」；给第 1 镜写上提示词、秒数（默认 5 秒）。
4. 输出 `frames → Create Video.images`、`sound → Create Video.audio`、`fps → Create Video.fps` → `Save Video`；`report → Preview Any` 看报告。
5. 点「运行」即可。镜头多、显存小：把 `run_mode` 改成「分段生成」，`run_list` 依次填 `1`、`2`、`3`… 一段一段做，最后自动拼成完整长视频。

## 图文教程预览

完整图文教程在 [`docs/使用教程.md`](docs/使用教程.md)，覆盖：安装、每个节点怎么连线、主节点界面与参数全表、比例/分辨率/帧率/时长规则、**分段生成步骤**、7 种模式逐步操作、接续、缓存、二采、镜头卡、提示词、配方、9 套示例、排错表、验证记录。

**面板顶部直接选比例 / 分辨率，标题左边是白底 LOGO**

![单镜面板](docs/images/ui-panel-single.png)

**分段生成：一段一段做，全部完成后自动拼接成长视频**

![分段生成](docs/images/segment-flow.png)

**7 种编排模式**

![7 种编排模式](docs/images/modes.png)

**多镜接续：原理与实测**

![多镜接续](docs/images/continuation.png)

**实测效果（真实 H3 权重、RTX 4080 跑出）**

| 主体参考（参考图生效） | 视频改写 + 纯文混排 |
|---|---|
| ![主体参考](docs/images/demo-r2v.jpg) | ![混合编排](docs/images/demo-mixed.jpg) |
| **首帧引航 + 放大二采（864×480 → 1088×608）** | **镜头卡首尾定框** |
| ![首帧引航与放大二采](docs/images/demo-i2v-enlarge.jpg) | ![镜头卡](docs/images/demo-cards.jpg) |

## 许可

插件代码为 MIT 许可。MiniMax H3 模型权重遵循其自身的社区许可，插件许可不覆盖模型许可。
