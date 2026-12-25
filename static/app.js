const STORAGE_KEY = "bailian_voice_studio_settings_v1";
const THEME_KEY = "bailian_voice_studio_theme_v1";

function syncThemeButton() {
  const btn = $("btn-toggle-theme");
  if (!btn) return;
  const isDark = document.documentElement.dataset.theme === "dark";
  btn.textContent = isDark ? "☀️ 明亮模式" : "🌙 护眼黑夜";
}

function toggleTheme() {
  const isDark = document.documentElement.dataset.theme === "dark";
  const next = isDark ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try {
    localStorage.setItem(THEME_KEY, next);
  } catch {}
  syncThemeButton();
}

// Bind theme button immediately so it works even before API calls finish
syncThemeButton();
document.getElementById("btn-toggle-theme")?.addEventListener("click", toggleTheme);

const state = {
  catalog: null,
  settings: loadSettings(),
  clonedVoices: [],
  selectedFile: null,
  clonePollTimer: null,
  voicePickerTarget: "tts", // "tts" | "long"
  ttsVoice: { id: "longanhuan_v3.1", name: "龙安欢_v3.1", model: null },
  longVoice: { id: "longanhuan_v3.1", name: "龙安欢_v3.1", model: null },
  activeJobId: null,
  jobPollTimer: null,
  ttsBlobUrl: null,
  longPreviewBlobUrl: null,
  lastLongEstimate: null,
  edgeVoices: null,
  azureVoices: null,
};

function $(id) { return document.getElementById(id); }

function loadSettings() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return {
      apiKey: parsed.apiKey || "",
      workspaceId: parsed.workspaceId || "",
      baseUrl: parsed.baseUrl || "",
      balance: parsed.balance ?? 50.0,
      azureKey: parsed.azureKey || "",
      azureRegion: parsed.azureRegion || "",
      azureEndpoint: parsed.azureEndpoint || "",
    };
  } catch {
    return { apiKey: "", workspaceId: "", baseUrl: "", balance: 50.0, azureKey: "", azureRegion: "", azureEndpoint: "" };
  }
}

function saveSettings(s) {
  state.settings = s;
  localStorage.setItem(STORAGE_KEY, JSON.stringify(s));
  updateKeyBadge();
}

function authHeaders(extra = {}) {
  const h = { ...extra };
  if (state.settings.apiKey) h["X-DashScope-Api-Key"] = state.settings.apiKey;
  if (state.settings.workspaceId) h["X-DashScope-Workspace-Id"] = state.settings.workspaceId;
  if (state.settings.baseUrl) h["X-DashScope-Base-Url"] = state.settings.baseUrl;
  if (state.settings.azureKey) h["X-Azure-Speech-Key"] = state.settings.azureKey;
  if (state.settings.azureRegion) h["X-Azure-Speech-Region"] = state.settings.azureRegion;
  if (state.settings.azureEndpoint) h["X-Azure-Speech-Endpoint"] = state.settings.azureEndpoint;
  return h;
}

function toast(msg, ms = 2600) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), ms);
}

function escHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatDuration(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return m > 0 ? `${m}分${s}秒` : `${s}秒`;
}

function formatBytes(b) {
  if (!b) return "0 B";
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / (1024 * 1024)).toFixed(2)} MB`;
}

function getModel(id) {
  return (state.catalog?.models || []).find((m) => m.id === id) || null;
}

function updateKeyBadge() {
  const pill = $("key-status-pill");
  const hasDash = Boolean(state.settings.apiKey || state.catalog?.env_has_api_key);
  const hasAzure = Boolean(state.settings.azureKey || state.catalog?.env_has_azure_key);
  if (hasDash && hasAzure) {
    pill.textContent = "百炼 + Azure 已配置";
    pill.className = "key-pill ok";
  } else if (hasDash) {
    pill.textContent = "百炼已配置 · Edge免费可用";
    pill.className = "key-pill ok";
  } else if (hasAzure) {
    pill.textContent = "Azure已配置 · Edge免费可用";
    pill.className = "key-pill ok";
  } else {
    pill.textContent = "Edge免费可用（未填百炼Key）";
    pill.className = "key-pill";
  }
}

async function apiJson(url, opts = {}) {
  const res = await fetch(url, { ...opts, headers: authHeaders(opts.headers || {}) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || data.detail || `请求失败 (${res.status})`);
  return data;
}

// ---------- Init ----------

async function init() {
  syncThemeButton();
  state.catalog = await apiJson("/api/catalog");
  updateKeyBadge();

  // Fill model selects (clone tab only lists models supporting voice cloning)
  for (const selId of ["clone-model", "tts-model", "long-model"]) {
    const sel = $(selId);
    const list =
      selId === "clone-model"
        ? state.catalog.models.filter((m) => m.supports_clone)
        : state.catalog.models;
    sel.innerHTML = list
      .map((m) => `<option value="${escHtml(m.id)}">${escHtml(m.name)} (${escHtml(m.id)})</option>`)
      .join("");
  }
  const azureStylesHtml = (state.catalog.azure_styles || [])
    .map((s) => `<option value="${escHtml(s.id)}">${escHtml(s.label)}</option>`)
    .join("");
  $("tts-azure-style").innerHTML = azureStylesHtml;
  $("long-azure-style").innerHTML = azureStylesHtml;

  updateModelDesc("clone");
  updateModelDesc("tts");
  updateModelDesc("long");
  syncProviderControls("tts");
  syncProviderControls("long");
  renderModelsCompareTable();

  // Fill instruction presets & emotion tags
  const instructPresetsHtml = state.catalog.instruction_presets
    .map((p) => `<button type="button" class="chip" data-instruct="${escHtml(p.text)}">${escHtml(p.label)}</button>`)
    .join("");
  $("tts-instruct-presets").innerHTML = instructPresetsHtml;
  $("long-instruct-presets").innerHTML = instructPresetsHtml;
  $("tts-emotion-tags").innerHTML = state.catalog.emotion_tags
    .map((t) => `<button type="button" class="chip" data-tag="${escHtml(t.tag)}" title="${escHtml(t.label)}">${escHtml(t.tag)} ${escHtml(t.label)}</button>`)
    .join("");

  bindEvents();
  refreshTtsEstimate();
  refreshJobs();

  if (state.settings.apiKey || state.catalog.env_has_api_key) {
    refreshClonedVoices(true);
  }
}

function syncProviderControls(prefix) {
  const m = getModel($(prefix + "-model")?.value);
  if (!m) return;
  const prov = m.provider || "dashscope";
  const isAzure = prov === "azure";
  const isEdge = prov === "edge";

  const instrWrap = $(prefix + "-instruct-wrap");
  const azureWrap = $(prefix + "-azure-style-wrap");
  if (instrWrap) instrWrap.classList.toggle("hidden", isAzure || isEdge);
  if (azureWrap) azureWrap.classList.toggle("hidden", !isAzure);

  if (prefix === "tts") {
    $("tts-ssml-wrap")?.classList.toggle("hidden", isEdge || isAzure);
    if (isEdge) {
      $("tts-format").value = "mp3";
    }
  } else if (prefix === "long") {
    if (isEdge) {
      $("long-format").value = "mp3";
    }
  }
}

function updateModelDesc(prefix) {
  const m = getModel($(prefix + "-model").value);
  const el = $(prefix + "-model-desc");
  if (!el || !m) return;
  const badges = [];
  if (m.provider === "edge") badges.push(`<span class="badge badge-ok">微软免费 · 免Key</span>`);
  else if (m.provider === "azure") badges.push(`<span class="badge badge-blue">微软官方 Azure</span>`);
  else badges.push(`<span class="badge badge-blue">阿里云百炼</span>`);
  badges.push(`<span class="badge">${escHtml(m.tier || "")}</span>`);
  badges.push(
    m.supports_system_voices
      ? `<span class="badge badge-ok">系统音色</span>`
      : `<span class="badge badge-warn">仅克隆/设计音色</span>`
  );
  if (m.supports_clone) badges.push(`<span class="badge">声音复刻</span>`);
  if (m.supports_instruction) badges.push(`<span class="badge badge-ok">Instruct指令</span>`);
  if (m.supports_emotion_tags) badges.push(`<span class="badge badge-ok">情感标签</span>`);
  if (m.supports_azure_style) badges.push(`<span class="badge badge-ok">SSML情绪风格</span>`);
  if (m.billing_mode === "token") badges.push(`<span class="badge badge-warn">按Token计费</span>`);
  if (m.billing_mode === "free") badges.push(`<span class="badge badge-ok">¥0 免费</span>`);
  el.innerHTML = `
    <div class="row-wrap">${badges.join("")}</div>
    <div><strong>适用：</strong>${escHtml(m.best_for || m.description)}</div>
    <div style="margin-top:2px;"><strong>计费：</strong>${escHtml(m.billing_label || "")} <button type="button" class="link-btn" onclick="openModelsModal('${prefix}')">查看全部对比</button></div>
    ${m.caveat ? `<div class="hint" style="margin-top:2px;">注意：${escHtml(m.caveat)}</div>` : ""}
  `;
}

let _modelsModalTarget = "tts";

window.openModelsModal = (target) => {
  if (target) {
    _modelsModalTarget = target;
  } else {
    const activeTab = document.querySelector(".tab.active")?.dataset?.tab || "tts";
    _modelsModalTarget = activeTab;
  }
  renderModelsCompareTable();
  $("models-dialog").showModal();
};

function renderModelsCompareTable() {
  const tbody = $("models-compare-tbody");
  if (!tbody || !state.catalog) return;
  const curId = $(_modelsModalTarget + "-model")?.value || "";
  tbody.innerHTML = state.catalog.models
    .map((m) => {
      const caps = [
        m.supports_system_voices ? `<span class="badge badge-ok">系统音色</span>` : `<span class="badge badge-warn">仅克隆/设计</span>`,
        m.supports_clone ? `<span class="badge">复刻</span>` : "",
        m.supports_instruction ? `<span class="badge badge-ok">指令</span>` : "",
        m.supports_emotion_tags ? `<span class="badge badge-ok">情感标签</span>` : "",
        m.supports_azure_style ? `<span class="badge badge-ok">SSML情绪风格</span>` : "",
        m.billing_mode === "free" ? `<span class="badge badge-ok">¥0 免费</span>` : "",
      ].filter(Boolean).join(" ");
      const isCur = m.id === curId;
      return `<tr>
        <td><strong>${escHtml(m.name)}</strong><div class="mono hint">${escHtml(m.id)}</div></td>
        <td><span class="badge badge-blue">${escHtml(m.tier || "")}</span><div class="hint mt-8">${escHtml(m.quality_note || "")}</div></td>
        <td><div class="row-wrap" style="gap:4px;">${caps}</div></td>
        <td><div style="font-size:12px;">${escHtml(m.billing_label || "")}</div>${m.free_quota_note ? `<div class="hint mt-8">${escHtml(m.free_quota_note)}</div>` : ""}</td>
        <td><div style="font-size:12px;">${escHtml(m.best_for || "")}</div>${m.caveat ? `<div class="hint mt-8">⚠️ ${escHtml(m.caveat)}</div>` : ""}</td>
        <td><button type="button" class="btn btn-sm ${isCur ? "btn-primary" : ""}" onclick="pickModelFromModal('${escHtml(m.id)}')">${isCur ? "当前已选" : "选用"}</button></td>
      </tr>`;
    })
    .join("");
}

window.pickModelFromModal = (modelId) => {
  const target = _modelsModalTarget || "tts";
  const sel = $(target + "-model");
  if (sel) {
    const exists = Array.from(sel.options).some((o) => o.value === modelId);
    if (!exists) {
      toast("音色克隆页仅支持阿里云百炼可复刻模型，已为你切换到「短文本合成」");
      document.querySelector('.tab[data-tab="tts"]').click();
      $("tts-model").value = modelId;
      updateModelDesc("tts");
      syncProviderControls("tts");
      ensureVoiceMatchesModel("tts");
      refreshTtsEstimate();
    } else {
      sel.value = modelId;
      updateModelDesc(target);
      if (target !== "clone") {
        syncProviderControls(target);
        ensureVoiceMatchesModel(target);
      }
      if (target === "tts") refreshTtsEstimate();
    }
  }
  $("models-dialog").close();
  toast(`已切换模型为：${modelId}`);
};

function applyVoice(target, voice) {
  if (target === "tts") {
    state.ttsVoice = voice;
    $("tts-voice-name").textContent = voice.name || voice.id;
    $("tts-voice-id").textContent = voice.id;
    if (voice.model && getModel(voice.model)) {
      $("tts-model").value = voice.model;
      updateModelDesc("tts");
      refreshTtsEstimate();
    }
  } else {
    state.longVoice = voice;
    $("long-voice-name").textContent = voice.name || voice.id;
    $("long-voice-id").textContent = voice.id;
    if (voice.model && getModel(voice.model)) {
      $("long-model").value = voice.model;
      updateModelDesc("long");
    }
  }
}

function ensureVoiceMatchesModel(target) {
  const modelId = $(target + "-model").value;
  const m = getModel(modelId);
  if (!m) return;
  const cur = target === "tts" ? state.ttsVoice : state.longVoice;
  // If user has a cloned voice bound to another model, warn / leave it for them
  if (cur.model && cur.model !== modelId) return;
  const list = state.catalog.voices_by_family[m.family] || [];
  if (list.length > 0 && !cur.isCustom && !list.some((v) => v.id === cur.id)) {
    applyVoice(target, { id: list[0].id, name: list[0].name, model: null });
  }
}

// ---------- Events ----------

function bindEvents() {
  // Top tabs
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $("panel-" + btn.dataset.tab).classList.add("active");
      if (btn.dataset.tab === "long") refreshJobs();
    });
  });

  // Theme toggle already bound immediately on script load

  // Models comparison dialog
  $("btn-open-models").addEventListener("click", () => openModelsModal());
  $("btn-close-models").addEventListener("click", () => $("models-dialog").close());

  // Settings dialog
  $("btn-open-settings").addEventListener("click", () => {
    $("set-api-key").value = state.settings.apiKey;
    $("set-workspace").value = state.settings.workspaceId;
    $("set-base-url").value = state.settings.baseUrl;
    $("set-balance").value = state.settings.balance;
    $("set-azure-key").value = state.settings.azureKey || "";
    $("set-azure-region").value = state.settings.azureRegion || "";
    $("set-azure-endpoint").value = state.settings.azureEndpoint || "";
    $("settings-dialog").showModal();
  });
  $("btn-close-settings").addEventListener("click", () => $("settings-dialog").close());
  $("btn-save-settings").addEventListener("click", () => {
    saveSettings({
      apiKey: $("set-api-key").value.trim(),
      workspaceId: $("set-workspace").value.trim(),
      baseUrl: $("set-base-url").value.trim(),
      balance: Number($("set-balance").value) || 0,
      azureKey: $("set-azure-key").value.trim(),
      azureRegion: $("set-azure-region").value.trim(),
      azureEndpoint: $("set-azure-endpoint").value.trim(),
    });
    $("settings-dialog").close();
    toast("设置已保存到当前浏览器");
    refreshClonedVoices(true);
    refreshTtsEstimate();
  });
  $("btn-clear-settings").addEventListener("click", () => {
    saveSettings({ apiKey: "", workspaceId: "", baseUrl: "", balance: 50.0, azureKey: "", azureRegion: "", azureEndpoint: "" });
    $("set-api-key").value = "";
    $("set-workspace").value = "";
    $("set-base-url").value = "";
    $("set-azure-key").value = "";
    $("set-azure-region").value = "";
    $("set-azure-endpoint").value = "";
    toast("已清空本地凭据");
  });

  // Model selectors
  $("clone-model").addEventListener("change", () => updateModelDesc("clone"));
  $("tts-model").addEventListener("change", () => {
    updateModelDesc("tts");
    syncProviderControls("tts");
    ensureVoiceMatchesModel("tts");
    refreshTtsEstimate();
  });
  $("long-model").addEventListener("change", () => {
    updateModelDesc("long");
    syncProviderControls("long");
    ensureVoiceMatchesModel("long");
  });

  // Clone source switch
  document.querySelectorAll('input[name="clone-src"]').forEach((r) => {
    r.addEventListener("change", () => {
      const isFile = r.value === "file";
      if (r.checked) {
        $("clone-file-box").classList.toggle("hidden", !isFile);
        $("clone-url-box").classList.toggle("hidden", isFile);
      }
    });
  });

  // Dropzone
  const dz = $("clone-dropzone");
  const fi = $("clone-file-input");
  dz.addEventListener("click", () => fi.click());
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("dragover"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    dz.classList.remove("dragover");
    if (e.dataTransfer.files[0]) handleCloneFileSelected(e.dataTransfer.files[0]);
  });
  fi.addEventListener("change", () => {
    if (fi.files[0]) handleCloneFileSelected(fi.files[0]);
  });

  $("btn-clone-submit").addEventListener("click", submitCloneVoice);
  $("btn-refresh-voices").addEventListener("click", () => refreshClonedVoices(false));

  // Sliders
  for (const [id, out] of [
    ["tts-rate", "tts-rate-val"],
    ["tts-pitch", "tts-pitch-val"],
    ["tts-volume", "tts-volume-val"],
    ["long-rate", "long-rate-val"],
    ["long-pitch", "long-pitch-val"],
    ["long-volume", "long-volume-val"],
  ]) {
    $(id).addEventListener("input", () => {
      $(out).textContent = id.includes("volume") ? $(id).value : Number($(id).value).toFixed(1);
    });
  }

  // Instruction presets & emotion tags
  $("tts-instruct-presets").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-instruct]");
    if (!btn) return;
    $("tts-instruction").value = btn.dataset.instruct;
  });
  $("tts-emotion-tags").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-tag]");
    if (!btn) return;
    const ta = $("tts-text");
    const tag = btn.dataset.tag;
    const start = ta.selectionStart ?? ta.value.length;
    const end = ta.selectionEnd ?? ta.value.length;
    ta.value = ta.value.slice(0, start) + tag + ta.value.slice(end);
    ta.focus();
    ta.setSelectionRange(start + tag.length, start + tag.length);
    refreshTtsEstimate();
  });

  $("tts-text").addEventListener("input", () => {
    clearTimeout(refreshTtsEstimate._t);
    refreshTtsEstimate._t = setTimeout(refreshTtsEstimate, 180);
  });
  $("btn-tts-run").addEventListener("click", runShortTts);

  // Voice picker dialog
  $("btn-tts-pick-voice").addEventListener("click", () => openVoicePicker("tts"));
  $("btn-long-pick-voice").addEventListener("click", () => openVoicePicker("long"));
  $("btn-close-voice").addEventListener("click", () => $("voice-dialog").close());
  document.querySelectorAll("[data-vtab]").forEach((btn) => {
    btn.addEventListener("click", () => switchVoiceTab(btn.dataset.vtab));
  });
  $("voice-search").addEventListener("input", () => {
    renderSystemVoicesGrid();
    renderClonedVoicesGrid();
  });
  $("btn-dialog-refresh-voices").addEventListener("click", () => refreshClonedVoices(false));
  $("btn-sync-ms-voices").addEventListener("click", syncMicrosoftVoices);
  $("btn-apply-custom-voice").addEventListener("click", () => {
    const id = $("custom-voice-input").value.trim();
    if (!id) return toast("请输入音色 ID");
    const name = $("custom-voice-name").value.trim() || id;
    applyVoice(state.voicePickerTarget, { id, name, model: null, isCustom: true });
    $("voice-dialog").close();
    toast(`已选中自定义音色：${id}`);
  });

  // Long text events
  const updateLongSelHint = () => {
    const ta = $("long-text");
    const len = ta.value.length;
    const selLen = (ta.selectionEnd ?? 0) - (ta.selectionStart ?? 0);
    if (selLen > 0) {
      $("long-char-hint").textContent = `${len.toLocaleString()} 字符（已选中 ${selLen.toLocaleString()} 字符）`;
      $("long-preview-hint").innerHTML = `已选中 <strong>${selLen.toLocaleString()}</strong> 字符，点击「🎧 试听当前效果」将使用当前全局指令与参数试听选中片段。`;
    } else {
      $("long-char-hint").textContent = `${len.toLocaleString()} 字符`;
      $("long-preview-hint").innerHTML = `提示：在左侧文本框<strong>选中一段文字</strong>再点「🎧 试听当前效果」会直接试听选中内容；未选中时默认试听第 1 片（结合当前模型、音色、语速、音调、音量与全局指令）。`;
    }
  };
  $("long-text").addEventListener("input", updateLongSelHint);
  $("long-text").addEventListener("mouseup", updateLongSelHint);
  $("long-text").addEventListener("keyup", updateLongSelHint);
  $("long-instruct-presets").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-instruct]");
    if (!btn) return;
    $("long-instruction").value = btn.dataset.instruct;
    toast(`已填入全局指令：${btn.textContent}`);
  });
  $("long-file-input").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    try {
      const res = await apiJson("/api/text/parse-file", { method: "POST", body: fd });
      $("long-text").value = res.text;
      $("long-char-hint").textContent = `${res.chars.toLocaleString()} 字符（${res.filename}）`;
      if (!$("long-title").value.trim()) $("long-title").value = f.name.replace(/\.[^.]+$/, "");
      toast(`已读取 ${res.filename}`);
    } catch (err) {
      toast(err.message, 4000);
    }
  });

  $("btn-long-estimate").addEventListener("click", runLongEstimate);
  $("btn-long-preview").addEventListener("click", () => previewLongSelection());
  $("btn-long-create").addEventListener("click", () => createLongJob(false));
  $("btn-long-create-start").addEventListener("click", () => createLongJob(true));
  $("btn-refresh-jobs").addEventListener("click", refreshJobs);
}

// ---------- Voice Cloning ----------

async function handleCloneFileSelected(file) {
  state.selectedFile = file;
  $("clone-file-name").textContent = `${file.name} (${formatBytes(file.size)})`;
  const box = $("clone-inspect-result");
  box.innerHTML = `<div class="alert alert-info">正在检测音频格式与质量...</div>`;

  const fd = new FormData();
  fd.append("file", file);
  try {
    const info = await apiJson("/api/audio/inspect", { method: "POST", body: fd });
    const meta = [];
    if (info.sample_rate) meta.push(`采样率 ${info.sample_rate}Hz`);
    if (info.channels) meta.push(`${info.channels} 声道`);
    if (info.sample_width_bits) meta.push(`${info.sample_width_bits}bit`);
    if (info.duration_sec !== null) meta.push(`时长 ${info.duration_sec}s`);
    meta.push(`大小 ${info.size_mb}MB`);

    let html = `<div class="alert alert-info"><strong>检测结果：</strong>${escHtml(meta.join(" · "))}</div>`;
    if (info.errors?.length) {
      html += `<div class="alert alert-err">${info.errors.map(escHtml).join("<br>")}</div>`;
    }
    if (info.warnings?.length) {
      html += `<div class="alert alert-warn">${info.warnings.map(escHtml).join("<br>")}</div>`;
    }
    if (info.ffmpeg_available) {
      $("clone-autoconvert-wrap").classList.remove("hidden");
      $("clone-autoconvert").checked = info.warnings?.length > 0 || info.errors?.length > 0;
    } else {
      $("clone-autoconvert-wrap").classList.add("hidden");
    }
    box.innerHTML = html;
  } catch (err) {
    box.innerHTML = `<div class="alert alert-err">${escHtml(err.message)}</div>`;
  }
}

async function submitCloneVoice() {
  const srcType = document.querySelector('input[name="clone-src"]:checked').value;
  const targetModel = $("clone-model").value;
  const prefix = $("clone-prefix").value.trim() || "myvoice";
  const displayName = $("clone-name").value.trim();
  const lang = $("clone-lang").value;

  const fd = new FormData();
  fd.append("target_model", targetModel);
  fd.append("prefix", prefix);
  fd.append("display_name", displayName);
  fd.append("language_hint", lang);
  fd.append("auto_convert", $("clone-autoconvert").checked ? "true" : "false");

  if (srcType === "file") {
    if (!state.selectedFile) return toast("请先选择或拖入本地音频文件");
    fd.append("file", state.selectedFile);
  } else {
    const url = $("clone-url-input").value.trim();
    if (!url) return toast("请输入公网音频 URL");
    fd.append("audio_url", url);
  }

  const btn = $("btn-clone-submit");
  const box = $("clone-progress-box");
  btn.disabled = true;
  box.innerHTML = `<div class="alert alert-info">正在提交音色复刻请求...</div>`;
  try {
    const res = await apiJson("/api/voices/clone", { method: "POST", body: fd });
    const voiceId = res.voice?.voice_id;
    if (!voiceId) throw new Error("接口未返回 voice_id");
    box.innerHTML = `<div class="alert alert-info">音色已创建：<code class="mono">${escHtml(voiceId)}</code>，正在等待云端部署就绪（自动轮询）...</div>`;
    pollVoiceReady(voiceId);
  } catch (err) {
    box.innerHTML = `<div class="alert alert-err">克隆失败：${escHtml(err.message)}</div>`;
  } finally {
    btn.disabled = false;
  }
}

function pollVoiceReady(voiceId) {
  clearInterval(state.clonePollTimer);
  const box = $("clone-progress-box");
  let ticks = 0;
  state.clonePollTimer = setInterval(async () => {
    ticks++;
    try {
      const info = await apiJson(`/api/voices/${encodeURIComponent(voiceId)}/status`);
      const st = info.status || "UNKNOWN";
      if (st === "OK") {
        clearInterval(state.clonePollTimer);
        box.innerHTML = `<div class="alert alert-ok">✅ 音色就绪！<code class="mono">${escHtml(voiceId)}</code>（状态：OK）</div>`;
        toast("音色克隆成功！");
        refreshClonedVoices(true);
      } else if (st !== "DEPLOYING") {
        clearInterval(state.clonePollTimer);
        box.innerHTML = `<div class="alert alert-err">音色不可用，状态：${escHtml(st)}</div>`;
      } else {
        box.innerHTML = `<div class="alert alert-info">部署中 (${ticks * 2}s)：<code class="mono">${escHtml(voiceId)}</code> · 状态 DEPLOYING...</div>`;
      }
      if (ticks > 90) {
        clearInterval(state.clonePollTimer);
        box.innerHTML = `<div class="alert alert-warn">轮询超时，请稍后在右侧点击「刷新云端列表」查看状态。</div>`;
      }
    } catch (err) {
      clearInterval(state.clonePollTimer);
      box.innerHTML = `<div class="alert alert-err">查询状态失败：${escHtml(err.message)}</div>`;
    }
  }, 2000);
}

async function refreshClonedVoices(silent = false) {
  try {
    const res = await apiJson("/api/voices");
    state.clonedVoices = res.voices || [];
    renderClonedVoicesTable();
    renderClonedVoicesGrid();
    if (!silent) toast(`已同步 ${state.clonedVoices.length} 个云端复刻音色`);
  } catch (err) {
    if (!silent) toast(err.message, 4000);
    $("voices-table-wrap").innerHTML = `<div class="alert alert-warn">${escHtml(err.message)}</div>`;
  }
}

function renderClonedVoicesTable() {
  const wrap = $("voices-table-wrap");
  if (!state.clonedVoices.length) {
    wrap.innerHTML = `<div class="hint">云端暂无复刻音色。可以在左侧上传一段 10～20 秒音频创建。</div>`;
    return;
  }
  const rows = state.clonedVoices
    .map((v) => {
      const badgeCls = v.status === "OK" ? "badge-ok" : v.status === "DEPLOYING" ? "badge-warn" : "badge-err";
      return `<tr>
        <td><strong>${escHtml(v.display_name || v.prefix || "-")}</strong><div class="mono hint">${escHtml(v.voice_id)}</div></td>
        <td><span class="badge badge-blue">${escHtml(v.target_model || "未记录")}</span></td>
        <td><span class="badge ${badgeCls}">${escHtml(v.status || "OK")}</span></td>
        <td>
          <div class="row-wrap">
            <button class="btn btn-sm" onclick="useClonedVoice('${escHtml(v.voice_id)}','${escHtml(v.display_name || v.voice_id)}','${escHtml(v.target_model || "")}','tts')">短文本合成</button>
            <button class="btn btn-sm" onclick="useClonedVoice('${escHtml(v.voice_id)}','${escHtml(v.display_name || v.voice_id)}','${escHtml(v.target_model || "")}','long')">长文本</button>
            <button class="btn btn-sm btn-danger" onclick="removeClonedVoice('${escHtml(v.voice_id)}')">删除</button>
          </div>
        </td>
      </tr>`;
    })
    .join("");
  wrap.innerHTML = `<table><thead><tr><th>音色</th><th>绑定模型</th><th>状态</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table>`;
}

window.useClonedVoice = (id, name, model, target) => {
  applyVoice(target, { id, name, model: model || null, isCustom: true });
  document.querySelector(`.tab[data-tab="${target}"]`).click();
  toast(`已选中复刻音色：${name}`);
};

window.removeClonedVoice = async (id) => {
  if (!confirm(`确定要从阿里云删除音色 ${id} 吗？删除后无法恢复。`)) return;
  try {
    await apiJson(`/api/voices/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast("已删除音色");
    refreshClonedVoices(true);
  } catch (err) {
    toast(err.message, 4000);
  }
};

// ---------- Voice Picker Dialog ----------

function openVoicePicker(target) {
  state.voicePickerTarget = target;
  $("voice-search").value = "";
  switchVoiceTab("system");
  $("voice-dialog").showModal();
}

function switchVoiceTab(tab) {
  document.querySelectorAll("[data-vtab]").forEach((b) => {
    b.classList.toggle("btn-primary", b.dataset.vtab === tab);
  });
  $("vpanel-system").classList.toggle("hidden", tab !== "system");
  $("vpanel-cloned").classList.toggle("hidden", tab !== "cloned");
  $("vpanel-custom").classList.toggle("hidden", tab !== "custom");
  if (tab === "system") renderSystemVoicesGrid();
  if (tab === "cloned") renderClonedVoicesGrid();
}

async function syncMicrosoftVoices() {
  const target = state.voicePickerTarget;
  const m = getModel($(target + "-model").value);
  if (!m) return;
  const btn = $("btn-sync-ms-voices");
  btn.disabled = true;
  btn.textContent = "⏳ 同步中...";
  try {
    if (m.provider === "edge") {
      const res = await apiJson("/api/microsoft/edge/voices?refresh=1");
      state.edgeVoices = res.voices || [];
      toast(`已同步 ${state.edgeVoices.length} 个 Edge-TTS 在线音色`);
    } else if (m.provider === "azure") {
      const res = await apiJson("/api/microsoft/azure/voices");
      state.azureVoices = res.voices || [];
      toast(`已同步 ${state.azureVoices.length} 个 Azure 官方音色`);
    }
    renderSystemVoicesGrid();
  } catch (err) {
    toast(err.message, 4000);
  } finally {
    btn.disabled = false;
    btn.textContent = "🔄 同步微软全部在线音色";
  }
}

function renderSystemVoicesGrid() {
  const target = state.voicePickerTarget;
  const modelId = $(target + "-model").value;
  const m = getModel(modelId);
  const q = $("voice-search").value.trim().toLowerCase();
  const curId = (target === "tts" ? state.ttsVoice : state.longVoice).id;
  const syncBtn = $("btn-sync-ms-voices");

  if (!m) return;
  const isMs = m.provider === "edge" || m.provider === "azure";
  syncBtn.classList.toggle("hidden", !isMs);

  let all = state.catalog.voices_by_family[m.family] || [];
  let sourceNote = "";
  if (m.provider === "edge" && state.edgeVoices?.length) {
    all = state.edgeVoices;
    sourceNote = `（已同步全部 ${all.length} 个微软 Edge-TTS 在线音色，中文已置顶）`;
  } else if (m.provider === "azure" && state.azureVoices?.length) {
    all = state.azureVoices;
    sourceNote = `（已同步全部 ${all.length} 个 Azure 官方音色，中文已置顶）`;
  } else if (isMs) {
    sourceNote = `（当前展示常用精选 ${all.length} 个；点左侧「同步微软全部在线音色」可拉取全部 300+ 音色）`;
  } else {
    sourceNote = `（共收录 ${all.length} 个常用系统音色；如官方新增其他音色，可点「手动输入音色 ID」直接使用）`;
  }

  if (!m.supports_system_voices) {
    $("voice-system-note").textContent = `${m.name} 仅支持复刻/设计音色，请切换到「我的复刻音色」或「手动输入音色 ID」。`;
    $("voice-system-grid").innerHTML = "";
    return;
  }
  $("voice-system-note").textContent = `当前模型：${m.name} ${sourceNote}`;
  const filtered = all.filter((v) => {
    if (!q) return true;
    return [v.id, v.name, v.gender, v.category, v.languages, v.locale, v.style].join(" ").toLowerCase().includes(q);
  });
  const displayList = filtered.slice(0, 120);
  $("voice-system-grid").innerHTML = displayList
    .map(
      (v) => `<div class="voice-card ${v.id === curId ? "selected" : ""}" onclick="pickSystemVoice('${escHtml(v.id)}','${escHtml(v.name)}')">
        <div class="voice-card-title"><span>${escHtml(v.name)}</span><span class="badge">${escHtml(v.gender)}</span></div>
        <div class="mono hint">${escHtml(v.id)}</div>
        <div class="voice-card-desc">${escHtml(v.style)}</div>
        <div class="row-wrap">
          <span class="badge badge-blue">${escHtml(v.category)}</span>
          ${v.instruct ? '<span class="badge badge-ok">Instruct</span>' : ""}
          ${v.styles?.length ? `<span class="badge badge-ok">${v.styles.length}种风格</span>` : ""}
          ${v.ssml ? '<span class="badge">SSML</span>' : ""}
        </div>
      </div>`
    )
    .join("") + (filtered.length > displayList.length ? `<div class="hint" style="grid-column:1/-1;text-align:center;">共匹配 ${filtered.length} 个，当前展示前 ${displayList.length} 个；请输入关键词缩小搜索范围。</div>` : "");
}

window.pickSystemVoice = (id, name) => {
  applyVoice(state.voicePickerTarget, { id, name, model: null });
  $("voice-dialog").close();
  toast(`已选择音色：${name}`);
};

function renderClonedVoicesGrid() {
  const q = $("voice-search").value.trim().toLowerCase();
  const grid = $("voice-cloned-grid");
  const filtered = state.clonedVoices.filter((v) => {
    if (!q) return true;
    return [v.voice_id, v.display_name, v.target_model].join(" ").toLowerCase().includes(q);
  });
  if (!filtered.length) {
    grid.innerHTML = `<div class="hint">暂无匹配的复刻音色，可点击上方「同步云端复刻音色」。</div>`;
    return;
  }
  grid.innerHTML = filtered
    .map(
      (v) => `<div class="voice-card" onclick="pickClonedInDialog('${escHtml(v.voice_id)}','${escHtml(v.display_name || v.voice_id)}','${escHtml(v.target_model || "")}')">
        <div class="voice-card-title"><span>${escHtml(v.display_name || v.prefix)}</span><span class="badge ${v.status === "OK" ? "badge-ok" : "badge-warn"}">${escHtml(v.status || "OK")}</span></div>
        <div class="mono hint">${escHtml(v.voice_id)}</div>
        <div class="voice-card-desc">绑定模型：${escHtml(v.target_model || "未记录")}</div>
      </div>`
    )
    .join("");
}

window.pickClonedInDialog = (id, name, model) => {
  applyVoice(state.voicePickerTarget, { id, name, model: model || null, isCustom: true });
  $("voice-dialog").close();
  toast(`已选中复刻音色：${name}${model ? `（已自动切到 ${model}）` : ""}`);
};

// ---------- Short Text TTS ----------

async function refreshTtsEstimate() {
  const text = $("tts-text").value || "";
  const model = $("tts-model").value;
  try {
    const est = await apiJson("/api/estimate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, model, max_chunk_chars: 20000 }),
    });
    $("tts-raw-chars").textContent = est.raw_chars.toLocaleString();
    $("tts-eff-chars").textContent = (est.billed_chars ?? est.effective_chars).toLocaleString();
    $("tts-est-sec").textContent = formatDuration(est.estimated_duration_sec);
    $("tts-est-cost").textContent = est.provider === "edge" ? "¥0.0000（免费）" : `¥${est.estimated_cost_cny.toFixed(4)}`;
  } catch {}
}

async function runShortTts() {
  const btn = $("btn-tts-run");
  const errBox = $("tts-error");
  errBox.innerHTML = "";
  btn.disabled = true;
  btn.textContent = "⏳ 合成中...";
  $("tts-meta").textContent = "";

  try {
    const fmt = $("tts-format").value;
    const res = await fetch("/api/tts/synthesize", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        text: $("tts-text").value,
        model: $("tts-model").value,
        voice: state.ttsVoice.id,
        format: fmt,
        sample_rate: Number($("tts-samplerate").value),
        rate: Number($("tts-rate").value),
        pitch: Number($("tts-pitch").value),
        volume: Number($("tts-volume").value),
        instruction: $("tts-instruction").value.trim(),
        enable_ssml: $("tts-ssml").checked,
        azure_style: $("tts-azure-style").value,
        azure_style_degree: Number($("tts-azure-degree").value) || 1.0,
      }),
    });
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      throw new Error(d.error || d.detail || `合成失败 (${res.status})`);
    }
    const blob = await res.blob();
    const actualFmt = res.headers.get("X-Actual-Format") || fmt;
    if (state.ttsBlobUrl) URL.revokeObjectURL(state.ttsBlobUrl);
    state.ttsBlobUrl = URL.createObjectURL(blob);
    $("tts-audio").src = state.ttsBlobUrl;
    $("tts-result").classList.remove("hidden");
    $("tts-audio").play().catch(() => {});

    const dl = $("btn-tts-download");
    dl.href = state.ttsBlobUrl;
    dl.download = `tts_${Date.now()}.${actualFmt}`;
    dl.classList.remove("hidden");

    const rid = res.headers.get("X-Request-Id") || "";
    const delay = res.headers.get("X-First-Package-Delay") || "";
    $("tts-meta").textContent = `${formatBytes(blob.size)}${delay ? ` · 首包 ${delay}ms` : ""}${rid ? ` · ${rid}` : ""}`;
    toast("合成完成！");
  } catch (err) {
    errBox.innerHTML = `<div class="alert alert-err">${escHtml(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "▶ 生成并试听";
  }
}

// ---------- Long Text Jobs ----------

function getLongPrice() {
  const v = $("long-custom-price").value.trim();
  return v ? Number(v) : null;
}

async function previewLongSelection() {
  const ta = $("long-text");
  const fullText = ta.value || "";
  if (!fullText.trim()) return toast("请先输入长文本或上传文件");

  const start = ta.selectionStart ?? 0;
  const end = ta.selectionEnd ?? 0;
  const selected = end > start ? fullText.slice(start, end).trim() : "";

  if (selected) {
    await runLongPreview(selected, `选中片段（${selected.length} 字）`);
    return;
  }

  // No text highlighted: use first chunk from estimate/split
  const est = await runLongEstimate();
  const first = est?.chunks_preview?.[0];
  if (!first || !first.text) return toast("未能生成预览分片，请检查文本内容");
  await runLongPreview(first.text, `第 1 片（${first.chars} 字）`);
}

window.previewLongChunk = async (chunkIndex) => {
  const chunks = state.lastLongEstimate?.chunks_preview || [];
  const item = chunks.find((c) => c.index === chunkIndex);
  if (!item || !item.text) return toast("未找到该分片内容，请先重新点击「预估费用与分片」");
  await runLongPreview(item.text, `第 ${item.index} 片（${item.chars} 字）`);
};

async function runLongPreview(snippet, label) {
  snippet = (snippet || "").trim();
  if (!snippet) return toast("试听文本不能为空");
  if (snippet.length > 20000) return toast("单次试听文本不能超过 20,000 字符，请缩小选中范围");

  const model = $("long-model").value;
  const voice = state.longVoice.id;
  const voiceName = state.longVoice.name || voice;
  const fmt = $("long-format").value;
  const rate = Number($("long-rate").value);
  const pitch = Number($("long-pitch").value);
  const volume = Number($("long-volume").value);
  const instruction = $("long-instruction").value.trim();
  const azureStyle = $("long-azure-style").value;
  const azureStyleDegree = Number($("long-azure-degree").value) || 1.0;
  const curModel = getModel(model);
  const prov = curModel?.provider || "dashscope";

  // Quick cost check and safety guard for very long selections
  let estInfo = null;
  try {
    estInfo = await apiJson("/api/estimate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: snippet,
        model,
        max_chunk_chars: 20000,
        custom_price_per_10k: getLongPrice(),
      }),
    });
  } catch {}

  if (
    snippet.length > 1200 &&
    !confirm(
      `当前试听文本较长（${snippet.length} 字${estInfo ? `，预估约 ¥${estInfo.estimated_cost_cny.toFixed(4)}` : ""}），确定继续试听吗？`
    )
  ) {
    return;
  }

  const box = $("long-preview-box");
  const btn = $("btn-long-preview");
  btn.disabled = true;
  btn.textContent = "⏳ 试听合成中...";
  box.classList.remove("hidden");
  box.innerHTML = `<div class="alert alert-info">正在按当前参数试听 <strong>${escHtml(label)}</strong>（模型：${escHtml(model)} · 音色：${escHtml(voiceName)}）...</div>`;

  try {
    const res = await fetch("/api/tts/synthesize", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        text: snippet,
        model,
        voice,
        format: fmt,
        sample_rate: 24000,
        rate,
        pitch,
        volume,
        instruction,
        azure_style: azureStyle,
        azure_style_degree: azureStyleDegree,
      }),
    });
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      throw new Error(d.error || d.detail || `试听合成失败 (${res.status})`);
    }
    const blob = await res.blob();
    const actualFmt = res.headers.get("X-Actual-Format") || fmt;
    if (state.longPreviewBlobUrl) URL.revokeObjectURL(state.longPreviewBlobUrl);
    state.longPreviewBlobUrl = URL.createObjectURL(blob);

    const rid = res.headers.get("X-Request-Id") || "";
    const delay = res.headers.get("X-First-Package-Delay") || "";
    const costStr =
      prov === "edge"
        ? "免费 ¥0.0000"
        : estInfo
        ? `预估 ¥${estInfo.estimated_cost_cny.toFixed(4)}（${estInfo.billed_chars ?? estInfo.effective_chars} 计费字符）`
        : "";
    const styleLine =
      prov === "azure"
        ? `Azure 风格：${escHtml(azureStyle)}（强度 ${azureStyleDegree.toFixed(1)}）`
        : prov === "edge"
        ? "Edge-TTS 免费模式（仅语速/音高/音量）"
        : instruction
        ? `指令：${escHtml(instruction)}`
        : "指令：（未填写）";

    box.innerHTML = `
      <div class="alert alert-ok" style="margin-top:0;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <span><strong>🎧 试听结果 · ${escHtml(label)}</strong> ${costStr ? `· ${escHtml(costStr)}` : ""}</span>
          <a class="btn btn-sm" href="${state.longPreviewBlobUrl}" download="preview_${Date.now()}.${escHtml(actualFmt)}">⬇ 下载试听</a>
        </div>
        <div class="hint mono mt-8">${escHtml(model)} · ${escHtml(voice)} · rate=${rate.toFixed(1)} · pitch=${pitch.toFixed(1)} · vol=${volume} · ${formatBytes(blob.size)}${delay ? ` · 耗时 ${delay}ms` : ""}${rid ? ` · ${escHtml(rid)}` : ""}</div>
        <div class="hint mt-8">${styleLine}</div>
        <details class="mt-8">
          <summary class="hint" style="cursor:pointer;">查看本次试听文本（${snippet.length} 字）</summary>
          <div class="chunk-text mt-8 preview-snippet">${escHtml(snippet)}</div>
        </details>
        <audio id="long-preview-audio" controls autoplay src="${state.longPreviewBlobUrl}"></audio>
      </div>`;
    toast("试听音频已生成！");
  } catch (err) {
    box.innerHTML = `<div class="alert alert-err" style="margin-top:0;">试听失败：${escHtml(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "🎧 试听当前效果";
  }
}

async function runLongEstimate() {
  const text = $("long-text").value;
  if (!text.trim()) return toast("请先输入长文本或上传文件");
  try {
    const est = await apiJson("/api/estimate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        model: $("long-model").value,
        max_chunk_chars: Number($("long-chunk-size").value) || 500,
        custom_price_per_10k: getLongPrice(),
      }),
    });
    state.lastLongEstimate = est;
    const bal = Number(state.settings.balance || 0);
    const overWarn =
      bal > 0 && est.estimated_cost_cny > bal
        ? `<div class="alert alert-err">⚠️ 预估费用 ¥${est.estimated_cost_cny.toFixed(4)} 超过你设置的参考余额 ¥${bal.toFixed(2)}！</div>`
        : "";
    const previewLimit = Math.min(est.chunks_preview.length, 50);
    const rows = est.chunks_preview
      .slice(0, previewLimit)
      .map(
        (c) => `<tr>
          <td>#${c.index}</td>
          <td>${c.chars}</td>
          <td>${escHtml(c.preview)}</td>
          <td style="white-space:nowrap;"><button type="button" class="btn btn-sm" onclick="previewLongChunk(${c.index})">🎧 试听</button></td>
        </tr>`
      )
      .join("");
    $("long-estimate-box").classList.remove("hidden");
    $("long-estimate-box").innerHTML = `
      <div class="cost-bar">
        <span>总分片：<b>${est.chunk_count} 段</b></span>
        <span>原文字符：<b>${est.raw_chars.toLocaleString()}</b></span>
        <span>估算计费字符：<b>${(est.billed_chars ?? est.effective_chars).toLocaleString()}</b></span>
        <span>参考单价：<b>${est.provider === "edge" ? "免费" : `¥${est.price_per_10k_chars}/万字符`}</b></span>
        <span>预计时长：<b>${formatDuration(est.estimated_duration_sec)}</b></span>
        <span>预估费用：<span class="cost-val">${est.provider === "edge" ? "¥0.0000（免费）" : `¥${est.estimated_cost_cny.toFixed(4)}`}</span></span>
      </div>
      ${overWarn}
      <details class="mt-8">
        <summary class="hint" style="cursor:pointer;">查看前 ${previewLimit} 片切片预览与单段试听（共 ${est.chunk_count} 片）</summary>
        <table class="mt-8"><thead><tr><th style="width:60px;">序号</th><th style="width:64px;">字数</th><th>内容预览</th><th style="width:90px;">操作</th></tr></thead><tbody>${rows}</tbody></table>
      </details>`;
    return est;
  } catch (err) {
    toast(err.message, 4000);
    return null;
  }
}

async function createLongJob(startNow = false) {
  const text = $("long-text").value;
  if (!text.trim()) return toast("请先输入长文本或上传文件");

  const est = await runLongEstimate();
  if (!est) return;
  if (
    startNow &&
    !confirm(
      `即将创建并开始合成：\n· 总段数：${est.chunk_count} 段\n· 估算计费字符：${est.effective_chars.toLocaleString()}\n· 预估费用：¥${est.estimated_cost_cny.toFixed(4)}\n\n确定开始吗？`
    )
  ) {
    return;
  }

  try {
    const res = await apiJson("/api/jobs/create", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: $("long-title").value.trim(),
        text,
        model: $("long-model").value,
        voice: state.longVoice.id,
        format: $("long-format").value,
        sample_rate: 24000,
        rate: Number($("long-rate").value),
        pitch: Number($("long-pitch").value),
        volume: Number($("long-volume").value),
        instruction: $("long-instruction").value.trim(),
        azure_style: $("long-azure-style").value,
        azure_style_degree: Number($("long-azure-degree").value) || 1.0,
        silence_ms: Number($("long-silence-ms").value) || 250,
        max_chunk_chars: Number($("long-chunk-size").value) || 500,
        custom_price_per_10k: getLongPrice(),
      }),
    });
    state.activeJobId = res.job.job_id;
    toast(`已创建任务：${res.job.title}`);
    await refreshJobs();
    if (startNow) {
      await startOrResumeJob(res.job.job_id);
    } else {
      await loadJobDetail(res.job.job_id);
    }
  } catch (err) {
    toast(err.message, 4000);
  }
}

async function refreshJobs() {
  try {
    const res = await apiJson("/api/jobs");
    const jobs = res.jobs || [];
    const wrap = $("jobs-list");
    if (!jobs.length) {
      wrap.innerHTML = `<div class="hint">暂无任务，请在上方创建一个长文本任务。</div>`;
      return;
    }
    wrap.innerHTML = jobs
      .map((j) => {
        const pct = j.total_chunks ? Math.round((j.done_chunks / j.total_chunks) * 100) : 0;
        const badge =
          j.status === "completed"
            ? "badge-ok"
            : j.is_running || j.status === "running"
            ? "badge-blue"
            : j.status === "partial_failed"
            ? "badge-err"
            : "badge-warn";
        return `<div class="job-item ${j.job_id === state.activeJobId ? "active" : ""}" onclick="selectJob('${escHtml(j.job_id)}')">
          <div style="display:flex;justify-content:space-between;gap:6px;">
            <strong>${escHtml(j.title)}</strong>
            <span class="badge ${badge}">${escHtml(j.is_running ? "running" : j.status)}</span>
          </div>
          <div class="hint mt-8">${j.done_chunks}/${j.total_chunks} 段 (${pct}%) · ¥${Number(j.estimate?.estimated_cost_cny || 0).toFixed(4)}</div>
          <div class="mono hint">${escHtml(j.model)} · ${escHtml(j.voice)}</div>
        </div>`;
      })
      .join("");
  } catch (err) {
    toast(err.message, 3000);
  }
}

window.selectJob = async (jobId) => {
  state.activeJobId = jobId;
  refreshJobs();
  await loadJobDetail(jobId);
};

async function loadJobDetail(jobId) {
  try {
    const res = await apiJson(`/api/jobs/${encodeURIComponent(jobId)}`);
    const j = res.job;
    renderJobDetail(j);
    clearTimeout(state.jobPollTimer);
    if (j.is_running || j.status === "running") {
      state.jobPollTimer = setTimeout(() => {
        if (state.activeJobId === jobId) {
          refreshJobs();
          loadJobDetail(jobId);
        }
      }, 1500);
    }
  } catch (err) {
    $("job-detail").innerHTML = `<div class="alert alert-err">${escHtml(err.message)}</div>`;
  }
}

function renderJobDetail(j) {
  const pct = j.total_chunks ? Math.round((j.done_chunks / j.total_chunks) * 100) : 0;
  const mergedHtml = j.merged_file
    ? `<div class="alert alert-ok mt-12">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <span>✅ 已合并完整音频（${formatBytes(j.merged_bytes)} · 方式：${escHtml(j.merge_method || "")}）</span>
          <a class="btn btn-sm btn-primary" href="/api/jobs/${escHtml(j.job_id)}/file/${escHtml(j.merged_file)}?download=1">⬇ 下载完整音频</a>
        </div>
        <audio controls src="/api/jobs/${escHtml(j.job_id)}/file/${escHtml(j.merged_file)}"></audio>
      </div>`
    : "";

  const chunksHtml = j.chunks
    .map((c) => {
      const b =
        c.status === "done"
          ? "badge-ok"
          : c.status === "failed"
          ? "badge-err"
          : c.status === "running"
          ? "badge-blue"
          : "";
      const audioBtn =
        c.status === "done"
          ? `<audio controls preload="none" src="/api/jobs/${escHtml(j.job_id)}/file/${escHtml(c.file)}"></audio>`
          : "";
      const errHtml = c.error ? `<div class="alert alert-err">${escHtml(c.error)}</div>` : "";
      return `<div class="chunk-row">
        <div class="chunk-head">
          <div>
            <strong>片段 #${c.index}</strong>
            <span class="badge ${b}">${escHtml(c.status)}</span>
            <span class="hint">${c.chars} 字${c.bytes ? ` · ${formatBytes(c.bytes)}` : ""}${c.retries ? ` · 重试${c.retries}次` : ""}</span>
          </div>
          <div class="row-wrap">
            <button class="btn btn-sm" ${j.is_running ? "disabled" : ""} onclick="editAndRetryChunk('${escHtml(j.job_id)}',${c.index})">✎ 编辑/重跑</button>
          </div>
        </div>
        <div id="chunk-text-${c.index}" class="chunk-text">${escHtml(c.text)}</div>
        ${errHtml}
        ${audioBtn}
      </div>`;
    })
    .join("");

  $("job-detail").innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:start;gap:10px;flex-wrap:wrap;">
      <div>
        <h3 style="margin:0;">${escHtml(j.title)}</h3>
        <div class="hint mono mt-8">${escHtml(j.model)} · ${escHtml(j.voice)} · ${escHtml(j.format.toUpperCase())} · 停顿 ${j.silence_ms}ms · 预估 ¥${Number(j.estimate?.estimated_cost_cny || 0).toFixed(4)}</div>
      </div>
      <div class="row-wrap">
        ${
          j.is_running
            ? `<button class="btn btn-danger btn-sm" onclick="pauseJob('${escHtml(j.job_id)}')">⏸ 暂停</button>`
            : `<button class="btn btn-primary btn-sm" onclick="startOrResumeJob('${escHtml(j.job_id)}')">${j.done_chunks > 0 && j.done_chunks < j.total_chunks ? "▶ 断点继续" : "▶ 开始/补跑未完成"}</button>`
        }
        <button class="btn btn-sm" onclick="mergeJob('${escHtml(j.job_id)}')">🔗 手动合并已完成段</button>
        <button class="btn btn-danger btn-sm" onclick="removeJob('${escHtml(j.job_id)}')">🗑 删除</button>
      </div>
    </div>
    <div class="progress-wrap"><div class="progress-fill" style="width:${pct}%"></div></div>
    <div class="hint">已完成 ${j.done_chunks} / ${j.total_chunks} 段（失败 ${j.failed_chunks} 段） · ${pct}%</div>
    ${mergedHtml}
    <div class="mt-12" style="max-height:520px;overflow-y:auto;">${chunksHtml}</div>
  `;
}

window.startOrResumeJob = async (jobId) => {
  try {
    await apiJson(`/api/jobs/${encodeURIComponent(jobId)}/start`, { method: "POST" });
    toast("任务已启动（已完成的片段将自动跳过）");
    await refreshJobs();
    await loadJobDetail(jobId);
  } catch (err) {
    toast(err.message, 4000);
  }
};

window.pauseJob = async (jobId) => {
  try {
    await apiJson(`/api/jobs/${encodeURIComponent(jobId)}/pause`, { method: "POST" });
    toast("已发送暂停信号，当前片段完成后停止");
  } catch (err) {
    toast(err.message, 3000);
  }
};

window.mergeJob = async (jobId) => {
  try {
    await apiJson(`/api/jobs/${encodeURIComponent(jobId)}/merge`, { method: "POST" });
    toast("已合并已完成片段！");
    await loadJobDetail(jobId);
  } catch (err) {
    toast(err.message, 4000);
  }
};

window.removeJob = async (jobId) => {
  if (!confirm("确定删除此任务及其所有已生成的音频片段？")) return;
  try {
    await apiJson(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
    state.activeJobId = null;
    $("job-detail").innerHTML = `<div class="hint">任务已删除。</div>`;
    refreshJobs();
  } catch (err) {
    toast(err.message, 4000);
  }
};

window.editAndRetryChunk = async (jobId, index) => {
  const textEl = $(`chunk-text-${index}`);
  const currentText = textEl ? textEl.textContent : "";
  const updated = prompt(`编辑片段 #${index} 文本（点确定将重新合成此段，点取消中止）：`, currentText);
  if (updated === null) return;
  toast(`正在重跑片段 #${index}...`);
  try {
    await apiJson(`/api/jobs/${encodeURIComponent(jobId)}/chunks/${index}/retry`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: updated }),
    });
    toast(`片段 #${index} 重跑成功！`);
    await refreshJobs();
    await loadJobDetail(jobId);
  } catch (err) {
    toast(err.message, 4000);
  }
};

init();
