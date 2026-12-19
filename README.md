# GeoPulse Analytics 39 · 自托管 GEO / AI 引流、GA4 双源联控与蜘蛛监控台

> **Zero-Dependency Self-Hosted GEO + GA4 + AI Crawler Intelligence Studio**  
> 一套**零第三方 Python 依赖**（纯 Python 3 标准库 + SQLite + Apache ECharts 5）的自托管网站分析平台，专为 **AI 搜索引擎引流（GEO：豆包 / DeepSeek / ChatGPT / Kimi / Perplexity / 元宝 / 秘塔）**、**Google Analytics 4 双向联控**、**高意向线索漏斗归因** 与 **全网蜘蛛 / 伪装无头爬虫隔离监控** 打造。

---

## 核心特性 Highlights

- **零依赖极速部署**：后端仅需 Python 3.9+ 标准库与内置 SQLite（`WAL` 模式），前端原生 JS + Apache ECharts 5，无需 Node 构建、无需 Redis/MySQL，单进程内存 < 50 MB。
- **AI / GEO 暗流量还原探针（`probe/geo-pulse.js`）**：
  - 精准识别 **13 大 AI 引擎**（豆包内联引用 `f_link_type` / `flow_extra` 位次解码、DeepSeek、ChatGPT、Kimi、腾讯元宝、秘塔、通义、文心、Claude、Gemini、Perplexity 等）；
  - 识别 7 大搜索引擎与微信/抖音/小红书/知乎/B 站等国内 App 内置浏览器（通过 UA 还原丢失的 `Referer`）；
  - 支持 `?gp_notrack=1` 本机免统计开关，自动追踪咨询弹窗与企微/转化点击。
- **7 大专业分析视图（初音清透风 Daylight UI）**：
  1. **报告首页**：5 项核心指标（活跃用户 / 会话数 / 互动率 / PV / 关键转化）自由多选叠加对比折线图 + 周期日均同比 + 自动增长洞察 + 实时 30 分钟脉冲卡；
  2. **实时概览**：支持自建探针 + GA4 实时双源融合，中国实时热点地图 + 境外活跃独立胶囊 + 去重逐人实时访客行为流；
  3. **路径与线索探索**：**单张全链路三层桑基图**（来源渠道 → 核心落地页 → 转化结果，悬停/点击锁定反向溯源前端渠道）+ 6 阶梯形漏斗 + 渠道 CVR 排行 + 线索跟单 CRM；
  4. **流量获取与归因**：每日渠道堆叠走势 + 会话/首次归因表 + 可选接入 Google Search Console（品牌词 vs 拉新词拆解）与 GA4 官方渠道；
  5. **留存与互动分析**：D0 → D6 留存曲线、新老访客转化对比、浏览深度与停留时长分布玫瑰图；
  6. **地域时段与终端**：7×24 小时活跃/转化热力图、全国省份 ECharts 地图、操作系统与浏览器 CVR 对比；
  7. **蜘蛛抓取监控（自动与真人隔离）**：
     - 独立展示搜索引擎蜘蛛（百度渲染、必应、搜狗、夸克/神马、360、谷歌）、AI 大模型蜘蛛（Meta AI、豆包字节、DeepSeek、OpenAI）与**伪装安卓手机无头巡检蜘蛛**；
     - 支持按「蜘蛛身份汇总 / 被读取页面排行」切换与逐条明细检索，同时将伪装爬虫自动标记 `is_bot = 1`，保证真人访客与转化率 100% 干净。
- **可选 Google Analytics 4 双向联控（`ga4_bridge.py`）**：
  - **GeoPulse → GA4**：通过 Measurement Protocol 将前端直连与 CRM 认领/成交状态异步回传 GA4；
  - **GA4 → GeoPulse**：通过 GA4 Data API v1beta 同步官方实时活跃、渠道与设备指标（内置 15 分钟报表缓存与 3 分钟实时缓存防触发配额限制）。

---

## 30 秒本地快速启动 Quick Start

### 1. 克隆并准备环境变量
```bash
git clone https://github.com/yvze233-commits/geo-pulse-analytics.git
cd geo-pulse-analytics
cp .env.example .env
```

按需修改 `.env` 中的访问口令与主站域名（默认口令为 `demo2026`，**上线前请务必修改**）：
```dotenv
GEO_PULSE_HOST=127.0.0.1
GEO_PULSE_PORT=8790
GEO_PULSE_PASSCODE=your-strong-passcode
GEO_PULSE_SALT=your-random-secret-salt
GEO_PULSE_PRIMARY_SITE=example.com
```

### 2. （可选）生成 14 天演示数据
如果你想先体验完整的图表、中国地图、桑基图、漏斗与蜘蛛监控数据：
```bash
python3 demo_seed.py
```

### 3. 启动服务
```bash
python3 server.py
```
浏览器打开 `http://127.0.0.1:8790`，输入口令（默认 `demo2026`）即可进入控制台。

---

## 网站埋点接入 Probe Integration

将 `probe/geo-pulse.js` 托管到你的网站静态目录，并在全站 HTML 的 `<head>` 或 `<body>` 末尾引入：

```html
<script>
  window.GEO_PULSE_CONFIG = {
    endpoint: 'https://analytics.example.com/api/collect',
    site: 'example.com',
    internalDomains: ['example.com'],
    // 可选：把支付回跳或内部子域名独立打标，不污染直达流量
    payHost: 'pay.example.com'
  };
</script>
<script src="/assets/geo-pulse.js" defer></script>
```

或者更简洁的 `data-endpoint` 写法：
```html
<script src="/assets/geo-pulse.js" data-endpoint="https://analytics.example.com/api/collect" defer></script>
```

- **标记转化点击**：给你的咨询按钮加上 `data-open-consult` 或 `data-cy-float-consult` 属性，或给企微/咨询外链加上 `data-gp-target="sales_consult"`，探针会自动上报事件并记录按钮文案上下文。
- **团队内部免统计**：访问 `https://example.com/?gp_notrack=1` 即可为当前浏览器永久开启免统计（`?gp_notrack=0` 恢复）。

---

## 进阶配置（全部可选）

1. **离线 IP 归属地毫秒解析**：下载 `ip2region_v4.xdb` 放到 `./data/ip2region_v4.xdb`（可在 `.env` 中通过 `GEO_PULSE_XDB_PATH` 自定义路径）。
2. **接入 GA4 与 Google Search Console**：
   - 在 Google Cloud 创建 Service Account 并下载 JSON 密钥放到 `./data/google-service-account.json`；
   - 将 Service Account 邮箱添加为 GA4 媒体资源的「查看者」及 GSC 站点「受限用户」；
   - 在 `.env` 中填写 `GEO_PULSE_GA4_PROPERTY_ID`、`GEO_PULSE_GA4_MEASUREMENT_ID`、`GEO_PULSE_GA4_API_SECRET` 与 `GEO_PULSE_GSC_SITE_URL`。
3. **生产环境 Nginx 反向代理（建议开启 Gzip）**：
   ```nginx
   server {
       listen 443 ssl http2;
       server_name analytics.example.com;

       gzip on;
       gzip_vary on;
       gzip_proxied any;
       gzip_comp_level 6;
       gzip_types text/plain text/css application/json application/javascript;

       location / {
           proxy_pass http://127.0.0.1:8790;
           proxy_set_header Host $host;
           proxy_set_header X-Real-IP $remote_addr;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
       }
   }
   ```

---

## 项目结构 Project Structure

```text
geo-pulse-analytics/
├── server.py              # HTTP 服务、/api/collect 采集网关、SQLite 持久化与导出
├── analytics_engine.py    # 多维聚合、桑基流向守恒、留存队列、日均同比引擎
├── realtime_engine.py     # 实时 30 分钟去重访客流 + GA4 实时双源融合引擎
├── spiders_engine.py      # 搜索引擎 / AI / 伪装无头爬虫识别与独立监控引擎
├── ga4_bridge.py          # GA4 Measurement Protocol 异步回传 & Data API 客户端
├── demo_seed.py           # 14 天演示数据生成器（开箱体验）
├── probe/
│   └── geo-pulse.js       # 零阻塞前端采集探针（支持 AI 引用与暗流量还原）
├── static/
│   ├── index.html         # 7 视图单页应用（初音清透风 Daylight UI）
│   ├── app.js             # ECharts 5 图表、桑基逆推、可搜索排序数据表
│   ├── app.css            # 视觉样式系统
│   ├── echarts.min.js     # Apache ECharts 5
│   └── china.json         # 中国地图 GeoJSON
├── .env.example           # 环境变量配置模板
├── .gitignore
└── LICENSE                # MIT License
```

---

## 安全与免责声明

- 本项目默认内置演示口令仅用于本地开发，部署到公网前请务必修改 `.env` 中的 `GEO_PULSE_PASSCODE` 与 `GEO_PULSE_SALT`，并确保 `data/` 与 `.env` 不暴露于公网或版本库中。
- 代码部分采用 **MIT License** 开源。
