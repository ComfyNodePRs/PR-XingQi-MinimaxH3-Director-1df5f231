# 示例工作流（API 格式，均在本机实测通过）

这些 JSON 是 ComfyUI **API 格式**工作流，由本插件的实机自检脚本提交到 `POST /prompt` 验证成功（ComfyUI 0.50.0 + MiniMax H3 权重，RTX 4080）。
它们同时是节点输入端口/参数用法的参考。

| 文件 | 内容 | 实测结果 |
|---|---|---|
| `01_text_to_video.json` | 纯文成片单镜 864×480、5 秒、8 步 | 124 帧 / 5.17 秒，带 32kHz 立体声 |
| `02_two_shot_continuation.json` | 两镜接续（锚定续拍，上下文 22，保尾） | 第 1 镜 107 帧，第 2 镜采样 141 帧裁后 119 帧，成片 226 帧 / 9.42 秒 |
| `03_first_frame_enlarge.json` | 首帧引航 864×480 5 秒 → `SecondPass`「放大后二采」×1.25 | 一采 124 帧 129 秒；二采输出 1088×608，共 280 秒 |
| `04_subject_ref.json` | 主体参考（`<Picture 1>`）单镜 640×384 4 步 | 107 帧 / 35 秒，人物发色、服饰、发饰与参考图一致 |
| `05_mixed_rewrite.json` | 混合编排：第 1 镜视频改写（源音频策略=source）+ 第 2 镜纯文 | 214 帧 / 8.92 秒；改写镜音频 RMS 与源视频一致 |
| `06_cards_first_last.json` | `XingQi-H3-StillCard`（首帧+尾帧）→ 导演台 `still_cards`；另接 `XingQi-H3-ConditionBake` | 107 帧 / 4.46 秒；首尾帧与卡片一致，烘焙详情「首尾帧条件：640×384，107 帧」 |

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
