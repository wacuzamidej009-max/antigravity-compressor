"""Embedded modern HTML/CSS/JS frontend for Antigravity Commander Web Studio (zero external CDN deps)."""

from __future__ import annotations

STUDIO_HTML = r"""<!DOCTYPE html>
<html lang="ru" data-theme="dark">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Antigravity Commander Studio</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0' stop-color='%234f46e5'/%3E%3Cstop offset='1' stop-color='%237c3aed'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect x='3' y='3' width='58' height='58' rx='15' fill='url(%23g)'/%3E%3Cpolygon points='36,11 17,35 31,35 27,54 47,29 33,29' fill='%23ffffff'/%3E%3C/svg%3E" />
<style>
  :root {
    --bg: #0b0f19;
    --bg-elev: #111827;
    --bg-card: rgba(17, 24, 39, 0.88);
    --bg-input: #0f172a;
    --border: rgba(148, 163, 184, 0.16);
    --border-focus: #6366f1;
    --text: #f8fafc;
    --text-muted: #94a3b8;
    --accent: #6366f1;
    --accent-2: #8b5cf6;
    --accent-hover: #4f46e5;
    --success: #10b981;
    --warn: #f59e0b;
    --danger: #ef4444;
    --chip-bg: rgba(99, 102, 241, 0.12);
    --shadow: 0 20px 50px rgba(0, 0, 0, 0.45);
  }
  [data-theme="light"] {
    --bg: #f1f5f9;
    --bg-elev: #ffffff;
    --bg-card: #ffffff;
    --bg-input: #f8fafc;
    --border: rgba(15, 23, 42, 0.12);
    --border-focus: #4f46e5;
    --text: #0f172a;
    --text-muted: #475569;
    --accent: #4f46e5;
    --accent-2: #7c3aed;
    --accent-hover: #4338ca;
    --success: #059669;
    --warn: #d97706;
    --danger: #dc2626;
    --chip-bg: rgba(79, 70, 229, 0.08);
    --shadow: 0 12px 32px rgba(15, 23, 42, 0.08);
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Inter, Roboto, sans-serif;
    background: radial-gradient(circle at 12% 8%, rgba(99,102,241,0.16), transparent 36%),
                radial-gradient(circle at 88% 92%, rgba(16,185,129,0.10), transparent 36%),
                var(--bg);
    color: var(--text);
    min-height: 100vh;
    line-height: 1.48;
  }
  .topbar {
    position: sticky; top: 0; z-index: 20;
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding: 12px 22px;
    background: rgba(11, 15, 25, 0.85);
    backdrop-filter: blur(14px);
    border-bottom: 1px solid var(--border);
  }
  [data-theme="light"] .topbar { background: rgba(255, 255, 255, 0.88); }
  .brand { display: flex; align-items: center; gap: 11px; font-weight: 700; font-size: 16px; }
  .logo-badge {
    width: 34px; height: 34px; border-radius: 10px;
    display: grid; place-items: center; font-size: 17px; color: #fff;
    background: linear-gradient(135deg, var(--accent), var(--accent-2));
    box-shadow: 0 6px 18px rgba(99,102,241,0.35);
  }
  .brand small { display: block; font-weight: 500; font-size: 11px; color: var(--text-muted); }
  .status-pills { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 5px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
    background: var(--bg-elev); border: 1px solid var(--border); color: var(--text-muted);
  }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: #64748b; }
  .dot.on { background: var(--success); box-shadow: 0 0 8px var(--success); }
  .dot.warn { background: var(--warn); }

  .layout {
    max-width: 1320px; margin: 0 auto; padding: 18px 20px 32px;
    display: grid; grid-template-columns: minmax(0, 1.85fr) minmax(310px, 1fr); gap: 18px;
  }
  @media (max-width: 960px) { .layout { grid-template-columns: 1fr; } }

  .card {
    background: var(--bg-card); border: 1px solid var(--border);
    border-radius: 16px; padding: 18px; box-shadow: var(--shadow);
  }
  .stack { display: flex; flex-direction: column; gap: 16px; }
  .card-title {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    font-size: 14px; font-weight: 700; margin: 0 0 12px; letter-spacing: 0.01em;
  }
  .step-num {
    display: inline-grid; place-items: center; width: 22px; height: 22px;
    border-radius: 7px; font-size: 12px; font-weight: 700; color: #fff;
    background: linear-gradient(135deg, var(--accent), var(--accent-2)); margin-right: 7px;
  }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .grow { flex: 1; min-width: 180px; }

  select, input[type="text"], textarea {
    width: 100%; border-radius: 11px; border: 1px solid var(--border);
    background: var(--bg-input); color: var(--text); font-family: inherit;
    font-size: 14px; padding: 10px 12px; outline: none; transition: border-color 0.15s;
  }
  select:focus, input:focus, textarea:focus { border-color: var(--border-focus); }
  textarea#universalInput {
    min-height: 175px; resize: vertical; line-height: 1.5;
    font-family: "Cascadia Code", Consolas, "Segoe UI", monospace; font-size: 13.5px;
  }

  .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 7px;
    border: 1px solid var(--border); background: var(--bg-elev); color: var(--text);
    border-radius: 11px; padding: 9px 14px; font-size: 13.5px; font-weight: 600;
    cursor: pointer; transition: all 0.15s ease; white-space: nowrap;
  }
  .btn:hover { border-color: var(--accent); transform: translateY(-1px); }
  .btn:disabled { opacity: 0.55; cursor: not-allowed; transform: none; }
  .btn-primary {
    border: none; color: #fff; padding: 12px 20px; font-size: 15px;
    background: linear-gradient(135deg, var(--accent), var(--accent-2));
    box-shadow: 0 8px 24px rgba(99,102,241,0.35);
  }
  .btn-primary:hover { filter: brightness(1.08); }
  .btn-success {
    border: none; color: #fff; background: linear-gradient(135deg, #10b981, #059669);
  }
  .btn-ghost { background: transparent; padding: 6px 10px; font-size: 12.5px; color: var(--text-muted); }

  .chips { display: flex; gap: 7px; flex-wrap: wrap; margin-bottom: 10px; }
  .chip {
    border: 1px solid rgba(99,102,241,0.28); background: var(--chip-bg); color: var(--text);
    border-radius: 999px; padding: 5px 11px; font-size: 12.5px; font-weight: 500;
    cursor: pointer; transition: all 0.15s;
  }
  .chip:hover { background: rgba(99,102,241,0.24); }

  .hint-bar {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    margin-top: 8px; font-size: 12.5px; color: var(--text-muted); flex-wrap: wrap;
  }
  .detect-badge {
    display: inline-flex; align-items: center; gap: 6px; padding: 3px 9px;
    border-radius: 8px; font-size: 12px; font-weight: 600;
    background: rgba(99,102,241,0.16); color: #a5b4fc;
  }
  [data-theme="light"] .detect-badge { color: #4338ca; }

  .actions-bar {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    margin-top: 14px; flex-wrap: wrap;
  }

  .result-box { display: none; }
  .result-box.visible { display: block; animation: fadeIn 0.2s ease; }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }

  .route-flow {
    display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
    padding: 10px 12px; border-radius: 11px; margin-bottom: 12px;
    background: rgba(16, 185, 129, 0.10); border: 1px solid rgba(16, 185, 129, 0.28);
    font-size: 13px; font-weight: 600;
  }
  .route-flow.warn {
    background: rgba(245, 158, 11, 0.10); border-color: rgba(245, 158, 11, 0.30);
  }
  .route-flow.err {
    background: rgba(239, 68, 68, 0.10); border-color: rgba(239, 68, 68, 0.30);
  }
  .metrics-grid {
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 12px;
  }
  .metric {
    padding: 10px; border-radius: 11px; background: var(--bg-input); border: 1px solid var(--border);
  }
  .metric .label { font-size: 11px; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.04em; }
  .metric .val { font-size: 18px; font-weight: 800; margin-top: 2px; }
  .metric .val.green { color: var(--success); }

  pre.code-out {
    margin: 0; padding: 12px; border-radius: 11px; background: var(--bg-input);
    border: 1px solid var(--border); max-height: 290px; overflow: auto;
    font-family: "Cascadia Code", Consolas, monospace; font-size: 12px; white-space: pre-wrap;
  }

  .guide-step {
    display: flex; gap: 10px; padding: 10px; border-radius: 11px;
    background: var(--bg-input); border: 1px solid var(--border); margin-bottom: 8px;
  }
  .guide-step:last-child { margin-bottom: 0; }
  .guide-ico { font-size: 18px; line-height: 1.2; }
  .guide-step b { display: block; font-size: 13px; margin-bottom: 2px; }
  .guide-step span { font-size: 12px; color: var(--text-muted); }

  .field { margin-bottom: 10px; }
  .field label { display: block; font-size: 12px; color: var(--text-muted); margin-bottom: 4px; font-weight: 600; }
  .check-row { display: flex; align-items: center; gap: 8px; font-size: 13px; margin: 8px 0 12px; cursor: pointer; }
  .check-row input { width: auto; }

  .toast {
    position: fixed; right: 20px; bottom: 20px; z-index: 99;
    padding: 11px 16px; border-radius: 12px; font-size: 13.5px; font-weight: 600;
    background: #1e293b; color: #fff; border: 1px solid rgba(255,255,255,0.12);
    box-shadow: 0 12px 30px rgba(0,0,0,0.4); opacity: 0; pointer-events: none; transition: opacity 0.2s;
  }
  .toast.show { opacity: 1; }
  details summary { cursor: pointer; font-size: 13px; color: var(--text-muted); font-weight: 600; padding: 6px 0; }
</style>
</head>
<body>

<header class="topbar">
  <div class="brand">
    <div class="logo-badge">⚡</div>
    <div>
      Antigravity Commander Studio
      <small id="versionLabel">v32.2 • Умное сжатие и авто-маршрутизация</small>
    </div>
  </div>
  <div class="status-pills">
    <span class="pill" id="pillAntigravity"><span class="dot"></span>Antigravity IDE</span>
    <span class="pill" id="pillOllama"><span class="dot"></span>Ollama</span>
    <span class="pill" id="pillCompat"><span class="dot"></span>LM Studio / API</span>
    <span class="pill" id="pillGemini"><span class="dot"></span>Gemini</span>
    <button class="btn btn-ghost" onclick="toggleTheme()" title="Сменить тему">🌓 Тема</button>
  </div>
</header>

<main class="layout">
  <!-- LEFT: MAIN SIMPLE WORKFLOW -->
  <div class="stack">
    <!-- STEP 1: PROJECT -->
    <section class="card">
      <div class="card-title">
        <span><span class="step-num">1</span>Выберите папку вашего проекта</span>
        <span id="projectMeta" style="font-size:12px;color:var(--text-muted);font-weight:500;">Не выбран</span>
      </div>
      <div class="row">
        <div class="grow">
          <select id="projectSelect" onchange="switchProject(this.value)"></select>
        </div>
        <button class="btn" onclick="pickFolder()">📁 Выбрать папку</button>
        <button class="btn btn-ghost" onclick="addProjectManual()" title="Ввести путь вручную">✏️ Путь</button>
      </div>
    </section>

    <!-- STEP 2: UNIVERSAL SMART INPUT -->
    <section class="card">
      <div class="card-title">
        <span><span class="step-num">2</span>Вставьте всё, что нужно: задачу, ошибку или ответ ИИ</span>
        <span class="detect-badge" id="detectBadge">Ожидание ввода</span>
      </div>

      <div class="chips">
        <button class="chip" onclick="pasteFromClipboard()">📋 Вставить из буфера</button>
        <button class="chip" onclick="insertTemplate('fix')">🐛 Исправить ошибку</button>
        <button class="chip" onclick="insertTemplate('feat')">✨ Добавить функцию</button>
        <button class="chip" onclick="insertTemplate('opt')">⚡ Оптимизировать код</button>
        <button class="chip" onclick="catchReply()">🧩 Поймать ответ ИИ из буфера</button>
        <button class="chip" onclick="clearInput()">🧹 Очистить</button>
      </div>

      <textarea id="universalInput"
        placeholder="Просто вставьте сюда текст:&#10;• Обычную задачу: «Исправь расчёт скидки в billing.py»&#10;• Ошибку или traceback из терминала (программа сама отделит лог и сожмёт шум)&#10;• Ответ ИИ с патчем SEARCH/REPLACE или diff (программа сама проверит безопасность и применит с откатом)&#10;• Упоминание документа (.docx / .xlsx / .md) — подключится безвекторный PageIndex"
        oninput="updateLiveDetection()"></textarea>

      <div class="hint-bar">
        <span id="routeHint">Авто-маршрут сам выберет лучший канал: локальная песочница → окно Antigravity → буфер обмена.</span>
        <span>Горячая клавиша: <b>Ctrl + Enter</b></span>
      </div>

      <div class="actions-bar">
        <div class="row">
          <button class="btn btn-primary" id="btnAuto" onclick="runAuto('auto')">🚀 Сжать и выполнить автоматически</button>
          <button class="btn" id="btnIDE" onclick="runAuto('antigravity')" title="Сжать и вставить прямо в окно Antigravity">🎯 В Antigravity</button>
          <button class="btn" id="btnSandbox" onclick="runAuto('sandbox')" title="Проверить решение в песочнице с автотестами">🧪 Песочница</button>
          <button class="btn btn-ghost" id="btnPreview" onclick="runAuto('preview')">👁 Только сжать</button>
        </div>
        <label class="check-row" style="margin:0;">
          <input type="checkbox" id="chkAutoApply" />
          <span>Автоприменять патч после 100% тестов</span>
        </label>
      </div>
    </section>

    <!-- STEP 3: RESULT & ONE-CLICK ACTIONS -->
    <section class="card result-box" id="resultCard">
      <div class="card-title">
        <span><span class="step-num">3</span>Результат авто-маршрутизации</span>
        <div class="row">
          <button class="btn btn-success" id="btnApplySuggested" style="display:none;" onclick="applyReturnedPatch()">✅ Применить проверенный патч</button>
          <button class="btn btn-ghost" onclick="copyResult()">📋 Копировать результат</button>
        </div>
      </div>

      <div class="route-flow" id="routeBanner">Готово</div>

      <div class="metrics-grid">
        <div class="metric">
          <div class="label">Было → Стало токенов</div>
          <div class="val" id="resTokens">—</div>
        </div>
        <div class="metric">
          <div class="label">Экономия</div>
          <div class="val green" id="resSaving">—</div>
        </div>
        <div class="metric">
          <div class="label">Канал / Защита</div>
          <div class="val" id="resRoute" style="font-size:14px;">—</div>
        </div>
      </div>

      <details open>
        <summary>Показать итоговый текст / патч / сжатый пакет</summary>
        <pre class="code-out" id="resultText"></pre>
      </details>
    </section>
  </div>

  <!-- RIGHT: GUIDE, ROI & SIMPLE SETTINGS -->
  <aside class="stack">
    <section class="card">
      <div class="card-title"><span>📘 Как пользоваться за 30 секунд</span></div>
      <div class="guide-step">
        <div class="guide-ico">📁</div>
        <div>
          <b>1. Укажите папку проекта один раз</b>
          <span>Нажмите «Выбрать папку». Программа сама проиндексирует код, стек и тесты.</span>
        </div>
      </div>
      <div class="guide-step">
        <div class="guide-ico">📋</div>
        <div>
          <b>2. Вставьте что угодно в одно окно</b>
          <span>Задачу, кусок лога ошибки или скопированный ответ ИИ — разделять вручную не нужно.</span>
        </div>
      </div>
      <div class="guide-step">
        <div class="guide-ico">🚀</div>
        <div>
          <b>3. Нажмите главную синюю кнопку</b>
          <span>Если это патч — проверит и применит с автооткатом. Если задача — сожмёт на ~70% и сам направит в локальную модель с тестами, в окно Antigravity IDE или в буфер.</span>
        </div>
      </div>
    </section>

    <section class="card">
      <div class="card-title">
        <span>💰 Ваша экономия (ROI)</span>
        <button class="btn btn-ghost" onclick="exportRepomix()">📦 Снимок IR</button>
      </div>
      <div class="metrics-grid">
        <div class="metric">
          <div class="label">Запросов</div>
          <div class="val" id="roiRuns">0</div>
        </div>
        <div class="metric">
          <div class="label">Экономия</div>
          <div class="val green" id="roiPct">0%</div>
        </div>
        <div class="metric">
          <div class="label">Сохранено $</div>
          <div class="val" id="roiUsd">$0.00</div>
        </div>
      </div>
      <div id="roiDetail" style="font-size:12px;color:var(--text-muted);">Выберите проект для отображения статистики.</div>
    </section>

    <section class="card">
      <div class="card-title"><span>⚙️ Быстрые настройки ИИ</span></div>
      <div class="field">
        <label>Локальный / облачный пресет (LM Studio, SGLang, Anthropic...)</label>
        <select id="cfgPreset"></select>
      </div>
      <div class="field">
        <label>Модель пресета (оставьте пустым для модели по умолчанию)</label>
        <input type="text" id="cfgCompatModel" placeholder="например qwen2.5-coder-7b-instruct или claude-sonnet-5-5" />
      </div>
      <div class="field">
        <label>Ollama модель (локально на :11434)</label>
        <input type="text" id="cfgOllamaModel" placeholder="qwen2.5-coder:7b" />
      </div>
      <div class="field">
        <label>Gemini модель (если задан GEMINI_API_KEY)</label>
        <input type="text" id="cfgGeminiModel" placeholder="gemini-2.5-flash" />
      </div>
      <label class="check-row">
        <input type="checkbox" id="cfgSandboxTests" checked />
        <span>Автозапуск затронутых тестов в песочнице</span>
      </label>
      <button class="btn" style="width:100%;" onclick="saveSettings()">💾 Сохранить настройки проекта</button>
    </section>
  </aside>
</main>

<div class="toast" id="toast"></div>

<script>
let lastOutputText = "";
let lastSuggestedPatch = "";

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window._t);
  window._t = setTimeout(() => el.classList.remove("show"), 3200);
}

function toggleTheme() {
  const root = document.documentElement;
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
}

async function api(url, payload) {
  const opts = payload !== undefined
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }
    : { method: "GET" };
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

function setPill(id, ok, text) {
  const el = document.getElementById(id);
  el.innerHTML = `<span class="dot ${ok ? 'on' : ''}"></span>${text}`;
}

async function loadState() {
  try {
    const st = await api("/api/state");
    document.getElementById("versionLabel").textContent = `v${st.version} • Умное сжатие и авто-маршрутизация`;
    setPill("pillAntigravity", st.channels.antigravity, st.channels.antigravity ? "Antigravity IDE" : "Antigravity (буфер)");
    setPill("pillOllama", st.channels.ollama, st.channels.ollama ? "Ollama Online" : "Ollama off");
    setPill("pillCompat", st.channels.compat, st.channels.compat_label || "LM Studio / API");
    setPill("pillGemini", st.channels.gemini, st.channels.gemini ? "Gemini API" : "Gemini off");

    const sel = document.getElementById("projectSelect");
    sel.innerHTML = "";
    if (!st.projects.length) {
      sel.innerHTML = `<option value="">— Нажмите «Выбрать папку» справа —</option>`;
      document.getElementById("projectMeta").textContent = "Проект не выбран";
    } else {
      for (const p of st.projects) {
        const opt = document.createElement("option");
        opt.value = p.alias;
        opt.textContent = `${p.alias} (${p.root_path})`;
        if (st.active_project && p.alias === st.active_project.alias) opt.selected = true;
        sel.appendChild(opt);
      }
      if (st.active_project) {
        document.getElementById("projectMeta").textContent =
          `${(st.active_project.stack || []).join(", ")} • ветка: ${st.active_project.git_branch}`;
      }
    }

    const presetSel = document.getElementById("cfgPreset");
    presetSel.innerHTML = `<option value="">— не выбран —</option>`;
    for (const k of st.presets || []) {
      const o = document.createElement("option");
      o.value = k; o.textContent = k;
      if (st.settings && st.settings.openai_compat_preset === k) o.selected = true;
      presetSel.appendChild(o);
    }
    if (st.settings) {
      document.getElementById("cfgCompatModel").value = st.settings.openai_compat_model || "";
      document.getElementById("cfgOllamaModel").value = st.settings.ollama_model || "qwen2.5-coder:7b";
      document.getElementById("cfgGeminiModel").value = st.settings.gemini_model || "gemini-2.5-flash";
      document.getElementById("cfgSandboxTests").checked = !!st.settings.run_impacted_tests;
    }

    if (st.roi) {
      document.getElementById("roiRuns").textContent = st.roi.runs;
      document.getElementById("roiPct").textContent = `${st.roi.saving_pct}%`;
      document.getElementById("roiUsd").textContent = `$${st.roi.saved_usd.toFixed(3)}`;
      document.getElementById("roiDetail").textContent =
        `Сэкономлено ${st.roi.saved_tokens.toLocaleString()} токенов • оффлоад квоты: ${st.roi.offload_pct}%`;
    }
  } catch (e) {
    toast("Ошибка загрузки состояния: " + e.message);
  }
}

function updateLiveDetection() {
  const txt = document.getElementById("universalInput").value.trim();
  const badge = document.getElementById("detectBadge");
  const hint = document.getElementById("routeHint");
  if (!txt) {
    badge.textContent = "Ожидание ввода";
    hint.textContent = "Авто-маршрут сам выберет лучший канал: песочница → окно Antigravity → буфер обмена.";
    return;
  }
  if (txt.includes("<<<<<<< SEARCH") || txt.includes("diff --git") || (txt.includes("--- a/") && txt.includes("+++ b/"))) {
    badge.textContent = "🧩 Распознан патч ИИ";
    hint.textContent = "Нажмите главную кнопку — проверю безопасность через PromptFirewall и безопасно применю патч с откатом.";
  } else if (/Traceback \(most recent call last\)|AssertionError|Exception:|FAILED\s+tests\//i.test(txt)) {
    badge.textContent = "🐛 Распознан лог ошибки / Traceback";
    hint.textContent = "Выделю ключевые строки ошибки, срежу шум, подключу целевые срезы кода и отправлю в лучший канал.";
  } else if (/\.(docx|xlsx|pdf|md|html|csv)\b/i.test(txt)) {
    badge.textContent = "📄 Задача + Документ (PageIndex)";
    hint.textContent = "Автоматически извлеку нужные разделы документа без векторной БД и сожму вместе с кодом.";
  } else {
    badge.textContent = "⚡ Задача разработки";
    hint.textContent = "Сожму контекст в Symbolic Machine-IR, скрою секреты/PII и направлю по оптимальному маршруту.";
  }
}

function insertTemplate(kind) {
  const el = document.getElementById("universalInput");
  const templates = {
    fix: "Найди причину ошибки и исправь минимальным патчем:\n\n[Вставьте сюда текст ошибки или имя файла]",
    feat: "Добавь новую функцию с тестами:\n- Файл / модуль: \n- Что должно делать: ",
    opt: "Оптимизируй производительность и убери узкие места в:\n[Укажите файл или функцию]",
  };
  el.value = templates[kind] || "";
  el.focus();
  updateLiveDetection();
}

function clearInput() {
  document.getElementById("universalInput").value = "";
  updateLiveDetection();
}

async function pasteFromClipboard() {
  try {
    const res = await api("/api/clipboard/read", {});
    if (!res.text) { toast("Буфер обмена пуст"); return; }
    const el = document.getElementById("universalInput");
    el.value = el.value.trim() ? (el.value.trim() + "\n\n" + res.text) : res.text;
    updateLiveDetection();
    toast("Вставлено из буфера обмена");
  } catch (e) { toast("Не удалось прочитать буфер: " + e.message); }
}

async function catchReply() {
  try {
    const res = await api("/api/patch/catch", {});
    if (!res.cleaned_text) { toast("В буфере нет ответа ИИ"); return; }
    document.getElementById("universalInput").value = res.cleaned_text;
    updateLiveDetection();
    toast(res.has_applicable_patch ? "Патч перехвачен и очищен от <think>! Жмите синюю кнопку для применения." : "Текст ответа перехвачен в поле ввода.");
  } catch (e) { toast("Ошибка: " + e.message); }
}

async function pickFolder() {
  try {
    toast("Открываю выбор папки...");
    const res = await api("/api/projects/pick", {});
    if (res.cancelled) return;
    await loadState();
    toast("Подключён проект: " + res.project.alias);
  } catch (e) { toast("Ошибка выбора папки: " + e.message); }
}

async function addProjectManual() {
  const path = prompt("Введите полный путь к папке проекта (например C:\\Projects\\my_app):");
  if (!path || !path.trim()) return;
  try {
    const res = await api("/api/projects/add", { path: path.trim() });
    await loadState();
    toast("Проект добавлен: " + res.project.alias);
  } catch (e) { toast("Ошибка: " + e.message); }
}

async function switchProject(alias) {
  if (!alias) return;
  try {
    await api("/api/projects/switch", { alias });
    await loadState();
    toast("Активный проект: " + alias);
  } catch (e) { toast("Ошибка: " + e.message); }
}

function setBusy(busy) {
  for (const id of ["btnAuto", "btnIDE", "btnSandbox", "btnPreview"]) {
    document.getElementById(id).disabled = busy;
  }
  document.getElementById("btnAuto").textContent = busy
    ? "⏳ Сжимаю и маршрутизирую..."
    : "🚀 Сжать и выполнить автоматически";
}

async function runAuto(mode) {
  const text = document.getElementById("universalInput").value.trim();
  if (!text) { toast("Сначала вставьте задачу, ошибку или патч"); return; }
  setBusy(true);
  try {
    const res = await api("/api/auto", {
      text,
      mode,
      auto_apply: document.getElementById("chkAutoApply").checked,
    });
    renderResult(res);
    await loadState();
  } catch (e) {
    toast("Ошибка: " + e.message);
  } finally {
    setBusy(false);
  }
}

function renderResult(res) {
  const card = document.getElementById("resultCard");
  card.classList.add("visible");
  const banner = document.getElementById("routeBanner");
  banner.className = "route-flow" + (res.ok ? "" : " err");
  banner.textContent = res.headline;

  document.getElementById("resTokens").textContent =
    res.raw_tokens ? `${res.raw_tokens.toLocaleString()} → ${res.compressed_tokens.toLocaleString()}` : "—";
  document.getElementById("resSaving").textContent =
    res.saving_pct !== undefined ? `${res.saving_pct.toFixed(1)}%` : "—";
  document.getElementById("resRoute").textContent = res.route_summary || res.action_taken;

  lastOutputText = res.output_text || "";
  lastSuggestedPatch = res.suggested_patch || "";
  document.getElementById("resultText").textContent = lastOutputText;

  const applyBtn = document.getElementById("btnApplySuggested");
  applyBtn.style.display = lastSuggestedPatch ? "inline-flex" : "none";
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function applyReturnedPatch() {
  if (!lastSuggestedPatch) return;
  try {
    const res = await api("/api/patch/apply", { patch_text: lastSuggestedPatch });
    toast(res.message);
    if (res.ok) document.getElementById("btnApplySuggested").style.display = "none";
    await loadState();
  } catch (e) { toast("Ошибка применения: " + e.message); }
}

async function copyResult() {
  if (!lastOutputText) return;
  try {
    await api("/api/clipboard/copy", { text: lastOutputText });
    toast("Скопировано в буфер обмена");
  } catch (e) {
    navigator.clipboard?.writeText(lastOutputText);
    toast("Скопировано");
  }
}

async function saveSettings() {
  try {
    await api("/api/settings", {
      openai_compat_preset: document.getElementById("cfgPreset").value,
      openai_compat_model: document.getElementById("cfgCompatModel").value.trim(),
      ollama_model: document.getElementById("cfgOllamaModel").value.trim() || "qwen2.5-coder:7b",
      gemini_model: document.getElementById("cfgGeminiModel").value.trim() || "gemini-2.5-flash",
      run_impacted_tests: document.getElementById("cfgSandboxTests").checked,
    });
    await loadState();
    toast("Настройки сохранены в config/compressor.toml");
  } catch (e) { toast("Ошибка сохранения: " + e.message); }
}

async function exportRepomix() {
  try {
    const res = await api("/api/repomix", {});
    renderResult({
      ok: true,
      headline: `📦 Symbolic Machine-IR снимок проекта готов и скопирован в буфер (${res.files_included} файлов, сохранён в ${res.output_path})`,
      raw_tokens: res.raw_tokens,
      compressed_tokens: res.packed_tokens,
      saving_pct: res.saving_pct,
      route_summary: "Symbolic Machine-IR",
      output_text: res.preview,
    });
    toast("Снимок проекта (Machine-IR) готов!");
  } catch (e) { toast("Ошибка: " + e.message); }
}

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    runAuto("auto");
  }
});

loadState();
</script>
</body>
</html>
"""
