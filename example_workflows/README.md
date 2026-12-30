# 示例工作流（API 格式，均在本机实测通过）

这些 JSON 是 ComfyUI **API 格式**工作流，由本插件的实机自检脚本提交到 `POST /prompt` 验证成功（ComfyUI 0.50.0 + MiniMax H3 权重，RTX 4080）。
它们同时是节点输入端口 / 参数用法的参考。面板里的「比例」「分辨率」对应参数 `aspect` / `resolution`；生成方式对应 `run_mode`；镜头列表对应 `run_list`。

| 文件 | 内容 | 面板比例 / 分辨率 | 实测结果 |
|---|---|---|---|
| `01_text_to_video.json` | 纯文成片单镜 5 秒，8 步，一次性整片 | 16:9 + 0.4（864×480） | 124 帧 / 5.17 秒，带 32kHz 立体声 |
| `02_two_shot_continuation.json` | 两镜接续（锚定续拍，上下文 22，保尾），每镜 4 秒 | 16:9 + 0.4（864×480） | 第 1 镜 107 帧，第 2 镜 119 帧，成片 226 帧 / 9.42 秒 |
| `03_first_frame_enlarge.json` | 首帧引航 5 秒 → `SecondPass`「放大后二采」×1.25 | 16:9 + 0.4（864×480） | 一采 124 帧；二采输出 1088×608 |
| `04_subject_ref.json` | 主体参考（`<Picture 1>`）单镜 4 秒，4 步 | 16:9 + 0.3（736×416） | 107 帧 / 4.46 秒，人物发色、服饰、发饰与参考图一致 |
| `05_mixed_rewrite.json` | 混合编排：第 1 镜视频改写（源音频策略=source）+ 第 2 镜纯文，各 4 秒 | 16:9 + 0.3（736×416） | 214 帧 / 8.92 秒；改写镜音频与源视频一致 |
| `06_cards_first_last.json` | `XingQi-H3-StillCard`（首帧+尾帧）→ 导演台 `still_cards`；另接 `XingQi-H3-ConditionBake` | 16:9 + 0.3（736×416） | 107 帧 / 4.46 秒；首尾帧与卡片一致 |
| `07_vertical_9x16_30fps.json` | 竖屏 9:16 + 30fps 纯文单镜 2 秒 | 9:16 + 0.3（416×736） | 70 帧 / 2.33 秒 @30fps，输出 416×736 |
| **`08_segment_by_segment.json`** | **分段生成示例：3 镜 × 3 秒，`run_mode=分段生成`，`run_list=1`** | 16:9 + 0.2（608×352） | 依次把 `run_list` 改成 1 / 2 / 3 运行：73 → 158 → 243 帧（3.04 → 6.58 → 10.12 秒），最后自动拼接为完整长视频 |
| `09_fps30_secondpass.json` | 30fps 成片 → `SecondPass` 精修二采（保持尺寸） | 16:9 + 0.2（608×352） | 输出 30fps、帧数一致、尺寸不变 |

## 08 分段示例怎么用

1. 加载后 `run_list` 默认是 `1`，直接运行 → 只生成第 1 镜（报告：已就绪 1/3 镜）；
2. 把 `run_list` 改成 `2` 运行 → 第 1 镜读缓存，只生成第 2 镜，输出自动拼接第 1+2 镜（2/3）；
3. 把 `run_list` 改成 `3` 运行 → 只生成第 3 镜，全部 3 镜就绪，**自动拼接成完整长视频**（3/3）；
4. 之后把 `run_list` 清空再运行 → 不生成新镜头，直接把缓存里的 3 镜拼接导出（几秒钟完成）。

缓存目录为 `output/xingqi_h3_cache/ex08_segment_<节点id>/`。想从头再来，关掉 ComfyUI 后删掉该目录即可。

## 使用前需要改的地方

1. **模型文件名**：示例里的 `minimax_h3_fl2va_pruned_int8_convrot.safetensors`、`minimax_h3_ref2va_pruned_int8_convrot.safetensors`、`qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`、`minimax_h3_video_vae_fp16.safetensors`、`minimax_h3_audio_vae_fp32.safetensors` 是测试机上的文件名，请换成你机器 `models/` 下对应的 H3 权重文件名。
   - 纯文成片、首帧引航、首尾定框用 `fl2va` UNET；主体参考、视频改写、参考改写用 `ref2va` UNET（与官方模板一致）。
2. **素材文件名**：
   - `03` 用到 `xingqi_h3/test_first.jpg`；
   - `06` 用到 `xingqi_h3/test_first.jpg` 与 `xingqi_h3/test_last.jpg`（需先放到 `ComfyUI/input/xingqi_h3/`，或改成你自己的图片）；
   - `04` 用到 `合欢宗女弟子1.png`（测试机 `input/` 下的图，换成你自己的主体参考图）；
   - `05` 用到 `xingqi_h3/src_test.mp4`（放在 `ComfyUI/input/xingqi_h3/` 的测试源视频）。
3. **提交方式**：

```bash
curl -X POST http://127.0.0.1:8188/prompt -H "Content-Type: application/json" \
  -d "{\"prompt\": $(cat 01_text_to_video.json), \"client_id\": \"xingqi-example\"}"
```

这些是接口格式；若要在网页里打开，请把节点拖进画布、在「织影台」面板按同样参数填写后保存为普通工作流。

> 小提醒：示例工作流里的 `release_between` 均为 `true`（每镜结束释放显存）。低显存电脑做长片请保持开启，并优先用 `08` 的分段生成方式。
