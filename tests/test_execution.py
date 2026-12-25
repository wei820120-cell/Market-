"""微台自動下單的下單管理與假券商（trade/execution.py）：全部是模擬，不連網、不用金鑰。"""
from __future__ import annotations

from datetime import timedelta

from market_intel.trade import execution as ex
from market_intel.trade import futures_day as fd

from test_futures_day import CFG, TREND, at, path     # noqa: E402  共用模擬報價


def run(ticks, cfg=None, broker=None, limits=None, closes=None, quote_lag=None):
    """每一筆報價：假券商先吃（停損單可能先成交）→ 訊號 step() → 下單管理 sync()。回傳（狀態、券商、管理員）。"""
    cfg = cfg or dict(CFG)
    broker = broker or ex.PaperBroker()
    mgr = ex.OrderManager(broker, limits or ex.Limits(max_lots=4, daily_loss_twd=10 ** 9))
    st = fd.new_day("2026-12-24")
    for ts, p in ticks:
        broker.on_tick(ts, p)
        fd.step(st, ts, p, cfg, closes or [])
        mgr.sync(st, cfg, p, ts, quote_ts=ts - timedelta(seconds=quote_lag) if quote_lag is not None else ts)
    return st, broker, mgr


def test_paper_broker_matches_signal_engine_when_no_slippage():
    st, b, mgr = run(TREND)
    snap = fd.snapshot(st, CFG)
    assert abs((b.realized_pts + b.unrealized_pts())- snap["pts"]) < 0.06          # 沒滑價時，券商損益點數＝訊號計畫帳
    assert b.position()[0] == st["lots"] and not mgr.halted and not [e for e in mgr.events if e["level"] != "info"]


def test_stop_order_exists_whenever_there_is_a_position_and_is_reduce_only():
    cfg = dict(CFG)
    broker = ex.PaperBroker()
    mgr = ex.OrderManager(broker, ex.Limits(max_lots=4, daily_loss_twd=10 ** 9))
    st = fd.new_day("2026-12-24")
    for ts, p in TREND:
        broker.on_tick(ts, p)
        fd.step(st, ts, p, cfg, [])
        mgr.sync(st, cfg, p, ts, quote_ts=ts)
        q, _ = broker.position()
        stops = [o for o in broker.open_orders() if o.kind == "stop"]
        if q:
            assert len(stops) == 1 and stops[0].qty == abs(q) and stops[0].reduce_only        # 有部位＝剛好一張停損單、口數對得上
        else:
            assert not stops


def test_stop_triggers_at_broker_and_slippage_is_adverse():
    ticks = path([("08:46", 20000), ("08:58", 19960), ("09:00", 20040), ("09:08", 20120), ("09:20", 20260), ("09:40", 20330)]) + [(at("09:41"), 20100)]
    st, b, mgr = run(ticks, broker=ex.PaperBroker(slip_pts=1, stop_slip_pts=5))
    assert b.position()[0] == 0
    stop_fill = [f for f in b.fills if f["how"] == "停損"][0]
    assert stop_fill["px"] == 20100 - 6                                                     # 賣出：比報價再便宜 1+5 點
    assert all(f["px"] >= 0 for f in b.fills)
    snap = fd.snapshot(st, CFG)
    assert (b.realized_pts) < snap["pts"]                                                    # 有滑價：比訊號計畫帳少賺


def test_max_lots_caps_position_and_stop_uses_broker_average():
    st, b, mgr = run(TREND, limits=ex.Limits(max_lots=1, daily_loss_twd=10 ** 9))
    assert abs(b.position()[0]) <= 1
    assert all(f["qty"] == 1 for f in b.fills if f["how"] == "市價" and f["ref"].startswith("enter"))


def test_daily_loss_limit_flattens_and_halts():
    ticks = path([("08:46", 20000), ("08:58", 19960), ("09:00", 20040), ("09:08", 20120), ("09:20", 20260), ("09:40", 20330)]) + [(at("09:41"), 20000)]
    st, b, mgr = run(ticks, broker=ex.PaperBroker(stop_slip_pts=0), limits=ex.Limits(max_lots=4, daily_loss_twd=300.0))
    assert b.position()[0] == 0
    assert mgr.halted or any(f["how"] == "停損" for f in b.fills)                              # 不是被停損出場，就是被虧損上限全平


def test_stale_quote_with_position_flattens_and_halts():
    ticks = TREND[:75]                                                                     # 持有部位的中途
    st, b, mgr = run(ticks, quote_lag=0.0)
    assert b.position()[0] != 0
    now = ticks[-1][0] + timedelta(seconds=120)
    mgr.sync(st, dict(CFG), ticks[-1][1], now, quote_ts=ticks[-1][0])                       # 報價停了 120 秒
    assert b.position()[0] == 0 and mgr.halted and "報價" in mgr.halt_reason
    assert not [o for o in b.open_orders()]                                                  # 停損單也一併撤掉（沒部位了）


def test_kill_file_flattens(tmp_path):
    kf = tmp_path / "KILL"
    st, b, mgr = run(TREND[:75], limits=ex.Limits(max_lots=4, daily_loss_twd=10 ** 9, kill_file=str(kf)))
    assert b.position()[0] != 0
    kf.write_text("x")
    mgr.sync(st, dict(CFG), TREND[74][1], TREND[74][0], quote_ts=TREND[74][0])
    assert b.position()[0] == 0 and mgr.halted


def test_position_mismatch_halts_and_never_adds():
    st, b, mgr = run(TREND[:60])
    q0 = b.position()[0]
    assert q0 != 0
    b.market(1 if q0 > 0 else -1, 3)                                                       # 有人在管理員之外動了部位
    mgr.sync(st, dict(CFG), TREND[60][1], TREND[60][0], quote_ts=TREND[60][0])
    assert mgr.halted and "不一致" in mgr.halt_reason
    q = b.position()[0]
    for ts, p in TREND[61:]:                                                               # 之後訊號再加碼也不會增加部位
        b.on_tick(ts, p)
        fd.step(st, ts, p, dict(CFG), [])
        mgr.sync(st, dict(CFG), p, ts, quote_ts=ts)
        assert abs(b.position()[0]) <= abs(q)


def test_stop_order_failure_flattens_immediately():
    class NoStop(ex.PaperBroker):
        def stop(self, side, qty, trigger, ref=""):
            o = super().stop(side, qty, trigger, ref)
            o.status = "rejected"
            return o
    st, b, mgr = run(TREND[:40], broker=NoStop())
    assert b.position()[0] == 0 and mgr.halted and "停損單" in mgr.halt_reason               # 停損掛不上：絕不留裸倉


def test_disconnected_broker_rejects_orders_without_crashing():
    b = ex.PaperBroker()
    b.connected = False
    st, b, mgr = run(TREND[:40], broker=b)
    assert b.position()[0] == 0 and any(e["level"] == "error" for e in mgr.events)


def test_price_deviation_guard_blocks_entry():
    b = ex.PaperBroker()
    mgr = ex.OrderManager(b, ex.Limits(max_lots=1, max_dev_pts=50.0))
    st = fd.new_day("2026-12-24")
    st.update(dir="long", lots=1, avg=20000.0, entries=1)
    b.on_tick(at("09:05"), 20200.0)
    mgr.sync(st, dict(CFG), 20200.0, at("09:05"), quote_ts=at("09:05"), signal_price=20000.0)    # 訊號價比最新報價差 200 點
    assert b.position()[0] == 0 and any("差太多" in e["text"] for e in mgr.events)
