# Alice Blue API (a3 / ANT v3 "open-api") — How to Use

Reference for the **new** Alice Blue API that powers `a3.aliceblueonline.com`.
Compiled from the official docs at
<https://ant.aliceblueonline.com/productdocumentation/> and the official Python
SDK `Ant-A3-tradehub-sdk-production` (module `TradeMaster`, by Codifi).

> ⚠️ **This is NOT the old `pya3` API.** The old library (`pya3`, base
> `ant.aliceblueonline.com/rest/AliceBlueAPIService/api/`, `userId + apiKey +
> encKey` → `customer/getUserSID`) **no longer authenticates** against accounts
> provisioned on the new `a3` portal — it returns `{"stat":"Not ok","emsg":"Invalid Input"}`.
> The new API is OAuth-style (browser login → `authCode` → `userSession`).

---

## 1. Base URLs

| Purpose | URL |
|---|---|
| API base (`BASE_URL`) | `https://a3.aliceblueonline.com/` |
| Browser login (SSO) | `https://ant.aliceblueonline.com/?appcode=<APP_CODE>` |
| Contract master (V2) | `https://v2api.aliceblueonline.com/restpy/static/contract_master/V2/` |
| Order-notify websocket | `wss://ant.aliceblueonline.com/order-notify/websocket` |

All REST endpoints below are **relative to `BASE_URL`** unless a full URL is shown.

---

## 2. Create an app (one time)

1. Log in at <https://a3.aliceblueonline.com/> → **Apps** → **Create App**.
2. Required fields: App Name, Description, **Redirect URL**, Business Type,
   Contact Name/Email, Mobile. Set the **Redirect URL** to wherever you can
   receive the login callback — e.g. `http://127.0.0.1:9000`.
3. To enable **Submit** you must fill at least one of Primary/Secondary
   IPv4/IPv6 — this is an **IP whitelist**. Enter your current **public** IP
   (`curl https://api.ipify.org`). Pick **Dynamic** IP Type if your ISP gives
   you a changing IP (home broadband / mobile), otherwise the whitelist breaks
   when your IP rotates.
4. After Submit, **My Apps** shows two secrets:
   - **App Key**  → this is the **`appCode`** (short, about 10 characters)
   - **App Secret Key** → this is the **`apiSecret`** (long)
5. **App activation may require Alice Blue admin approval** before the API
   works. A `Status: Active` row generally means it's ready.

> Keep `appCode` and `apiSecret` confidential.

---

## 3. Authentication flow (OAuth-style)

```
                 ┌─ browser ─────────────────────────────────────────┐
 (1) open        │  https://ant.aliceblueonline.com/?appcode=APPCODE   │
                 │  user logs in with Alice Blue creds (+ TOTP)        │
                 └───────────────────┬────────────────────────────────┘
                                     │ (2) redirect
                 http://127.0.0.1:9000/?authCode=<AUTH>&userId=<UID>
                                     │
 (3) checksum = SHA256(userId + authCode + apiSecret)
                                     │
 (4) POST  https://a3.aliceblueonline.com/open-api/od/v1/vendor/getUserDetails
     body:  { "checkSum": "<checksum>" }
                                     │
 (5) response: { "stat":"Ok", "userSession":"<TOKEN>", ... }
                                     │
 (6) all further calls send header:  Authorization: Bearer <userSession>
```

### Details

- **Login URL:** `https://ant.aliceblueonline.com/?appcode=<APP_CODE>`
  (parameter name is lowercase `appcode`; value is the **App Key**).
- **Redirect** returns query params **`authCode`** and **`userId`**.
- **Checksum:** `hashlib.sha256(f"{userId}{authCode}{apiSecret}".encode()).hexdigest()`
- **Session exchange:** `POST open-api/od/v1/vendor/getUserDetails`
  with JSON body `{"checkSum": "<checksum>"}`.
  Response contains **`userSession`** (JWT-like string). (Some docs also show
  `clientId`.)
- **Authorization header for every other call:** `Authorization: Bearer <userSession>`
  (the official SDK builds it as `f"Bearer {userSession}"`).

> `authCode` is **single-use and short-lived**; `userSession` is good for the
> **trading day**. Persist `userSession` and re-login (new `authCode`) once a day
> or whenever a call returns `401`.

### Minimal raw-HTTP example

```python
import hashlib, requests

BASE = "https://a3.aliceblueonline.com/"
user_id   = "<client-id>"
app_code  = "<app-key>"           # App Key
api_secret= "<app-secret-key>"     # App Secret Key
auth_code = "<from redirect>"     # ?authCode=... after browser login

checksum = hashlib.sha256(f"{user_id}{auth_code}{api_secret}".encode()).hexdigest()
r = requests.post(BASE + "open-api/od/v1/vendor/getUserDetails",
                  json={"checkSum": checksum}, timeout=20).json()
session = r["userSession"]
headers = {"Authorization": f"Bearer {session}"}
```

---

## 4. Historical / chart data

**Endpoint:** `POST open-api/od/ChartAPIService/api/chart/history`
Header: `Authorization: Bearer <userSession>`

**Body:**

| Field | Type | Notes |
|---|---|---|
| `token` | string | Instrument token from the contract master |
| `exchange` | string | `NSE`, `NFO`, `CDS`, `MCX` (for an index use `"<EX>::index"`) |
| `resolution` | string | Officially documented: `"1"` (1-min), `"1D"` (daily). The SDK does **not** restrict the value, so TradingView-style values like `"15"`, `"5"`, `"30"`, `"60"` are worth trying; if a value returns empty, fetch `"1"` and **resample** locally. |
| `from` | string | UNIX time in **milliseconds, IST** (epoch seconds × 1000) |
| `to` | string | UNIX time in **milliseconds, IST** |

**Response:**

```json
{ "stat": "Ok",
  "result": [
    {"time": 1720000000, "open": 100.0, "high": 101.2, "low": 99.8, "close": 100.9, "volume": 12345},
    ...
  ]
}
```

Field keys are lowercase (`time, open, high, low, close, volume`); `time` is the
candle-start timestamp. (The docs render them capitalized — treat keys
case-insensitively.)

```python
from datetime import datetime, timedelta
to_dt   = datetime.now()
from_dt = to_dt - timedelta(days=12)
payload = {"token": "2885", "exchange": "NSE", "resolution": "15",
           "from": f"{int(from_dt.timestamp())}000",
           "to":   f"{int(to_dt.timestamp())}000"}
res = requests.post(BASE + "open-api/od/ChartAPIService/api/chart/history",
                    json=payload, headers=headers, timeout=20).json()
candles = res.get("result", [])
```

---

## 5. Contract master (instrument list)

> ⚠️ The **legacy** (non-`/V2/`) contract master is being discontinued
> (announced for 30 Nov 2025). Use the **`/V2/`** URLs.

| Exchange | CSV | JSON |
|---|---|---|
| NSE | `.../contract_master/V2/NSE.csv` | `.../contract_master/V2/NSE` |
| NFO | `.../contract_master/V2/NFO.csv` | `.../contract_master/V2/NFO` |
| BSE | `.../contract_master/V2/BSE.csv` | `.../contract_master/V2/BSE` |
| MCX | `.../contract_master/V2/MCX.csv` | `.../contract_master/V2/MCX` |

Base: `https://v2api.aliceblueonline.com/restpy/static/contract_master/`

**NSE columns:** `Exch, Exchange Segment, Group Name, Symbol, Token,
Instrument Type, Instrument Name, Formatted Ins Name, Trading Symbol, Lot Size,
Tick Size`. Cash equities have `Group Name == "EQ"` (their `Instrument Type` is `0`).

**NFO columns:** `Exch, Exchange Segment, Symbol, Token, Instrument Type,
Option Type, Strike Price, Instrument Name, Formatted Ins Name, Trading Symbol,
Expiry Date, Lot Size, Tick Size`. Instrument types: `FUTSTK, FUTIDX, OPTSTK,
OPTIDX`. **F&O stocks** = unique `Symbol` where `Instrument Type == "FUTSTK"`
(exclude `*NSETEST*` dummy rows). Map each to its NSE cash `Token` via NSE.csv.

---

## 6. Other REST endpoints (all relative to `BASE_URL`)

| Area | Method | Endpoint |
|---|---|---|
| Vendor session | POST | `open-api/od/v1/vendor/getUserDetails` |
| Profile | GET | `open-api/od/v1/profile/` |
| Funds / limits | GET | `open-api/od/v1/limits/` |
| Positions | GET | `open-api/od/v1/positions` |
| Holdings | GET | `open-api/od/v1/holdings` |
| Position conversion | POST | `open-api/od/v1/conversion` |
| Order margin (single) | POST | `open-api/od/v1/orders/checkMargin` |
| Basket margin | POST | `open-api/od/v1/orders/basket/margin` |
| Place order | POST | `open-api/od/v1/orders/placeorder` |
| Modify order | POST | `open-api/od/v1/orders/modify` |
| Cancel order | POST | `open-api/od/v1/orders/cancel` |
| Exit bracket order | POST | `open-api/od/v1/orders/exit/sno` |
| Square-off position | POST | `open-api/od/v1/orders/positions/sqroff` |
| GTT place / modify / cancel | POST | `open-api/od/v1/orders/gtt/execute` · `/gtt/modify` · `/gtt/cancel` |
| Order book | GET | `open-api/od/v1/orders/book` |
| Trade book | GET | `open-api/od/v1/orders/trades` |
| Order history | GET | `open-api/od/v1/orders/history` |
| GTT order book | GET | `open-api/od/v1/orders/gtt/orderbook` |
| Option chain — underlying | GET | `obrest/optionChain/getUnderlying` |
| Option chain — expiries | GET | `obrest/optionChain/getUnderlyingExp` |
| Option chain | GET | `obrest/optionChain/getOptionChain` |
| Websocket token | GET | `open-api/order-notify/ws/createWsToken` |

Market-data websocket: `wss://ws1.aliceblueonline.com/NorenWS/`.

---

## 7. Rate limits

- **All non-order requests: 1800 requests / 15 minutes** (≈ **2 req/s**, 120/min).
- **Order operations: not limited** (place / modify / cancel / square-off).
- No documented per-endpoint or concurrency limits — stay under ~2 req/s
  overall. For a full-universe scan (~210 F&O stocks) at 2 req/s, budget
  ~2 minutes per cycle.

---

## 8. Python SDK (official)

`pip install Ant-A3-tradehub-sdk-production` → module **`TradeMaster`**
(class in `TradeMaster/TradeSync.py`; constructor takes
`user_id, auth_code, secret_key`).

```python
from TradeMaster.TradeSync import <Client>          # see module for class name
c = <Client>(user_id="<client-id>", auth_code="<authCode>", secret_key="<apiSecret>")
c.get_session_id()                                    # exchanges checksum -> userSession
# reuse a saved token instead of logging in again:
c.get_session_id(session_id="<previous userSession>")

inst = ...  # object with .token and .exchange
df = c.get_HistoricalData(inst, resolution="15",
                          from_datetime="20260622", to_datetime="20260703")
```

Notes:
- The SDK prints debug output (checksum, dataframes) to stdout.
- `get_HistoricalData` sends `from/to` as `int(dt.timestamp())*1000`; string dates
  are parsed as `%Y%m%d`.
- For a long-running server, calling the REST endpoints directly (Section 3–4)
  gives more control (no stray prints, own throttling/retry).

---

## 9. Gotchas

- **Daily login.** `authCode` is single-use; you must open the login URL and
  authenticate once per trading day to mint a fresh `userSession`.
- **IP whitelist.** Requests must originate from a whitelisted IP (set at app
  creation). On a dynamic IP, update it when calls start failing.
- **Admin activation.** A newly created app may need Alice Blue approval.
- **`pya3` is the wrong library** for `a3`-provisioned accounts (see top note).
- **Legacy contract master** is deprecated — use `/V2/` URLs.
