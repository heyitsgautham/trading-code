# Broker/Platform Selection for Automated NSE F&O Trading (July 2026)

**Prepared for:** 15-minute-bar signal system, F&O futures + options, long-only, currently live on Alice Blue (pya3) for scanning + Dhan Data API (₹499/mo, active) for historical data. Priority: reliability over microseconds.

---

## 0. Regulatory context first (this changed the game in 2025–26)

The SEBI retail algo framework (effective phased from **1 Oct 2025**, hard cutoffs through **1 Apr 2026**) now applies to *every* broker API below, so it's a constant, not a differentiator:

- **Static IP mandatory**: all API orders must originate from a broker-whitelisted static IP (1 primary + 1 optional secondary). API keys without static-IP binding **expired 1 Apr 2026** — only static-IP-mapped keys can place orders now. Budget ₹100–500/mo for a static IP (ISP add-on or India-hosted VPS; SEBI requires India-hosted servers for retail algos).
- **10 orders/second threshold**: below 10 OPS per exchange, no exchange algo registration needed ("white-box"/unregistered path). Above it, mandatory Algo-ID registration. **A 15m system is orders of magnitude below this** — you stay in the light-touch lane, but orders still carry broker-assigned tagging.
- Brokers must log all API activity 5 years; most have built self-serve static-IP whitelisting UIs (Dhan, Zerodha, Fyers, Kotak, Angel all have them).
- Side effect: several brokers trimmed order rate limits toward the 10 OPS regulatory number (e.g., Dhan 25/s → 10/s).

---

## 1. Comparison table

| Platform | API cost | F&O brokerage | Latency notes | Docs (1–5) | Python SDK | WS order updates | Sandbox |
|---|---|---|---|---|---|---|---|
| **Zerodha Kite Connect** | **₹0** (Personal plan, since Apr 2025: full order/GTT/margin/portfolio APIs, no market data). ₹500/mo "Connect" adds live WS ticks + historical candles | ₹20 or 0.03% fut; ₹20 flat opt | ~20ms internal OMS→exchange (self-published); explicitly refuse to guarantee over-internet times; community REST round trips ~150–300ms | **5** | `pykiteconnect` — oldest, most mature, huge community | Yes (postbacks + order updates on WS) | No |
| **Dhan (DhanHQ v2)** | **₹0** trading API; Data API ₹499+GST/mo (already paying) | ₹20 flat opt; 0.03% or ₹20 fut | Claims "90–95% of orders in 25ms" (internal, questioned on TradingQnA); margin-update lags reported by users | **4** | `dhanhq` v2 — official, actively maintained | Yes (dedicated Order Update WS) | **Yes** (developer.dhanhq.co/sandbox — best-in-class) |
| **Fyers API v3** | **₹0** (incl. live + historical data — rare) | ₹20/order | Marketing "low latency"; no independent numbers; 10 req/s cap is the real constraint | **4** | `fyers-apiv3` — official, active (release as recent as Jul 2026) | Yes (dedicated Order WS in v3) | No (API playground only) |
| **Upstox API v3** | **₹0** (incl. market data WS) | ₹20/order | Claims <45ms execution, 99.9% uptime; one community A/B test: beat Zerodha ~55% of simultaneous orders (~90% in bursts) | **4** | `upstox-python` — official, auto-generated (functional, less loved) | Yes (Portfolio Stream Feed WS) | **Yes** (place/modify/cancel simulation, no time limit) |
| **Angel One SmartAPI** | ₹0 | ₹20/order | ~20 orders/s cap; forum full of 2025 reports: WS 2.0 silent disconnects, 429s, wrong F&O timestamps, bad tick H/L | **3** | `smartapi-python` — official but chronically buggy; big community | Yes (flaky per forums) | No |
| **Shoonya (Finvasia)** | ₹0 | **₹5**/order F&O (zero-brokerage ended Dec 2024) | No published latency; reviewers report instability in first 30 min of session (duplicate orders, failed cancels) | **2** | `ShoonyaApi-py` (Noren wrapper) — basic | Yes (Noren WS order callback) | No |
| **Flattrade (Pi API)** | ₹0 | **₹0** (only true zero-brokerage left) | No published numbers; Reddit reports of WS instability; same Noren stack as Shoonya | **2** | NorenRestApiPy variant — basic | Yes (Noren WS) | No |
| **Alice Blue ANT (pya3)** — *current* | ₹0 | ₹20 or 0.05% | No published numbers; community threads on algo-system outages; session valid till logout (one plus) | **2** | `pya3` — official but rough; thin maintenance | No dedicated stream (order-book polling is the norm) | No |
| **ICICI Breeze** | ₹0 | ~₹20/order (plan-dep.) | **100 calls/min, 5,000/day** — tightest limits here; "dated, slower than discount brokers" per reviewers | **3** | `breeze-connect` — official | Yes (socket.io notifications) | No |
| **Kotak Neo API** | ₹0 | ₹10–20 (₹0 on Trade Free Youth) | Claims sub-50ms execution (marketing); API reborn after messy 2023 migration | **2** | `neo-api-client` — official, rough edges | Yes | No |
| **5paisa** | ₹0 | ₹20/order | None published | **2** | `py5paisa` — stale | Unclear | No |
| **XTS retail (Jainam etc., Symphony Fintech)** | **₹0** at Jainam ("Jainam API — zero charge", incl. market data) | Plan-dependent ~₹10–20 | Dealer-grade OMS; the only retail path toward broker colo/proximity hosting; latency genuinely better but unpublished for retail | **3** (institutional-style) | `xts-pythonclient-api-sdk` — workable, small community | Yes (Interactive socket) | Broker-dependent UAT |
| **Zebu (MYNT API)** | ₹0 | 0.01%/₹20 intraday F&O; ₹20/lot opt | None published; no independent data | **2** (MkDocs on a firebase web.app subdomain; no published rate limits) | Thin official client, tiny community | Yes (WS in docs) | No |

**Execution-layer SaaS (not broker APIs — they sit on top of one):**

| Layer | Cost | What it is |
|---|---|---|
| **OpenAlgo** | Free, open-source, self-hosted | Unified API/bridge across 30+ Indian brokers (Flask+React); lets you swap brokers without rewriting strategy code. Closest in spirit to own-stack philosophy |
| **AlgoTest** | Free backtest; execution via partner brokers | Backtester already rejected; its execution product is broker-account-on-top, adds a dependency layer |
| **Tradetron** | ₹999–3,000+/mo | Strategy hosting + marketplace; free paper trading; vendor lock-in, opaque execution path |
| **uTrade Algos** (Share India) | Plan-based | Broker-tied algo platform; only makes sense if you move accounts to Share India |

For someone with a working Python engine, SaaS layers add cost + a second point of failure for nothing you can't do yourself. OpenAlgo is the only one worth a look (as a broker-abstraction library, not a platform).

---

## 2. Latency reality check (honest version)

**At 15-minute bars, every latency number in the marketing above is noise.** The signal fires on bar close; whether the order reaches the exchange 25ms or 2,500ms later is invisible against a 900,000ms bar. Specifically:

- **Marketing numbers are internal OMS→exchange times, not your round trip.** Dhan's "90% within 25ms", Upstox's "<45ms", Kotak's "sub-50ms" all measure inside their datacenter. Zerodha publishes ~20ms internal and — credit to them — states plainly they *"still can't guarantee over-the-internet response times."* Home/VPS → broker leg alone is 30–80ms, and a full REST place-order round trip from a retail machine is realistically **150–500ms on any of these brokers**.
- The only genuinely faster tier is **XTS dealer/colo via a broker like Jainam** — and it buys milliseconds you cannot monetize on 15m signals.
- What community A/B tests show (TradingQnA, simultaneous-order tests): differences between top brokers are tens of ms and flip depending on time of day. Ranking tables (e.g., Pocketful's "under 50ms" chart ranking itself first) never state methodology — treat as ads.

**What actually matters for this system, in order:**
1. **Session/token lifecycle** — the #1 cause of missed opens in retail algos is the daily re-login dance. Dhan tokens live **up to 30 days**; Zerodha access tokens die daily (~6 AM, TOTP automation needed); Fyers daily token (15-day refresh token); Alice Blue session lives till logout.
2. **Uptime + order-rejection behavior during the 9:15–9:30 burst** — this is where Angel's websocket drops and Shoonya's opening-30-min duplicate-order reports disqualify them for unattended money, regardless of price.
3. **Websocket order-update stream + auto-reconnect** — fill confirmations pushed, not polled (pya3's weakest area).
4. **Rate-limit headroom** — scanning the liquid-50 universe each 15m close: Fyers 10/s = 5s sweep, Dhan data 10/s similar, Kite quote API batches 500 instruments/call. All adequate; ICICI Breeze's 100/min is the only one that actually pinches.
5. **Margin API accuracy** — F&O basket margin pre-check before entry (Zerodha and Dhan both expose margin/basket-margin endpoints; Dhan users report occasional margin-update lag — test in paper phase).

---

## 3. Top 3 for this user

### 1. Dhan (DhanHQ v2) — recommended primary execution
- **Why:** Already paying its ₹499/mo Data API and the historical pipeline is Dhan-shaped — one broker for data + execution kills a whole class of symbol-mapping/timestamp-mismatch bugs. Trading API is ₹0. It's the **only Indian broker with a real sandbox** (matches the backtest → paper → live discipline exactly). Dedicated order-update websocket. **Access tokens up to 30 days** — no daily-login automation, the single biggest unattended-reliability win. 10 orders/s post-SEBI limit is 100x the need. Active v2 SDK, good docs.
- **Costs:** ₹20/order options, 0.03%/₹20 futures — at the 8–11bps RT cost model, brokerage is a rounding error on futures notional.
- **Caveats:** Younger infra than Zerodha; the "25ms" claim is marketing; users have reported margin-update lags — verify margin endpoint freshness during the paper phase before trusting basket entries.

### 2. Zerodha Kite Connect (free Personal tier) — battle-tested fallback / dual-broker redundancy
- **Why:** Execution APIs became **free for personal use (Apr 2025)** — the old ₹2,000→₹500 objection is gone if data keeps coming from Dhan. Most battle-tested retail OMS in India, best documentation and SDK ecosystem bar none (docs quality is genuinely 5/5), postbacks + websocket order updates, 10 orders/s, ~5,000 orders/day. Running Dhan-primary + Kite-fallback gives broker redundancy for near zero incremental cost — worth having before live phase.
- **Caveats:** Daily access-token expiry (~6 AM) means TOTP login automation (works, but it's ToS-grey and a daily failure point); live ticks/historical need the ₹500/mo plan (unnecessary — Dhan covers data); no sandbox.

### 3. Fyers API v3 — best "everything free" third option
- **Why:** ₹0 API **including live + historical data** (unique among the reliable tier), dedicated order websocket in v3, clean docs, actively maintained SDK (July 2026 release), 10/s / 200/min / 100k/day limits — ample at 15m. If the Dhan data subscription is ever dropped, Fyers is the only top-tier broker where data is genuinely free.
- **Caveats:** Daily token (15-day refresh softens it); no sandbox; smaller community than Zerodha.

**Honorable mention — Upstox:** sandbox + free data + good docs; only loses #3 on SDK polish and shorter track record of API stability. **Cost play — Flattrade (₹0) / Shoonya (₹5):** at 15m-futures scale, saving ₹15–20/order ≈ 0.2–0.4bp — not worth the Noren-stack stability reports and 2/5 docs. Reliability > brokerage at this trade frequency. **Alice Blue (current):** fine to keep for the live scanner short-term, but pya3 has no order-update stream and the thinnest maintenance of the serious options — plan to consolidate execution onto Dhan rather than build more on it. **XTS/Jainam colo:** real institutional-grade access a retail trader can get, but it solves a latency problem this system doesn't have.

**Suggested path:** wire the execution module to DhanHQ v2 now (sandbox first), keep the Alice Blue scanner as-is, add a Kite Personal (free) key as cold-standby fallback, and get a static IP whitelisted at both brokers before go-live — non-negotiable since 1 Apr 2026.

## Decision (2026-07-10)

**Dhan all-in: data + execution.** No Zerodha account exists and opening one buys
nothing pre-live (no sandbox, daily token death, no expired-options data). Fyers'
only edge (free data) is moot — ₹499/mo approved as ongoing. Live timeline 1-3
months → build against Dhan sandbox now; arrange SEBI static IP + whitelist ~2
weeks before go-live. Zerodha reconsidered only as a redundancy broker once live
capital justifies it.

---

## 4. Sources

- Zerodha: [Kite API charges (support)](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/what-are-the-charges-for-kite-apis) · [Free personal APIs announcement](https://zerodha.com/z-connect/updates/free-personal-apis-from-kite-connect) · [Fee revision ₹2000→₹500 (forum)](https://kite.trade/forum/discussion/15015/revising-kite-connect-fees-from-2000-to-500-per-month) · [Rate limit clarity (forum)](https://kite.trade/forum/discussion/15701/clarity-on-api-rate-limit) · [Order rate limits](https://support.zerodha.com/category/trading-and-markets/alerts-and-nudges/kite-error-messages/articles/order-rate-limits-on-kite) · [Postbacks docs](https://kite.trade/docs/connect/v3/postbacks/) · [WS order updates (forum)](https://kite.trade/forum/discussion/10402/web-socket-order-updates)
- Dhan: [DhanHQ v2 docs](https://dhanhq.co/docs/v2/) · [Rate limits](https://dhan.co/support/platforms/dhanhq-api/what-are-the-api-rate-limits-for-dhan/) · [Sandbox](https://developer.dhanhq.co/sandbox) · [Data API ₹499/mo](https://dhan.co/support/platforms/dhanhq-api/how-does-the-dhanhq-data-api-subscription-work/) · [Token validity up to 30 days](https://dhan.co/support/platforms/dhanhq-api/what-is-the-maximum-validity-of-an-api-access-token-in-dhan-apis/) · [Rate-limit change thread](https://madefortrade.in/t/update-on-apis-now-unlimited-rate-limits-on-dhanhq-apis/21353)
- Latency reality: [TradingQnA — Dhan vs Zerodha API latency](https://tradingqna.com/t/latency-dhan-api-vs-zerodha-api/183544) · [openbroker.in speedtest](https://openbroker.in/) · [Pocketful latency blog (self-ranked — bias)](https://www.pocketful.in/blog/trading/lowest-latency-broker-platforms-in-india/)
- Fyers: [v3 announcement](https://fyers.in/community/blogs-gdppin8d/post/unveiling-fyers-api-version-3-v3-0-0-a-comprehensive-update-to-enhance-NUuYJmm6gt9toPm) · [Rate limits (community)](https://fyers.in/community/questions-5gz5j8db/post/apiv3---rate-limits-AFLejjYhJQDw9yI) · [Order websocket](https://support.fyers.in/portal/en/kb/articles/what-functionalities-does-the-order-websocket-in-api-v3-offer) · [fyers-apiv3 PyPI](https://pypi.org/project/fyers-apiv3/)
- Upstox: [Rate limits](https://upstox.com/developer/api-documentation/rate-limiting/) · [Sandbox](https://upstox.com/developer/api-documentation/sandbox/) · [Trading API (<45ms claim)](https://upstox.com/trading-api/) · [upstox-python](https://github.com/upstox/upstox-python)
- Angel One: [WS disconnection thread](https://smartapi.angelone.in/smartapi/forum/topic/4712/websocket-disconnection-issue) · [WS 2.0 silent stop](https://smartapi.angelone.in/smartapi/forum/topic/3942/websocket2-0-just-stops-after-running-for-1-min-without-any-errors-etc)
- Shoonya/Flattrade: [Shoonya 2026 review (₹5 F&O, stability notes)](https://shoonyatrader.in/blog/shoonya-broker-review-2026/) · [comparesharebrokers review](https://comparesharebrokers.com/review/finvasia) · [Flattrade Pi API docs](https://pi.flattrade.in/docs)
- Alice Blue: [Pricing](https://aliceblueonline.com/pricing) · [pya3](https://github.com/Aliceblueofficial/pya3) · [Community algo-outage thread](https://community.aliceblueonline.com/t/explanation-of-the-issue-with-our-algo-trading-system/8467)
- Others: [Breeze rate limit](https://www.icicidirect.com/faqs/fno/what-is-the-rate-limit-for-breeze-api) · [Kotak Neo Trade API](https://www.kotakneo.com/platform/kotak-neo-trade-api/) · [Jainam API (zero charge)](https://www.jainam.in/jainam-api/) · [Symphony XTS](https://symphonyfintech.com/xts-trading-front-end-api/) · [5paisa API review](https://www.chittorgarh.com/broker/5paisa/api-for-algo-trading-review/4/)
- SEBI/NSE framework: [Zerodha Z-Connect NSE retail algo circular overview](https://zerodha.com/z-connect/general/a-comprehensive-overview-of-nses-circular-on-the-new-retail-algo-trading-framework) · [SEBI 2025 framework practical guide](https://cskruti.com/sebis-2025-algo-trading-framework-a-practical-guide/) · [Apr 2026 static-IP cutoff](https://www.sahi.com/blogs/sebi-algo-trading-rules-2026-what-every-retail-trader-must-know-before-april) · [Kotak static-IP whitelisting](https://www.kotakneo.com/platform/kotak-neo-trade-api/static-ip-details/)
- Ecosystem: [AlgoTest — best brokers 2026](https://algotest.in/blog/best-brokers-for-algo-trading-in-india/) · [OpenAlgo](https://openalgo.in/) · [OpenAlgo GitHub](https://github.com/marketcalls/openalgo) · [AlgoTest vs Tradetron vs uTrade pricing](https://algotest.in/blog/algo-trading-software-price-in-india/)
