#!/usr/bin/env python3
"""Self-check for news_alert.py — run: python3.11 test_news_alert.py (no network, no API key)."""

import json
from datetime import datetime, timedelta, timezone

import news_alert as na

# --- feed entry extraction (feedparser on a fixture, no network) -------------
RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>RBI hikes repo rate by 50bps</title>
<link>http://x/1</link><guid>g1</guid>
<pubDate>Thu, 09 Jul 2026 10:00:00 +0530</pubDate></item>
<item><title></title><link>http://x/empty</link></item>
</channel></rss>"""

import feedparser
parsed = feedparser.parse(RSS)
entries = []
for e in parsed.entries:
    title = (e.get("title") or "").strip()
    if not title:
        continue
    t = e.get("published_parsed")
    pub = datetime(*t[:6], tzinfo=timezone.utc) if t else None
    entries.append({"guid": e.get("id") or e.get("link"), "title": title,
                    "link": e.get("link", ""), "published": pub, "source": "test"})
assert len(entries) == 1, "empty-title item must be dropped"
assert entries[0]["guid"] == "g1"
assert entries[0]["published"] is not None

# --- classify() batching + id mapping with a fake client ---------------------
class FakeBlock:
    type = "text"
    def __init__(self, text): self.text = text

class FakeResp:
    stop_reason = "end_turn"
    def __init__(self, items): self.content = [FakeBlock(json.dumps({"items": items}))]

class FakeMessages:
    def __init__(self): self.calls = []
    def create(self, **kw):
        self.calls.append(kw)
        ids = [x["id"] for x in json.loads(kw["messages"][0]["content"])]
        return FakeResp([{"id": i, "relevant": i % 2 == 0, "symbols": ["RELIANCE"],
                          "direction": "up", "confidence": "high", "reason": "r"} for i in ids])

class FakeClient:
    def __init__(self): self.messages = FakeMessages()

fake = FakeClient()
many = [{"title": f"h{i}", "source": "s"} for i in range(na.BATCH_SIZE + 5)]
res = na.classify(fake, "sys", many)
assert len(fake.messages.calls) == 2, "must chunk into 2 batches"
assert len(res) == len(many), "every headline must get a result"
assert res[na.BATCH_SIZE + 1]["id"] == na.BATCH_SIZE + 1, "ids must be global, not per-batch"

# --- alert filter -------------------------------------------------------------
ok = {"relevant": True, "confidence": "high", "direction": "down", "symbols": ["GOLD"],
      "reason": "hawkish Fed pressures non-yielding assets"}
assert na.is_alertable(ok)
assert not na.is_alertable({**ok, "confidence": "medium"})
assert not na.is_alertable({**ok, "direction": "unclear"})
assert not na.is_alertable({**ok, "symbols": []})
assert not na.is_alertable({**ok, "relevant": False})
assert not na.is_alertable(None)

# --- alert formatting matches the agreed shape --------------------------------
entry = {"title": "Fed hawkish, dollar up", "link": "http://x", "source": "MC-economy",
         "published": datetime(2026, 7, 9, 4, 30, tzinfo=timezone.utc)}
msg = na.format_alert(entry, ok)
assert msg.startswith("📰 News — Fed hawkish")
assert "Alert — Sell GOLD" in msg
assert "10:00 IST" in msg  # 04:30 UTC -> 10:00 IST

print("all checks pass")
