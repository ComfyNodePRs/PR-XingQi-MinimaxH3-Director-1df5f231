import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

/*
 * XingQiHanTu-Director - on-node shot planning studio.
 * The DOM panel edits the JSON stored in the hidden `plan` widget; the Python
 * node does all the real work.  Everything here is plain DOM + delegated events.
 */

const NODE_TYPE = "XingQiHanTu-Director";
const LOGO_URL = new URL("./xingqi_logo.jpg", import.meta.url).href;
const logoImg = new Image();
logoImg.src = LOGO_URL;
logoImg.onload = () => {
  try { app.graph.setDirtyCanvas(true, true); } catch (e) { /* ignore */ }
};

// Mirrors xq_h3/resolution.py (same table + same nearest-32 arithmetic).
const RES_ROWS = [
  ["0.2", 608, 352], ["0.3", 736, 416], ["0.4", 864, 480], ["0.5", 960, 544],
  ["0.6", 1056, 608], ["0.7", 1152, 640], ["0.8", 1216, 672], ["0.9", 1280, 736],
  ["0.98", 1344, 768], ["1.0", 1376, 768], ["1.2", 1504, 832], ["1.5", 1664, 928],
  ["1.8", 1824, 1024], ["2.0", 1920, 1088],
];
const ASPECT_ROWS = [
  ["1:1", "方形", 1], ["2:3", "竖幅照片", 2 / 3], ["3:2", "照片", 1.5], ["3:4", "竖幅标准", 0.75],
  ["4:3", "标准", 4 / 3], ["9:16", "竖幅宽屏", 9 / 16], ["16:9", "宽屏", 16 / 9], ["21:9", "超宽屏", 21 / 9],
];
const RES_OPTIONS = RES_ROWS.map((r) => `${r[0]} ｜ ${r[1]}×${r[2]}`);
const ASPECT_OPTIONS = ASPECT_ROWS.map((r) => `${r[0]} ｜ ${r[1]}`);

function headOf(v) {
  const t = String(v == null ? "" : v).trim();
  return t.includes("｜") ? t.split("｜")[0].trim() : t.split(/\s+/)[0] || "";
}

function dimsFor(resVal, aspVal) {
  const rh = headOf(resVal);
  let base = RES_ROWS[2];
  for (const row of RES_ROWS) if (row[0] === rh) { base = row; break; }
  const ah = headOf(aspVal);
  let asp = ASPECT_ROWS[6];
  for (const row of ASPECT_ROWS) if (row[0] === ah) { asp = row; break; }
  if (asp[0] === "16:9") return [base[1], base[2]];
  const area = base[1] * base[2];
  const step = (x) => Math.max(32, Math.round(x / 32) * 32);
  return [step(Math.sqrt(area * asp[2])), step(Math.sqrt(area / asp[2]))];
}

function installTitleLogo(node) {
  node.onDrawTitleText = function (ctx, titleHeight, size, scale, fontStyle, emphasized) {
    const pad = 5;
    const icon = Math.max(14, titleHeight - 8);
    const y = -titleHeight + (titleHeight - icon) / 2;
    if (logoImg.complete && logoImg.naturalWidth) {
      ctx.save();
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(pad, y, icon, icon, 4);
      else ctx.rect(pad, y, icon, icon);
      ctx.clip();
      ctx.drawImage(logoImg, pad, y, icon, icon);
      ctx.restore();
      ctx.save();
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(0,0,0,0.28)";
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(pad + 0.5, y + 0.5, icon - 1, icon - 1, 4);
      else ctx.rect(pad + 0.5, y + 0.5, icon - 1, icon - 1);
      ctx.stroke();
      ctx.restore();
    }
    const title = String((this.getTitle && this.getTitle()) || this.title || "");
    ctx.font = fontStyle;
    ctx.textAlign = "left";
    ctx.fillStyle = emphasized ? "#ffffff" : (this.constructor.title_text_color || "#ffffff");
    const x = pad + icon + 6;
    const maxW = size[0] - x - 10;
    let text = title;
    if (maxW > 10 && ctx.measureText(text).width > maxW) {
      while (text.length > 1 && ctx.measureText(text + "…").width > maxW) text = text.slice(0, -1);
      text += "…";
    }
    ctx.fillText(text, x, 20 - titleHeight);
  };
}
const MODES = ["text_only", "first_frame", "first_last", "subject_ref", "video_rewrite", "subject_video_rewrite"];
const MODE_LABEL = {
  mixed: "混合编排",
  text_only: "纯文成片",
  first_frame: "首帧引航",
  first_last: "首尾定框",
  subject_ref: "主体参考",
  video_rewrite: "视频改写",
  subject_video_rewrite: "参考改写",
};
const SUBJECT_MODES = ["subject_ref", "video_rewrite", "subject_video_rewrite"];
const STILL_MODES = ["first_frame", "first_last"];
const AUDIO_POLICY_LABEL = { generate: "模型生成声音", source: "保留源视频原声", mute: "静音" };

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function codeOf(v) {
  const t = String(v || "");
  if (t.includes("｜")) return t.split("｜")[0].trim();
  return t.trim().split(/\s+/)[0] || "";
}

function defaultSegment(mode) {
  return {
    mode: mode || "text_only",
    seconds: 5.0,
    prompt: "",
    first: "",
    last: "",
    refs: { images: [], videos: [], video_audios: [], audios: [] },
    source: { file: "", start: 0.0, end: 0.0, audio: "generate" },
    link: true,
    slack: null,
    seed: null,
    note: "",
  };
}

function defaultPlan() {
  return {
    v: 1,
    title: "",
    mode: "mixed",
    shared: { prompt: "", ref_image_size: "match", images: [], videos: [], video_audios: [], audios: [] },
    segments: [defaultSegment("text_only")],
  };
}

function normalizeForUi(raw) {
  const p = defaultPlan();
  if (!raw || typeof raw !== "object") return p;
  const shared = raw.shared && typeof raw.shared === "object" ? raw.shared : {};
  p.title = raw.title || "";
  p.mode = raw.mode || "mixed";
  for (const k of ["images", "videos", "video_audios", "audios"]) {
    if (Array.isArray(shared[k])) p.shared[k] = shared[k].filter((x) => typeof x === "string" && x);
  }
  p.shared.prompt = shared.prompt || "";
  p.shared.ref_image_size = shared.ref_image_size === "max" ? "max" : "match";
  const segs = Array.isArray(raw.segments) ? raw.segments : [];
  if (segs.length) {
    p.segments = segs.map((s) => {
      const d = defaultSegment(MODES.includes(s.mode) ? s.mode : "text_only");
      d.seconds = Number.isFinite(Number(s.seconds)) ? Math.max(0.2, Math.min(15, Number(s.seconds))) : 5.0;
      d.prompt = s.prompt || "";
      d.first = s.first || "";
      d.last = s.last || "";
      d.link = s.link !== false;
      d.slack = s.slack === null || s.slack === undefined || s.slack === "" ? null : Math.max(0, Math.min(1, Number(s.slack)));
      d.seed = s.seed === null || s.seed === undefined || s.seed === "" ? null : Math.trunc(Number(s.seed));
      d.note = s.note || "";
      const refs = s.refs || {};
      for (const k of ["images", "videos", "video_audios", "audios"]) {
        d.refs[k] = Array.isArray(refs[k]) ? refs[k].filter((x) => typeof x === "string" && x) : [];
      }
      const src = s.source || {};
      d.source.file = src.file || "";
      d.source.start = Number.isFinite(Number(src.start)) ? Number(src.start) : 0.0;
      d.source.end = Number.isFinite(Number(src.end)) ? Number(src.end) : 0.0;
      d.source.audio = ["generate", "source", "mute"].includes(src.audio) ? src.audio : "generate";
      return d;
    });
  }
  return p;
}

function assetUrl(name) {
  if (!name) return "";
  let clean = String(name).replace(/\\/g, "/").replace(/^\/+/, "");
  if (clean.startsWith("input/")) clean = clean.slice(6);
  const idx = clean.lastIndexOf("/");
  const sub = idx >= 0 ? clean.slice(0, idx) : "";
  const base = idx >= 0 ? clean.slice(idx + 1) : clean;
  const q = new URLSearchParams({ filename: base, type: "input" });
  if (sub) q.set("subfolder", sub);
  return "/view?" + q.toString();
}

function assetKind(name) {
  const e = String(name || "").toLowerCase().split(".").pop();
  if (["mp4", "mov", "webm", "mkv", "avi", "m4v"].includes(e)) return "video";
  if (["mp3", "wav", "flac", "ogg", "m4a", "aac", "opus"].includes(e)) return "audio";
  return "image";
}

function acceptFor(kind) {
  if (kind === "video") return "video/*,.mp4,.mov,.webm,.mkv,.avi";
  if (kind === "audio") return "audio/*,.mp3,.wav,.flac,.ogg,.m4a";
  return "image/*,.png,.jpg,.jpeg,.webp,.bmp";
}

function uploadAsset(kind) {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = acceptFor(kind);
    input.style.display = "none";
    document.body.appendChild(input);
    input.addEventListener("change", async () => {
      const f = input.files && input.files[0];
      document.body.removeChild(input);
      if (!f) return resolve(null);
      try {
        const fd = new FormData();
        fd.append("file", f, f.name);
        const res = await api.fetchApi("/xingqi_h3/upload", { method: "POST", body: fd });
        const data = await res.json();
        if (data && data.ok) return resolve(data.name);
        alert("上传失败：" + ((data && data.error) || "未知错误"));
        resolve(null);
      } catch (err) {
        alert("上传失败：" + err);
        resolve(null);
      }
    });
    input.click();
  });
}

const CSS = `
.xq-studio{font:12px/1.45 "Microsoft YaHei","PingFang SC",system-ui,sans-serif;color:#e8e8ee;background:#17171d;border:1px solid #2c2c38;border-radius:8px;padding:8px;display:flex;flex-direction:column;gap:8px;height:100%;box-sizing:border-box;overflow:hidden;user-select:none}
.xq-row{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.xq-title{font-weight:700;font-size:13px;letter-spacing:.3px;color:#ffd479;margin-right:auto}
.xq-btn{border:1px solid #3a3a4a;background:#24242f;color:#dcdce6;border-radius:5px;padding:3px 8px;cursor:pointer;font-size:12px;line-height:1.4}
.xq-btn:hover{background:#30303f;border-color:#55556a}
.xq-btn.primary{background:#2f5fd0;border-color:#2f5fd0;color:#fff}
.xq-btn.danger:hover{background:#5a2430;border-color:#a33}
.xq-btn.small{padding:1px 6px;font-size:11px}
.xq-strip{display:flex;gap:6px;overflow-x:auto;padding-bottom:4px;min-height:86px;flex:0 0 auto}
.xq-card{flex:0 0 auto;width:128px;border:1px solid #33334a;background:#1e1e28;border-radius:6px;padding:5px;cursor:pointer;position:relative}
.xq-card.active{border-color:#ffd479;box-shadow:0 0 0 1px #ffd479 inset;background:#242432}
.xq-card .idx{position:absolute;left:5px;top:5px;background:#000a;border-radius:4px;padding:0 5px;font-weight:700;color:#ffd479}
.xq-card .thumb{height:46px;border-radius:4px;background:linear-gradient(135deg,#2a2a3a,#1b1b25);display:flex;align-items:center;justify-content:center;overflow:hidden;font-size:10px;color:#777}
.xq-card .thumb img{width:100%;height:100%;object-fit:cover}
.xq-card .meta{display:flex;justify-content:space-between;margin-top:4px;font-size:11px;color:#b9b9c9;gap:4px}
.xq-card .prompt{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#8f8fa3;font-size:11px;margin-top:2px}
.xq-chip{border-radius:10px;padding:0 6px;font-size:10px;background:#2c3a5e;color:#bcd0ff}
.xq-chip.link{background:#2f4a32;color:#b7e3bd}
.xq-chip.cut{background:#4a3a2f;color:#e3c7b7}
.xq-panel{flex:1 1 auto;overflow-y:auto;border-top:1px solid #2c2c38;padding-top:8px;min-height:0}
.xq-label{color:#9a9ab0;font-size:11px;margin-right:2px}
.xq-input,.xq-select,.xq-area{background:#101018;border:1px solid #3a3a4a;color:#e6e6f0;border-radius:5px;padding:3px 6px;font:inherit;outline:none}
.xq-input:focus,.xq-select:focus,.xq-area:focus{border-color:#ffd479}
.xq-input.num{width:64px}
.xq-select.compact{padding:1px 4px;font-size:11px;height:22px;max-width:150px;line-height:1.2}
.xq-area{width:100%;min-height:56px;resize:vertical;box-sizing:border-box;user-select:text}
.xq-grid{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.xq-slot{position:relative;width:52px;height:52px;border-radius:6px;border:1px dashed #44445a;background:#14141c;display:flex;align-items:center;justify-content:center;cursor:pointer;overflow:hidden;font-size:10px;color:#8a8aa0;text-align:center}
.xq-slot img{width:100%;height:100%;object-fit:cover}
.xq-slot .tag{position:absolute;left:2px;top:2px;background:#000b;border-radius:3px;padding:0 3px;font-size:9px;color:#ffd479}
.xq-slot .del{position:absolute;right:1px;top:1px;background:#000b;border-radius:3px;padding:0 4px;font-size:11px;color:#ff9a9a;display:none}
.xq-slot:hover .del{display:block}
.xq-slot.file{width:auto;min-width:70px;padding:0 8px;font-size:11px;flex-direction:column}
.xq-shared{border:1px solid #2c2c38;border-radius:6px;padding:6px;background:#1a1a22}
.xq-shared summary{cursor:pointer;color:#ffd479;font-weight:600}
.xq-hint{color:#7f7f96;font-size:11px}
.xq-sep{width:1px;height:16px;background:#33334a;margin:0 2px}
.xq-badge{font-size:10px;border-radius:4px;padding:0 5px;background:#33334a;color:#c9c9dc}
`;

function injectCss() {
  if (document.getElementById("xq-studio-css")) return;
  const st = document.createElement("style");
  st.id = "xq-studio-css";
  st.textContent = CSS;
  document.head.appendChild(st);
}

function setupStudio(node) {
  injectCss();
  const state = {
    plan: defaultPlan(),
    sel: 0,
    sharedOpen: false,
    ready: false,
  };

  const root = document.createElement("div");
  root.className = "xq-studio";

  const widget = node.addDOMWidget("studio", "xq_studio", root, {
    getValue: () => JSON.stringify(state.plan),
    setValue: () => {},
    serialize: false,
    hideOnZoom: false,
  });
  widget.computeSize = () => [root.offsetWidth || 760, 430];

  const planWidget = node.widgets.find((w) => w.name === "plan");
  const modeWidget = node.widgets.find((w) => w.name === "mode");
  const resWidget = node.widgets.find((w) => w.name === "resolution");
  const aspWidget = node.widgets.find((w) => w.name === "aspect");
  const fpsWidget = node.widgets.find((w) => w.name === "fps");
  const runModeWidget = node.widgets.find((w) => w.name === "run_mode");
  const runListWidget = node.widgets.find((w) => w.name === "run_list");
  if (planWidget) {
    planWidget.computeSize = () => [0, -4];
    planWidget.draw = () => {};
    planWidget.hidden = true;
  }
  // 比例 / 分辨率移入面板标题栏（原生控件只做数据载体，不再绘制）
  for (const w of [resWidget, aspWidget]) {
    if (!w) continue;
    w.computeSize = () => [0, -4];
    w.draw = () => {};
    w.hidden = true;
  }
  function syncSpecChoices() {
    if (resWidget && !RES_OPTIONS.includes(resWidget.value)) {
      const h = headOf(resWidget.value);
      resWidget.value = RES_OPTIONS.find((o) => headOf(o) === h) || RES_OPTIONS[2];
    }
    if (aspWidget && !ASPECT_OPTIONS.includes(aspWidget.value)) {
      const h = headOf(aspWidget.value);
      aspWidget.value = ASPECT_OPTIONS.find((o) => headOf(o) === h) || ASPECT_OPTIONS[6];
    }
  }

  const planCode = () => codeOf(modeWidget ? modeWidget.value : "mixed");
  const segs = () => state.plan.segments;
  const cur = () => state.plan.segments[Math.min(state.sel, state.plan.segments.length - 1)];
  const effMode = (seg) => (planCode() === "mixed" ? seg.mode : planCode());

  function syncWidget() {
    if (!planWidget) return;
    let text = JSON.stringify(state.plan);
    planWidget.value = text;
    try {
      app.graph.setDirtyCanvas(true, true);
    } catch (e) { /* ignore */ }
  }

  function loadFromWidget() {
    let raw = null;
    if (planWidget) {
      const v = planWidget.value;
      if (v && typeof v === "object") raw = v;
      else if (typeof v === "string" && v.trim()) {
        try { raw = JSON.parse(v); } catch (e) { raw = null; }
      }
    }
    state.plan = normalizeForUi(raw);
    state.sel = Math.min(state.sel, state.plan.segments.length - 1);
    syncSpecChoices();
    state.ready = true;
    render();
  }

  function thumbHtml(name) {
    if (!name) return "";
    if (assetKind(name) === "image") return `<img src="${esc(assetUrl(name))}" alt="">`;
    return `<span>${assetKind(name) === "video" ? "🎞" : "♪"}</span>`;
  }

  function slotHtml(opts) {
    // opts: {kind, name, act, idx, label, fields}
    const a = `data-act="${opts.act}" data-kind="${opts.kind}" data-idx="${opts.idx}"`;
    const name = opts.name || "";
    return `<div class="xq-slot ${name && opts.kind !== "image" ? "file" : ""}" ${a} title="${esc(name || "点击上传")}">
      ${name ? `<span class="tag">${esc(opts.label || "")}</span>${thumbHtml(name)}${opts.kind !== "image" ? `<span>${esc(name.split("/").pop())}</span>` : ""}<span class="del" data-act="clear-slot" data-kind="${opts.kind}" data-idx="${opts.idx}">✕</span>` : `<span>＋${esc(opts.label || "上传")}</span>`}
    </div>`;
  }

  function segRefsHtml(seg, mode) {
    const maxImg = 9, maxVid = mode === "subject_video_rewrite" ? 2 : 3, maxAud = 3;
    const refs = seg.refs;
    let html = "";
    if (mode === "subject_ref" || mode === "subject_video_rewrite") {
      html += `<div class="xq-row"><span class="xq-label">参考图（${refs.images.length}/${maxImg}）</span></div>`;
      html += `<div class="xq-grid">${refs.images.map((nm, i) => `<div class="xq-slot" title="${esc(nm)}"><span class="tag">图${i + 1}</span><img src="${esc(assetUrl(nm))}" alt=""><span class="del" data-act="del-ref" data-kind="images" data-idx="${i}">✕</span></div>`).join("")}${refs.images.length < maxImg ? `<div class="xq-slot" data-act="add-ref" data-kind="images"><span>＋参考图</span></div>` : ""}</div>`;
    }
    if (mode === "subject_ref") {
      html += `<div class="xq-row" style="margin-top:4px"><span class="xq-label">参考视频（${refs.videos.length}/${maxVid}，各≤15s，24fps 帧序列）</span></div>`;
      html += `<div class="xq-grid">${refs.videos.map((nm, i) => slotHtml({ kind: "video", name: nm, act: "noop", idx: i, label: "视" + (i + 1) })).join("")}${refs.videos.length < maxVid ? `<div class="xq-slot file" data-act="add-ref" data-kind="videos"><span>＋参考视频</span></div>` : ""}</div>`;
    }
    if (mode === "subject_ref" || mode === "subject_video_rewrite") {
      html += `<div class="xq-row" style="margin-top:4px"><span class="xq-label">参考音频（${refs.audios.length}/${maxAud}）</span></div>`;
      html += `<div class="xq-grid">${refs.audios.map((nm, i) => slotHtml({ kind: "audio", name: nm, act: "noop", idx: i, label: "音" + (i + 1) })).join("")}${refs.audios.length < maxAud ? `<div class="xq-slot file" data-act="add-ref" data-kind="audios"><span>＋参考音频</span></div>` : ""}</div>`;
    }
    return html;
  }

  function sourceHtml(seg, mode) {
    const src = seg.source;
    const win = assetKind(src.file);
    return `<div class="xq-row" style="margin-top:4px">
        <span class="xq-label">源视频</span>
        <div class="xq-slot file" data-act="upload-source">${src.file ? `<span>${esc(src.file.split("/").pop())}</span>` : "<span>＋上传源视频</span>"}</div>
        ${src.file ? `<span class="del xq-btn small danger" data-act="clear-source">清除</span>` : ""}
        <span class="xq-label">起</span><input class="xq-input num" type="number" step="0.1" min="0" data-bind="source.start" value="${esc(src.start)}">
        <span class="xq-label">止(0=自动)</span><input class="xq-input num" type="number" step="0.1" min="0" data-bind="source.end" value="${esc(src.end)}">
        <span class="xq-label">声音</span>
        <select class="xq-select" data-bind="source.audio">${Object.keys(AUDIO_POLICY_LABEL).map((k) => `<option value="${k}" ${src.audio === k ? "selected" : ""}>${AUDIO_POLICY_LABEL[k]}</option>`).join("")}</select>
      </div>
      <div class="xq-hint">改写模式把源视频窗口作为 &lt;Video 1&gt; 参考；窗口长度=止-起（止填 0 时自动取镜头秒数）。${src.file && assetKind(src.file) !== "video" ? "（提示：当前文件扩展名不像视频，请确认）" : ""}</div>`;
  }

  function stillHtml(seg, mode) {
    return `<div class="xq-row" style="margin-top:4px">
        <div class="xq-slot" data-act="upload-still" data-field="first" style="width:84px;height:84px">${seg.first ? `<span class="tag">首帧</span><img src="${esc(assetUrl(seg.first))}"><span class="del" data-act="clear-still" data-field="first">✕</span>` : `<span>＋首帧</span>`}</div>
        <div class="xq-slot" data-act="upload-still" data-field="last" style="width:84px;height:84px">${seg.last ? `<span class="tag">尾帧</span><img src="${esc(assetUrl(seg.last))}"><span class="del" data-act="clear-still" data-field="last">✕</span>` : `<span>＋尾帧</span>`}</div>
        <div class="xq-hint">${mode === "first_frame" ? "首帧引航：必须有首帧。" : "首尾定框：首/尾至少一个；只填尾帧也可以。"}画面按画布自动缩放/裁切。</div>
      </div>`;
  }

  function inspectorHtml() {
    const seg = cur();
    const mode = effMode(seg);
    const isMixed = planCode() === "mixed";
    const segIdx = state.sel;
    const linkAllowed = segIdx > 0 && !(STILL_MODES.includes(mode) && (seg.first || seg.last));
    let modeBlock = "";
    if (mode === "text_only") {
      modeBlock = `<div class="xq-hint" style="margin-top:4px">纯文成片：只需要提示词。模型用 fl2va UNET，直接生成画面 + 声音。</div>`;
    } else if (STILL_MODES.includes(mode)) {
      modeBlock = stillHtml(seg, mode);
    } else if (mode === "subject_ref") {
      modeBlock = segRefsHtml(seg, mode);
    } else {
      modeBlock = sourceHtml(seg, mode) + segRefsHtml(seg, mode);
    }
    const modeSelect = isMixed
      ? `<select class="xq-select" data-bind="seg.mode">${MODES.map((m) => `<option value="${m}" ${seg.mode === m ? "selected" : ""}>${MODE_LABEL[m]}</option>`).join("")}</select>`
      : `<span class="xq-badge">模式由节点 mode 决定：${MODE_LABEL[mode] || mode}</span>`;
    return `
      <div class="xq-row">
        <span class="xq-badge">第 ${segIdx + 1} 镜</span>
        ${modeSelect}
        <span class="xq-label">时长(秒)</span><input class="xq-input num" type="number" min="0.2" max="15" step="0.1" data-bind="seg.seconds" value="${esc(seg.seconds)}">
        <span class="xq-label">种子(-1继承)</span><input class="xq-input num" type="number" step="1" data-bind="seg.seed" value="${seg.seed === null ? -1 : esc(seg.seed)}">
        <label class="xq-label"><input type="checkbox" data-bind="seg.link" ${seg.link ? "checked" : ""} ${linkAllowed ? "" : "disabled"}> 接续上一镜</label>
      </div>
      <textarea class="xq-area" data-bind="seg.prompt" placeholder="写这一镜的提示词（六段式：subject_definitions / summary / retention_analysis / detailed_description / overall_soundscape / non_diegetic_music）。参考素材用 <Picture 1> <Video 1> <Audio 1> 标签。">${esc(seg.prompt)}</textarea>
      ${modeBlock}
      ${state.plan.shared.prompt ? `<div class="xq-hint">公共提示词会拼接在本镜提示词之前。</div>` : ""}
    `;
  }

  function sharedHtml() {
    const sh = state.plan.shared;
    const mode = planCode();
    const showRefs = mode === "mixed" || SUBJECT_MODES.includes(mode);
    const imgs = sh.images.map((nm, i) => `<div class="xq-slot" title="${esc(nm)}"><span class="tag">图${i + 1}</span><img src="${esc(assetUrl(nm))}" alt=""><span class="del" data-act="del-shared" data-kind="images" data-idx="${i}">✕</span></div>`).join("");
    const vids = sh.videos.map((nm, i) => slotHtml({ kind: "video", name: nm, act: "noop", idx: i, label: "视" + (i + 1) }).replace('data-act="noop"', `data-act="noop"`)).join("");
    const auds = sh.audios.map((nm, i) => slotHtml({ kind: "audio", name: nm, act: "noop", idx: i, label: "音" + (i + 1) })).join("");
    return `<details class="xq-shared" ${state.sharedOpen ? "open" : ""} data-act="toggle-shared">
      <summary>公共参数（共享提示词 / 参考素材，作用于所有镜头）</summary>
      <div style="margin-top:6px">
        <textarea class="xq-area" data-bind="shared.prompt" placeholder="公共提示词（可选）：角色设定、画面风格、镜头语言…会拼在每一镜提示词之前">${esc(sh.prompt)}</textarea>
        ${showRefs ? `
        <div class="xq-row" style="margin-top:4px"><span class="xq-label">参考图上限缩放</span>
          <select class="xq-select" data-bind="shared.ref_image_size"><option value="match" ${sh.ref_image_size === "match" ? "selected" : ""}>match（匹配画布像素量，快）</option><option value="max" ${sh.ref_image_size === "max" ? "selected" : ""}>max（2048 短边，最像但慢）</option></select>
          <span class="xq-hint">共享参考图 ${sh.images.length}/9 · 视频 ${sh.videos.length}/3 · 音频 ${sh.audios.length}/3</span></div>
        <div class="xq-grid">${imgs}${sh.images.length < 9 ? `<div class="xq-slot" data-act="add-shared" data-kind="images"><span>＋共享图</span></div>` : ""}</div>
        <div class="xq-grid" style="margin-top:4px">${vids}${sh.videos.length < 3 ? `<div class="xq-slot file" data-act="add-shared" data-kind="videos"><span>＋共享视频</span></div>` : ""}${auds}${sh.audios.length < 3 ? `<div class="xq-slot file" data-act="add-shared" data-kind="audios"><span>＋共享音频</span></div>` : ""}</div>` : `<div class="xq-hint">当前模式不使用参考素材；把节点 mode 设为「主体参考 / 参考改写 / 混合编排」后显示共享素材槽。</div>`}
      </div>
    </details>`;
  }

  function specText() {
    const [w, h] = dimsFor(resWidget ? resWidget.value : "", aspWidget ? aspWidget.value : "");
    const ah = headOf(aspWidget ? aspWidget.value : "");
    let aspName = "";
    for (const row of ASPECT_ROWS) if (row[0] === ah) { aspName = row[0] + " " + row[1]; break; }
    const fh = headOf(fpsWidget ? fpsWidget.value : "24") || "24";
    const fpsNote = fh === "24" ? "原生" : "重采样";
    const sum = state.plan.segments.reduce((a, sg) => a + (Number(sg.seconds) || 0), 0);
    return `成片规格：${w}×${h} · ${aspName || "16:9 宽屏"} · ${fh}fps（${fpsNote}）· 总时长 ${sum.toFixed(1)}s（各镜时长相加）`;
  }

  function runHint() {
    const rm = codeOf(runModeWidget ? runModeWidget.value : "all");
    const rl = String(runListWidget ? runListWidget.value : "").trim();
    if (rm === "segment") {
      return rl
        ? `生成方式：分段生成 · 本次生成第 ${rl} 镜（已生成的自动用缓存；全部镜头就绪后自动拼接成完整长视频）`
        : "生成方式：分段生成 · run_list 留空 = 不生成新镜头，只把已缓存的镜头拼接导出";
    }
    return rl
      ? `生成方式：一次性整片 · 只重跑第 ${rl} 镜，其余镜头用缓存`
      : "生成方式：一次性生成整片（全部镜头）· 显存不够时把 run_mode 改为「分段生成」即可一段一段做";
  }

  function headerSpecHtml() {
    const rv = resWidget ? resWidget.value : "";
    const av = aspWidget ? aspWidget.value : "";
    return `
      <span class="xq-label">比例</span>
      <select class="xq-select compact" data-bind="node.aspect" title="视频比例（成片严格按这个比例输出）">${ASPECT_OPTIONS.map((o) => `<option value="${esc(o)}" ${av === o ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>
      <span class="xq-label">分辨率</span>
      <select class="xq-select compact" data-bind="node.resolution" title="视频分辨率（成片严格按这个尺寸输出）">${RES_OPTIONS.map((o) => `<option value="${esc(o)}" ${rv === o ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>
    `;
  }

  function cardsHtml() {
    return state.plan.segments.map((seg, i) => {
      const mode = effMode(seg);
      const thumbName = seg.first || (seg.refs && seg.refs.images && seg.refs.images[0]) || (seg.source && seg.source.file) || "";
      const isSubject = SUBJECT_MODES.includes(mode);
      const hasFirst = STILL_MODES.includes(mode);
      const thumb = (hasFirst || isSubject) && thumbName ? thumbHtml(thumbName) : "";
      const linkChip = i === 0 ? "" : seg.link ? `<span class="xq-chip link">续</span>` : `<span class="xq-chip cut">切</span>`;
      return `<div class="xq-card ${i === state.sel ? "active" : ""}" data-act="select-seg" data-idx="${i}">
        <div class="thumb">${thumb || `<span>${MODE_LABEL[mode] || mode}</span>`}</div>
        <div class="meta"><span class="idx" style="position:static">${i + 1}</span><span>${esc(seg.seconds)}s</span>${linkChip}</div>
        <div class="prompt">${esc(seg.prompt || "（空提示词）")}</div>
        <div class="meta"><span class="xq-chip">${MODE_LABEL[mode] || mode}</span></div>
      </div>`;
    }).join("");
  }

  function render() {
    if (!state.ready) return;
    const seg = cur();
    if (planCode() !== "mixed") {
      // keep plan mode label in sync with node widget
    }
    root.innerHTML = `
      <div class="xq-row">
        <span class="xq-title">织影台 · 镜头编排</span>
        ${headerSpecHtml()}
        <span class="xq-sep"></span>
        <button class="xq-btn primary" data-act="add-seg">＋新镜头</button>
        <button class="xq-btn" data-act="dup-seg">复制</button>
        <button class="xq-btn" data-act="move-up">←</button>
        <button class="xq-btn" data-act="move-down">→</button>
        <button class="xq-btn danger" data-act="del-seg">删除</button>
        <span class="xq-sep"></span>
        <button class="xq-btn" data-act="import">导入计划</button>
        <button class="xq-btn" data-act="export">导出计划</button>
      </div>
      <div class="xq-strip">${cardsHtml()}</div>
      <div class="xq-panel">
        ${inspectorHtml()}
        ${sharedHtml()}
      </div>
      <div class="xq-row"><span class="xq-hint">${esc(specText())}</span></div>
      <div class="xq-row"><span class="xq-hint">${esc(runHint())}</span></div>
      <div class="xq-row"><span class="xq-hint">比例 / 分辨率在上方直接选；帧率在节点控件设置。总时长 = 各镜时长相加（单镜 0.2–15s，按 17k+5 帧网格对齐）。无论输入图片/视频是什么比例和分辨率，成片都严格按上面的画布尺寸输出。</span></div>
    `;
  }

  function bindPath(path) {
    // returns setter for bind paths relative to the selected segment
    const parts = path.split(".");
    const seg = cur();
    if (parts[0] === "seg") {
      return (val) => {
        if (parts.length === 2) seg[parts[1]] = val;
        else if (parts[1] === "source") seg.source[parts[2]] = val;
        else if (parts[1] === "refs") seg.refs[parts[2]] = val;
      };
    }
    if (parts[0] === "shared") {
      return (val) => { state.plan.shared[parts[1]] = val; };
    }
    return () => {};
  }

  root.addEventListener("input", (e) => {
    const t = e.target;
    if (!t || !t.dataset || !t.dataset.bind) return;
    const path = t.dataset.bind;
    const seg = cur();
    if (path === "seg.prompt" || path === "shared.prompt") {
      bindPath(path)(t.value);
      syncWidget();
      // live-update the card prompt text without re-rendering the textarea
      const card = root.querySelector(`.xq-card[data-idx="${state.sel}"] .prompt`);
      if (card && path === "seg.prompt") card.textContent = t.value || "（空提示词）";
    } else if (path === "seg.seconds") {
      const v = Math.max(0.2, Math.min(15, Number(t.value) || 5));
      seg.seconds = v;
      const card = root.querySelector(`.xq-card[data-idx="${state.sel}"] .meta span:nth-child(2)`);
      if (card) card.textContent = v + "s";
      syncWidget();
    } else if (path === "seg.seed") {
      const v = Math.trunc(Number(t.value));
      seg.seed = Number.isFinite(v) && v >= 0 ? v : null;
      syncWidget();
    } else if (path === "source.start" || path === "source.end") {
      const v = Math.max(0, Number(t.value) || 0);
      seg.source[path.split(".")[1]] = v;
      syncWidget();
    }
  });

  root.addEventListener("change", (e) => {
    const t = e.target;
    if (!t || !t.dataset || !t.dataset.bind) return;
    const path = t.dataset.bind;
    if (path === "node.aspect") {
      if (aspWidget) aspWidget.value = t.value;
      syncWidget();
      render();
      return;
    }
    if (path === "node.resolution") {
      if (resWidget) resWidget.value = t.value;
      syncWidget();
      render();
      return;
    }
    const seg = cur();
    if (path === "seg.mode") {
      seg.mode = t.value;
      syncWidget();
      render();
    } else if (path === "seg.link") {
      seg.link = !!t.checked;
      syncWidget();
      render();
    } else if (path === "source.audio") {
      seg.source.audio = t.value;
      syncWidget();
    } else if (path === "shared.ref_image_size") {
      state.plan.shared.ref_image_size = t.value;
      syncWidget();
    }
  });

  root.addEventListener("toggle", (e) => {
    const d = e.target;
    if (d && d.classList && d.classList.contains("xq-shared")) state.sharedOpen = d.open;
  }, true);

  root.addEventListener("click", async (e) => {
    const t = e.target.closest ? e.target.closest("[data-act]") : null;
    if (!t) return;
    const act = t.dataset.act;
    if (act === "noop" || act === "toggle-shared") return;
    e.stopPropagation();
    const seg = cur();
    const idx = state.sel;

    if (act === "select-seg") {
      state.sel = Number(t.dataset.idx) || 0;
      render();
    } else if (act === "add-seg") {
      const mode = planCode() === "mixed" ? "text_only" : planCode();
      state.plan.segments.push(defaultSegment(mode));
      state.sel = state.plan.segments.length - 1;
      syncWidget();
      render();
    } else if (act === "dup-seg") {
      const copy = JSON.parse(JSON.stringify(seg));
      state.plan.segments.splice(idx + 1, 0, copy);
      state.sel = idx + 1;
      syncWidget();
      render();
    } else if (act === "del-seg") {
      if (state.plan.segments.length <= 1) return;
      state.plan.segments.splice(idx, 1);
      state.sel = Math.max(0, idx - 1);
      syncWidget();
      render();
    } else if (act === "move-up") {
      if (idx <= 0) return;
      const a = state.plan.segments;
      [a[idx - 1], a[idx]] = [a[idx], a[idx - 1]];
      state.sel = idx - 1;
      syncWidget();
      render();
    } else if (act === "move-down") {
      const a = state.plan.segments;
      if (idx >= a.length - 1) return;
      [a[idx + 1], a[idx]] = [a[idx], a[idx + 1]];
      state.sel = idx + 1;
      syncWidget();
      render();
    } else if (act === "export") {
      const blob = new Blob([JSON.stringify(state.plan, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = (state.plan.title || "xingqi_weave_plan") + ".json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    } else if (act === "import") {
      const input = document.createElement("input");
      input.type = "file";
      input.accept = ".json,application/json";
      input.style.display = "none";
      document.body.appendChild(input);
      input.addEventListener("change", () => {
        const f = input.files && input.files[0];
        document.body.removeChild(input);
        if (!f) return;
        const fr = new FileReader();
        fr.onload = () => {
          try {
            state.plan = normalizeForUi(JSON.parse(String(fr.result)));
            state.sel = 0;
            syncWidget();
            render();
          } catch (err) {
            alert("计划文件解析失败：" + err);
          }
        };
        fr.readAsText(f);
      });
      input.click();
    } else if (act === "upload-still") {
      const field = t.dataset.field;
      const name = await uploadAsset("image");
      if (name) { seg[field] = name; syncWidget(); render(); }
    } else if (act === "clear-still") {
      const field = t.dataset.field;
      seg[field] = "";
      syncWidget();
      render();
    } else if (act === "upload-source") {
      const name = await uploadAsset("video");
      if (name) { seg.source.file = name; syncWidget(); render(); }
    } else if (act === "clear-source") {
      seg.source.file = "";
      syncWidget();
      render();
    } else if (act === "add-ref") {
      const kind = t.dataset.kind; // images | videos | audios
      const want = kind === "images" ? "image" : kind === "videos" ? "video" : "audio";
      const name = await uploadAsset(want);
      if (name) {
        if (kind === "videos") {
          seg.refs.videos.push(name);
          while (seg.refs.video_audios.length < seg.refs.videos.length) seg.refs.video_audios.push("");
        } else {
          seg.refs[kind].push(name);
        }
        syncWidget();
        render();
      }
    } else if (act === "del-ref") {
      const kind = t.dataset.kind;
      const i = Number(t.dataset.idx);
      seg.refs[kind].splice(i, 1);
      if (kind === "videos" && seg.refs.video_audios.length > seg.refs.videos.length) seg.refs.video_audios.length = seg.refs.videos.length;
      syncWidget();
      render();
    } else if (act === "add-shared") {
      const kind = t.dataset.kind;
      const want = kind === "images" ? "image" : kind === "videos" ? "video" : "audio";
      const name = await uploadAsset(want);
      if (name) {
        if (kind === "videos") {
          state.plan.shared.videos.push(name);
          while (state.plan.shared.video_audios.length < state.plan.shared.videos.length) state.plan.shared.video_audios.push("");
        } else {
          state.plan.shared[kind].push(name);
        }
        syncWidget();
        render();
      }
    } else if (act === "del-shared") {
      const kind = t.dataset.kind;
      const i = Number(t.dataset.idx);
      state.plan.shared[kind].splice(i, 1);
      if (kind === "videos" && state.plan.shared.video_audios.length > state.plan.shared.videos.length) state.plan.shared.video_audios.length = state.plan.shared.videos.length;
      syncWidget();
      render();
    }
  });

  // keep in sync when the node's mode widget changes
  if (modeWidget) {
    const orig = modeWidget.callback;
    modeWidget.callback = function () {
      const r = orig ? orig.apply(this, arguments) : undefined;
      try { render(); } catch (e) { /* ignore */ }
      return r;
    };
  }
  for (const w of [resWidget, aspWidget, fpsWidget, runModeWidget, runListWidget]) {
    if (!w) continue;
    const orig = w.callback;
    w.callback = function () {
      const r = orig ? orig.apply(this, arguments) : undefined;
      try { render(); } catch (e) { /* ignore */ }
      return r;
    };
  }

  const origConfigure = node.onConfigure;
  node.onConfigure = function () {
    const r = origConfigure ? origConfigure.apply(this, arguments) : undefined;
    try { loadFromWidget(); } catch (e) { console.warn("[XingQi] plan load failed", e); }
    return r;
  };

  loadFromWidget();
}

app.registerExtension({
  name: "XingQi.H3.Studio",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_TYPE) return;
    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = origCreated ? origCreated.apply(this, arguments) : undefined;
      try {
        setupStudio(this);
        installTitleLogo(this);
        if (this.size && this.size[0] < 780) this.size[0] = 780;
      } catch (e) {
        console.error("[XingQi] studio setup failed", e);
      }
      return r;
    };
  },
});
