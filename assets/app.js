/* Product Hunt 新站监控 — 前端逻辑（原生 JS，无构建） */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = {
    tab: "candidates",
    data: null,
    serverMode: false,
    day: null,
    selected: null,
    bsk: null,
    drawerCtx: null,
    online: false,
    jobs: [],
    polling: false,
    pollUntil: 0,
    candQ: "",
    candStatus: "all",
    candTopic: "all",
    candTodo: false,
    candPassed: false,
    candSort: "score",
    prodQ: "",
    prodResolve: "all",
    historyRange: "30",
    historyQ: "",
    kwScope: "candidates",
    kwQ: "",
    kwMin: 1,
    zhMap: new Map(),
  };

  const ZH_KEY = "ph_zh_v2";
  try {
    const saved = JSON.parse(localStorage.getItem(ZH_KEY) || "{}");
    state.zhMap = new Map(Object.entries(saved));
  } catch (e) {}

  // ------------------------------------------------------------ 基础工具
  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "html") node.innerHTML = value;
      else if (key.startsWith("on") && typeof value === "function") {
        node.addEventListener(key.slice(2), value);
      } else if (key === "style" && typeof value === "object") {
        Object.assign(node.style, value);
      } else {
        node.setAttribute(key, value);
      }
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); return node; }
  function fmtInt(v) { return v === null || v === undefined || v === "" ? "—" : Number(v).toLocaleString("en-US"); }
  function fmtPct(v) { return v === null || v === undefined || v === "" ? "—" : `${Math.round(Number(v) * 10) / 10}%`; }
  function safeUrl(u) {
    if (!u) return "";
    try {
      const parsed = new URL(u, location.href);
      return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : "";
    } catch (e) { return ""; }
  }
  function hostOf(u) { try { return new URL(u).host; } catch (e) { return ""; } }
  function methodLabel(m) {
    return { ph_redirect: "PH 跳转", google: "Google", duckduckgo: "DuckDuckGo", manual: "手动" }[m] || "—";
  }
  function statusLabel(s) {
    return { todo: "待核查", candidate: "候选", watch: "关注", rejected: "淘汰" }[s] || s || "待核查";
  }
  function statusClass(s) { return ["todo", "candidate", "watch", "rejected"].includes(s) ? s : "todo"; }
  function isServer() { return state.serverMode; }
  function todayLabel(iso) { return iso ? String(iso).slice(0, 10) : "—"; }

  async function api(path, options = {}) {
    const opts = { ...options, headers: { "Content-Type": "application/json", ...(options.headers || {}) } };
    const res = await fetch(path, opts);
    let data = {};
    try { data = await res.json(); } catch (e) {}
    if (!res.ok || data.ok === false) throw new Error(data.error || `${res.status} ${res.statusText}`);
    return data;
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast("已复制：" + text, "ok");
    } catch (e) {
      const ta = el("textarea", { style: { position: "fixed", left: "-9999px" } });
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); toast("已复制：" + text, "ok"); }
      catch (err) { toast("复制失败，请手动选择", "error"); }
      ta.remove();
    }
  }

  let toastTimer = null;
  function toast(message, type = "") {
    const node = $("toast");
    node.textContent = message;
    node.className = "toast " + type;
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { node.hidden = true; }, 3200);
  }

  function badge(label, value) {
    if (value === true) return el("span", { class: "badge pass" }, "✓ " + label);
    if (value === false) return el("span", { class: "badge fail" }, "✕ " + label);
    return el("span", { class: "badge unknown" }, "? " + label);
  }

  function statusPill(status) {
    return el("span", { class: "status " + statusClass(status), text: statusLabel(status) });
  }

  // ------------------------------------------------------------ 加载
  async function refresh(first = false) {
    let data = null;
    let server = false;
    if (location.protocol === "file:" && window.PH_DATA) {
      data = window.PH_DATA;
      server = false;
    } else {
      try {
        const qs = state.day ? `?day=${encodeURIComponent(state.day)}` : "";
        data = await api("/api/state" + qs);
        server = true;
      } catch (err) {
        if (window.PH_DATA) {
          data = window.PH_DATA;
          server = false;
        } else {
          $("subtitle").textContent = "暂无数据：请先运行 fetch_ph.py / build_data.py，或启动本地服务。";
          return;
        }
        if (!first) toast("服务不可用，已显示只读缓存", "error");
      }
    }
    state.data = data;
    state.serverMode = server;
    state.online = !!(data && data.online);
    if (!state.day) state.day = data.day || (data.days?.[0]?.day) || null;
    const hash = (location.hash || "").replace("#", "");
    if (first && !["candidates", "products", "history", "keywords", "settings"].includes(hash)) {
      // 还没有录入任何 AITDK 数据时，先落在“全部新品”更好用
      if (!(data.candidates || []).some((c) => c.monthly_visits != null)) state.tab = "products";
    }
    renderAll();
    updateMode();
    if (first) {
      if (["candidates", "products", "history", "keywords", "settings"].includes(hash)) switchTab(hash, false);
    }
  }

  function updateMode() {
    const pill = $("mode-pill");
    if (state.serverMode && state.online) {
      pill.textContent = "线上 Supabase";
      pill.className = "pill online";
    } else if (state.serverMode) {
      pill.textContent = "本地服务";
      pill.className = "pill online";
    } else {
      pill.textContent = "只读模式";
      pill.className = "pill offline";
    }
    $("readonly-banner").hidden = state.serverMode;
    $("run-btn").disabled = !state.serverMode || state.online;
    $("run-btn").title = state.online
      ? "线上只读：抓取请在本机执行"
      : "立即执行一次每日抓取：抓取 UTC 昨天的 featured 产品；是否解析官网取决于设置";
    for (const id of ["btn-save-settings", "btn-check-bsk", "btn-rebuild", "btn-run-now", "btn-resolve-now", "btn-manual-site"]) {
      const btn = $(id);
      if (!btn) continue;
      if (id === "btn-save-settings" || id === "btn-manual-site") {
        btn.disabled = !state.serverMode;
      } else {
        btn.disabled = !state.serverMode || state.online;
      }
    }
    const logsBtn = $("btn-logs");
    if (logsBtn) logsBtn.disabled = !state.serverMode || state.online;
    const daySel = $("day-select");
    if (daySel) daySel.disabled = !state.serverMode;
    const canExport = state.serverMode && !state.online;
    const exportTip = state.online ? "线上暂不提供导出，请在本机导出" : "只读模式不能导出";
    const kwExport = $("kw-export");
    if (kwExport) {
      kwExport.href = canExport
        ? `/api/export/keywords.csv?scope=${encodeURIComponent(state.kwScope)}`
        : "#";
      kwExport.onclick = canExport ? null : (e) => { e.preventDefault(); toast(exportTip, "error"); };
    }
    const historyExport = $("history-export");
    if (historyExport) {
      historyExport.href = canExport ? "/api/export/history.csv" : "#";
      historyExport.onclick = canExport ? null : (e) => { e.preventDefault(); toast(exportTip, "error"); };
    }
  }

  // ------------------------------------------------------------ 整体渲染
  function renderAll() {
    renderHeader();
    renderTabs();
    // 先渲染全部新品，让简介优先进入翻译队列；话题数量多，排在后面
    renderProducts();
    renderCandidates();
    renderHistory();
    renderKeywords();
    renderSettings();
  }

  function renderHeader() {
    const d = state.data || {};
    const job = d.last_job;
    const bits = [];
    if (d.day) bits.push(`数据日期 ${d.day}`);
    if (d.generated_at) bits.push(`生成于 ${String(d.generated_at).replace("T", " ").slice(0, 19)}`);
    if (job) bits.push(`最近任务 ${job.status}${job.kind ? " · " + job.kind : ""}`);
    $("subtitle").textContent = bits.join(" · ") || "加载中…";
  }

  function switchTab(tab, doRender = true) {
    state.tab = tab;
    document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".tab-panel").forEach((p) => { p.hidden = p.id !== `tab-${tab}`; });
    try { history.replaceState(null, "", "#" + tab); } catch (e) {}
    if (doRender) renderAll();
    if (tab === "settings" && state.serverMode) {
      loadJobs();
      loadLogs();
    }
  }

  function renderTabs() {
    document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === state.tab));
    document.querySelectorAll(".tab-panel").forEach((p) => { p.hidden = p.id !== `tab-${state.tab}`; });
  }

  // ------------------------------------------------------------ KPI
  function renderKpis(id, tiles) {
    const root = clear($(id));
    for (const t of tiles) {
      root.appendChild(el("div", { class: "kpi" + (t.accent ? " accent" : "") },
        el("div", { class: "label", text: t.label }),
        el("div", { class: "value", text: t.value }),
        t.note ? el("div", { class: "note", text: t.note }) : null
      ));
    }
  }

  // ------------------------------------------------------------ 候选站点
  function filteredCandidates() {
    const d = state.data || {};
    const list = d.candidates || [];
    const q = state.candQ.toLowerCase();
    return list.filter((c) => {
      if (state.candStatus !== "all" && (c.status || "todo") !== state.candStatus) return false;
      if (state.candTopic !== "all" && !(c.topics || []).includes(state.candTopic)) return false;
      if (!state.candTodo && c.monthly_visits == null && (c.status || "todo") === "todo") return false;
      if (state.candPassed && !c.passed) return false;
      if (!q) return true;
      const hay = [
        c.domain, c.product_name, c.tagline, c.notes, c.status_label,
        (c.topics || []).join(" "), c.keywords_text || "",
        (c.keywords || []).map((k) => k.keyword).join(" "),
      ].filter(Boolean).join(" ").toLowerCase();
      return hay.includes(q);
    });
  }

  function sortCandidates(list) {
    const key = state.candSort;
    const arr = [...list];
    arr.sort((a, b) => {
      if (key === "traffic") return (b.monthly_visits || 0) - (a.monthly_visits || 0);
      if (key === "age") return (a.age_days ?? 99999) - (b.age_days ?? 99999);
      if (key === "votes") return (b.votes_count || 0) - (a.votes_count || 0);
      if (key === "recent") return String(b.first_seen_at || "").localeCompare(String(a.first_seen_at || ""));
      return (b.score || 0) - (a.score || 0);
    });
    return arr;
  }

  function renderCandidates() {
    const d = state.data || {};
    const k = d.kpis || {};
    renderKpis("kpi-candidates", [
      { label: "达标候选", value: fmtInt(k.candidates || 0), note: "四项规则全部通过", accent: true },
      { label: "已加入候选", value: fmtInt(k.shortlisted || 0), note: "从全部新品添加" },
      { label: "待核查", value: fmtInt(k.todo || 0), note: "尚未录入 AITDK 数据" },
      { label: "已录入", value: fmtInt(k.entered || 0), note: `共 ${fmtInt(k.sites || 0)} 个域名` },
      { label: "平均分", value: k.avg_score != null ? k.avg_score : "—", note: "0-100，只统计已补全四项" },
      { label: "关键词", value: fmtInt(k.keyword_count || 0), note: "候选/关注站点聚合" },
    ]);
    renderTrend();

    const topicSel = $("cand-topic");
    const cur = state.candTopic;
    clear(topicSel);
    topicSel.appendChild(el("option", { value: "all", text: "全部话题" }));
    const counts = new Map();
    for (const c of d.candidates || []) {
      for (const t of c.topics || []) counts.set(t, (counts.get(t) || 0) + 1);
    }
    const sortedTopics = [...counts.entries()].sort((a, b) => b[1] - a[1]);
    // 下拉框话题很多；优先翻译最常见的 30 个，避免首次进入翻译队列过长
    requestTranslation(sortedTopics.slice(0, 30).map(([t]) => t));
    sortedTopics.forEach(([t, n]) => {
      const zh = topicZh(t);
      const label = zh && zh !== t ? `${zh} / ${t} (${n})` : `${t} (${n})`;
      topicSel.appendChild(el("option", { value: t, text: label }));
    });
    topicSel.value = counts.has(cur) || cur === "all" ? cur : "all";
    state.candTopic = topicSel.value;

    const list = sortCandidates(filteredCandidates());
    requestTranslation(list.map((c) => c.tagline));
    requestTranslation(list.flatMap((c) => c.topics || []));
    $("cand-count").textContent = `共 ${list.length} 个站点`;
    const tbody = clear($("candidates-table").querySelector("tbody"));
    if (!list.length) {
      tbody.appendChild(el("tr", {}, el("td", { colspan: 12, class: "empty", text: "没有匹配的站点。先在“全部新品”里点“加入候选”。" })));
      return;
    }
    for (const c of list) {
      const tr = el("tr", { onclick: (e) => { if (!e.target.closest("button,a")) openDrawer(c.domain); } });
      tr.dataset.domain = c.domain;
      tr.appendChild(el("td", { class: "num" }, el("strong", { text: c.score != null ? c.score : "—" })));
      const zhTag = taglineZh(c.tagline);
      const topicsZh = (c.topics || []).map(topicZh);
      const origTopics = (c.topics || []).join(" / ");
      const topicsTranslated = (c.topics || []).some((t, i) => topicsZh[i] && topicsZh[i] !== t);
      const nameCell = el("td", {},
        el("div", { class: "name" }, c.product_name || c.domain || "（未知）"),
        zhTag
          ? el("div", { class: "zh-tagline", text: zhTag })
          : (c.tagline ? el("div", { class: "orig-tagline", text: c.tagline }) : null),
        zhTag && c.tagline ? el("div", { class: "orig-tagline", text: c.tagline }) : null,
        topicsZh.length
          ? el("div", { class: "zh-topics", text: topicsZh.join(" / ") })
          : null,
        topicsTranslated ? el("div", { class: "orig-topics", text: origTopics }) : null
      );
      tr.appendChild(nameCell);

      const url = safeUrl(c.real_url) || (c.domain ? `https://${c.domain}/` : "");
      const domainCell = el("td", {});
      if (url) {
        domainCell.appendChild(el("a", { class: "domain", href: url, target: "_blank", rel: "noreferrer", text: c.domain }));
      } else {
        domainCell.appendChild(el("span", { class: "domain", text: c.domain || "未解析" }));
      }
      domainCell.appendChild(el("div", { class: "small", text: methodLabel(c.resolve_method) }));
      domainCell.appendChild(el("button", {
        class: "link-btn", text: "复制域名", onclick: (e) => { e.stopPropagation(); copyText(c.domain || ""); },
      }));
      tr.appendChild(domainCell);

      tr.appendChild(el("td", { class: "num", text: c.age_days != null ? `${fmtInt(c.age_days)} 天` : "—" }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(c.monthly_visits) }));
      tr.appendChild(el("td", { class: "num", text: fmtPct(c.search_share) }));
      tr.appendChild(el("td", { class: "num", text: fmtPct(c.direct_share) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt((c.keywords || []).length) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(c.votes_count) }));

      const badges = el("td", {}, el("div", { class: "badge-row" },
        badge("新站", c.pass_age),
        badge("3k+", c.pass_traffic),
        badge("搜索", c.pass_search),
        badge("直访", c.pass_direct)
      ));
      tr.appendChild(badges);
      tr.appendChild(el("td", {}, statusPill(c.status)));
      tr.appendChild(el("td", {}, el("div", { class: "row-actions" },
        state.online ? el("button", {
          class: "link-btn", text: "抓取 AITDK",
          onclick: (e) => { e.stopPropagation(); requestOnlineTraffic(c.domain, e.currentTarget); },
        }) : state.serverMode ? el("button", {
          class: "link-btn", text: "抓取 AITDK",
          onclick: (e) => { e.stopPropagation(); fetchTraffic(c.domain, e.currentTarget); },
        }) : null,
        el("button", {
          class: "link-btn", text: "录入",
          onclick: (e) => { e.stopPropagation(); openDrawer(c.domain); },
        }),
        el("button", {
          class: "link-btn danger", text: "删除",
          onclick: (e) => { e.stopPropagation(); deleteCandidate(c.domain); },
        })
      )));
      tbody.appendChild(tr);
    }
  }

  function renderTrend() {
    const d = state.data || {};
    const root = clear($("trend-chart"));
    const legend = clear($("trend-legend"));
    legend.appendChild(el("span", { class: "item" }, el("span", { class: "swatch", style: { background: "var(--series-1)" } }), "新品"));
    legend.appendChild(el("span", { class: "item" }, el("span", { class: "swatch", style: { background: "var(--series-2)" } }), "达标"));
    const days = (d.days || []).slice(0, 14).reverse();
    if (!days.length) {
      root.appendChild(el("div", { class: "trend-empty", text: "暂无历史数据" }));
      return;
    }
    const passedByDay = new Map();
    for (const c of d.candidates || []) {
      if (c.passed && c.launch_date) passedByDay.set(c.launch_date, (passedByDay.get(c.launch_date) || 0) + 1);
    }
    const max = Math.max(1, ...days.map((x) => x.total || 0), ...days.map((x) => passedByDay.get(x.day) || 0));
    for (const day of days) {
      const total = day.total || 0;
      const passed = passedByDay.get(day.day) || 0;
      const bars = el("div", { class: "trend-bars" },
        el("div", { class: "trend-bar", title: `${day.day} 新品 ${total}`, style: { height: `${Math.max(2, (total / max) * 100)}%` } }),
        el("div", { class: "trend-bar passed", title: `${day.day} 达标 ${passed}`, style: { height: `${Math.max(2, (passed / max) * 100)}%` } })
      );
      root.appendChild(el("div", { class: "trend-col" }, bars, el("div", { class: "trend-label", text: day.day.slice(5) })));
    }
  }

  // ------------------------------------------------------------ 全部新品
  function renderProducts() {
    const d = state.data || {};
    const ps = d.products || [];
    const resolved = ps.filter((p) => ["ok", "manual"].includes(p.resolve_status)).length;
    const pending = ps.filter((p) => p.resolve_status === "pending").length;
    const failed = ps.filter((p) => p.resolve_status === "failed").length;
    renderKpis("kpi-products", [
      { label: "当日新品", value: fmtInt(ps.length), note: d.day || "" },
      { label: "已解析", value: fmtInt(resolved), note: "真实官网已拿到", accent: true },
      { label: "待解析", value: fmtInt(pending), note: "可用 bsk 批量解析" },
      { label: "解析失败", value: fmtInt(failed), note: "可在抽屉里手动填域名" },
      { label: "已录入", value: fmtInt(ps.filter((p) => p.site && p.site.monthly_visits != null).length), note: "已填 AITDK 数据" },
    ]);

    const daySel = $("day-select");
    const cur = state.day;
    clear(daySel);
    for (const item of d.days || []) {
      daySel.appendChild(el("option", { value: item.day, text: `${item.day}（${item.total}）` }));
    }
    if (cur) daySel.value = cur;

    const q = state.prodQ.toLowerCase();
    const list = ps.filter((p) => {
      if (state.prodResolve !== "all" && p.resolve_status !== state.prodResolve) return false;
      if (!q) return true;
      const hay = [p.name, p.tagline, p.registrable_domain, (p.topics || []).join(" ")].filter(Boolean).join(" ").toLowerCase();
      return hay.includes(q);
    });
    requestTranslation(list.map((p) => p.tagline));
    requestTranslation(list.flatMap((p) => p.topics || []));
    $("prod-count").textContent = `共 ${list.length} 个产品`;
    const tbody = clear($("products-table").querySelector("tbody"));
    if (!list.length) {
      tbody.appendChild(el("tr", {}, el("td", { colspan: 9, class: "empty", text: "没有匹配的产品。" })));
      return;
    }
    for (const p of list) {
      const tr = el("tr", {});
      const name = el("td", {},
        el("div", { class: "name" }, p.name || "（未命名）")
      );
      tr.appendChild(name);
      const zh = taglineZh(p.tagline);
      const topicsZh = (p.topics || []).map(topicZh);
      const origTopics = (p.topics || []).join(" / ");
      const topicsTranslated = (p.topics || []).some((t, i) => topicsZh[i] && topicsZh[i] !== t);
      tr.appendChild(el("td", {},
        zh ? el("div", { class: "zh-tagline", text: zh }) : null,
        p.tagline ? el("div", { class: "orig-tagline", text: p.tagline }) : null,
        !zh && p.tagline && !zhFailed.has((p.tagline || "").trim())
          ? el("div", { class: "zh-loading", text: "翻译中…" }) : null,
        !p.tagline ? "—" : null
      ));
      tr.appendChild(el("td", {},
        el("div", { class: "zh-topics", text: topicsZh.join(" / ") || "—" }),
        topicsTranslated ? el("div", { class: "orig-topics", text: origTopics }) : null
      ));

      const url = safeUrl(p.real_url);
      const domCell = el("td", {});
      if (url) {
        domCell.appendChild(el("a", { href: url, target: "_blank", rel: "noreferrer", text: p.registrable_domain || hostOf(url) }));
        domCell.appendChild(el("div", { class: "small", text: `${methodLabel(p.resolve_method)}${p.resolve_error ? " · " + p.resolve_error.slice(0, 60) : ""}` }));
      } else {
        domCell.appendChild(el("span", { class: "small", text: p.resolve_status === "failed" ? "解析失败" : p.resolve_status === "store" ? "商店/非站点" : "待解析" }));
        if (p.resolve_error) domCell.appendChild(el("div", { class: "small", text: p.resolve_error.slice(0, 80) }));
        if (p.ph_url) domCell.appendChild(el("a", { class: "small", href: p.ph_url, target: "_blank", rel: "noreferrer", text: "打开 PH ↗" }));
      }
      tr.appendChild(domCell);
      tr.appendChild(el("td", { class: "num", text: fmtInt(p.votes_count) }));
      const reg = p.meta && (p.meta.manual_registration_date || p.meta.registration_date);
      tr.appendChild(el("td", { text: reg ? todayLabel(reg) : "—" }));
      tr.appendChild(el("td", { class: "num", text: p.site ? fmtInt(p.site.monthly_visits) : "—" }));
      tr.appendChild(el("td", {}, statusPill(p.site?.status || "todo")));

      const canAdd = !!p.registrable_domain && ["ok", "manual"].includes(p.resolve_status);
      const added = ["candidate", "watch"].includes(p.site?.status);
      let addBtn = null;
      if (canAdd) {
        addBtn = el("button", {
          class: "link-btn" + (added ? " muted" : ""),
          text: added ? "已在候选" : "加入候选",
          disabled: added ? "" : null,
          onclick: (e) => { e.stopPropagation(); if (!added) addToCandidates(p); },
        });
      } else if (!p.registrable_domain) {
        addBtn = el("button", {
          class: "link-btn", text: "加候选",
          title: "先填写真实域名，再自动加入候选",
          onclick: (e) => { e.stopPropagation(); openProduct(p, true); },
        });
      }
      const actions = el("td", {}, el("div", { class: "row-actions" },
        addBtn,
        url ? el("a", { class: "link-btn", href: url, target: "_blank", rel: "noreferrer", text: "官网" }) : null,
        p.ph_url ? el("a", { class: "link-btn", href: p.ph_url, target: "_blank", rel: "noreferrer", text: "PH" }) : null
      ));
      tr.appendChild(actions);
      tbody.appendChild(tr);
    }
  }

  // ------------------------------------------------------------ 历史记录
  function filteredHistory() {
    const list = state.data?.history || [];
    let out = list;
    if (state.historyRange !== "all") out = out.slice(0, Number(state.historyRange) || 30);
    const q = state.historyQ.toLowerCase();
    if (q) {
      out = out.filter((h) => [h.day, h.top_product, (h.top_topics || []).join(" ")]
        .filter(Boolean).join(" ").toLowerCase().includes(q));
    }
    return out;
  }

  function renderHistory() {
    const d = state.data || {};
    const all = d.history || [];
    const k = d.kpis || {};
    renderKpis("kpi-history", [
      { label: "历史天数", value: fmtInt(k.history_days ?? all.length), note: "所有已抓取日期" },
      { label: "累计抓取产品", value: fmtInt(k.history_products ?? 0), note: "含历史导入" },
      { label: "累计已解析", value: fmtInt(k.history_resolved ?? 0), note: "已拿到真实官网" },
      { label: "站点库已录入", value: fmtInt(k.entered ?? 0), note: "AITDK 手动录入" },
      { label: "站点库达标", value: fmtInt(k.candidates ?? 0), note: "四项规则全过", accent: true },
    ]);
    const list = filteredHistory();
    requestTranslation(list.flatMap((h) => h.top_topics || []));
    $("history-count").textContent = `共 ${list.length} 天`;

    const tbody = clear($("history-table").querySelector("tbody"));
    if (!list.length) {
      tbody.appendChild(el("tr", {}, el("td", { colspan: 13, class: "empty", text: "没有匹配的历史数据。" })));
      return;
    }
    for (const h of list) {
      const tr = el("tr", {});
      tr.appendChild(el("td", {}, el("strong", { text: h.day })));
      tr.appendChild(el("td", { class: "num", text: fmtInt(h.total) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(h.resolved) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(h.pending) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(h.failed) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(h.store) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(h.no_website) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(h.sites) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(h.entered) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(h.passed) }));
      tr.appendChild(el("td", { class: "num", text: fmtInt(h.keywords) }));
      const historyTopicsZh = (h.top_topics || []).map(topicZh);
      const historyTopicsOrig = (h.top_topics || []).join(" / ");
      const historyTopicsTranslated = (h.top_topics || []).some(
        (t, i) => historyTopicsZh[i] && historyTopicsZh[i] !== t
      );
      tr.appendChild(el("td", {},
        el("div", { class: "small", text: h.top_product || "—" }),
        (h.top_topics || []).length
          ? el("div", { class: "zh-topics", text: historyTopicsZh.join(" / ") })
          : null,
        historyTopicsTranslated
          ? el("div", { class: "orig-topics", text: historyTopicsOrig })
          : null
      ));
      tr.appendChild(el("td", {}, el("button", {
        class: "link-btn", text: "查看当天",
        onclick: () => openHistoryDay(h.day),
      })));
      tbody.appendChild(tr);
    }
  }

  async function openHistoryDay(day) {
    if (!state.serverMode) return toast("只读模式不能切换日期", "error");
    state.day = day;
    switchTab("products", false);
    await refresh();
  }

  // ------------------------------------------------------------ 关键词
  function renderKeywords() {
    const d = state.data || {};
    const src = state.kwScope === "all" ? (d.keywords_all || []) : (d.keywords || []);
    const q = state.kwQ.toLowerCase();
    const minSites = Math.max(1, Number(state.kwMin) || 1);
    const list = src.filter((k) => {
      if ((k.site_count || 0) < minSites) return false;
      if (!q) return true;
      return [k.keyword, (k.domains || []).join(" ")].filter(Boolean).join(" ").toLowerCase().includes(q);
    });
    $("kw-count").textContent = `共 ${list.length} 个关键词`;
    const tbody = clear($("keywords-table").querySelector("tbody"));
    if (!list.length) {
      tbody.appendChild(el("tr", {}, el("td", { colspan: 6, class: "empty", text: "还没有关键词。录入 AITDK 关键词后会自动聚合。" })));
    } else {
      for (const k of list) {
        const tr = el("tr", {});
        tr.appendChild(el("td", {}, el("span", { class: "mono", text: k.keyword || "" })));
        tr.appendChild(el("td", { class: "num", text: fmtInt(k.site_count) }));
        tr.appendChild(el("td", { class: "num", text: fmtInt(k.total_volume) }));
        tr.appendChild(el("td", { class: "num", text: fmtInt(k.total_traffic) }));
        tr.appendChild(el("td", { class: "num", text: k.avg_position != null ? (Math.round(k.avg_position * 10) / 10) : "—" }));
        const domains = el("td", {});
        for (const domain of k.domains || []) {
          domains.appendChild(el("button", {
            class: "link-btn", text: domain,
            onclick: () => openDrawer(domain),
          }));
          domains.appendChild(document.createTextNode(" "));
        }
        tr.appendChild(domains);
        tbody.appendChild(tr);
      }
    }

    const bars = clear($("keyword-bars"));
    const top = [...list].sort((a, b) => (b.site_count || 0) - (a.site_count || 0)).slice(0, 15);
    if (!top.length) {
      bars.appendChild(el("div", { class: "empty", text: "暂无关键词" }));
      return;
    }
    const max = Math.max(1, ...top.map((k) => k.site_count || 0));
    for (const k of top) {
      bars.appendChild(el("div", { class: "rank-row" },
        el("div", { class: "rank-label", text: k.keyword || "", title: k.keyword || "" }),
        el("div", { class: "rank-track" }, el("div", { class: "rank-fill", style: { width: `${Math.max(2, (k.site_count / max) * 100)}%` } })),
        el("div", { class: "rank-val", text: `${k.site_count} 站` })
      ));
    }
    const exportLink = $("kw-export");
    if (exportLink && state.serverMode) exportLink.href = `/api/export/keywords.csv?scope=${encodeURIComponent(state.kwScope)}`;
  }

  // ------------------------------------------------------------ 设置
  function fillSettings(force = false) {
    const d = state.data || {};
    const s = d.settings || {};
    const active = document.activeElement;
    if (!force && active && active.closest && active.closest("#tab-settings")) return;
    const set = (id, value) => { const n = $(id); if (n) n.value = value ?? ""; };
    set("set-age", s.max_domain_age_days);
    set("set-visits", s.min_monthly_visits);
    set("set-search", s.min_search_share);
    set("set-direct", s.min_direct_share);
    $("set-featured").checked = !!s.featured_only;
    $("set-autoresolve").checked = !!s.auto_resolve;
    $("set-searchfirst").checked = !!s.prefer_search;
    set("set-maxresolve", s.max_resolve_per_run);
    set("set-settle", s.bsk_settle_seconds);
    set("set-proxy", s.ph_proxy || "");
    $("set-schedule").checked = s.schedule_enabled !== false;
    set("set-time", s.schedule_time || "08:05");
    set("set-port", s.server_port || 8787);
  }

  function renderSettings() {
    fillSettings();
    const d = state.data || {};
    const list = clear($("status-list"));
    const line = (label, value, kind = "") => list.appendChild(el("div", { class: "status-line" },
      el("span", { class: "dot " + kind }), el("span", { text: label + "：" }), el("strong", { text: value })
    ));
    line("PH token", state.online ? "本机 .env（线上抓取请在本机执行）" : (d.token_configured ? "已配置" : "未配置（.env）"), state.online ? "warn" : (d.token_configured ? "ok" : "bad"));
    line("服务模式", state.online ? "线上 Supabase（可录入/修改）" : (state.serverMode ? "本地服务（可编辑）" : "只读（未启动 server）"), state.serverMode ? "ok" : "warn");
    if (state.online) {
      line("bsk / traffic.cv", "仅在本机执行", "warn");
    } else if (state.bsk) {
      const daemon = state.bsk.daemon || {};
      const browsers = state.bsk.browsers || {};
      line("bsk 守护进程", daemon.ok ? "运行中" : "未运行", daemon.ok ? "ok" : "bad");
      line("浏览器连接", browsers.ok ? `已连接 ${browsers.connected || 0} 个` : "未连接", browsers.ok ? "ok" : "bad");
    } else {
      line("bsk", "未检查（点“检查 bsk”）", "warn");
    }
    const job = d.last_job;
    line("最近任务", job ? `${job.kind || ""} · ${job.status} · ${String(job.created_at || "").replace("T", " ").slice(0, 19)}` : "暂无", job && job.status === "failed" ? "bad" : "ok");
    renderJobs();
  }

  function renderJobs() {
    const tbody = clear($("jobs-table").querySelector("tbody"));
    const jobs = state.jobs && state.jobs.length ? state.jobs : (state.data?.last_job ? [state.data.last_job] : []);
    if (!jobs.length) {
      tbody.appendChild(el("tr", {}, el("td", { colspan: 8, class: "empty", text: "暂无任务记录" })));
      return;
    }
    for (const j of jobs) {
      const stats = j.stats || {};
      const bits = [];
      if (stats.fetch?.fetched != null) bits.push(`抓取 ${stats.fetch.fetched}`);
      if (stats.resolve?.ok_count != null) bits.push(`解析 ${stats.resolve.ok_count}`);
      if (stats.resolve?.failed != null) bits.push(`失败 ${stats.resolve.failed}`);
      if (stats.generated?.products != null) bits.push(`生成 ${stats.generated.products}`);
      const tr = el("tr", {},
        el("td", { class: "num", text: j.id }),
        el("td", { text: j.kind || "" }),
        el("td", { text: j.trigger || "" }),
        el("td", {}, el("span", { class: "status " + (j.status === "success" ? "candidate" : j.status === "failed" ? "rejected" : "watch"), text: j.status })),
        el("td", { class: "small", text: String(j.started_at || j.created_at || "").replace("T", " ").slice(0, 19) }),
        el("td", { class: "small", text: String(j.finished_at || "").replace("T", " ").slice(0, 19) || "—" }),
        el("td", { class: "small", text: bits.join(" · ") || "—" }),
        el("td", { class: "small", text: (j.error || "").slice(0, 80) || "—" })
      );
      tbody.appendChild(tr);
    }
  }

  async function saveSettings() {
    if (!isServer()) return toast("只读模式不能保存", "error");
    const cfg = {
      max_domain_age_days: Number($("set-age").value),
      min_monthly_visits: Number($("set-visits").value),
      min_search_share: Number($("set-search").value),
      min_direct_share: Number($("set-direct").value),
      featured_only: $("set-featured").checked,
      auto_resolve: $("set-autoresolve").checked,
      prefer_search: $("set-searchfirst").checked,
      max_resolve_per_run: Number($("set-maxresolve").value),
      bsk_settle_seconds: Number($("set-settle").value),
      ph_proxy: $("set-proxy").value.trim(),
      schedule_enabled: $("set-schedule").checked,
      schedule_time: $("set-time").value || "08:05",
      server_port: Number($("set-port").value),
      rdap_concurrency: state.data?.settings?.rdap_concurrency ?? 4,
    };
    try {
      const res = await api("/api/settings", { method: "POST", body: JSON.stringify(cfg) });
      toast("设置已保存", "ok");
      if (state.data) state.data.settings = res.settings;
      await refresh();
    } catch (err) { toast("保存失败：" + err.message, "error"); }
  }

  async function checkBsk() {
    if (!isServer()) return toast("只读模式不能检查", "error");
    if (state.online) return toast("线上环境请在本机执行 bsk 检查", "error");
    toast("检查 bsk…");
    try {
      state.bsk = await api("/api/bsk-status");
      renderSettings();
      const ok = state.bsk.daemon?.ok && state.bsk.browsers?.ok;
      toast(ok ? "bsk 已连接" : "bsk 未就绪，请启动 daemon 并打开 Chrome", ok ? "ok" : "error");
    } catch (err) { toast("检查失败：" + err.message, "error"); }
  }

  async function rebuild() {
    if (!isServer()) return toast("只读模式不能重建", "error");
    if (state.online) return toast("线上环境请在本机执行重建", "error");
    try { await api("/api/rebuild", { method: "POST", body: "{}" }); toast("data.js 已重建", "ok"); await refresh(); }
    catch (err) { toast("重建失败：" + err.message, "error"); }
  }

  async function startRun() {
    if (!isServer()) return toast("只读模式不能抓取", "error");
    if (state.online) return toast("线上环境请在本机执行抓取", "error");
    try {
      const res = await api("/api/run", { method: "POST", body: "{}" });
      if (res.skipped) return toast(res.error || "已有任务在运行", "error");
      const autoResolve = !!state.data?.settings?.auto_resolve;
      toast(autoResolve ? "已启动抓取（含官网解析）" : "已启动抓取（只抓产品）", "ok");
      state.pollSince = Date.now();
      state.pollUntil = Date.now() + 180000;
      pollJob();
    } catch (err) { toast("启动失败：" + err.message, "error"); }
  }

  async function startResolve() {
    if (!isServer()) return toast("只读模式不能解析", "error");
    if (state.online) return toast("线上环境请在本机执行解析", "error");
    try {
      const res = await api("/api/resolve", { method: "POST", body: "{}" });
      if (res.skipped) return toast(res.error || "已有解析任务在运行", "error");
      toast("已启动批量解析", "ok");
      state.pollSince = Date.now();
      state.pollUntil = Date.now() + 180000;
      pollJob();
    } catch (err) { toast("启动失败：" + err.message, "error"); }
  }

  async function loadJobs() {
    if (!isServer()) { renderJobs(); return; }
    try { state.jobs = (await api("/api/jobs?limit=20")).jobs || []; renderJobs(); } catch (e) {}
  }

  async function loadLogs() {
    if (!isServer()) { $("log-box").textContent = "只读模式没有日志。"; return; }
    if (state.online) { $("log-box").textContent = "线上环境不提供本地日志，请在本机查看。"; return; }
    try {
      const res = await api("/api/logs?tail=120");
      $("log-box").textContent = `${res.file}\n\n${res.lines || "（空）"}`;
    } catch (err) { $("log-box").textContent = "读取失败：" + err.message; }
  }

  async function pollJob() {
    if (state.polling) return;
    state.polling = true;
    let lastStatus = "";
    try {
      while (Date.now() < state.pollUntil) {
        const res = await api("/api/job");
        const job = res.job;
        if (job) {
          const created = job.created_at ? new Date(job.created_at).getTime() : 0;
          const isNew = !state.pollSince || created >= state.pollSince - 5000;
          if (!isNew && !["queued", "running"].includes(job.status)) {
            // 子进程还没写入新任务，继续等
            await new Promise((r) => setTimeout(r, 1200));
            continue;
          }
          if (state.data) state.data.last_job = job;
          renderHeader();
          renderSettings();
          if (job.status !== lastStatus) {
            lastStatus = job.status;
            toast(`任务 #${job.id} ${job.status}`, job.status === "success" ? "ok" : "");
          }
          if (["queued", "running"].includes(job.status)) {
            await new Promise((r) => setTimeout(r, 2500));
            continue;
          }
          await refresh();
          toast(`任务 #${job.id} ${job.status}`, job.status === "success" ? "ok" : "");
          return;
        }
        await new Promise((r) => setTimeout(r, 1500));
      }
    } catch (e) {
      // 服务暂不可用时静默结束
    } finally {
      state.polling = false;
    }
  }

  // ------------------------------------------------------------ 抽屉
  function findCandidate(domain) {
    return (state.data?.candidates || []).find((c) => c.domain === domain) || null;
  }

  async function openDrawer(domain) {
    if (!domain) return;
    let detail = null;
    let candidate = findCandidate(domain);
    if (isServer()) {
      try { detail = await api("/api/site?domain=" + encodeURIComponent(domain)); }
      catch (e) { detail = null; }
    }
    if (!detail) {
      if (!candidate) return toast("找不到这个站点", "error");
      detail = {
        site: candidate,
        meta: { registration_date: candidate.registration_date, manual_registration_date: candidate.manual_registration_date },
        keywords: candidate.keywords || [],
        snapshots: candidate.snapshots || [],
        product: candidate.ph_key ? { ph_key: candidate.ph_key, name: candidate.product_name, tagline: candidate.tagline, ph_url: candidate.ph_url, real_url: candidate.real_url } : null,
      };
    }
    state.selected = domain;
    renderDrawer(detail, candidate);
    $("drawer").hidden = false;
    document.body.style.overflow = "hidden";
  }

  function closeDrawer() {
    $("drawer").hidden = true;
    document.body.style.overflow = "";
    state.selected = null;
    state.drawerCtx = null;
  }

  function keywordsText(detail, candidate) {
    if (candidate && candidate.keywords_text) return candidate.keywords_text;
    return (detail.keywords || []).map((k) => {
      const bits = [k.keyword];
      if (k.volume != null) bits.push(k.volume);
      if (k.traffic != null) bits.push(k.traffic);
      return bits.join(" | ");
    }).join("\n");
  }

  function renderSegBar(site) {
    const parts = [
      ["搜索", site.search_share, "var(--series-1)", false],
      ["直接", site.direct_share, "var(--series-2)", false],
      ["社交", site.social_share, "var(--series-3)", false],
      ["推荐", site.referral_share, "var(--series-4)", false],
      ["付费", site.paid_share, "var(--series-5)", false],
    ];
    const known = parts.filter((p) => p[1] !== null && p[1] !== undefined && p[1] !== "");
    if (!known.length) return el("div", { class: "hint", text: "还没有流量结构数据。" });
    const sum = known.reduce((acc, p) => acc + Number(p[1] || 0), 0);
    if (sum < 100) parts.push(["其他", Math.max(0, 100 - sum), "var(--series-6)", true]);
    const bar = el("div", { class: "seg-bar" });
    const legend = el("div", { class: "seg-legend" });
    for (const [label, value, color, isOther] of parts) {
      if (value === null || value === undefined || value === "" || Number(value) <= 0) continue;
      const v = Number(value);
      const seg = el("div", {
        class: "seg" + (color === "var(--series-4)" ? " yellow" : ""),
        title: `${label} ${fmtPct(v)}`,
        style: { background: color, flex: String(Math.max(v, 0.4)) },
      });
      if (v >= 8) seg.textContent = `${Math.round(v)}%`;
      bar.appendChild(seg);
      legend.appendChild(el("span", { class: "item" },
        el("span", { class: "swatch", style: { background: color } }),
        `${label} ${fmtPct(v)}`
      ));
    }
    const wrap = el("div", {});
    wrap.appendChild(bar);
    wrap.appendChild(legend);
    if (sum > 100) wrap.appendChild(el("div", { class: "hint", text: "占比合计超过 100%，请检查 AITDK 数据。" }));
    return wrap;
  }

  function renderSparkline(snapshots) {
    const points = (snapshots || []).map((s) => Number(s.monthly_visits)).filter((v) => !Number.isNaN(v) && v > 0);
    if (points.length < 2) return el("div", { class: "spark-empty", text: "至少保存两次不同的月访问后，这里会出现趋势线。" });
    const w = 520, h = 56, pad = 5;
    const min = Math.min(...points), max = Math.max(...points);
    const span = max - min || 1;
    const coords = points.map((v, i) => {
      const x = pad + (i / (points.length - 1)) * (w - pad * 2);
      const y = h - pad - ((v - min) / span) * (h - pad * 2);
      return [x, y];
    });
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    svg.setAttribute("class", "spark");
    const poly = document.createElementNS(ns, "polyline");
    poly.setAttribute("points", coords.map((p) => p.join(",")).join(" "));
    poly.setAttribute("fill", "none");
    poly.setAttribute("stroke", "var(--series-1)");
    poly.setAttribute("stroke-width", "2");
    poly.setAttribute("stroke-linejoin", "round");
    poly.setAttribute("stroke-linecap", "round");
    svg.appendChild(poly);
    const last = coords[coords.length - 1];
    const dot = document.createElementNS(ns, "circle");
    dot.setAttribute("cx", last[0]);
    dot.setAttribute("cy", last[1]);
    dot.setAttribute("r", "4");
    dot.setAttribute("fill", "var(--series-1)");
    svg.appendChild(dot);
    const minText = document.createElementNS(ns, "text");
    minText.setAttribute("x", pad);
    minText.setAttribute("y", h - 1);
    minText.setAttribute("fill", "var(--muted)");
    minText.setAttribute("font-size", "10");
    minText.textContent = `低 ${fmtInt(min)}`;
    svg.appendChild(minText);
    const maxText = document.createElementNS(ns, "text");
    maxText.setAttribute("x", w - pad);
    maxText.setAttribute("y", 10);
    maxText.setAttribute("text-anchor", "end");
    maxText.setAttribute("fill", "var(--muted)");
    maxText.setAttribute("font-size", "10");
    maxText.textContent = `高 ${fmtInt(max)}`;
    svg.appendChild(maxText);
    return svg;
  }

  function renderDrawer(detail, candidate) {
    const site = detail.site || {};
    const meta = detail.meta || {};
    const product = detail.product || {};
    const domain = site.domain || "";
    state.drawerCtx = { detail, candidate };
    requestTranslation([product.tagline]);
    const zhTag = taglineZh(product.tagline);
    $("drawer-title").textContent = product.name || site.domain || "站点详情";
    $("drawer-sub").textContent = [site.domain, zhTag || product.tagline].filter(Boolean).join(" · ");
    const body = clear($("drawer-body"));
    if (!domain) {
      body.appendChild(el("div", { class: "hint", text: "这个产品还没有解析出真实域名。请先填写官网域名/网址。" }));
      return;
    }
    const disabled = !isServer();
    const siteUrl = safeUrl(product.real_url) || (domain ? `https://${domain}/` : "");

    const links = el("div", { class: "link-row" },
      siteUrl ? el("a", { href: siteUrl, target: "_blank", rel: "noreferrer", text: "打开官网 ↗" }) : null,
      el("button", { class: "link-btn", text: "复制域名", onclick: () => copyText(domain) }),
      state.online ? el("button", {
        class: "link-btn", text: "请求本机抓取 AITDK",
        onclick: (e) => { e.stopPropagation(); requestOnlineTraffic(domain, e.currentTarget); },
      }) : state.serverMode ? el("button", {
        class: "link-btn", text: "自动抓取 AITDK 数据",
        onclick: (e) => { e.stopPropagation(); fetchTraffic(domain, e.currentTarget); },
      }) : null,
      el("a", { href: "https://aitdk.com/", target: "_blank", rel: "noreferrer", text: "打开 AITDK ↗" }),
      product.ph_url ? el("a", { href: product.ph_url, target: "_blank", rel: "noreferrer", text: "PH 页面 ↗" }) : null,
      el("button", { class: "link-btn danger", text: "删除站点", onclick: () => deleteCandidate(domain) })
    );
    body.appendChild(el("div", { class: "drawer-section" }, links,
      el("div", { class: "hint", text: state.online
        ? "线上点“抓取 AITDK”会把任务排队到本机：需要本机开机并运行 start_traffic_worker.cmd + bsk daemon。也可以直接在下面手动录入。"
        : "打开官网后，点浏览器里的 AITDK 扩展（默认 Alt+D），把月访问/搜索占比/直访占比/关键词填到下面。" })
    ));

    const ev = candidate || {};
    body.appendChild(el("div", { class: "drawer-section" },
      el("h3", { text: "筛选结果" }),
      el("div", { class: "score-hero" },
        el("span", { class: "num", text: ev.score != null ? ev.score : "—" }),
        el("span", { class: "unit", text: "综合评分 / 100" }),
        el("span", { class: "unit", text: ev.passed ? "· 全部达标" : ev.complete ? "· 未全部达标" : "· 数据待补全" })
      ),
      el("div", { class: "criteria", style: { marginTop: "8px" } },
        el("div", { class: "criterion" }, "域名 ≤ 365 天", el("span", { class: "right" }, badge("新站", ev.pass_age))),
        el("div", { class: "criterion" }, "月访问 ≥ 3,000", el("span", { class: "right" }, badge("流量", ev.pass_traffic))),
        el("div", { class: "criterion" }, "搜索占比 ≥ 20%", el("span", { class: "right" }, badge("搜索", ev.pass_search))),
        el("div", { class: "criterion" }, "直接访问 ≥ 20%", el("span", { class: "right" }, badge("直访", ev.pass_direct)))
      )
    ));

    body.appendChild(el("div", { class: "drawer-section" },
      el("h3", { text: "流量结构" }),
      renderSegBar(site)
    ));

    // 手动录入表单
    const form = el("div", { class: "drawer-section" });
    form.appendChild(el("h3", { text: "AITDK 数据（手动录入）" }));
    const field = (label, input, hint) => el("label", { class: "field" }, label, input, hint ? el("span", { class: "hint", text: hint }) : null);
    const numInput = (value, step = "1", min = "0") => el("input", {
      type: "number", step, min, value: value ?? "", disabled: disabled ? "" : null,
    });
    const regDate = meta.manual_registration_date || meta.registration_date || "";
    const regInput = el("input", { type: "date", value: regDate ? String(regDate).slice(0, 10) : "", disabled: disabled ? "" : null });
    const visitsInput = numInput(site.monthly_visits);
    const searchInput = numInput(site.search_share, "0.1");
    const directInput = numInput(site.direct_share, "0.1");
    const socialInput = numInput(site.social_share, "0.1");
    const referralInput = numInput(site.referral_share, "0.1");
    const paidInput = numInput(site.paid_share, "0.1");
    const kwArea = el("textarea", { disabled: disabled ? "" : null, placeholder: "每行一个关键词，可带 | 搜索量 | 流量\n例如：ai headshot | 1200 | 300" });
    kwArea.value = keywordsText(detail, candidate);
    const notesInput = el("textarea", { disabled: disabled ? "" : null, placeholder: "备注：为什么值得做 / 竞品 / 风险…" });
    notesInput.value = site.notes || "";
    const tagsInput = el("input", { type: "text", value: site.tags || "", disabled: disabled ? "" : null, placeholder: "标签，逗号分隔" });
    const statusSelect = el("select", { disabled: disabled ? "" : null });
    for (const [value, label] of [["todo", "待核查"], ["candidate", "候选"], ["watch", "关注"], ["rejected", "淘汰"]]) {
      statusSelect.appendChild(el("option", { value, text: label }));
    }
    statusSelect.value = site.status || "todo";

    form.appendChild(el("div", { class: "field-row" },
      field("域名注册日期", regInput, "RDAP 自动填；可手动修正"),
      field("月访问量", visitsInput)
    ));
    form.appendChild(el("div", { class: "field-row three" },
      field("搜索占比 %", searchInput),
      field("直接访问 %", directInput),
      field("社交 %", socialInput)
    ));
    form.appendChild(el("div", { class: "field-row three" },
      field("推荐 %", referralInput),
      field("付费 %", paidInput),
      field("状态", statusSelect)
    ));
    form.appendChild(field("核心关键词", kwArea, "支持：关键词 或 关键词 | 搜索量 | 流量；逗号/Tab 也识别"));
    form.appendChild(field("备注", notesInput));
    form.appendChild(field("标签", tagsInput));

    const gather = () => ({
      domain,
      registration_date: regInput.value || "",
      monthly_visits: visitsInput.value === "" ? null : Number(visitsInput.value),
      search_share: searchInput.value === "" ? null : Number(searchInput.value),
      direct_share: directInput.value === "" ? null : Number(directInput.value),
      social_share: socialInput.value === "" ? null : Number(socialInput.value),
      referral_share: referralInput.value === "" ? null : Number(referralInput.value),
      paid_share: paidInput.value === "" ? null : Number(paidInput.value),
      keywords: kwArea.value,
      notes: notesInput.value,
      tags: tagsInput.value,
      status: statusSelect.value,
    });

    async function save(next = false) {
      if (!isServer()) return toast("只读模式不能保存", "error");
      try {
        const res = await api("/api/site", { method: "POST", body: JSON.stringify(gather()) });
        toast("已保存", "ok");
        await refresh();
        if (next) {
          closeDrawer();
          const nextCand = nextTodo(domain);
          if (nextCand) openDrawer(nextCand.domain);
          else toast("没有更多待核查站点", "ok");
          return;
        }
        if (res.detail) renderDrawer(res.detail, findCandidate(domain));
      } catch (err) { toast("保存失败：" + err.message, "error"); }
    }

    const actions = el("div", { class: "form-actions" },
      el("button", { class: "btn primary", text: "保存", disabled: disabled ? "" : null, onclick: () => save(false) }),
      el("button", { class: "btn", text: "保存并下一个", disabled: disabled ? "" : null, onclick: () => save(true) }),
      el("button", {
        class: "btn ghost", text: "刷新 RDAP", disabled: disabled ? "" : null,
        onclick: async () => {
          try {
            await api("/api/rdap", { method: "POST", body: JSON.stringify({ domain }) });
            toast("RDAP 已刷新", "ok");
            await refresh();
            openDrawer(domain);
          } catch (err) { toast("RDAP 失败：" + err.message, "error"); }
        },
      })
    );
    form.appendChild(actions);
    body.appendChild(form);

    // 历史快照
    body.appendChild(el("div", { class: "drawer-section" },
      el("h3", { text: "月访问历史" }),
      renderSparkline(detail.snapshots || [])
    ));

    // 产品链接 / 修正域名
    if (product.ph_key) {
      const fix = el("div", { class: "drawer-section" },
        el("h3", { text: "链接与修正" }),
        el("div", { class: "link-row" },
          product.ph_url ? el("a", { href: product.ph_url, target: "_blank", rel: "noreferrer", text: "PH 页面 ↗" }) : null,
          safeUrl(product.real_url) ? el("a", { href: safeUrl(product.real_url), target: "_blank", rel: "noreferrer", text: "当前官网 ↗" }) : null
        )
      );
      if (isServer()) {
        const input = el("input", { type: "text", placeholder: "如果真实官网不对，填新的域名/网址" });
        fix.appendChild(el("div", { class: "field-row", style: { marginTop: "10px" } },
          el("label", { class: "field" }, "修正真实网址", input,
            el("button", {
              class: "btn ghost", text: "保存域名",
              style: { alignSelf: "flex-start" },
              onclick: async () => {
                if (!input.value.trim()) return toast("请填写域名", "error");
                try {
                  const res = await api("/api/product/domain", { method: "POST", body: JSON.stringify({ ph_key: product.ph_key, value: input.value.trim() }) });
                  toast("域名已更新", "ok");
                  await refresh();
                  const newDomain = res.result?.registrable;
                  if (newDomain) openDrawer(newDomain);
                } catch (err) { toast("更新失败：" + err.message, "error"); }
              },
            })
          )
        ));
      }
      body.appendChild(fix);
    }
  }

  function nextTodo(exclude) {
    const list = (state.data?.candidates || []).filter((c) =>
      c.domain !== exclude && (c.status || "todo") === "todo" && c.monthly_visits == null
    );
    list.sort((a, b) => (b.votes_count || 0) - (a.votes_count || 0));
    return list[0] || null;
  }

  async function addToCandidates(product) {
    if (!state.serverMode) return toast("只读模式不能操作", "error");
    try {
      const res = await api("/api/candidate", {
        method: "POST",
        body: JSON.stringify({ ph_key: product.ph_key }),
      });
      toast("已加入候选", "ok");
      // 重置候选页筛选，确保新加入的站点能马上看到
      state.candQ = "";
      state.candStatus = "all";
      state.candTopic = "all";
      state.candPassed = false;
      state.candTodo = false;
      if ($("cand-q")) $("cand-q").value = "";
      if ($("cand-status")) $("cand-status").value = "all";
      if ($("cand-passed")) $("cand-passed").checked = false;
      if ($("cand-todo")) $("cand-todo").checked = false;
      await refresh();
      switchTab("candidates", false);
      highlightCandidate(res.domain || product.registrable_domain);
    } catch (err) {
      toast("加入候选失败：" + err.message, "error");
    }
  }

  function highlightCandidate(domain) {
    if (!domain) return;
    for (const row of document.querySelectorAll("#candidates-table tbody tr")) {
      if (row.dataset.domain === domain) {
        row.classList.add("selected");
        row.scrollIntoView({ block: "center", behavior: "smooth" });
        setTimeout(() => row.classList.remove("selected"), 3200);
        return;
      }
    }
  }

  async function deleteCandidate(domain) {
    if (!state.serverMode) return toast("只读模式不能删除", "error");
    if (!window.confirm(`确定删除候选站点 ${domain}？\n会同时删除它的 AITDK 数据、关键词和快照。`)) return;
    try {
      await api("/api/site/delete", {
        method: "POST",
        body: JSON.stringify({ domain }),
      });
      toast("已删除", "ok");
      if (state.selected === domain) closeDrawer();
      await refresh();
      switchTab("candidates", false);
    } catch (err) {
      toast("删除失败：" + err.message, "error");
    }
  }

  async function requestOnlineTraffic(domain, btn) {
    if (!state.online) return fetchTraffic(domain, btn);
    const original = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "提交中…";
    }
    try {
      const res = await api("/api/traffic-request", {
        method: "POST",
        body: JSON.stringify({ domain }),
      });
      toast(res.existed ? "已有抓取任务在排队，本机处理中…" : "已提交，等待本机 worker 抓取…", "ok");
      if (btn) btn.textContent = "排队中…";
      let lastError = "";
      for (let i = 0; i < 90; i++) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        let latest = null;
        try {
          const st = await api(`/api/traffic-request?domain=${encodeURIComponent(domain)}`);
          latest = st.request;
        } catch (e) {
          continue;
        }
        if (!latest) continue;
        if (latest.status === "done") {
          toast("AITDK 已抓取完成", "ok");
          await refresh();
          switchTab("candidates", false);
          highlightCandidate(domain);
          if (!$("drawer").hidden && state.selected === domain) openDrawer(domain);
          return;
        }
        if (latest.status === "error") {
          toast("抓取失败：" + (latest.error || "本机 worker 报错"), "error");
          return;
        }
        if (latest.error) lastError = String(latest.error).split("\n")[0].slice(0, 160);
        if (btn) {
          btn.title = lastError || "";
          if (latest.status === "claimed") btn.textContent = "本机抓取中…";
          else if (lastError) btn.textContent = "等待本机 bsk…";
          else btn.textContent = "排队中…";
        }
      }
      toast("已提交，但等待超时" + (lastError
        ? "：" + lastError
        : "。请确认本机 start_traffic_worker.cmd 和 bsk daemon 正在运行"), "error");
    } catch (err) {
      toast("提交失败：" + err.message, "error");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = original || "抓取 AITDK";
      }
    }
  }

  async function fetchTraffic(domain, btn) {
    if (!state.serverMode) return toast("只读模式不能抓取：请先运行 start_server.cmd 后刷新页面", "error");
    if (state.online) return toast("线上环境请在本机执行 AITDK 抓取", "error");
    const original = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "抓取中…";
    }
    try {
      const res = await api("/api/traffic", {
        method: "POST",
        body: JSON.stringify({ domain }),
      });
      const savedDomain = res.domain || domain;
      toast("AITDK 数据已抓取", "ok");
      await refresh();
      switchTab("candidates", false);
      highlightCandidate(savedDomain);
      if (!$("drawer").hidden && state.selected === savedDomain) {
        openDrawer(savedDomain);
      }
    } catch (err) {
      const msg = String((err && err.message) || err);
      const friendly = /Failed to fetch|NetworkError|Load failed|network/i.test(msg)
        ? "无法连接本地服务（127.0.0.1:8787）。请先运行 start_server.cmd 并保持窗口打开，然后刷新页面"
        : msg;
      toast("抓取失败：" + friendly, "error");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = original || "抓取 AITDK";
      }
    }
  }

  function openManualSite() {
    if (!isServer()) return toast("只读模式不能添加", "error");
    state.drawerCtx = null;
    $("drawer-title").textContent = "手动添加站点";
    $("drawer-sub").textContent = "添加不在 Product Hunt 抓取里的站点；关键词会进入关键词机会";
    const body = clear($("drawer-body"));
    const field = (label, input, hint) => el("label", { class: "field" }, label, input,
      hint ? el("span", { class: "hint", text: hint }) : null);
    const makeInput = (attrs) => el("input", attrs);
    const domainInput = makeInput({ type: "text", placeholder: "example.com 或 https://example.com" });
    const regInput = makeInput({ type: "date" });
    const visitsInput = makeInput({ type: "number", min: "0", step: "1", placeholder: "如 12000" });
    const searchInput = makeInput({ type: "number", min: "0", max: "100", step: "0.1" });
    const directInput = makeInput({ type: "number", min: "0", max: "100", step: "0.1" });
    const socialInput = makeInput({ type: "number", min: "0", max: "100", step: "0.1" });
    const referralInput = makeInput({ type: "number", min: "0", max: "100", step: "0.1" });
    const paidInput = makeInput({ type: "number", min: "0", max: "100", step: "0.1" });
    const kwArea = el("textarea", { placeholder: "每行一个关键词，可带 | 搜索量 | 流量\n例如：ai headshot | 1200 | 300" });
    const notesInput = el("textarea", { placeholder: "备注：为什么值得做 / 竞品 / 风险…" });
    const tagsInput = makeInput({ type: "text", placeholder: "标签，逗号分隔" });
    const statusSelect = el("select", {});
    for (const [value, label] of [["candidate", "候选"], ["watch", "关注"], ["todo", "待核查"], ["rejected", "淘汰"]]) {
      statusSelect.appendChild(el("option", { value, text: label }));
    }
    statusSelect.value = "candidate";

    body.appendChild(el("div", { class: "drawer-section" },
      el("h3", { text: "站点信息" }),
      el("div", { class: "field-row" },
        field("域名（必填）", domainInput, "支持直接粘贴 https://example.com/path，会自动取主域名"),
        field("域名注册日期", regInput)
      ),
      el("div", { class: "field-row three" },
        field("月访问量", visitsInput),
        field("搜索占比 %", searchInput),
        field("直接访问 %", directInput)
      ),
      el("div", { class: "field-row three" },
        field("社交 %", socialInput),
        field("推荐 %", referralInput),
        field("付费 %", paidInput)
      ),
      el("div", { class: "field-row" },
        field("状态", statusSelect),
        field("标签", tagsInput)
      ),
      field("核心关键词", kwArea, "每行一个，可带搜索量/流量；保存后会进入关键词机会"),
      field("备注", notesInput)
    ));

    const save = async () => {
      const domain = domainInput.value.trim();
      if (!domain) return toast("请填写域名", "error");
      const num = (node) => (node.value === "" ? null : Number(node.value));
      const payload = {
        domain,
        registration_date: regInput.value || "",
        monthly_visits: num(visitsInput),
        search_share: num(searchInput),
        direct_share: num(directInput),
        social_share: num(socialInput),
        referral_share: num(referralInput),
        paid_share: num(paidInput),
        keywords: kwArea.value,
        notes: notesInput.value,
        tags: tagsInput.value,
        status: statusSelect.value,
      };
      try {
        const res = await api("/api/site", { method: "POST", body: JSON.stringify(payload) });
        toast("已添加站点", "ok");
        closeDrawer();
        state.candQ = "";
        state.candStatus = "all";
        state.candTopic = "all";
        state.candPassed = false;
        state.candTodo = false;
        if ($("cand-q")) $("cand-q").value = "";
        if ($("cand-status")) $("cand-status").value = "all";
        if ($("cand-passed")) $("cand-passed").checked = false;
        if ($("cand-todo")) $("cand-todo").checked = false;
        await refresh();
        switchTab("candidates", false);
        highlightCandidate(res.detail?.site?.domain || domain);
      } catch (err) {
        toast("添加失败：" + err.message, "error");
      }
    };

    body.appendChild(el("div", { class: "form-actions" },
      el("button", { class: "btn primary", text: "保存并加入候选", onclick: save }),
      el("button", { class: "btn ghost", text: "取消", onclick: closeDrawer })
    ));
    $("drawer").hidden = false;
    document.body.style.overflow = "hidden";
  }

  function openProduct(product, addCandidate = false) {
    if (product.registrable_domain) return openDrawer(product.registrable_domain);
    // 没有域名：先让用户填真实域名
    state.drawerCtx = { detail: { site: {}, product }, candidate: null };
    requestTranslation([product.tagline]);
    $("drawer-title").textContent = product.name || "填写真实域名";
    $("drawer-sub").textContent = taglineZh(product.tagline) || product.tagline || "";
    const body = clear($("drawer-body"));
    const input = el("input", { type: "text", placeholder: "example.com 或 https://example.com" });
    body.appendChild(el("div", { class: "drawer-section" },
      el("h3", { text: "这个产品还没有解析出真实官网" }),
      el("div", { class: "hint", text: "可以打开 PH 页面看官网，或直接填域名。保存后会创建站点，继续录入 AITDK 数据。" }),
      el("div", { class: "link-row", style: { marginTop: "8px" } },
        product.ph_url ? el("a", { href: product.ph_url, target: "_blank", rel: "noreferrer", text: "打开 PH 页面 ↗" }) : null
      ),
      el("label", { class: "field", style: { marginTop: "10px" } }, "真实域名 / 官网",
        input,
        el("button", {
          class: "btn primary", text: addCandidate ? "保存并加入候选" : "保存域名",
          disabled: isServer() ? null : "",
          onclick: async () => {
            if (!input.value.trim()) return toast("请填写域名", "error");
            try {
              const res = await api("/api/product/domain", { method: "POST", body: JSON.stringify({ ph_key: product.ph_key, value: input.value.trim() }) });
              toast("域名已保存", "ok");
              await refresh();
              const domain = res.result?.registrable;
              if (addCandidate) {
                closeDrawer();
                await addToCandidates(product);
              } else if (domain) {
                openDrawer(domain);
              }
            } catch (err) { toast("保存失败：" + err.message, "error"); }
          },
        })
      )
    ));
    $("drawer").hidden = false;
    document.body.style.overflow = "hidden";
  }

  // ------------------------------------------------------------ 自动中文翻译
  const TOPIC_GLOSSARY = {
    "artificial intelligence": "人工智能",
    "developer tools": "开发者工具",
    "productivity": "生产力",
    "saas": "SaaS",
    "mac": "Mac",
    "design tools": "设计工具",
    "marketing": "营销",
    "sales": "销售",
    "open source": "开源",
    "tech": "科技",
    "api": "API",
    "analytics": "分析",
    "no-code": "无代码",
    "fintech": "金融科技",
    "social media": "社交媒体",
    "photography": "摄影",
    "travel": "旅行",
    "music": "音乐",
    "hardware": "硬件",
    "education": "教育",
    "health": "健康",
    "e-commerce": "电商",
    "crypto": "加密",
    "web3": "Web3",
    "engineering": "工程",
    "recruiting": "招聘",
    "customer support": "客户支持",
    "video": "视频",
    "video cameras": "摄像机",
    "animation": "动画",
    "writing": "写作",
    "security": "安全",
    "privacy": "隐私",
    "automation": "自动化",
    "workflow": "工作流",
    "data": "数据",
    "machine learning": "机器学习",
    "generative ai": "生成式 AI",
    "large language models": "大语言模型",
    "chatgpt": "ChatGPT",
    "openai": "OpenAI",
    "github": "GitHub",
    "software engineering": "软件工程",
    "menu bar apps": "菜单栏应用",
    "vibe coding": "Vibe Coding",
    "customer communication": "客户沟通",
    "health & fitness": "健康与健身",
    "social networking": "社交网络",
    "virtual assistants": "虚拟助手",
    "website builder": "建站工具",
    "chrome extensions": "Chrome 扩展",
    "task management": "任务管理",
    "personal finance": "个人理财",
    "user experience": "用户体验",
    "ux design": "UX 设计",
    "email marketing": "邮件营销",
    "web design": "网页设计",
    "design templates": "设计模板",
    "3d modeling": "3D 建模",
    "augmented reality": "增强现实",
    "video cameras": "摄像机",
    "maker tools": "创客工具",
    "global nomad": "数字游民",
    "inclusivity": "包容性",
    "hiring": "招聘",
    "investing": "投资",
    "accounting": "会计",
    "books": "图书",
    "fashion": "时尚",
    "shopping": "购物",
    "accessories": "配件",
    "art": "艺术",
    "digital art": "数字艺术",
    "languages": "语言",
    "kids": "儿童",
    "kids & parenting": "儿童与育儿",
    "construction": "建筑",
    "cars": "汽车",
    "database": "数据库",
    "games": "游戏",
    "audio": "音频",
    "messaging": "消息",
    "payments": "支付",
    "development": "开发",
    "apple": "Apple",
    "android": "Android",
    "ios": "iOS",
    "slack": "Slack",
    "youtube": "YouTube",
    "seo": "SEO",
    "advertising": "广告",
    "email": "邮件",
    "notes": "笔记",
    "meetings": "会议",
    "search": "搜索",
    "home": "家居",
    "photo & video": "照片与视频",
    "product design": "产品设计",
    "design": "设计",
    "venture capital": "风险投资",
    "fundraising": "融资",
    "software": "软件",
  };

  const zhQueue = [];
  const zhPending = new Set();
  const zhFailed = new Set();
  let zhTranslating = false;
  let zhRenderTimer = null;

  function topicZh(topic) {
    const text = (topic || "").trim();
    if (!text) return "";
    return TOPIC_GLOSSARY[text.toLowerCase()] || state.zhMap.get(text) || text;
  }

  function taglineZh(text) {
    const src = (text || "").trim();
    return src ? (state.zhMap.get(src) || "") : "";
  }

  function requestTranslation(texts) {
    for (const raw of texts || []) {
      const text = (raw || "").trim();
      if (!text) continue;
      if (TOPIC_GLOSSARY[text.toLowerCase()]) continue;
      if (state.zhMap.has(text) || zhPending.has(text) || zhFailed.has(text)) continue;
      zhPending.add(text);
      zhQueue.push(text);
    }
    pumpTranslations();
  }

  async function mmTranslateOne(text) {
    const q = encodeURIComponent(text.slice(0, 480));
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 9000);
    try {
      const res = await fetch(
        `https://api.mymemory.translated.net/get?langpair=en|zh-CN&q=${q}`,
        { signal: ctrl.signal }
      );
      const data = await res.json();
      const out = data?.responseData?.translatedText;
      if (data?.responseStatus === 200 && out && !/MYMEMORY WARNING/i.test(out)) {
        return String(out).trim();
      }
      return "";
    } finally {
      clearTimeout(timer);
    }
  }

  async function googleTranslateOne(text) {
    const q = encodeURIComponent(text.slice(0, 480));
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 9000);
    try {
      const res = await fetch(
        `https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=zh-CN&dt=t&q=${q}`,
        { signal: ctrl.signal }
      );
      const data = await res.json();
      const segments = Array.isArray(data) && Array.isArray(data[0]) ? data[0] : [];
      return segments.map((seg) => (Array.isArray(seg) && typeof seg[0] === "string" ? seg[0] : "")).join("").trim();
    } finally {
      clearTimeout(timer);
    }
  }

  async function staticTranslateOne(text) {
    try {
      const out = await googleTranslateOne(text);
      if (out) return out;
    } catch (e) {}
    try {
      return await mmTranslateOne(text);
    } catch (e) {
      return "";
    }
  }

  async function translateBatch(texts) {
    if (state.serverMode) {
      const res = await api("/api/translate", {
        method: "POST",
        body: JSON.stringify({ texts }),
      });
      return res.translations || {};
    }
    const map = {};
    await Promise.all(texts.map(async (text) => {
      const out = await staticTranslateOne(text);
      if (out) map[text] = out;
    }));
    return map;
  }

  function saveZhCache() {
    try {
      localStorage.setItem(ZH_KEY, JSON.stringify(Object.fromEntries(state.zhMap)));
    } catch (e) {}
  }

  function scheduleTranslatedRender() {
    clearTimeout(zhRenderTimer);
    zhRenderTimer = setTimeout(() => {
      renderCandidates();
      renderProducts();
      renderHistory();
      if (!$("drawer").hidden && state.drawerCtx) {
        const product = state.drawerCtx.detail?.product || {};
        const tag = taglineZh(product.tagline) || product.tagline || "";
        const domain = state.drawerCtx.detail?.site?.domain || "";
        $("drawer-sub").textContent = [domain, tag].filter(Boolean).join(" · ");
      }
    }, 250);
  }

  async function pumpTranslations() {
    if (zhTranslating) return;
    zhTranslating = true;
    const status = $("zh-status");
    if (status) status.textContent = "自动翻译中…";
    try {
      while (zhQueue.length) {
        const batch = zhQueue.splice(0, 10);
        let map = {};
        try {
          map = await translateBatch(batch);
        } catch (e) {}
        for (const text of batch) {
          if (map[text]) state.zhMap.set(text, map[text]);
          else zhFailed.add(text);
          zhPending.delete(text);
        }
        saveZhCache();
        scheduleTranslatedRender();
        await new Promise((r) => setTimeout(r, 80));
      }
    } finally {
      zhTranslating = false;
      if (status) status.textContent = zhFailed.size ? "部分简介暂未翻译" : "";
    }
  }

  // ------------------------------------------------------------ 事件
  function bind() {
    document.querySelectorAll("#tabs button").forEach((b) => {
      b.addEventListener("click", () => switchTab(b.dataset.tab));
    });
    $("theme-btn").addEventListener("click", () => {
      const cur = document.documentElement.dataset.theme;
      const next = cur === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("ph-theme", next); } catch (e) {}
    });
    $("refresh-btn").addEventListener("click", () => refresh());
    $("run-btn").addEventListener("click", startRun);

    $("cand-q").addEventListener("input", (e) => { state.candQ = e.target.value.trim(); renderCandidates(); });
    $("cand-status").addEventListener("change", (e) => { state.candStatus = e.target.value; renderCandidates(); });
    $("cand-topic").addEventListener("change", (e) => { state.candTopic = e.target.value; renderCandidates(); });
    $("cand-todo").addEventListener("change", (e) => { state.candTodo = e.target.checked; renderCandidates(); });
    $("cand-passed").addEventListener("change", (e) => { state.candPassed = e.target.checked; renderCandidates(); });
    $("cand-sort").addEventListener("change", (e) => { state.candSort = e.target.value; renderCandidates(); });
    $("btn-manual-site").addEventListener("click", openManualSite);

    $("prod-q").addEventListener("input", (e) => { state.prodQ = e.target.value.trim(); renderProducts(); });
    $("resolve-filter").addEventListener("change", (e) => { state.prodResolve = e.target.value; renderProducts(); });
    $("history-range").addEventListener("change", (e) => { state.historyRange = e.target.value; renderHistory(); });
    $("history-q").addEventListener("input", (e) => { state.historyQ = e.target.value.trim(); renderHistory(); });
    $("day-select").addEventListener("change", async (e) => {
      if (!isServer()) return;
      state.day = e.target.value;
      await refresh();
    });

    $("kw-scope").addEventListener("change", (e) => { state.kwScope = e.target.value; renderKeywords(); updateMode(); });
    $("kw-min").addEventListener("input", (e) => { state.kwMin = Number(e.target.value) || 1; renderKeywords(); });
    $("kw-q").addEventListener("input", (e) => { state.kwQ = e.target.value.trim(); renderKeywords(); });

    $("btn-save-settings").addEventListener("click", saveSettings);
    $("btn-check-bsk").addEventListener("click", checkBsk);
    $("btn-rebuild").addEventListener("click", rebuild);
    $("btn-run-now").addEventListener("click", startRun);
    $("btn-resolve-now").addEventListener("click", startResolve);
    $("btn-refresh-jobs").addEventListener("click", loadJobs);
    $("btn-logs").addEventListener("click", loadLogs);

    $("drawer-close").addEventListener("click", closeDrawer);
    $("drawer").addEventListener("click", (e) => { if (e.target.dataset.close) closeDrawer(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("drawer").hidden) closeDrawer(); });
  }

  document.addEventListener("DOMContentLoaded", async () => {
    bind();
    await refresh(true);
  });
})();
