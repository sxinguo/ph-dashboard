# Product Hunt 新站监控后台

在原有 `ph-dashboard` 基础上改造：每天抓取 Product Hunt 前一天的 featured 产品（默认只抓产品，不强制解析每个官网），按需解析真实官网，并在解析后自动查域名注册日期；再提供一个可手动录入 AITDK 数据的本地后台，用来筛选“新站 + 有流量 + 有搜索/回访”的候选站点，同时聚合关键词找需求。

> 这是一个本地单用户工具，只绑定 `127.0.0.1:8787`，无登录。数据、备注和关键词都在本机。

---

## 1. 它解决什么问题

原需求流程：

```
Product Hunt API（前一天产品）
  → 解析产品真实官网
  → 查 AITDK（域名年龄 / 月访问 / 流量结构 / 关键词）
  → 按规则筛选：新站 + 月访问≥3000 + 搜索≥20% + 直访≥20%
  → 后台页面辅助判断，找需求词
```

本项目把其中可自动化的部分做完，AITDK 部分保留手动录入：

- ✅ Product Hunt API 抓取（默认 featured，约 47 条/天；全部约 2000+/天，不现实）
- ✅ 真实官网解析（按需）：先跟随 PH `/r/` 跳转；被 Cloudflare 拦截时，按产品名/简介去 Google 搜，Google 触发人机验证时自动改用 DuckDuckGo
- ✅ RDAP 自动查域名注册日期，计算域名年龄
- ✅ SQLite 持久化：产品、站点、关键词、历史快照、任务记录
- ✅ 手动录入 AITDK 数据后，自动打勾、评分、筛选
- ✅ 关键词聚合：多个候选站点共同出现的关键词，优先看
- ✅ 应用内每日定时 + Windows 任务计划双保险
- ✅ 候选站点一键抓取 AITDK 数据（traffic.cv）
- ✅ CSV 导出、深浅色、静态只读降级

---

## 2. 快速开始

### 2.1 环境要求

- Windows 10/11
- Python 3.11+（本机可用路径：`C:\Users\zoesoft\.workbuddy\binaries\python\versions\3.13.12\python.exe`）
- Chrome + BrowserSkill 扩展（仅在需要解析官网时使用；每日抓取不需要）
- **不需要 pip 安装任何第三方包**，全部使用 Python 标准库

### 2.2 首次配置

1. **填 Product Hunt token**

   编辑 `.env`（没有就从 `.env.example` 复制），填入：

   ```
   PRODUCTHUNT_TOKEN=你的 token
   ```

   token 在 https://www.producthunt.com/v2/oauth/applications 创建应用后获取。
   > 旧 `test_0526/ph_daily.py` 里硬编码过一个 token，本项目的 `.env` 已迁移该 token；建议到 PH 后台重新生成并替换，避免泄露风险。

2. **初始化数据库**

   双击 `setup.cmd`，或手动运行：

   ```bat
   python.cmd db.py --init --import-history --stats
   python.cmd build_data.py
   ```

   会把 `data/ph_*.json` 历史数据导入 `data/app.db`。

3. **启动 bsk（域名解析需要）**

   - 先打开 Chrome，确认 BrowserSkill 扩展已连接（浏览器右上角扩展图标）。
   - 另开一个终端运行 `start_bsk_daemon.cmd`，保持窗口打开。
   - 验证：

     ```bat
     set BSK_AUTO_START=0
     bsk status --json
     bsk browsers --json
     ```

     应看到 daemon 运行、至少一个浏览器 connected。

4. **启动后台**

   双击 `start_server.cmd`，或：

   ```bat
   python.cmd server.py --open
   ```

   浏览器打开 http://127.0.0.1:8787 。

5. **注册每日任务（可选）**

   右键 `install_task.ps1` → 使用 PowerShell 运行，注册每天 08:05 的任务。

### 2.3 验证安装

```bat
python.cmd selftest.py
```

应输出 `ALL PASS`（纯函数测试，不联网）。

---

## 3. 每天怎么用

1. **早上看“全部新品”**
   - 默认显示最新一天（UTC 昨天）的 featured 产品。
   - **简介和话题会自动翻译成中文，不需要点按钮**；中文为主，英文原文保留为小字。
   - 每行有官网、PH 页面、解析方式（PH 跳转 / Google / DuckDuckGo / 手动）。
   - 已解析的产品在操作列有 **“加入候选”**：点击后自动切到“候选站点”，新站点会高亮。
   - 没解析出域名的，点 **“加候选”**：先填真实域名，保存后会自动加入候选并切过去；也可以到设置页点“批量解析未解析”。

2. **在“候选站点”抓取 / 录入 AITDK**
   - 每行末尾有 **“抓取 AITDK”** 和 **“录入”**。
   - **抓取 AITDK**：自动用 bsk 打开 `https://traffic.cv/<域名>`，解析月访问、流量来源、域名注册日期和 Top 关键词，保存后自动打勾、评分，关键词进入“关键词机会”。
   - 也可以点 **“录入”** 手动填/修正数据。
   - 点“打开官网”，在浏览器里打开 AITDK 扩展（默认 `Alt+D`）。
   - 域名注册日期由 RDAP / traffic.cv 自动预填，可手动改。
   - 点“保存”或“保存并下一个”，继续下一条。

3. **回到“候选站点”看筛选结果**
   - 四项徽章自动打勾：`新站` / `3k+` / `搜索` / `直访`。
   - “仅看达标”只显示四项全过的站点。
   - 按评分/月访问/年龄/票数排序。
   - 设置状态：待核查、候选、关注、淘汰。
   - 每行有 **删除**：删除该候选站点及其 AITDK 数据、关键词、快照；Product Hunt 产品本身还在“全部新品”里，之后可以重新加入候选。
   - 右上角 **“手动添加站点”**：不在 Product Hunt 抓取里的站点也能加，填域名、月访问、搜索/直访占比、关键词、备注；保存后进入候选，关键词自动进入“关键词机会”。

4. **看“关键词机会”**
   - 把候选站点（包括手动添加的站点）的关键词按归一化结果聚合。
   - 默认统计“候选/关注”站点；可切换全部已录入站点。
   - 按出现站点数、合计流量排序；点域名可打开站点详情。
   - 导出 CSV 进一步分析。

5. **需要时点“立即抓取”**
   - 抓取 UTC 昨天（约 47 条 featured）。
   - **默认只抓产品，不自动解析每个官网**，通常 1 分钟内完成。
   - 它也是**手动补执行入口**：自动任务没跑、失败、或想刷新当天票数时，点它即可。
   - 需要解析时：到“任务与设置”点“批量解析未解析”，或在产品行“录入”里手动填真实域名；开启“每日自动解析官网（bsk）”后才会在每日任务里自动解析。
   - 抓取失败/bsk 不可用不影响已入库数据；域名留待批量解析或手动填。

6. **回看“历史记录”**
   - 所有抓取过的日期都在这里：每天的新品数、已解析、待解析、失败、商店、无官网、站点数、已录入、达标、关键词数。
   - 支持最近 7/30 天/全部筛选、按日期/产品/话题搜索、导出 CSV。
   - 点“查看当天”直接跳到该日的“全部新品”继续录入。

### 页面结构

```
顶部：最新数据日 / 最近任务 / 立即抓取 / 深浅色
│
├─ 候选站点      KPI + 近 14 天趋势 + 手动添加/加入候选 + 抓取 AITDK / 录入
├─ 全部新品      选一天 → 当天产品 + 解析状态 + 加入候选/加候选
├─ 历史记录      所有抓取日期汇总 + 查看当天 + CSV
├─ 关键词机会    聚合关键词 + Top 15 + 站点列表 + CSV
└─ 任务与设置    阈值 / 抓取 / 调度 / bsk 状态 / 任务历史 / 日志
   └─ 站点详情抽屉（跨页面）：产品信息 / 四项达标 / 流量结构条形图 /
      AITDK 表单 / 关键词 / 月访问快照 / 修正域名
```

数据分层：

- `products`：每次抓取的产品（按 `launch_date` 归档），历史页按这个表汇总。
- `sites`：按可注册域名去重的手动 AITDK 数据（月访问、占比、备注、状态）。
- `keywords` / `snapshots`：关键词聚合与月访问历史趋势。
- `job_runs`：抓取 / 解析任务的运行记录。

历史数据说明：

- 首次启动会把 `data/ph_*.json` 全部导入 SQLite；历史页展示所有已抓取日期（当前 16 天、542 条产品）。
- `data.js` 里也包含 `history` 数组，静态打开 `index.html` 时历史页同样可看（只读）。
- 每个站点的月访问快照在详情抽屉的“月访问历史”里，按你每次保存的指标累积。

---

## 4. 筛选与评分

### 4.1 硬性规则（设置页可改）

| 规则 | 默认值 |
|---|---|
| 域名年龄 | ≤ 365 天 |
| 月访问 | ≥ 3,000 |
| 搜索流量占比 | ≥ 20% |
| 直接访问占比 | ≥ 20% |

四项数据都已知才叫“完整”；四项都通过才叫“达标”。

### 4.2 评分（0-100，透明）

```
流量分   = min(月访问/3000, 10)/10 × 30
搜索分   = min(搜索占比,100)/100 × 25
直访分   = min(直访占比,100)/100 × 20
新鲜度分 = max(0, 1 - 域名年龄/365) × 15
票数分   = min(PH票数/500, 1) × 10
```

评分只用于排序，不替代硬性规则。

### 4.3 关键词格式

每行一个关键词，支持：

```
ai headshot | 1200 | 300
lead generation, 800, 120
photo enhancer
```

- `|`、Tab、逗号都识别；逗号后不是数字时，整行当关键词（避免把 `ai headshot, photo enhancer` 拆坏）。
- 支持 `1.2K` / `3M` / `1,234`。
- 同一站点重复关键词会取更大的搜索量/流量。

---

## 5. 真实域名解析策略

PH 的 `website` 和 `productLinks` 都是 `producthunt.com/r/...` 跟踪链接，直接 HTTP 请求会返回 Cloudflare 403。解析顺序：

1. **bsk 浏览器跟随 PH 跳转**（真实 Chrome，成功率较高）
2. **Google 搜索兜底**：用 API 拿到的产品名 + 简介搜索 `"产品名" official website -site:producthunt.com`；Google 触发人机验证时，30 分钟内不再尝试
3. **DuckDuckGo HTML 兜底**：HTTP 请求 `html.duckduckgo.com`，解析结果并过滤 Product Hunt、应用商店、新闻/目录站
4. **手动**：详情抽屉里“修正真实网址”，或产品行“录入”时填域名

解析结果会记录 `resolve_method`，页面显示来源。解析失败的会每天重试，最多 3 次。

> 连续 2 条 PH 跳转没成功时，本次批量会自动切到“搜索优先”；也可以在设置页勾选“优先搜索”，或手动运行 `python.cmd resolve_bsk.py --search-first`。搜索优先会先用 Google，Google 被验证码拦截后自动用 DuckDuckGo。

> 自动解析可能偶发拿错域名（尤其产品名很通用时），录入前建议点开官网确认。

---

## 6. 文件与数据

| 路径 | 说明 |
|---|---|
| `index.html` | 后台页面（4 个 Tab） |
| `assets/app.js` / `assets/styles.css` | 前端逻辑与样式 |
| `server.py` | 本地 HTTP 服务 + API + 内置定时 |
| `pipeline.py` | 每日流水线入口（抓取 → 解析（可选）→ RDAP（可选）→ 生成 data.js） |
| `fetch_ph.py` | Product Hunt GraphQL 抓取 |
| `resolve_bsk.py` | bsk 解析 + Google/DuckDuckGo 兜底 |
| `traffic_cv.py` | 从 traffic.cv（AITDK）抓取并解析流量、来源、关键词 |
| `rdap_lookup.py` | RDAP 域名注册日期 |
| `db.py` / `schema.sql` | SQLite 数据层 |
| `scoring.py` | 筛选、评分、关键词解析 |
| `build_data.py` | 从 SQLite 生成静态 `data.js` |
| `config.py` / `config.json` | 配置与阈值 |
| `sync_to_supabase.py` | 本机数据增量同步到 Supabase（流水线结束、traffic 抓取后自动调用，也可手动跑） |
| `traffic_worker.py` / `start_traffic_worker.cmd` | 领取线上 AITDK 抓取队列，在本机用 bsk 执行 |
| `migrate_to_supabase.py` | 首次全量迁移 SQLite → Supabase |
| `supabase/schema.sql` | Supabase Postgres 表结构（含 RLS） |
| `vercel-deploy/` | 线上版：Vercel 静态前端 + `api/*` Serverless 接口 |
| `.env` | `PRODUCTHUNT_TOKEN`、Supabase URL / service role、可选代理（不要提交/分享） |
| `data/app.db` | 主数据库（建议定期备份） |
| `data/ph_*.json` | 历史/当日原始产品数据（兼容旧版） |
| `data/raw/` | 每次抓取的原始归档 |
| `data/cache/resolved.json` | 域名解析缓存 |
| `data/cache/translations.json` | 简介/话题中文翻译缓存 |
| `logs/` | 服务/任务日志（默认保留 30 天） |
| `index.legacy.html` | 改造前的旧看板备份 |

### 备份

复制 `data/app.db`（以及 `.env` 里的 token 自己保存）即可。`data.js` 是可再生成的。

---

## 7. 调度

### 7.1 应用内定时

`server.py` 启动后，每分钟检查一次；到 `schedule_time`（默认 08:05）且当天还没抓取时，启动 `pipeline.py daily`。

- 优点：用户在场；如果开启“每日自动解析官网”，服务在运行时可以完成解析。
- 关掉服务就不会跑。

### 7.2 Windows 任务计划

`install_task.ps1` 注册每天 08:05 运行 `run_daily.cmd`：

- 使用当前用户、仅在登录时运行。
- 默认只抓产品，不依赖 Chrome/bsk；如果开启“每日自动解析官网”，则需要 Chrome + bsk 守护进程。
- 当前机器上原来的任务已经不存在；改造后需要重新运行一次 `install_task.ps1`。
- 任务路径已指向 `D:\vibe_coding\归档\ph-dashboard\run_daily.cmd`。

两个调度同时触发时，数据库里的活动任务锁会让后到者跳过，不会重复抓取。

### 7.3 bsk 守护进程

只有需要解析官网时（设置页“批量解析未解析”或开启“每日自动解析官网”）才需要 bsk；纯抓取不需要。bsk daemon 不能由本应用自动拉起（Claude Code/任务计划可能处于 Job Object 中）。请在**独立终端**运行：

```bat
start_bsk_daemon.cmd
```

或：

```bat
set BSK_AUTO_START=0
bsk daemon start --foreground
```

保持窗口打开。Chrome 也要保持打开。

---

## 8. 常见问题

### 抓取 AITDK 失败

- 需要 bsk 守护进程：另开终端运行 `start_bsk_daemon.cmd`，并保持 Chrome 打开。
- `traffic.cv` 可能触发 Cloudflare 验证：先在 Chrome 里手动打开 `https://traffic.cv/<域名>` 完成一次验证，再回页面点“抓取 AITDK”。
- 页面没有流量数据：该域名可能太小/无数据，手动录入兜底。

### bsk 解析全部失败

- `bsk status --json` 是否成功？
- `bsk browsers --json` 是否有 connected 浏览器？
- Chrome 是否打开，BrowserSkill 扩展是否在该 profile 启用？
- 先试 `python.cmd resolve_bsk.py --limit 3`，看具体错误。
- 扩展 Automation 设置如果对每条导航要求人工确认，批量解析会卡住，需要在扩展设置里放行。

### Google 搜索被人机验证

正常。第一次触发后 30 分钟内自动改用 DuckDuckGo；仍失败就手动填域名。

### RDAP 查不到注册日期

部分 ccTLD 不支持 RDAP。表单里手动填注册日期即可，不影响其他筛选。

### PH 抓取报“未配置 PRODUCTHUNT_TOKEN”

检查 `.env` 是否存在、是否有 `PRODUCTHUNT_TOKEN=`；`python.cmd config.py` 会打印“已配置/未配置”。

### 任务计划里 Python 找不到

编辑 `python.cmd`，把 `PY` 指向可用的 Python 3.11+ 解释器。系统自带 `python` 可能是 Windows Store 别名，不能执行。

### 任务计划环境 TLS 握手失败

在 `.env` 里启用本机代理：

```
HTTPS_PROXY=http://127.0.0.1:7897
HTTP_PROXY=http://127.0.0.1:7897
```

或在设置页“代理”里填。

### 端口被占用

设置页改 `server_port`，重启 `start_server.cmd`。

### 静态打开 index.html 是只读

正常。运行 `start_server.cmd` 后打开 `http://127.0.0.1:8787` 才能录入/抓取。

---

## 9. 兼容与迁移

- `data.js` 仍保留旧结构 `{date,total,posts:[...]}`，并额外附加 `domain/score/passed/site` 等字段；旧的“PH 日榜→小程序灵感”自动化读取不会报错。
- 旧的 `data/ph_*.jsonl` / `.meta.json` 保留不删；新流程不再追加 JSONL，改用 SQLite 幂等 upsert。
- 首次启动自动扫描 `data/ph_*.json` 导入历史产品。
- 既有 08:30 自动化如果仍引用旧路径 `D:\vibe_coding\ph-dashboard` 或 `test_0526/ph_daily.py`，需要后续改到归档目录的新脚本；本项目未主动修改自动化配置。

---

## 10. 安全与隐私

- 服务只绑定 `127.0.0.1`，拒绝非本机 Host/Origin；不要改成 `0.0.0.0`。
- `.env` 含 PH token 和 Supabase service role key，`.gitignore` 已排除；不要提交或分享。
- Supabase service role key 只用于本机同步和 Vercel Serverless；不要写进前端或公开仓库。
- `data.js` / CSV / `data/app.db` 含备注、关键词等私有数据；对外分享前先清理。
- 静态文件白名单只允许 `index.html`、`assets/*`、`data.js`、`favicon.ico`；不会暴露 `.env` 或数据库。
- 简介/话题自动翻译会把**公开的产品文案**发送到翻译服务（Google 翻译优先、MyMemory 兜底），结果缓存在 `data/cache/translations.json`；不会发送备注、关键词等本地数据。
- 旧 `test_0526/ph_daily.py` 中硬编码的 token 建议轮换。

---

## 11. 不在本期范围

- AITDK 官方 API（无公开文档）；目前通过 `traffic.cv` 页面抓取，失败时手动录入兜底。
- Claude/AI 需求总结、关键词聚类
- 全量 PH 产品解析（默认 featured）
- 多用户/权限体系（线上版目前是单用户 + Vercel 登录保护）

---

## 12. 线上版（Vercel + Supabase）

线上地址（Vercel Production，需登录 Vercel）：

```
https://zippy-nova-992p2gk-nanjuans-projects.vercel.app
```

### 12.1 架构

```
本机 Windows（抓取/解析）                    线上（随时可用）
┌──────────────────────────┐              ┌──────────────────────────┐
│ PH API → SQLite          │  增量同步    │ Supabase Postgres        │
│ bsk 解析 / RDAP          │ ───────────► │  ▲                       │
│ traffic.cv (AITDK)       │              │  │ Vercel /api/*         │
└──────────────────────────┘              │  │ Vercel 静态前端        │
                                          └──────────────────────────┘
```

- **线上可做**：查看全部新品/候选/历史/关键词，手动录入与修改 AITDK 数据，加入候选、删除候选、改真实网址、改设置、刷新 RDAP、自动翻译；也可以点“抓取 AITDK”把任务排队到本机 worker。
- **线上不做**：PH 抓取、bsk 域名解析、本地日志、CSV 导出。这些仍在本机执行，结果通过同步写回 Supabase。
- bsk / traffic.cv 依赖本机 Chrome 和 bsk 守护进程，无法放到 Serverless；线上只负责把抓取请求写入队列。

### 12.2 首次配置

1. 在 Supabase 项目 SQL Editor 运行 `supabase/schema.sql`。
2. 在 `.env` 填（service role 只放本机/服务端，绝不进前端）：

```
SUPABASE_URL=https://<project-ref>.supabase.co
SUPABASE_SERVICE_ROLE_KEY=<service_role 或 secret key>
```

3. 首次全量迁移：

```bat
python.cmd migrate_to_supabase.py
```

4. 在 Vercel 项目环境变量里配置同样的 `SUPABASE_URL` 和 `SUPABASE_SERVICE_ROLE_KEY`（Production/Preview/Development）。
5. `vercel-deploy/` 已链接到同一个 Vercel 项目；部署：

```bat
cd vercel-deploy
npx vercel deploy --prod
```

### 12.3 本机 → Supabase 同步

- `pipeline.py daily` / `resolve` 结束后自动调用 `sync_to_supabase.sync_all()`。
- `traffic_cv.fetch_and_save()` 保存后自动调用 `sync_domain(domain)`。
- 也可手动：

```bat
python.cmd sync_to_supabase.py
python.cmd sync_to_supabase.py basebros.com
```

合并规则（避免覆盖线上手工数据）：

| 数据 | 规则 |
|---|---|
| products | 本地为准；线上 `resolve_status='manual'` 的产品跳过，保留线上修正 |
| sites | 仅当本地 `updated_at` 晚于远端才写；已有站点只更新指标，不覆盖线上备注/标签/状态 |
| domain_meta | 只补远端不存在的域名，不覆盖线上手动注册日期 |
| keywords / snapshots | 跟随被同步的站点；关键词先 upsert，再删除本地已不存在的旧词 |

### 12.4 线上抓取 AITDK（本机队列）

线上页面点“抓取 AITDK”不会在 Vercel 直接抓，而是：

```
线上页面 POST /api/traffic-request
  → Supabase fetch_requests 插入 pending
  → 本机 traffic_worker.py 领取 claimed
  → traffic.cv + bsk 抓取
  → 写回 sites/keywords/snapshots，并完成 fetch_requests
  → 线上页面轮询到 done，自动刷新
```

本机需要保持两个进程：

```bat
REM 1. bsk 守护进程（独立终端，保持打开；Chrome 也要打开）
start_bsk_daemon.cmd

REM 2. 队列 worker（独立终端，保持打开）
start_traffic_worker.cmd
```

只想处理一轮可以运行：

```bat
python.cmd traffic_worker.py --once
```

说明：

- worker 每 5 秒轮询一次；没有 bsk 时任务会保留为 pending，不会丢。
- 线上页面提交后会显示“排队中 / 本机抓取中 / 完成 / 失败”，最多等 3 分钟。
- 如果本机关机或 worker 没开，任务会一直 pending；下次 worker 启动后自动处理。
- 超过 15 分钟仍在 claimed 的任务，worker 启动时会自动重置回 pending。

### 12.5 安全

- Supabase 所有表启用 RLS 且没有 public 策略；只有 Vercel 服务端的 service role 能读写。
- `SUPABASE_SERVICE_ROLE_KEY` 只出现在本机 `.env` 和 Vercel 环境变量；不要发到聊天/提交 GitHub。
- Vercel 项目开启了 Deployment Protection（Vercel Authentication），访问线上页需要登录。
- `vercel-deploy/data.js` 与 `.env.local`、`.vercel/` 已在 `.gitignore` 中，不会进 GitHub。
- 线上页面顶部显示“线上 Supabase”；PH 抓取、bsk 解析、日志、导出按钮会禁用并提示在本机执行；AITDK 抓取会走本机队列。
- `fetch_requests` 启用 RLS；线上只能通过 Vercel API 写请求，本机 worker 用 service role 领取。

