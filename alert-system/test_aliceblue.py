"""Tests for the Alice Blue data client. Every broker call is faked.

Run from the repo root: `uv run pytest alert-system`
"""

import hashlib
import json
import time
from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest

import aliceblue as ab


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Point the client at a temp dir and start from a logged-out state."""
    for var in ("ALICE_USER_ID", "ALICE_APP_CODE", "ALICE_API_SECRET"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(ab, "HERE", tmp_path)
    monkeypatch.setattr(ab, "SESSION_FILE", tmp_path / "session.json")
    monkeypatch.setattr(ab, "MIN_INTERVAL", 0.0)
    monkeypatch.setitem(ab.SESSION, "token", None)
    monkeypatch.setattr(ab, "_universe_cache", {"day": None, "list": None})
    ab._have_session.clear()
    yield tmp_path
    ab._have_session.clear()


def write_config(tmp_path, **cfg):
    (tmp_path / "config.json").write_text(json.dumps(cfg))


def test_credentials_env_overrides_config(isolated, monkeypatch):
    write_config(isolated, user_id=111, app_code="CFGAPP", api_key="LEGACY")
    assert ab.load_credentials() == ("111", "CFGAPP", "LEGACY")  # api_key is a legacy alias
    monkeypatch.setenv("ALICE_APP_CODE", "ENVAPP")
    monkeypatch.setenv("ALICE_API_SECRET", "ENVSECRET")
    assert ab.load_credentials() == ("111", "ENVAPP", "ENVSECRET")


def test_credentials_missing_everywhere():
    assert ab.load_credentials() == (None, None, None)
    assert ab.login_url() == ""


def test_login_url_uses_app_code(isolated):
    write_config(isolated, app_code="APPX")
    assert ab.login_url() == ab.LOGIN_BASE + "APPX"


def test_session_cache_is_valid_for_today_only(isolated):
    ab.save_session("tok-1", "U1")
    assert ab._have_session.is_set() and ab.SESSION["token"] == "tok-1"

    ab._have_session.clear()
    assert ab.load_cached_session() is True
    assert ab.SESSION["user_id"] == "U1"

    stale = {"token": "old", "user_id": "U1", "day": "2000-01-01"}
    ab.SESSION_FILE.write_text(json.dumps(stale))
    ab._have_session.clear()
    assert ab.load_cached_session() is False and not ab._have_session.is_set()

    ab.SESSION_FILE.write_text("{not json")
    assert ab.load_cached_session() is False


def test_clear_session_forgets_token_and_file(isolated):
    ab.save_session("tok", "U1")
    ab.clear_session()
    assert ab.SESSION["token"] is None
    assert not ab._have_session.is_set()
    assert not ab.SESSION_FILE.exists()


def test_exchange_authcode_sends_sha256_checksum(isolated, monkeypatch):
    write_config(isolated, api_secret="S3CRET")
    sent = {}

    def fake_post(url, json, timeout):
        sent.update(url=url, body=json)
        return SimpleNamespace(json=lambda: {"stat": "Ok", "userSession": "SESSION-TOKEN"})

    monkeypatch.setattr(ab.requests, "post", fake_post)
    assert ab.exchange_authcode("U1", "CODE") == "SESSION-TOKEN"
    assert sent["url"] == ab.BASE + ab.SESSION_EP
    assert sent["body"] == {"checkSum": hashlib.sha256(b"U1CODES3CRET").hexdigest()}


def test_exchange_authcode_surfaces_broker_error(isolated, monkeypatch):
    write_config(isolated, api_secret="S3CRET")
    monkeypatch.setattr(
        ab.requests,
        "post",
        lambda url, json, timeout: SimpleNamespace(json=lambda: {"stat": "Not_Ok", "emsg": "bad"}),
    )
    with pytest.raises(RuntimeError, match="bad"):
        ab.exchange_authcode("U1", "CODE")


def test_exchange_authcode_requires_secret():
    with pytest.raises(RuntimeError, match="api_secret"):
        ab.exchange_authcode("U1", "CODE")


def _post_returning(status, payload, sent):
    def fake_post(url, json, headers, timeout):
        sent.update(url=url, body=json, headers=headers)
        return SimpleNamespace(status_code=status, json=lambda: payload)

    return fake_post


def test_history_sends_bearer_and_millisecond_window(monkeypatch):
    sent = {}
    monkeypatch.setitem(ab.SESSION, "token", "TOK")
    monkeypatch.setattr(
        ab.requests, "post", _post_returning(200, {"stat": "Ok", "result": [1]}, sent)
    )
    t0, t1 = datetime(2026, 7, 3, 9, 15), datetime(2026, 7, 3, 15, 30)
    assert ab._history(2885, "NSE", "1", t0, t1) == [1]
    assert sent["headers"] == {"Authorization": "Bearer TOK"}
    assert sent["body"]["from"] == f"{int(t0.timestamp())}000"
    assert sent["body"]["token"] == "2885" and sent["body"]["resolution"] == "1"


def test_history_raises_auth_error_on_401(monkeypatch):
    monkeypatch.setattr(ab.requests, "post", _post_returning(401, {}, {}))
    with pytest.raises(ab.AuthError):
        ab._history(1, "NSE", "1", datetime.now(), datetime.now())


def test_history_treats_non_ok_as_no_data(monkeypatch):
    monkeypatch.setattr(ab.requests, "post", _post_returning(200, {"stat": "Not_Ok"}, {}))
    assert ab._history(1, "NSE", "1", datetime.now(), datetime.now()) == []


def test_to_df_parses_naive_ist_strings():
    rows = [
        {
            "time": "2026-07-03 09:16:00",
            "open": "10",
            "high": 11,
            "low": 9,
            "close": 10.5,
            "volume": 5,
        },
        {"time": "2026-07-03 09:15:00", "open": 9, "high": 10, "low": 8, "close": 9.5, "volume": 7},
    ]
    df = ab._to_df(rows)
    assert str(df["datetime"].dt.tz) == ab.IST
    assert df["datetime"].iloc[0] == pd.Timestamp("2026-07-03 09:15", tz=ab.IST)
    assert df["open"].iloc[1] == 10.0  # numeric strings are coerced


@pytest.mark.parametrize("scale", [1, 1000])
def test_to_df_parses_epoch_seconds_and_millis(scale):
    """Epoch candles must land on the right IST minute, not in January 1970."""
    epoch = int(pd.Timestamp("2026-07-03 03:45", tz="UTC").timestamp()) * scale
    df = ab._to_df([{"time": epoch, "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}])
    assert df["datetime"].iloc[0] == pd.Timestamp("2026-07-03 09:15", tz=ab.IST)


def test_to_df_parses_epoch_strings():
    epoch_ms = str(int(pd.Timestamp("2026-07-03 03:45", tz="UTC").timestamp()) * 1000)
    df = ab._to_df([{"time": epoch_ms, "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}])
    assert df["datetime"].iloc[0] == pd.Timestamp("2026-07-03 09:15", tz=ab.IST)


def test_to_df_and_resample_handle_empty_input():
    assert ab._to_df([]) is None
    assert ab._resample(None, 15) is None


def test_resample_builds_left_labelled_bars():
    idx = pd.date_range("2026-07-03 09:15", periods=30, freq="1min", tz=ab.IST)
    df = pd.DataFrame(
        {
            "datetime": idx,
            "open": range(30),
            "high": range(1, 31),
            "low": range(30),
            "close": range(30),
            "volume": [1] * 30,
        }
    )
    out = ab._resample(df, 15)
    assert list(out["datetime"].dt.strftime("%H:%M")) == ["09:15", "09:30"]
    assert out["open"].tolist() == [0, 15] and out["close"].tolist() == [14, 29]
    assert out["high"].tolist() == [15, 30] and out["volume"].tolist() == [15, 15]


def test_build_universe_joins_futures_with_cash_tokens(isolated, monkeypatch):
    (isolated / "NFO.csv").write_text(
        "Instrument Type,Symbol\nFUTSTK,TCS\nFUTSTK,TCS\nFUTSTK,NOCASH\nFUTIDX,NIFTY\nFUTSTK,NSETEST1\n"
    )
    (isolated / "NSE.csv").write_text("Group Name,Symbol,Token\nEQ,TCS,11536\nBE,NOCASH,1\n")

    def no_download(url, timeout):
        raise AssertionError("fresh contract masters must not be re-downloaded")

    monkeypatch.setattr(ab.requests, "get", no_download)
    assert ab.build_universe() == [("TCS", 11536, "NSE")]
    assert ab._universe_cache["day"] == ab.today()


def test_fresh_csv_downloads_when_missing(isolated, monkeypatch):
    calls = []

    def fake_get(url, timeout):
        calls.append(url)
        return SimpleNamespace(text="a,b\n1,2\n", raise_for_status=lambda: None)

    monkeypatch.setattr(ab.requests, "get", fake_get)
    path = ab._fresh_csv("NFO")
    assert calls == [ab.CM_URL % "NFO"] and path.read_text() == "a,b\n1,2\n"
    ab._fresh_csv("NFO")
    assert len(calls) == 1  # same-day file is reused


def test_throttle_spaces_out_calls(monkeypatch):
    monkeypatch.setattr(ab, "MIN_INTERVAL", 0.05)
    monkeypatch.setattr(ab, "_last_hit", time.time())
    t = time.time()
    ab._throttle()
    assert time.time() - t >= 0.04


def test_unreadable_session_cache_is_ignored_with_a_warning(isolated, caplog):
    ab.SESSION_FILE.write_text("{torn")
    assert ab.load_cached_session() is False
    assert "ignoring unreadable session.json" in caplog.text
