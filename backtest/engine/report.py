"""Self-contained HTML report card. No external deps — inline CSS/SVG/JS.

House requirements: per-year table is the primary view; IS vs OOS side by side
with OOS always in a distinct color; net-of-costs numbers only; VALIDATED stamp
only for liquid50 + >=3bp runs; config hash + data stamp in the footer.
"""
import html
import json


def _fmt(v):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:,.2f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


HEAD_FIELDS = [("trades", "trades"), ("avg_net_bps", "net bps/trade"),
               ("profit_factor", "PF"), ("pf_ci95", "PF 95% CI"),
               ("tstat", "t-stat"), ("win_rate_pct", "win %"),
               ("total_net", "total net ₹"), ("total_costs", "costs ₹"),
               ("max_drawdown", "max DD ₹"), ("turnover", "turnover ₹"),
               ("long_trades", "longs"), ("short_trades", "shorts")]

YEAR_FIELDS = ["trades", "avg_net_bps", "profit_factor", "win_rate_pct",
               "total_net", "tstat"]


def _table(rows, header):
    h = "".join(f"<th>{html.escape(str(c))}</th>" for c in header)
    body = "".join("<tr>" + "".join(f"<td>{_fmt(c)}</td>" for c in r) + "</tr>"
                   for r in rows)
    return f"<div class='tw'><table><thead><tr>{h}</tr></thead><tbody>{body}</tbody></table></div>"


def _equity_svg(eq):
    """Single-series equity line, inline SVG with crosshair tooltip."""
    dates, vals = eq["dates"], eq["cum_net"]
    if len(vals) < 2:
        return "<p class='muted'>not enough daily points for an equity curve</p>"
    W, H, PL, PB, PT = 860, 260, 64, 24, 12
    lo, hi = min(min(vals), 0), max(max(vals), 0)
    span = (hi - lo) or 1
    n = len(vals)

    def x(i):
        return PL + i * (W - PL - 8) / (n - 1)

    def y(v):
        return PT + (hi - v) * (H - PT - PB) / span

    pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(vals))
    zero_y = y(0)
    # 4 recessive horizontal gridlines + y labels
    grid, ylab = [], []
    for k in range(5):
        v = lo + span * k / 4
        gy = y(v)
        grid.append(f"<line x1='{PL}' y1='{gy:.1f}' x2='{W-8}' y2='{gy:.1f}' class='grid'/>")
        ylab.append(f"<text x='{PL-6}' y='{gy+4:.1f}' class='axlab' text-anchor='end'>"
                    f"{v/1e5:,.1f}L</text>")
    # sparse x labels (~6)
    xlab = []
    for i in range(0, n, max(1, n // 6)):
        xlab.append(f"<text x='{x(i):.1f}' y='{H-6}' class='axlab' text-anchor='middle'>"
                    f"{dates[i]}</text>")
    return f"""
<div class="chart" data-dates='{json.dumps(dates)}' data-vals='{json.dumps(vals)}'
     data-pl="{PL}" data-w="{W}" data-h="{H}" data-pb="{PB}" data-pt="{PT}"
     data-lo="{lo}" data-hi="{hi}">
<svg viewBox="0 0 {W} {H}" role="img" aria-label="cumulative net equity curve">
  {''.join(grid)}
  <line x1="{PL}" y1="{zero_y:.1f}" x2="{W-8}" y2="{zero_y:.1f}" class="zero"/>
  <polyline points="{pts}" class="eqline"/>
  {''.join(ylab)}{''.join(xlab)}
  <line class="xhair" x1="0" y1="{PT}" x2="0" y2="{H-PB}" style="display:none"/>
  <circle class="dot" r="4" style="display:none"/>
</svg>
<div class="tip" style="display:none"></div>
</div>"""


def render_html(report):
    s = report["summary"]
    head = s.get("headline", {})
    cfg = report["config"]
    name = html.escape(report["name"])
    badge = ("<span class='badge ok'>VALIDATED (liquid-50, ≥3bp)</span>"
             if report["validated"] else
             "<span class='badge no'>NOT VALIDATED — full-210 results inflate edges</span>")

    hrows = [[label, _fmt(head.get(k))] for k, label in HEAD_FIELDS]
    headline_tbl = _table(hrows, ["metric", "net of costs"])

    per_year = s.get("per_year", {})
    yrows = [[y] + [per_year[y].get(f) for f in YEAR_FIELDS] for y in sorted(per_year)]
    year_tbl = _table(yrows, ["year"] + YEAR_FIELDS) if yrows else "<p class='muted'>no trades</p>"

    isb, oob = s.get("is", {}), s.get("oos", {})
    io_rows = [[f, _fmt(isb.get(f)), f"<span class='oos'>{_fmt(oob.get(f))}</span>"]
               for f in ["trades", "avg_net_bps", "profit_factor", "win_rate_pct",
                         "total_net", "tstat"]]
    io_tbl = _table(io_rows, ["metric", f"IS {cfg['window']['is'][0]}→{cfg['window']['is'][1]}",
                              f"OOS {cfg['window']['oos'][0]}→"])
    io_tbl = io_tbl.replace("&lt;span class='oos'&gt;", "<span class='oos'>") \
                   .replace("&lt;/span&gt;", "</span>")

    top = s.get("symbols_top10", {})
    bot = s.get("symbols_bottom10", {})
    sym_tbl = _table([[k, _fmt(v)] for k, v in list(top.items())[::-1]] +
                     [[k, f"<span class='neg'>{_fmt(v)}</span>"] for k, v in bot.items()],
                     ["symbol", "net ₹"]).replace("&lt;span class='neg'&gt;", "<span class='neg'>") \
                                         .replace("&lt;/span&gt;", "</span>") \
        if top or bot else ""

    eq_svg = _equity_svg(s["equity"]) if "equity" in s else "<p class='muted'>no equity data</p>"

    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>{name} — backtest report</title>
<style>
:root {{
  --surface:#fcfcfb; --ink:#0b0b0b; --ink2:#52514e; --ink3:#8a887f;
  --line:#2a78d6; --oos:#eb6834; --neg:#e34948; --grid:#e7e6e1; --card:#ffffff;
}}
@media (prefers-color-scheme: dark) {{ :root {{
  --surface:#1a1a19; --ink:#ffffff; --ink2:#c3c2b7; --ink3:#8a887f;
  --line:#3987e5; --oos:#d95926; --neg:#e66767; --grid:#33322f; --card:#222220;
}} }}
body {{ margin:0; padding:24px; background:var(--surface); color:var(--ink);
  font:14px/1.45 -apple-system, "Segoe UI", sans-serif; }}
h1 {{ font-size:20px; margin:0 0 2px; }} h2 {{ font-size:15px; margin:24px 0 8px; color:var(--ink2); }}
.sub {{ color:var(--ink2); margin-bottom:16px; }}
.badge {{ font-size:12px; padding:2px 8px; border-radius:10px; margin-left:8px; }}
.badge.ok {{ background:#00830022; color:#008300; border:1px solid #00830066; }}
.badge.no {{ background:#eda10022; color:#a67102; border:1px solid #eda10066; }}
.grid2 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:20px; }}
.tw {{ overflow-x:auto; }}
table {{ border-collapse:collapse; width:100%; background:var(--card); }}
th,td {{ text-align:right; padding:5px 10px; border-bottom:1px solid var(--grid); white-space:nowrap; }}
th:first-child, td:first-child {{ text-align:left; }}
th {{ color:var(--ink2); font-weight:600; }}
.oos {{ color:var(--oos); font-weight:600; }} .neg {{ color:var(--neg); }}
.muted {{ color:var(--ink3); }}
.chart {{ position:relative; max-width:900px; }}
svg {{ width:100%; height:auto; display:block; }}
.grid {{ stroke:var(--grid); stroke-width:1; }}
.zero {{ stroke:var(--ink3); stroke-width:1; stroke-dasharray:4 4; }}
.eqline {{ fill:none; stroke:var(--line); stroke-width:2; }}
.axlab {{ font-size:11px; fill:var(--ink2); }}
.xhair {{ stroke:var(--ink3); stroke-width:1; }}
.dot {{ fill:var(--line); stroke:var(--surface); stroke-width:2; }}
.tip {{ position:absolute; pointer-events:none; background:var(--card); color:var(--ink);
  border:1px solid var(--grid); border-radius:4px; padding:4px 8px; font-size:12px; }}
footer {{ margin-top:28px; color:var(--ink3); font-size:12px; }}
code {{ color:var(--ink2); }}
</style></head><body>
<h1>{name} {badge}</h1>
<div class="sub">{html.escape(cfg.get('notes', ''))} exit=<code>{cfg['exit']['type']}</code>
 costs=<code>{cfg['costs']['route']}</code> slip=<code>{cfg['slippage_bp']}bp</code>
 universe=<code>{html.escape(str(cfg['universe']))}</code> tf=<code>{cfg['timeframe']}m</code>
 · run {report['ts']} in {report.get('runtime_s')}s</div>

<h2>Equity curve (cumulative net ₹, daily)</h2>
{eq_svg}

<div class="grid2">
<div><h2>Headline (net of costs — no gross mode exists)</h2>{headline_tbl}</div>
<div><h2>IS vs OOS <span class="oos">(OOS always in this color)</span></h2>{io_tbl}
<h2>Per-year — the regime-robustness view</h2>{year_tbl}</div>
</div>

<h2>Symbol contribution (top / bottom 10)</h2>
<div style="max-width:420px">{sym_tbl}</div>

<footer>config <code>{report['config_hash']}</code> · data {html.escape(json.dumps(report['data_stamp']))}
<br>full config in <code>report.json</code>; trades in <code>trades.csv.gz</code></footer>
<script>
(function() {{
  const c = document.querySelector('.chart'); if (!c) return;
  const svg = c.querySelector('svg'), tip = c.querySelector('.tip');
  const xh = c.querySelector('.xhair'), dot = c.querySelector('.dot');
  const dates = JSON.parse(c.dataset.dates), vals = JSON.parse(c.dataset.vals);
  const W = +c.dataset.w, H = +c.dataset.h, PL = +c.dataset.pl,
        PB = +c.dataset.pb, PT = +c.dataset.pt, lo = +c.dataset.lo, hi = +c.dataset.hi;
  const n = vals.length, span = (hi - lo) || 1;
  const X = i => PL + i * (W - PL - 8) / (n - 1);
  const Y = v => PT + (hi - v) * (H - PT - PB) / span;
  svg.addEventListener('mousemove', e => {{
    const r = svg.getBoundingClientRect();
    const mx = (e.clientX - r.left) * W / r.width;
    let i = Math.round((mx - PL) * (n - 1) / (W - PL - 8));
    i = Math.max(0, Math.min(n - 1, i));
    xh.setAttribute('x1', X(i)); xh.setAttribute('x2', X(i)); xh.style.display = '';
    dot.setAttribute('cx', X(i)); dot.setAttribute('cy', Y(vals[i])); dot.style.display = '';
    tip.style.display = '';
    tip.innerHTML = dates[i] + '<br><b>' + vals[i].toLocaleString() + '</b>';
    const px = X(i) * r.width / W;
    tip.style.left = Math.min(px + 12, r.width - 130) + 'px';
    tip.style.top = (Y(vals[i]) * r.height / H - 40) + 'px';
  }});
  svg.addEventListener('mouseleave', () => {{
    tip.style.display = 'none'; xh.style.display = 'none'; dot.style.display = 'none';
  }});
}})();
</script>
</body></html>"""
