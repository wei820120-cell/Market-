"""微台自動下單的「下單管理」與「假券商」（只有模擬，沒有任何真實下單、不連網、不需要金鑰）。

目的：先把自動下單最難的部分——停損永遠在、換停損不留空窗、斷線與部位不一致的處理、風控硬上限——用測試跑通，
之後換上真的券商介面（同一組 Broker 方法）時，管理邏輯不用重寫。

分工
- 訊號：trade/futures_day.py 的 step()（進場、加碼、出場、停損價）完全不動。
- OrderManager.sync(st, cfg, price, now, quote_ts)：每筆報價處理完 step() 之後呼叫一次，
  把「訊號想要的部位」變成「券商實際的部位」，並保證有部位就一定有停損單（觸價單，掛在券商端）。
- Broker：下單介面（市價單、觸價停損單、撤單、查部位）。PaperBroker 是假券商，可設定一般滑價與停損額外滑價。

安全規則（程式強制，不靠人）
1. 有部位一定有停損單；換停損「先掛新的、再撤舊的」；出場「先送出場單、再撤停損」。停損單都是 reduce_only（只能減倉，不會反向開倉）。
2. 口數硬上限 max_lots；訊號想加到更多也只做到上限。
3. 每日虧損達上限、報價停止更新、緊急全平檔案出現：全部平倉並停止新增部位（halted）。
4. 券商部位和管理員預期不一致：停止新增部位並警告，不自動修復（只允許減倉）。
5. 市價單前檢查：訊號價和最新報價差太大不送單。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import futures_day

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- 委託與券商介面

@dataclass
class Order:
    id: int
    kind: str                  # "market"｜"stop"
    side: int                  # +1 買、-1 賣
    qty: int
    trigger: float | None = None
    reduce_only: bool = False
    ref: str = ""
    status: str = "open"       # open｜filled｜cancelled｜rejected
    filled: int = 0
    fill_px: float | None = None


class Broker:
    """券商介面。真的券商（永豐 Shioaji 等）要實作同一組方法；管理邏輯只透過這組方法下單。"""

    def market(self, side: int, qty: int, ref: str = "", reduce_only: bool = False) -> Order: ...
    def stop(self, side: int, qty: int, trigger: float, ref: str = "") -> Order: ...      # 觸價單：碰到 trigger 就送市價單，永遠 reduce_only
    def cancel(self, order_id: int) -> bool: ...
    def position(self) -> tuple[int, float | None]: ...          # （帶正負號的口數，均價）
    def open_orders(self) -> list[Order]: ...


class PaperBroker(Broker):
    """假券商：報價一筆筆餵進 on_tick。市價單用「最新報價 ± 滑價（對自己不利）」成交；
    觸價單碰到觸發價的那一筆報價成交，價格是「該筆報價 ± 滑價 ± 停損額外滑價」。"""

    def __init__(self, slip_pts: float = 0.0, stop_slip_pts: float = 0.0, multiplier: float = 10.0,
                 fee_per_side: float = 20.0, tax_rate: float = 0.00002):
        self.slip, self.stop_slip, self.mult, self.fee, self.tax = slip_pts, stop_slip_pts, multiplier, fee_per_side, tax_rate
        self.last: float | None = None
        self.ts: datetime | None = None
        self.qty, self.avg = 0, None
        self.realized_pts = 0.0
        self.cost_twd = 0.0
        self.orders: dict[int, Order] = {}
        self.fills: list[dict] = []
        self._id = 0
        self.connected = True

    # ---- 報價
    def on_tick(self, ts: datetime, price: float) -> None:
        self.ts, self.last = ts, price
        for o in [o for o in self.orders.values() if o.status == "open" and o.kind == "stop"]:
            if (o.side < 0 and price <= o.trigger) or (o.side > 0 and price >= o.trigger):
                self._fill(o, price, self.stop_slip, "停損")

    # ---- 下單
    def _new(self, **kw) -> Order:
        self._id += 1
        o = Order(id=self._id, **kw)
        self.orders[o.id] = o
        return o

    def market(self, side, qty, ref="", reduce_only=False):
        o = self._new(kind="market", side=side, qty=qty, reduce_only=reduce_only, ref=ref)
        if not self.connected or self.last is None or qty <= 0:
            o.status = "rejected"
            return o
        self._fill(o, self.last, 0.0, "市價")
        return o

    def stop(self, side, qty, trigger, ref=""):
        o = self._new(kind="stop", side=side, qty=qty, trigger=trigger, reduce_only=True, ref=ref)
        if not self.connected or qty <= 0:
            o.status = "rejected"
        return o

    def cancel(self, order_id):
        o = self.orders.get(order_id)
        if self.connected and o and o.status == "open":
            o.status = "cancelled"
            return True
        return False

    def position(self):
        return self.qty, self.avg

    def open_orders(self):
        return [o for o in self.orders.values() if o.status == "open"]

    # ---- 成交與帳
    def _fill(self, o: Order, px: float, extra_slip: float, how: str) -> None:
        qty = o.qty
        if o.reduce_only:
            closable = abs(self.qty) if self.qty * o.side < 0 else 0
            qty = min(qty, closable)
        if qty <= 0:
            o.status = "cancelled" if o.reduce_only else "rejected"
            return
        px = px + o.side * (self.slip + extra_slip)            # 買貴、賣便宜
        prev = self.qty
        if prev == 0 or prev * o.side > 0:                     # 開倉或加碼
            self.avg = ((self.avg or 0) * abs(prev) + px * qty) / (abs(prev) + qty)
            self.qty = prev + o.side * qty
        else:                                                  # 減倉（含反向）
            closing = min(qty, abs(prev))
            self.realized_pts += (px - self.avg) * (1 if prev > 0 else -1) * closing
            self.qty = prev + o.side * qty
            if self.qty == 0:
                self.avg = None
            elif self.qty * prev < 0:
                self.avg = px
        self.cost_twd += qty * self.fee + px * self.mult * qty * self.tax                       # 這一邊的手續費＋期交稅
        o.filled, o.fill_px, o.status = qty, px, "filled"
        self.fills.append({"ts": self.ts.isoformat(timespec="seconds") if self.ts else None, "order": o.id, "how": how, "side": o.side,
                           "qty": qty, "px": px, "ref": o.ref})

    def unrealized_pts(self) -> float:
        return 0.0 if not self.qty or self.last is None else (self.last - self.avg) * (1 if self.qty > 0 else -1) * abs(self.qty)

    def net_twd(self) -> float:
        return (self.realized_pts + self.unrealized_pts()) * self.mult - self.cost_twd


# ---------------------------------------------------------------- 下單管理

@dataclass
class Limits:
    max_lots: int = 1                  # 口數硬上限（訊號想加更多也只做到這裡）
    daily_loss_twd: float = 5000.0     # 當日虧損（含浮動、含成本）達這個數字：全平、停止新增部位
    stale_sec: float = 30.0            # 有部位時，報價超過這麼多秒沒更新：全平、停止新增部位
    max_dev_pts: float = 100.0         # 市價單前：訊號價和最新報價差超過這麼多點就不送
    kill_file: str | None = None       # 這個檔案存在＝緊急全平（手動建立一個檔案即可）
    fill_timeout_sec: float = 20.0     # 市價單送出後這麼久還沒成交：撤單、停止新增部位


@dataclass
class OrderManager:
    broker: Broker
    limits: Limits = field(default_factory=Limits)
    halted: bool = False
    halt_reason: str = ""
    events: list[dict] = field(default_factory=list)
    stop_order: Order | None = None
    expected: int = 0                  # 管理員自己認為的部位（帶正負號口數）
    _pending: Order | None = None
    _pending_at: datetime | None = None

    # ---- 小工具
    def _log(self, now: datetime, level: str, text: str) -> None:
        self.events.append({"ts": now.isoformat(timespec="seconds"), "level": level, "text": text})
        log.log(logging.WARNING if level != "info" else logging.INFO, "下單管理：%s", text)

    def _halt(self, now: datetime, reason: str) -> None:
        if not self.halted:
            self.halted, self.halt_reason = True, reason
            self._log(now, "warn", f"停止新增部位：{reason}")

    def _cancel_all_stops(self) -> None:
        for o in self.broker.open_orders():
            if o.kind == "stop":
                self.broker.cancel(o.id)
        self.stop_order = None

    def flatten(self, now: datetime, why: str) -> None:
        """全平：先送出場單（reduce_only），確認後才撤停損單（不留空窗）。"""
        q, _ = self.broker.position()
        if q:
            o = self.broker.market(-1 if q > 0 else 1, abs(q), ref=f"flatten:{why}", reduce_only=True)
            self._log(now, "info" if why == "訊號出場" else "warn", f"全平 {abs(q)} 口（{why}）：{o.status}")
        if self.broker.position()[0] == 0:
            self._cancel_all_stops()
            self.expected = 0

    def _set_stop(self, now: datetime, trigger: float) -> None:
        """換停損單：先掛新的，成功後再撤舊的。口數＝目前券商實際部位。"""
        q, _ = self.broker.position()
        if not q:
            self._cancel_all_stops()
            return
        old = self.stop_order
        if old and old.status == "open" and old.qty == abs(q) and old.trigger is not None and abs(old.trigger - trigger) < 1e-6:
            return                                                                    # 已經是對的
        new = self.broker.stop(-1 if q > 0 else 1, abs(q), trigger, ref="stop")
        if new.status != "open":
            self._log(now, "error", "停損單掛不上：立刻全平，停止新增部位")
            self.flatten(now, "停損單失敗")
            self._halt(now, "停損單掛不上")
            return
        if old and old.status == "open":
            self.broker.cancel(old.id)
        self.stop_order = new

    # ---- 主流程：每筆報價處理完 step() 之後呼叫
    def sync(self, st: dict, cfg: dict, price: float, now: datetime, quote_ts: datetime | None = None, signal_price: float | None = None) -> None:
        lim = self.limits
        q, avg = self.broker.position()

        # 0. 待成交的市價單：成交了就放行；逾時就撤單、停手
        if self._pending is not None:
            if self._pending.status == "open":
                if self._pending_at and (now - self._pending_at).total_seconds() >= lim.fill_timeout_sec:
                    self.broker.cancel(self._pending.id)
                    self._log(now, "error", "市價單逾時未成交，已撤單")
                    self._halt(now, "市價單逾時")
                    self._pending = None
                else:
                    return
            else:
                self._pending = None
            q, avg = self.broker.position()

        # 1. 有停損單被觸發（券商端已出場）：部位和預期不同是正常的，更新預期
        if self.expected != 0 and q == 0:
            self._cancel_all_stops()
            self.expected = 0
            q, avg = self.broker.position()

        # 2. 部位核對：不一致就停止新增部位（不自動修復）
        if q != self.expected:
            self._halt(now, f"券商部位 {q:+d} 與預期 {self.expected:+d} 不一致")
            self.expected = q                    # 之後以券商實際為準，只允許減倉

        # 3. 風控硬規則
        if lim.kill_file and Path(lim.kill_file).exists():
            self._halt(now, "緊急全平檔案存在")
            self.flatten(now, "緊急全平")
            return
        if q and quote_ts is not None and (now - quote_ts).total_seconds() > lim.stale_sec:
            self._halt(now, f"報價超過 {lim.stale_sec:.0f} 秒沒更新")
            self.flatten(now, "報價中斷")
            return
        pnl = getattr(self.broker, "net_twd", lambda: 0.0)()
        if pnl <= -lim.daily_loss_twd:
            self._halt(now, f"當日虧損達 {lim.daily_loss_twd:,.0f} 元")
            self.flatten(now, "虧損上限")
            return

        # 4. 訊號想要的部位
        sign = 1 if st.get("dir") == "long" else -1
        want = sign * min(int(st.get("lots") or 0), lim.max_lots) if st.get("lots") else 0
        if self.halted and abs(want) > abs(q):
            want = q                                                                   # 停手後只許減倉
        if self.halted and want * q < 0:
            want = 0

        # 5. 把部位調成想要的
        if want == q:
            pass
        elif want == 0 or want * q < 0:                                                  # 出場（或反向：先全平）：先出場、再撤停損
            self.flatten(now, "訊號出場")
        elif q == 0 or want * q > 0 and abs(want) > abs(q):                              # 進場或加碼
            sp = signal_price if signal_price is not None else price
            last = getattr(self.broker, "last", None)
            if last is not None and abs(sp - last) > lim.max_dev_pts:
                self._log(now, "error", f"訊號價 {sp:,.0f} 和最新報價 {last:,.0f} 差太多，不送單")
                return
            side = 1 if want > 0 else -1
            o = self.broker.market(side, abs(want) - abs(q), ref=f"enter:{st.get('date')}:{st.get('entries')}:{abs(want)}")
            if o.status == "open":
                self._pending, self._pending_at = o, now
                return
            if o.status != "filled":
                self._log(now, "error", f"市價單被拒（{o.status}）")
                return
        else:                                                                            # 分批減倉：先減、再換停損
            o = self.broker.market(-1 if q > 0 else 1, abs(q) - abs(want), ref="reduce", reduce_only=True)
            if o.status == "open":
                self._pending, self._pending_at = o, now
                return

        # 6. 有部位就一定要有停損單（價格用訊號的停損價；口數被上限壓住時改用券商均價）
        q, avg = self.broker.position()
        self.expected = q
        if q:
            stop_px, _ = futures_day._stop_px(st, cfg) if st.get("lots") and st.get("lots") <= abs(q) else (None, False)
            if stop_px is None:
                dist = avg * cfg["stop_pct"] / 100
                stop_px = avg - (1 if q > 0 else -1) * dist
            self._set_stop(now, stop_px)
        else:
            self._cancel_all_stops()
