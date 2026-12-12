/**
 * Shared server-side logic for the Vercel deployment.
 * Uses Supabase REST with the service_role/secret key (never exposed to the browser).
 */
const SUPABASE_URL = (process.env.SUPABASE_URL || '').replace(/\/$/, '');
const SUPABASE_KEY = process.env.SUPABASE_SERVICE_ROLE_KEY || '';

const DEFAULT_CONFIG = {
  max_domain_age_days: 365,
  min_monthly_visits: 3000,
  min_search_share: 20,
  min_direct_share: 20,
  featured_only: true,
  max_resolve_per_run: 50,
  prefer_search: false,
  auto_resolve: false,
  bsk_settle_seconds: 2,
  schedule_enabled: true,
  schedule_time: '08:05',
  server_port: 8787,
  rdap_concurrency: 4,
  ph_proxy: '',
};

const STATUS_LABELS = {
  todo: '待核查',
  candidate: '候选',
  watch: '关注',
  rejected: '淘汰',
};

const MULTI_SUFFIXES = new Set([
  'co.uk','org.uk','ac.uk','gov.uk','me.uk','ltd.uk','plc.uk',
  'com.au','net.au','org.au','edu.au','gov.au','id.au',
  'co.jp','ne.jp','or.jp','ac.jp','go.jp',
  'co.kr','or.kr','ac.kr','go.kr',
  'com.cn','net.cn','org.cn','gov.cn','edu.cn',
  'com.hk','org.hk','net.hk','edu.hk',
  'com.tw','org.tw','net.tw','edu.tw',
  'com.sg','org.sg','net.sg','edu.sg',
  'com.br','net.br','org.br','gov.br',
  'com.mx','org.mx','gob.mx',
  'com.ar','org.ar','net.ar',
  'co.in','net.in','org.in','gen.in','firm.in',
  'co.nz','net.nz','org.nz',
  'co.za','org.za','net.za',
  'com.tr','org.tr','net.tr',
  'com.sa','com.ae','co.il','org.il',
  'com.ua','com.pl','com.ru','co.id','com.my','com.ph',
  'co.th','in.th','co.ve','com.co','com.pe','com.cl','com.ec',
  'com.uy','com.py','com.bo',
]);

const STORE_HOSTS = new Set([
  'apps.apple.com','itunes.apple.com','play.google.com','apps.microsoft.com',
  'chromewebstore.google.com','github.com','gitlab.com','bitbucket.org',
  'twitter.com','x.com','youtube.com','youtu.be','linkedin.com','www.linkedin.com',
  'discord.gg','discord.com','t.me','telegram.me','facebook.com','www.facebook.com',
  'instagram.com','www.instagram.com','threads.net','reddit.com','www.reddit.com',
  'medium.com','npmjs.com','www.npmjs.com','pypi.org','huggingface.co',
  'vercel.com','netlify.app','producthunt.com','www.producthunt.com',
]);

// ---------------------------------------------------------------- Supabase REST
function ensureEnv() {
  if (!SUPABASE_URL || !SUPABASE_KEY) {
    throw new Error('SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY 未配置');
  }
}

async function rest(path, options = {}) {
  ensureEnv();
  const { method = 'GET', body, prefer } = options;
  const headers = {
    apikey: SUPABASE_KEY,
    Authorization: `Bearer ${SUPABASE_KEY}`,
    'Content-Type': 'application/json',
  };
  if (prefer) headers.Prefer = prefer;
  const res = await fetch(`${SUPABASE_URL}/rest/v1/${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  if (!res.ok) {
    throw new Error(`${method} ${path.split('?')[0]} ${res.status}: ${text.slice(0, 500)}`);
  }
  return text ? JSON.parse(text) : null;
}

const select = (table, query = '') => rest(`${table}${query ? `?${query}` : ''}`);
const upsert = (table, rows, conflict) => {
  if (!rows || !rows.length) return Promise.resolve([]);
  const q = conflict ? `?on_conflict=${conflict}` : '';
  return rest(`${table}${q}`, {
    method: 'POST',
    body: rows,
    prefer: 'resolution=merge-duplicates,return=representation',
  });
};
const remove = (table, query) =>
  rest(`${table}?${query}`, { method: 'DELETE', prefer: 'return=minimal' });
const eq = (value) => encodeURIComponent(String(value));

// ---------------------------------------------------------------- utils
const nowIso = () => new Date().toISOString();
const todayUtc = () => new Date().toISOString().slice(0, 10);

function hostOf(input) {
  const raw = String(input || '').trim();
  if (!raw) return '';
  try {
    const url = new URL(raw.includes('://') ? raw : `https://${raw}`);
    return (url.hostname || '').toLowerCase().replace(/\.$/, '');
  } catch (e) {
    return '';
  }
}

function registrableDomain(input) {
  const host = hostOf(input);
  if (!host) return '';
  if (STORE_HOSTS.has(host)) return host;
  const parts = host.split('.').filter(Boolean);
  if (parts.length < 2) return '';
  const last2 = parts.slice(-2).join('.');
  if (MULTI_SUFFIXES.has(last2) && parts.length >= 3) return parts.slice(-3).join('.');
  return last2;
}

function ageDays(regDate) {
  if (!regDate) return null;
  const text = String(regDate).slice(0, 10);
  const d = new Date(`${text}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return null;
  const now = new Date();
  return Math.max(0, Math.floor((now.getTime() - d.getTime()) / 86400000));
}

function parseNumber(value) {
  if (value === null || value === undefined || value === '') return null;
  if (typeof value === 'number') return Math.round(value);
  let text = String(value).trim().replace(/,/g, '').replace(/，/g, '');
  if (!text) return null;
  let mult = 1;
  const last = text.slice(-1).toUpperCase();
  if (last === 'K' || last === 'M' || last === 'B') {
    mult = last === 'K' ? 1000 : last === 'M' ? 1e6 : 1e9;
    text = text.slice(0, -1).trim();
  }
  const n = parseFloat(text);
  return Number.isFinite(n) ? Math.round(n * mult) : null;
}

function normalizeKeyword(text) {
  return String(text || '').trim().toLowerCase().replace(/\s+/g, ' ').replace(/^[-|,;\s]+|[-|,;\s]+$/g, '');
}

function parseKeywords(text) {
  const out = new Map();
  for (const raw of String(text || '').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const low = line.toLowerCase();
    if (low.includes('keyword') && (low.includes('volume') || low.includes('搜索量'))) continue;
    let parts;
    if (line.includes('|')) parts = line.split('|');
    else if (line.includes('\t')) parts = line.split('\t');
    else if (line.includes(',')) {
      const c = line.split(',');
      if (c.length >= 2 && parseNumber(c[1]) === null) parts = [line];
      else parts = c;
    } else parts = [line];
    parts = parts.map((x) => x.trim()).filter((x) => x !== '');
    if (!parts.length) continue;
    const keyword = parts[0];
    const norm = normalizeKeyword(keyword);
    if (!norm) continue;
    const item = {
      keyword,
      keyword_norm: norm,
      volume: parts.length > 1 ? parseNumber(parts[1]) : null,
      traffic: parts.length > 2 ? parseNumber(parts[2]) : null,
    };
    const prev = out.get(norm);
    if (prev) {
      if (item.volume !== null && (prev.volume === null || item.volume > prev.volume)) prev.volume = item.volume;
      if (item.traffic !== null && (prev.traffic === null || item.traffic > prev.traffic)) prev.traffic = item.traffic;
    } else out.set(norm, item);
  }
  return [...out.values()];
}

function keywordsToText(rows) {
  return (rows || []).map((k) => {
    const parts = [k.keyword || ''];
    if (k.volume !== null && k.volume !== undefined) parts.push(String(k.volume));
    if (k.traffic !== null && k.traffic !== undefined) parts.push(String(k.traffic));
    return parts.join(' | ');
  }).join('\n');
}

// ---------------------------------------------------------------- scoring
function evaluate(site, meta, config, votes = 0) {
  site = site || {};
  meta = meta || {};
  const reg = meta.manual_registration_date || meta.registration_date || null;
  const age = ageDays(reg);
  const visits = site.monthly_visits;
  const search = site.search_share;
  const direct = site.direct_share;

  const maxAge = Number(config.max_domain_age_days ?? 365);
  const minVisits = Number(config.min_monthly_visits ?? 3000);
  const minSearch = Number(config.min_search_share ?? 20);
  const minDirect = Number(config.min_direct_share ?? 20);

  const ageKnown = age !== null;
  const visitsKnown = visits !== null && visits !== undefined;
  const searchKnown = search !== null && search !== undefined;
  const directKnown = direct !== null && direct !== undefined;

  const passAge = ageKnown && age <= maxAge;
  const passTraffic = visitsKnown && Number(visits) >= minVisits;
  const passSearch = searchKnown && Number(search) >= minSearch;
  const passDirect = directKnown && Number(direct) >= minDirect;
  const complete = ageKnown && visitsKnown && searchKnown && directKnown;
  const passed = passAge && passTraffic && passSearch && passDirect;

  let score = 0;
  if (visitsKnown) score += Math.min(Number(visits) / 3000, 10) / 10 * 30;
  if (searchKnown) score += Math.min(Math.max(Number(search), 0), 100) / 100 * 25;
  if (directKnown) score += Math.min(Math.max(Number(direct), 0), 100) / 100 * 20;
  if (ageKnown) score += Math.max(0, 1 - age / 365) * 15;
  score += Math.min(Math.max(Number(votes) || 0, 0) / 500, 1) * 10;

  const missing = [];
  if (!ageKnown) missing.push('注册日期');
  if (!visitsKnown) missing.push('月访问');
  if (!searchKnown) missing.push('搜索占比');
  if (!directKnown) missing.push('直访占比');

  return {
    age_days: age,
    registration_date: reg,
    pass_age: passAge,
    pass_traffic: passTraffic,
    pass_search: passSearch,
    pass_direct: passDirect,
    age_known: ageKnown,
    visits_known: visitsKnown,
    search_known: searchKnown,
    direct_known: directKnown,
    complete,
    passed,
    score: Math.round(score * 10) / 10,
    missing,
  };
}

// ---------------------------------------------------------------- state
async function loadConfig() {
  const rows = await select('settings', 'select=*&key=eq.config');
  const config = { ...DEFAULT_CONFIG };
  if (rows && rows[0] && rows[0].value) {
    try { Object.assign(config, JSON.parse(rows[0].value)); } catch (e) {}
  }
  return config;
}

function topicsOf(row) {
  return Array.isArray(row.topics_json) ? row.topics_json : [];
}

async function buildState(day) {
  const [productsRaw, sitesRaw, metasRaw, keywordsRaw, snapshotsRaw, settingRows, jobsRaw] =
    await Promise.all([
      select('products', 'select=*&order=launch_date.desc,votes_count.desc'),
      select('sites', 'select=*'),
      select('domain_meta', 'select=*'),
      select('keywords', 'select=*&order=traffic.desc'),
      select('snapshots', 'select=*&order=captured_on.asc'),
      select('settings', 'select=*'),
      select('job_runs', 'select=*&order=id.desc&limit=20'),
    ]);

  const config = { ...DEFAULT_CONFIG };
  const cfgRow = (settingRows || []).find((r) => r.key === 'config');
  if (cfgRow && cfgRow.value) {
    try { Object.assign(config, JSON.parse(cfgRow.value)); } catch (e) {}
  }

  const products = (productsRaw || []).map((p) => ({ ...p, topics: topicsOf(p) }));
  const siteMap = new Map((sitesRaw || []).map((s) => [s.domain, s]));
  const metaMap = new Map((metasRaw || []).map((m) => [m.domain, m]));
  const kwMap = new Map();
  for (const k of keywordsRaw || []) {
    if (!kwMap.has(k.domain)) kwMap.set(k.domain, []);
    kwMap.get(k.domain).push(k);
  }
  const snapMap = new Map();
  for (const s of snapshotsRaw || []) {
    if (!snapMap.has(s.domain)) snapMap.set(s.domain, []);
    snapMap.get(s.domain).push(s);
  }

  const latestByDomain = new Map();
  for (const p of products) {
    if (!p.registrable_domain) continue;
    const prev = latestByDomain.get(p.registrable_domain);
    if (!prev || String(p.launch_date || '') > String(prev.launch_date || '') ||
        (p.launch_date === prev.launch_date && (p.votes_count || 0) > (prev.votes_count || 0))) {
      latestByDomain.set(p.registrable_domain, p);
    }
  }

  const productsByDay = new Map();
  for (const p of products) {
    const d = p.launch_date || '';
    if (!d) continue;
    if (!productsByDay.has(d)) productsByDay.set(d, []);
    productsByDay.get(d).push(p);
  }
  const days = [...productsByDay.keys()].sort().reverse().map((d) => {
    const list = productsByDay.get(d) || [];
    return {
      day: d,
      total: list.length,
      resolved: list.filter((p) => p.resolve_status === 'ok' || p.resolve_status === 'manual').length,
    };
  });

  const selectedDay = (day || days[0]?.day || todayUtc()).slice(0, 10);
  const selectedRaw = productsByDay.get(selectedDay) || [];

  function annotateProduct(p) {
    const site = p.registrable_domain ? siteMap.get(p.registrable_domain) || null : null;
    const meta = p.registrable_domain ? metaMap.get(p.registrable_domain) || null : null;
    const ev = evaluate(site, meta, config, p.votes_count || 0);
    return {
      ...p,
      topics: topicsOf(p),
      site,
      meta,
      score: ev.score,
      passed: ev.passed,
      complete: ev.complete,
      pass_age: ev.pass_age,
      pass_traffic: ev.pass_traffic,
      pass_search: ev.pass_search,
      pass_direct: ev.pass_direct,
      missing: ev.missing,
      age_days: ev.age_days,
    };
  }

  const productsOut = selectedRaw.map(annotateProduct);

  const candidatesRaw = (sitesRaw || []).map((site) => {
    const p = latestByDomain.get(site.domain) || {};
    const meta = metaMap.get(site.domain) || null;
    const ev = evaluate(site, meta, config, p.votes_count || 0);
    const keywords = kwMap.get(site.domain) || [];
    return {
      id: site.domain,
      domain: site.domain,
      monthly_visits: site.monthly_visits,
      search_share: site.search_share,
      direct_share: site.direct_share,
      social_share: site.social_share,
      referral_share: site.referral_share,
      paid_share: site.paid_share,
      notes: site.notes || '',
      tags: site.tags || '',
      status: site.status || 'todo',
      status_label: STATUS_LABELS[site.status] || site.status || '',
      aitdk_updated_at: site.aitdk_updated_at,
      first_seen_at: site.first_seen_at,
      created_at: site.created_at,
      updated_at: site.updated_at,
      ph_key: p.ph_key || null,
      product_name: p.name || null,
      tagline: p.tagline || null,
      ph_url: p.ph_url || null,
      real_url: p.real_url || null,
      votes_count: p.votes_count || 0,
      comments_count: p.comments_count || 0,
      topics: topicsOf(p),
      launch_date: p.launch_date || null,
      resolve_status: p.resolve_status || null,
      resolve_method: p.resolve_method || null,
      registration_date: meta?.manual_registration_date || meta?.registration_date || null,
      manual_registration_date: meta?.manual_registration_date || null,
      rdap_status: meta?.rdap_status || null,
      ...ev,
      keywords: keywords.map((k) => ({
        keyword: k.keyword, keyword_norm: k.keyword_norm, volume: k.volume,
        traffic: k.traffic, rank_position: k.rank_position, cpc: k.cpc,
      })),
      snapshots: snapMap.get(site.domain) || [],
      keywords_text: keywordsToText(keywords),
    };
  });

  const candidateDomains = new Set(candidatesRaw.map((c) => c.domain));

  function keywordAggregation(scope) {
    const allowed = new Set(
      candidatesRaw
        .filter((c) => scope === 'all' || c.status === 'candidate' || c.status === 'watch')
        .map((c) => c.domain)
    );
    const map = new Map();
    for (const k of keywordsRaw || []) {
      if (!allowed.has(k.domain)) continue;
      const key = k.keyword_norm;
      const item = map.get(key) || {
        keyword_norm: key, keyword: k.keyword, domains: new Set(),
        total_volume: 0, total_traffic: 0, positions: [],
      };
      item.domains.add(k.domain);
      item.total_volume += Number(k.volume) || 0;
      item.total_traffic += Number(k.traffic) || 0;
      if (k.rank_position !== null && k.rank_position !== undefined) item.positions.push(Number(k.rank_position));
      map.set(key, item);
    }
    return [...map.values()].map((x) => ({
      keyword_norm: x.keyword_norm,
      keyword: x.keyword,
      site_count: x.domains.size,
      total_volume: x.total_volume,
      total_traffic: x.total_traffic,
      avg_position: x.positions.length ? x.positions.reduce((a, b) => a + b, 0) / x.positions.length : null,
      domains: [...x.domains].sort(),
    })).sort((a, b) => (b.site_count - a.site_count) || (b.total_traffic - a.total_traffic));
  }

  const candidateMap = new Map(candidatesRaw.map((c) => [c.domain, c]));
  const history = [];
  for (const d of [...productsByDay.keys()].sort().reverse()) {
    const list = productsByDay.get(d);
    const domains = new Set();
    const counts = { ok: 0, manual: 0, store: 0, pending: 0, failed: 0, no_website: 0 };
    const topics = new Map();
    let topProduct = null;
    for (const p of list) {
      const st = p.resolve_status || 'pending';
      if (st in counts) counts[st] += 1;
      if ((st === 'ok' || st === 'manual') && p.registrable_domain) domains.add(p.registrable_domain);
      for (const t of topicsOf(p)) topics.set(t, (topics.get(t) || 0) + 1);
      if (!topProduct || (p.votes_count || 0) > (topProduct.votes_count || 0)) topProduct = p;
    }
    const domainList = [...domains];
    const entered = domainList.filter((x) => candidateMap.get(x)?.monthly_visits !== null && candidateMap.get(x)?.monthly_visits !== undefined).length;
    const passed = domainList.filter((x) => candidateMap.get(x)?.passed).length;
    const shortlisted = domainList.filter((x) => ['candidate', 'watch'].includes(candidateMap.get(x)?.status)).length;
    const keywordCount = domainList.reduce((sum, x) => sum + (kwMap.get(x) || []).length, 0);
    const topTopics = [...topics.entries()].sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0])).slice(0, 3).map((x) => x[0]);
    history.push({
      day: d, total: list.length, resolved: counts.ok + counts.manual,
      ok: counts.ok, manual: counts.manual, store: counts.store,
      pending: counts.pending, failed: counts.failed, no_website: counts.no_website,
      sites: domains.size, entered, passed, candidates: shortlisted, keywords: keywordCount,
      top_topics: topTopics, top_product: topProduct?.name || '', top_votes: topProduct?.votes_count || 0,
    });
  }

  const keywords = keywordAggregation('candidates');
  const keywordsAll = keywordAggregation('all');
  const completeCandidates = candidatesRaw.filter((c) => c.complete);
  const stats = {
    products: products.length,
    resolved: products.filter((p) => p.resolve_status === 'ok' || p.resolve_status === 'manual').length,
    pending: products.filter((p) => p.resolve_status === 'pending').length,
    sites: (sitesRaw || []).length,
    entered: (sitesRaw || []).filter((s) => s.monthly_visits !== null && s.monthly_visits !== undefined).length,
    keywords: (keywordsRaw || []).length,
  };
  const kpis = {
    products: selectedRaw.length,
    resolved: selectedRaw.filter((p) => p.resolve_status === 'ok' || p.resolve_status === 'manual').length,
    pending: selectedRaw.filter((p) => p.resolve_status === 'pending').length,
    candidates: candidatesRaw.filter((c) => c.passed).length,
    entered: stats.entered,
    todo: (sitesRaw || []).filter((s) => (s.status || 'todo') === 'todo').length,
    avg_score: completeCandidates.length
      ? Math.round((completeCandidates.reduce((s, c) => s + c.score, 0) / completeCandidates.length) * 10) / 10
      : 0,
    keyword_count: keywords.length,
    sites: stats.sites,
    shortlisted: (sitesRaw || []).filter((s) => ['candidate', 'watch'].includes(s.status)).length,
    history_days: history.length,
    history_products: history.reduce((s, h) => s + h.total, 0),
    history_resolved: history.reduce((s, h) => s + h.resolved, 0),
  };
  const jobs = (jobsRaw || []).map((j) => ({
    ...j,
    params: j.params_json || {},
    stats: j.stats_json || {},
  }));
  const lastJob = jobs[0] || null;

  return {
    schema: 2,
    online: true,
    server_mode: true,
    token_configured: false,
    generated_at: nowIso(),
    date: selectedDay,
    day: selectedDay,
    days,
    total: productsOut.length,
    products: productsOut,
    candidates: candidatesRaw,
    keywords,
    keywords_all: keywordsAll,
    history,
    settings: config,
    kpis,
    stats,
    last_job: lastJob,
  };
}

// ---------------------------------------------------------------- site detail / save
function siteOut(site) {
  return {
    domain: site.domain,
    monthly_visits: site.monthly_visits,
    search_share: site.search_share,
    direct_share: site.direct_share,
    social_share: site.social_share,
    referral_share: site.referral_share,
    paid_share: site.paid_share,
    notes: site.notes || '',
    tags: site.tags || '',
    status: site.status || 'todo',
    aitdk_updated_at: site.aitdk_updated_at,
    first_seen_at: site.first_seen_at,
    created_at: site.created_at,
    updated_at: site.updated_at,
  };
}

async function getSiteDetail(domain) {
  const [siteRows, metaRows, kwRows, snapRows, productRows] = await Promise.all([
    select('sites', `select=*&domain=eq.${eq(domain)}`),
    select('domain_meta', `select=*&domain=eq.${eq(domain)}`),
    select('keywords', `select=*&domain=eq.${eq(domain)}&order=traffic.desc`),
    select('snapshots', `select=*&domain=eq.${eq(domain)}&order=captured_on.asc`),
    select('products', `select=*&registrable_domain=eq.${eq(domain)}&order=launch_date.desc&limit=1`),
  ]);
  if (!siteRows || !siteRows.length) return null;
  const product = productRows && productRows[0]
    ? { ...productRows[0], topics: topicsOf(productRows[0]) }
    : null;
  return {
    site: siteOut(siteRows[0]),
    meta: metaRows && metaRows[0] ? metaRows[0] : null,
    keywords: kwRows || [],
    snapshots: snapRows || [],
    product,
  };
}

function cleanNumber(value, { min = 0, max = 100 } = {}) {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  if (!Number.isFinite(n) || n < min || n > max) return undefined;
  return n;
}

async function saveSite(body) {
  const domain = registrableDomain(body.domain || '');
  if (!domain) throw new Error('域名格式不正确');
  const ts = nowIso();
  const existingRows = await select('sites', `select=*&domain=eq.${eq(domain)}`);
  const existing = existingRows && existingRows[0] ? existingRows[0] : null;
  const status = ['todo', 'candidate', 'watch', 'rejected'].includes(body.status)
    ? body.status : (existing?.status || 'candidate');
  const metrics = {};
  for (const key of ['monthly_visits', 'search_share', 'direct_share', 'social_share', 'referral_share', 'paid_share']) {
    const raw = body[key];
    if (key === 'monthly_visits') {
      const n = raw === '' || raw === null || raw === undefined ? null : Number(raw);
      if (n !== null && (!Number.isFinite(n) || n < 0)) throw new Error('月访问量不合法');
      metrics[key] = n;
    } else {
      const n = cleanNumber(raw, { min: 0, max: 100 });
      if (n === undefined) throw new Error(`${key} 需要在 0-100 之间`);
      metrics[key] = n;
    }
  }
  const siteRow = {
    domain,
    ...metrics,
    notes: String(body.notes || ''),
    tags: String(body.tags || ''),
    status,
    aitdk_updated_at: ts,
    first_seen_at: existing?.first_seen_at || todayUtc(),
    created_at: existing?.created_at || ts,
    updated_at: ts,
  };
  await upsert('sites', [siteRow], 'domain');

  const reg = String(body.registration_date || '').slice(0, 10);
  const metaRows = await select('domain_meta', `select=*&domain=eq.${eq(domain)}`);
  const meta = metaRows && metaRows[0] ? metaRows[0] : null;
  const metaRow = {
    domain,
    registration_date: meta?.registration_date || null,
    registrar: meta?.registrar || null,
    rdap_status: reg ? 'manual' : (meta?.rdap_status === 'manual' ? 'pending' : (meta?.rdap_status || 'pending')),
    rdap_error: meta?.rdap_error || null,
    rdap_raw_json: meta?.rdap_raw_json || null,
    fetched_at: meta?.fetched_at || null,
    manual_registration_date: reg || null,
    updated_at: ts,
  };
  await upsert('domain_meta', [metaRow], 'domain');

  const keywords = typeof body.keywords === 'string'
    ? parseKeywords(body.keywords)
    : Array.isArray(body.keywords) ? body.keywords : [];
  await remove('keywords', `domain=eq.${eq(domain)}`);
  if (keywords.length) {
    await upsert('keywords', keywords.map((k) => ({
      domain,
      keyword: String(k.keyword || ''),
      keyword_norm: k.keyword_norm || normalizeKeyword(k.keyword),
      volume: k.volume === undefined ? null : k.volume,
      traffic: k.traffic === undefined ? null : k.traffic,
      traffic_share: k.traffic_share === undefined ? null : k.traffic_share,
      rank_position: k.rank_position === undefined ? null : k.rank_position,
      cpc: k.cpc === undefined ? null : k.cpc,
      created_at: ts, updated_at: ts,
    })), 'domain,keyword_norm');
  }

  await upsert('snapshots', [{
    domain,
    captured_on: todayUtc(),
    ...metrics,
    keywords_json: keywords.map((k) => ({
      keyword: k.keyword, volume: k.volume, traffic: k.traffic,
    })),
    note: String(body.snapshot_note || ''),
    created_at: ts,
  }], 'domain,captured_on');

  return getSiteDetail(domain);
}

async function deleteSite(domain) {
  const clean = registrableDomain(domain || '');
  if (!clean) throw new Error('域名格式不正确');
  const rows = await select('sites', `select=*&domain=eq.${eq(clean)}`);
  if (!rows || !rows.length) return false;
  await remove('sites', `domain=eq.${eq(clean)}`);
  return true;
}

async function addCandidate(phKey) {
  const rows = await select('products', `select=*&ph_key=eq.${eq(phKey)}`);
  const product = rows && rows[0];
  if (!product) throw new Error('产品不存在');
  if (!['ok', 'manual'].includes(product.resolve_status)) throw new Error('请先解析或手动填写真实域名');
  const domain = product.registrable_domain;
  if (!domain) throw new Error('没有可注册域名');
  const siteRows = await select('sites', `select=*&domain=eq.${eq(domain)}`);
  const existing = siteRows && siteRows[0];
  const ts = nowIso();
  await upsert('sites', [{
    ...(existing || {}),
    domain,
    status: 'candidate',
    first_seen_at: existing?.first_seen_at || todayUtc(),
    created_at: existing?.created_at || ts,
    updated_at: ts,
  }], 'domain');
  return { domain, detail: await getSiteDetail(domain) };
}

async function setProductDomain(phKey, value) {
  const rows = await select('products', `select=*&ph_key=eq.${eq(phKey)}`);
  const product = rows && rows[0];
  if (!product) throw new Error('产品不存在');
  const domain = registrableDomain(value || '');
  if (!domain) throw new Error('域名格式不正确');
  const ts = nowIso();
  await upsert('products', [{
    ...product,
    real_url: String(value || '').includes('://') ? value : `https://${domain}/`,
    domain,
    registrable_domain: domain,
    resolve_status: 'manual',
    resolve_method: 'manual',
    resolve_error: null,
    resolved_at: ts,
  }], 'ph_key');
  const siteRows = await select('sites', `select=*&domain=eq.${eq(domain)}`);
  if (!siteRows || !siteRows.length) {
    await upsert('sites', [{
      domain, status: 'todo', first_seen_at: todayUtc(), created_at: ts, updated_at: ts,
    }], 'domain');
  }
  return { domain };
}

// ---------------------------------------------------------------- settings / jobs / rdap / translate
async function getSettings() {
  const config = await loadConfig();
  return { ...config };
}

async function saveSettings(body) {
  const current = await loadConfig();
  const next = { ...current, ...body };
  const num = (key, lo, hi, cast) => {
    const n = cast(next[key]);
    if (!Number.isFinite(n) || n < lo || n > hi) throw new Error(`${key} 不合法`);
    next[key] = n;
  };
  num('max_domain_age_days', 1, 3650, Number);
  num('min_monthly_visits', 0, 100000000, Number);
  num('min_search_share', 0, 100, Number);
  num('min_direct_share', 0, 100, Number);
  num('max_resolve_per_run', 0, 500, Number);
  num('bsk_settle_seconds', 0, 30, Number);
  num('server_port', 1024, 65535, Number);
  num('rdap_concurrency', 1, 12, Number);
  next.featured_only = Boolean(next.featured_only ?? true);
  next.prefer_search = Boolean(next.prefer_search ?? false);
  next.auto_resolve = Boolean(next.auto_resolve ?? false);
  next.schedule_enabled = Boolean(next.schedule_enabled ?? true);
  next.ph_proxy = String(next.ph_proxy || '');
  const time = String(next.schedule_time || '08:05');
  const m = /^(\d{1,2}):(\d{2})$/.exec(time);
  if (!m || Number(m[1]) > 23 || Number(m[2]) > 59) throw new Error('schedule_time 需要 HH:MM');
  next.schedule_time = `${String(Number(m[1])).padStart(2, '0')}:${m[2]}`;
  await upsert('settings', [{
    key: 'config', value: JSON.stringify(next), updated_at: nowIso(),
  }], 'key');
  return next;
}

async function listJobs(limit = 20) {
  const rows = await select('job_runs', `select=*&order=id.desc&limit=${Math.min(Number(limit) || 20, 100)}`);
  return (rows || []).map((j) => ({ ...j, params: j.params_json || {}, stats: j.stats_json || {} }));
}

async function refreshRdap(domain) {
  const clean = registrableDomain(domain || '');
  if (!clean) throw new Error('域名格式不正确');
  const res = await fetch(`https://rdap.org/domain/${encodeURIComponent(clean)}`, {
    headers: { 'User-Agent': 'ph-dashboard/1.0', Accept: 'application/rdap+json, application/json' },
  });
  if (!res.ok) throw new Error(`RDAP HTTP ${res.status}`);
  const data = await res.json();
  let reg = '';
  for (const ev of data.events || []) {
    const action = String(ev.eventAction || '').toLowerCase();
    if (action === 'registration' || action === 'registered') { reg = ev.eventDate || ''; break; }
  }
  let registrar = '';
  for (const ent of data.entities || []) {
    if ((ent.roles || []).includes('registrar')) {
      const v = ent.vcardArray || [];
      if (v[1]) for (const item of v[1]) if (item[0] === 'fn') registrar = item[3] || '';
      break;
    }
  }
  const ts = nowIso();
  await upsert('domain_meta', [{
    domain: clean,
    registration_date: reg ? reg.slice(0, 10) : null,
    registrar: registrar || null,
    rdap_status: reg ? 'ok' : 'not_found',
    rdap_error: reg ? null : 'no registration event',
    rdap_raw_json: data,
    fetched_at: ts,
    manual_registration_date: null,
    updated_at: ts,
  }], 'domain');
  return { domain: clean, registration_date: reg.slice(0, 10), registrar };
}

function cleanTranslation(text) {
  return String(text || '').replace(/[​‌‍﻿]/g, '').trim();
}

const TRANSLATE_HEADERS = {
  'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
    '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
  'Accept': 'application/json,text/plain,*/*',
  'Accept-Language': 'en-US,en;q=0.9,zh-CN;q=0.8',
  'Referer': 'https://translate.google.com/',
};

function parseGoogleSingle(data) {
  const segs = Array.isArray(data) && Array.isArray(data[0]) ? data[0] : [];
  return cleanTranslation(segs.map((s) => (Array.isArray(s) && typeof s[0] === 'string' ? s[0] : '')).join(''));
}

function parseGoogleBatch(data) {
  if (!Array.isArray(data) || !data.length) return '';
  const first = data[0];
  if (Array.isArray(first)) {
    if (Array.isArray(first[0])) {
      return cleanTranslation(first.map((x) => (Array.isArray(x) && typeof x[0] === 'string' ? x[0] : '')).join(''));
    }
    return cleanTranslation(typeof first[0] === 'string' ? first[0] : '');
  }
  return cleanTranslation(typeof first === 'string' ? first : '');
}

async function googleTranslate(text) {
  const q = encodeURIComponent(String(text || '').slice(0, 480));
  const candidates = [
    { url: `https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=zh-CN&dt=t&q=${q}`, batch: false },
    { url: `https://translate.google.com/translate_a/single?client=gtx&sl=en&tl=zh-CN&dt=t&q=${q}`, batch: false },
    { url: `https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl=en&tl=zh-CN&q=${q}`, batch: true },
    { url: `https://translate.googleapis.com/translate_a/t?client=dict-chrome-ex&sl=en&tl=zh-CN&q=${q}`, batch: true },
  ];
  for (const item of candidates) {
    try {
      const res = await fetch(item.url, {
        headers: TRANSLATE_HEADERS,
        signal: AbortSignal.timeout(4000),
      });
      if (!res.ok) continue;
      const data = await res.json();
      const out = item.batch ? parseGoogleBatch(data) : parseGoogleSingle(data);
      if (out) return out;
    } catch (e) {
      // try next endpoint
    }
  }
  return '';
}

async function translateTexts(texts) {
  const clean = [...new Set((texts || []).map((x) => String(x || '').trim()).filter(Boolean))].slice(0, 50);
  if (!clean.length) return { translations: {}, failed: [] };
  const existing = await select('translations', 'select=*');
  const cache = new Map((existing || []).map((r) => [r.source_text, r.translated_text]));
  const todo = clean.filter((t) => !cache.has(t));
  const results = [];
  for (let i = 0; i < todo.length; i += 4) {
    const chunk = todo.slice(i, i + 4);
    const part = await Promise.all(chunk.map(async (t) => {
      try { return [t, await googleTranslate(t)]; } catch (e) { return [t, '']; }
    }));
    results.push(...part);
    if (i + 4 < todo.length) await new Promise((resolve) => setTimeout(resolve, 120));
  }
  const ts = nowIso();
  const rows = [];
  for (const [text, zh] of results) {
    if (zh) { cache.set(text, zh); rows.push({ source_text: text, translated_text: zh, updated_at: ts }); }
  }
  if (rows.length) await upsert('translations', rows, 'source_text');
  const translations = {};
  for (const t of clean) if (cache.has(t)) translations[t] = cache.get(t);
  return { translations, failed: clean.filter((t) => !cache.has(t)) };
}

function normalizeTrafficDomain(domain) {
  const value = String(domain || '').trim().toLowerCase();
  if (!value) throw new Error('域名不能为空');
  const reg = registrableDomain(hostOf(value));
  if (!reg || !/^[a-z0-9][a-z0-9.-]*\.[a-z]{2,}$/i.test(reg)) throw new Error('域名不合法');
  return reg;
}

async function requestTraffic(domain) {
  const value = normalizeTrafficDomain(domain);
  const activeQuery =
    `domain=eq.${eq(value)}&status=in.(pending,claimed)&select=id,domain,status,requested_at,claimed_at&order=id.desc&limit=1`;
  const active = await select('fetch_requests', activeQuery);
  if (active.length) return { domain: value, request: active[0], existed: true };
  try {
    const rows = await rest('fetch_requests', {
      method: 'POST',
      body: [{ domain: value, status: 'pending', requested_by: 'online' }],
      prefer: 'return=representation',
    });
    return { domain: value, request: rows[0], existed: false };
  } catch (err) {
    if (/duplicate|23505|409|conflict/i.test(String(err.message))) {
      const again = await select('fetch_requests', activeQuery);
      if (again.length) return { domain: value, request: again[0], existed: true };
    }
    throw err;
  }
}

async function getTrafficRequest(domain) {
  const value = normalizeTrafficDomain(domain);
  const rows = await select(
    'fetch_requests',
    `domain=eq.${eq(value)}&select=*&order=id.desc&limit=1`
  );
  return rows[0] || null;
}

module.exports = {
  buildState, getSiteDetail, saveSite, deleteSite, addCandidate, setProductDomain,
  getSettings, saveSettings, listJobs, refreshRdap, translateTexts,
  requestTraffic, getTrafficRequest,
  evaluate, registrableDomain, parseKeywords, keywordsToText,
};
