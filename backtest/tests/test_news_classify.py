"""NSE filing classifier (news_classify.py): the pre-filter, the rules fallback
and the Gemini call path with the HTTP layer mocked.

news_drift_bt.py reads the rules output by default, so a wrong rule moves the
drift study's event classes.

Run from the repo root: `uv run pytest backtest/tests/test_news_classify.py`
"""

import json

import news_classify as nc
import pytest


def row(desc, text="", symbol="TCS"):
    return {"symbol": symbol, "desc": desc, "attchmntText": text}


def test_keep_drops_other_symbols_boilerplate_and_reactive_filings():
    u = {"TCS"}
    assert nc.keep(row("Acquisition"), u)
    assert not nc.keep(row("Acquisition", symbol="INFY"), u)
    assert not nc.keep(row("Trading Window"), u)
    assert not nc.keep(row("Spurt in Volume"), u)  # reacts to a move already underway
    assert not nc.keep(row("Shareholding Pattern-XBRL"), u)
    assert nc.keep({"symbol": "TCS"}, u)  # a filing with no category is kept


@pytest.mark.parametrize(
    ("desc", "text", "want"),
    [
        ("Credit Rating", "CRISIL upgraded the long term rating", ("rating_action", "up", "high")),
        ("Credit Rating", "outlook revised to negative", ("rating_action", "down", "high")),
        ("Credit Rating", "rating reaffirmed", ("rating_action", "unclear", "medium")),
        ("Press Release", "The company bags order worth Rs 500 crore", ("order_win", "up", "high")),
        ("Updates", "NCLT admission of CIRP petition", ("default_distress", "down", "high")),
        ("Updates", "Show cause notice received", ("regulatory_action", "down", "medium")),
        ("Updates", "Receipt of USFDA final approval", ("regulatory_approval", "up", "medium")),
        ("Updates", "EIR issued for the Pune site", ("regulatory_approval", "up", "medium")),
        ("Acquisition", "", ("ma_stake_jv", "unclear", "medium")),
        ("Dividend", "", ("dividend_buyback", "up", "low")),
        ("Outcome of Board Meeting", "", ("earnings", "unclear", "high")),
        (
            "Resignation",
            "resignation of the Chief Financial Officer",
            ("mgmt_change", "down", "high"),
        ),
        (
            "Resignation",
            "resignation of an independent director",
            ("mgmt_change", "neutral", "low"),
        ),
        ("Appointment", "", ("mgmt_change", "neutral", "low")),
        ("Updates", "Board approved a QIP", ("fundraise_dilution", "unclear", "medium")),
        ("Updates", "creation of pledge by promoter", ("pledge_encumbrance", "down", "medium")),
        ("Updates", "commissioning of the new plant", ("capex_expansion", "up", "medium")),
        (
            "Updates",
            "Monthly business update for June",
            ("operational_update", "unclear", "medium"),
        ),
        ("Press Release", "", ("other", "unclear", "low")),
        ("Something odd", "", ("boilerplate", "neutral", "low")),
    ],
)
def test_rules_classify(desc, text, want):
    assert nc.rules_classify(row(desc, text)) == want


@pytest.mark.parametrize(
    "text",
    [
        "The directors and their relatives hold no stake",
        "Shareholders may cast their votes electronically",
        "Weir Minerals signed a distribution agreement",
    ],
)
def test_eir_only_matches_as_a_word(text):
    """'eir ' as a substring matched 'their ' and 'Weir ', which made ordinary
    filings look like US FDA establishment-inspection approvals."""
    assert nc.rules_classify(row("Updates", text))[0] != "regulatory_approval"


class Resp:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


def ok(items):
    body = {"candidates": [{"content": {"parts": [{"text": json.dumps({"items": items})}]}}]}
    return Resp(200, body)


def test_gemini_call_sends_capped_text_and_maps_items_by_id(monkeypatch):
    sent = {}

    def post(url, **kw):
        sent.update(kw)
        return ok([{"id": 0, "event_class": "order_win", "direction": "up", "materiality": "high"}])

    monkeypatch.setattr(nc, "VERTEX_PROJECT", None)
    monkeypatch.setattr(nc.requests, "post", post)
    out = nc.gemini_classify("k", [(row("Updates", "x" * 1000), 0)])
    assert out[0]["event_class"] == "order_win"
    items = json.loads(sent["json"]["contents"][0]["parts"][0]["text"])
    assert len(items[0]["text"]) == nc.TEXT_CAP
    assert sent["params"] == {"key": "k"}


def test_gemini_retries_rate_limits_then_fails_on_other_errors(monkeypatch):
    calls = iter([Resp(429), Resp(503), ok([])])
    monkeypatch.setattr(nc, "VERTEX_PROJECT", None)
    monkeypatch.setattr(nc.requests, "post", lambda *a, **k: next(calls))
    monkeypatch.setattr(nc.time, "sleep", lambda s: None)
    assert nc.gemini_classify("k", []) == {}
    monkeypatch.setattr(nc.requests, "post", lambda *a, **k: Resp(400, text="bad request"))
    with pytest.raises(RuntimeError, match="gemini 400"):
        nc.gemini_classify("k", [])
    monkeypatch.setattr(nc.requests, "post", lambda *a, **k: Resp(500))
    with pytest.raises(RuntimeError, match="retries exhausted"):
        nc.gemini_classify("k", [])
