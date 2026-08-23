# Multi-Timeframe Inside Candle (IC) Strategy

### Applicable for

* Bitcoin (BTCUSD)
* Ethereum (ETHUSD)
* Solana (SOLUSD)
* Dogecoin (DOGEUS)

---

# Step 1 – Find the Setup

Open TradingView.

Set timeframe to **30 Minutes**.

Search for an **Inside Candle (IC).**

Definition:

* Candle-1 = Mother Candle (MC)
* Candle-2 = Inside Candle (IC)

Conditions

✔ Entire body of IC (including the wick) must lie inside Mother Candle body.

✔ Upper wick of IC must not cross Mother Candle High.

✔ Lower wick of IC must not cross Mother Candle Low.

✔ Mother Candle should preferably be larger than the average of previous candles.

The **Inside Bar V2** indicator in Trading view can be used for quick identification.

---

# Step 2 – Mark Important Levels

Once an IC is identified, immediately draw:

* MC High
* MC Low

These two levels become the trigger levels.

Do not trade before price breaks either level.

---

# Step 3 – Shift to 5-Min Timeframe

Switch to

**5 Minute Chart**

Wait patiently.

Do nothing until a 5-minute candle  range **closes** outside the MC.

Avoid entering on an incomplete candle.

---

# Step 4 – Breakout Confirmation

Bullish Setup

A complete 5-minute candle closes above IMC High.

Bearish Setup

A complete 5-minute candle closes below MC Low.

Ignore wick-only Full breakouts to be considered 

Full candle formation should be above or below the trigger levels

---

# Step 5 – Heikin Ashi Confirmation

Switch the candle type to **Heikin Ashi**.

Bullish Confirmation

Latest Heikin Ashi candle

✔ Green

✔ No lower wick (preferred) (full candle )

Bearish Confirmation

Latest Heikin Ashi candle

✔ Red

✔ No upper wick (preferred) (Full Candle only)

If the candle color is opposite,

No Trade.

---

# Step 6 – Supertrend Confirmation

Apply **Supertrend Indicator**.

Recommended settings

* ATR = 10
* Multiplier = 3

Bullish Trade

* Supertrend Green
* Price above Supertrend line

Bearish Trade

* Supertrend Red
* Price below Supertrend line

If Supertrend disagrees,

No Trade.

---

# Step 7 – Triple Confirmation

Only trade when all three conditions are satisfied:

✓ 5-Min Breakout/Breakdown

✓ Heikin Ashi Confirmation

✓ Supertrend Confirmation

If any one confirmation fails = No Trade.

---

# Step 8 – Entry

BUY

Immediately after confirmation candle closes.

SELL

Immediately after bearish confirmation candle closes.

---

# Step 9 – Stop Loss

For BUY

Stop Loss

A few ticks below the MC Low.

For SELL

Stop Loss

A few ticks above the MC High.

Avoid placing the stop exactly at the MC boundary to reduce stop hunting.

---

# Step 10 – Target

Risk : Reward

**1 : 1.50**

Example

Risk = ₹100

Target = ₹150

Never reduce the stop loss after entering.

---

# Step 11 – Trade Cancellation Rules

Cancel the trade if:

IF another IC gets formed in 30 min timeframe with in the TP/ SL with the IC High & Low above/ below  the previous /Initial IC . 

Continue if it is within the same range 

* Supertrend changes direction before entry.
* Heikin Ashi changes to the opposite color before entry.
* Price re-enters the IC range after the breakout.
* The breakout candle closes back inside the IC.
* Volume is unusually low (optional filter).

---

# Step 12 – Telegram / Alert Messages

Your strategy should generate the following alerts.

### Alert 1 – Inside Candle Formed

```
🔔 INSIDE CANDLE DETECTED

Symbol : BTCUSDT

Timeframe : 30 Min

IC High : 118420

IC Low : 117980

Waiting for breakout...
```

---

### Alert 2 – Buy Signal

```
🟢 BUY SIGNAL

BTCUSDT

Entry : 118435

Stop Loss : 117970

Target : 119132

Risk Reward : 1 : 1.50

Confirmation:
✅ Breakout
✅ Heikin Ashi
✅ Supertrend
```

---

### Alert 3 – Sell Signal

```
🔴 SELL SIGNAL

BTCUSDT

Entry : 117960

Stop Loss : 118430

Target : 117255

Risk Reward : 1 : 1.50

Confirmation:
✅ Breakdown
✅ Heikin Ashi
✅ Supertrend
```

---

### Alert 4 – Trade Cancelled

```
❌ TRADE CANCELLED

Reason

Heikin Ashi Confirmation Failed

or

Supertrend Reversed

Do Not Enter.
```

---

# Step 13 – Trade Management

Once the trade is active:

* If Stop Loss is hit, exit without re-entering immediately.
* When price reaches 1R (profit equal to your initial risk), consider moving the stop loss to breakeven.
* Exit fully at the predefined 1:1.5 target unless you have a tested trailing-stop strategy.

---

## Suggested Filters to Improve Win Rate

To reduce false signals in crypto, consider adding these filters:

1. **Trade only during high-liquidity sessions**, such as the London–New York overlap.
2. **Volume confirmation**: require the breakout candle's volume to be above the 20-period average.
3. **Trend filter**: on the 30-minute chart, only take longs when price is above the 200 EMA and shorts when below it.
4. **Minimum IC size**: ignore very small Inside Candles that often produce choppy breakouts.(candle with small body and big wick) 
5. **Avoid major news events** (e.g., U.S. CPI, FOMC, major crypto announcements), as they can invalidate technical setups.

## Overall Assessment

This is a disciplined **multi-timeframe breakout strategy** that combines:

* **30-minute market structure** (Inside Candle)
* **5-minute execution**
* **Heikin Ashi** for momentum confirmation
* **Supertrend** for trend confirmation
* **Fixed 1:1.5 risk-reward**

The approach is logically consistent and should reduce many false signals compared with trading an Inside Candle breakout alone. That said, no strategy is consistently profitable without testing. Before using real capital, backtest it on at least **200–300 historical trades** across BTC, ETH, SOL, and DOGE, and then forward-test it in a paper trading account. Record metrics such as win rate, average reward-to-risk, maximum drawdown, and performance by market condition (trending vs. ranging). This evidence will tell you whether the rules provide a genuine edge and whether any refinements are needed.

