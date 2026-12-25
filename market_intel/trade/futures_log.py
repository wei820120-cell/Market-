"""微台計畫帳的「觸發紀錄」：日盤＋夜盤每一次觸發（進場／加碼／出場／停損…）和每一場的損益，累積存一份，跟著 state/ 一起 commit。

- state/futures_log.json：原始紀錄（機器讀）。每一場一筆：events＝這場所有觸發（時間、價格、訊號全文）、summary＝這場目前的點數與元。
- state/futures_log.md：同一份資料排成人看的表（總表＋逐日明細），每次有新觸發就重寫。
- 即時記錄：cli 的日盤、夜盤每次 step 有觸發就 record()，收盤再 refresh() 一次（把最後的損益寫進去）。
- 歷史補錄：日盤上線（2026-11-04）到夜盤加入之間，當天沒把訊號全文存下來，只剩當天存檔裡的觸發代號與損益，
  所以補錄的事件只有「順序＋能從代號推回的時間」，標 source=補錄；損益是當時存檔的數字（準）。

交易成本：手續費＝每口、單邊 fee_per_side 元，期交稅＝契約價值 × tax_rate，開倉、平倉各收一次（設定在 settings.yaml 的 futures_day）。
summary 的 twd 是扣完手續費與期交稅的淨損益，gross_twd＝點數 × 每點元數（未扣）、fee＝手續費、tax＝期交稅；pts 仍是價差點數。
這些欄位上線前存的場次沒有 fee／tax，讀檔時（load）依事件數出開倉口數補算，下一次寫檔就一併存下來（補算只用事件，所以不需要動 state/ 的舊紀錄）。

只是模擬計畫帳的紀錄，不是真實成交，也不是投資建議。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import futures_day

log = logging.getLogger(__name__)

LOG_PATH = futures_day.STATE_PATH.parent / "futures_log.json"
MD_PATH = futures_day.STATE_PATH.parent / "futures_log.md"
YEARLY_PATH = futures_day.STATE_PATH.parent / "futures_yearly.md"
FIRST_SETTLE_MONTH = "2026-11"      # 日盤 11/4 上線；更早只有一筆 10/30 的測試紀錄（0 點），不做月結算
TZ = ZoneInfo("Asia/Taipei")


# ---------------------------------------------------------------- 讀寫

def _paths(path: Path | None) -> tuple[Path, Path, Path]:
    """測試時給別的 state 檔路徑，紀錄就跟著放在同一個資料夾，不會寫到真的 state/。"""
    if path is None:
        return LOG_PATH, MD_PATH, YEARLY_PATH
    return path.parent / "futures_log.json", path.parent / "futures_log.md", path.parent / "futures_yearly.md"


def _cost_cfg() -> dict:
    """手續費、期交稅的設定（fee_per_side、tax_rate、每點元數）；設定讀不到就用預設，不能讓讀紀錄失敗。"""
    keys = ("fee_per_side", "tax_rate", "contract_multiplier")
    try:
        c = futures_day.settings()
    except Exception:  # noqa: BLE001
        c = futures_day.DEFAULTS
    return {k: c.get(k, futures_day.DEFAULTS[k]) for k in keys}


def _fee_rate() -> float:
    return float(_cost_cfg().get("fee_per_side") or 0)


def _legacy_fee_lots(s: dict) -> int:
    """手續費上線前存的場次：開倉口數＝事件裡的進場＋加碼（每筆 1 口）。補錄場次沒有任何事件時（11/16 只剩收盤彙總），用彙總的進場＋加碼次數估。"""
    n = sum(1 for e in s.get("events", []) if e.get("kind") in ("進場", "加碼"))
    if n:
        return n
    m = s.get("summary") or {}
    return int(m.get("entries", 0)) + int(m.get("adds", 0)) if s.get("source") == "補錄" else 0


def _apply_legacy_fees(d: dict) -> dict:
    """沒有 fee 欄位的舊場次補上手續費與期交稅：gross_twd＝原本的 twd、twd 改成扣完交易成本的淨額。已經有 fee 的不動（重複讀不會重複扣）。
    期交稅用該場開盤價估（開盤價沒留存的場次，例如只剩彙總的 11/16 補錄，借用前一場的開盤價）。"""
    cfg = {"contract_multiplier": 10, "unit_lots": 1, **{k: v for k, v in _cost_cfg().items()}}
    ref = 0.0
    for s in sorted(d["sessions"], key=_sort_key):
        m = s.get("summary")
        if not isinstance(m, dict):
            continue
        ref = m.get("open") or ref
        if not m.get("entries") or "fee" in m:
            continue
        # 日盤上線（FIRST_SETTLE_MONTH）以前只有一筆 10/30 的測試紀錄、不是真的在做單，不收交易成本
        lots = _legacy_fee_lots(s) if _month(s) >= FIRST_SETTLE_MONTH else 0
        fee = round(lots * 2 * float(cfg.get("fee_per_side") or 0))
        tax = lots * 2 * futures_day.tax_side(m.get("open") or ref, cfg, 1)
        m["gross_twd"] = m.get("twd", 0)
        m["fee"], m["tax"] = fee, tax
        m["twd"] = m["gross_twd"] - fee - tax
    return d


def load(path: Path | None = None) -> dict:
    jp = _paths(path)[0]
    try:
        d = json.loads(jp.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("sessions"), list):
            return _apply_legacy_fees(d)
    except (OSError, ValueError):
        pass
    return {"sessions": []}


def _sort_key(s: dict) -> tuple:
    return (s["date"].rstrip("N"), 1 if s["session"] == "night" else 0)


def save(data: dict, path: Path | None = None) -> None:
    jp, mp, yp = _paths(path)
    data["sessions"].sort(key=_sort_key)
    jp.parent.mkdir(parents=True, exist_ok=True)
    jp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    mp.write_text(render_md(data), encoding="utf-8")
    yp.write_text(render_yearly_md(data, datetime.now(TZ)), encoding="utf-8")


def _session(data: dict, st: dict, session: str) -> dict:
    for s in data["sessions"]:
        if s["date"] == st["date"] and s["session"] == session:
            return s
    s = {"date": st["date"], "session": session, "source": "即時", "events": [], "summary": {}}
    data["sessions"].append(s)
    return s


# ---------------------------------------------------------------- 逐筆交易明細（最大浮盈／浮虧、持有時間）

def trade_details(st: dict, events: list[dict], direction: str | None) -> list[dict]:
    """把一場的事件切成「進場 → 全數出場」的逐筆交易，並用這一場存的報價算每筆的最大浮盈（MFE）、最大浮虧（MAE）、持有分鐘。
    點數都是「每口、相對第一次進場價」；pts 是這一筆實際賺賠（所有口數合計，不含成本）。拿來檢討：賠單是不是曾經賺過、停損是不是太近。"""
    sign = {"long": 1, "short": -1}.get(direction or "")
    if not sign:
        return []
    ticks = st.get("ticks") or []
    out: list[dict] = []
    cur: dict | None = None
    prev_pts = 0.0
    for e in events:
        k = e.get("kind")
        if k == "進場":
            cur = {"entry_ts": e.get("ts"), "entry": e.get("price"), "adds": 0, "lots_max": e.get("lots_after") or 1}
        elif cur and k == "加碼":
            cur["adds"] += 1
            cur["lots_max"] = max(cur["lots_max"], e.get("lots_after") or 0)
        elif cur and k in ("停損", "出場") and not e.get("lots_after"):
            txt = e.get("text") or ""
            why = "提早出場" if "提早出場" in txt else "虧損上限" if "虧損已達上限" in txt else "停損" if k == "停損" else "收盤出場"
            pts_after = e.get("pts_after") or 0.0
            cur.update(exit_ts=e.get("ts"), exit=e.get("price"), why=why, pts=round(pts_after - prev_pts, 1))
            prev_pts = pts_after
            path = [p for t, p in ticks if cur["entry_ts"] and cur["exit_ts"] and cur["entry_ts"] <= t <= cur["exit_ts"]]
            if path and cur["entry"] is not None:
                moves = [(p - cur["entry"]) * sign for p in path]
                cur["mfe"], cur["mae"] = round(max(0.0, max(moves)), 1), round(min(0.0, min(moves)), 1)
            try:
                cur["hold_min"] = round((datetime.fromisoformat(cur["exit_ts"]) - datetime.fromisoformat(cur["entry_ts"])).total_seconds() / 60, 1)
            except (TypeError, ValueError):
                pass
            out.append(cur)
            cur = None
    return out


def trade_stats(data: dict) -> dict:
    """所有有逐筆明細的交易：賺賠次數、平均賺賠、賠單曾經浮盈多少（看停損前是不是賺過）。"""
    tr = [t for s in data["sessions"] for t in s.get("trades", []) if t.get("pts") is not None]
    win, lose = [t for t in tr if t["pts"] > 0], [t for t in tr if t["pts"] <= 0]
    avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else 0.0   # noqa: E731
    return {"n": len(tr), "win": len(win), "lose": len(lose), "avg_win": avg([t["pts"] for t in win]), "avg_lose": avg([t["pts"] for t in lose]),
            "lose_mfe": avg([t.get("mfe", 0) for t in lose]), "lose_had_profit": sum(1 for t in lose if t.get("mfe", 0) >= 30),
            "hold_win": avg([t["hold_min"] for t in win if "hold_min" in t]), "hold_lose": avg([t["hold_min"] for t in lose if "hold_min" in t])}


# ---------------------------------------------------------------- 影子記帳（A1 一口版）

def shadow_sync(cfg: dict, state_path: Path | None = None, log_path: Path | None = None) -> int:
    """影子帳：拿 state/futures_ticks 存的每個日盤報價，用「同樣規則、最多 1 口」重播一遍，記成 session＝day1 的場次（不推播、不下單）。
    已經記過的日期不重做，所以收盤時呼叫一次就會把還沒記的日子（含上線前存好的歷史報價）補齊。回傳這次新增幾天。
    前幾天日收盤用存檔裡更早幾天的最後一筆報價（沒有更早的存檔就少幾筆，『連漲／連跌』判斷會比實盤少資料）。"""
    base = (state_path or futures_day.STATE_PATH).parent / "futures_ticks"
    if not base.is_dir():
        return 0
    cfg1 = {**cfg, "max_lots": 1}
    data = load(log_path)
    have = {x["date"] for x in data["sessions"] if x["session"] == "day1"}
    closes: list[float] = []
    added = 0
    for f in sorted(base.glob("*.json")):
        if f.stem.endswith("N"):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            ticks = [(datetime.fromisoformat(t), float(p)) for t, p in d["ticks"]]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not ticks:
            continue
        day = d.get("date") or f.stem
        if day not in have:
            exch = d.get("exch")
            exch = exch if exch and len(exch) == len(ticks) else None
            st1 = futures_day.new_day(f"{ticks[0][0]:%Y-%m-%d}")
            for i, (ts, p) in enumerate(ticks):                  # 一筆筆餵、一有訊號就記（事件裡的口數、累計點數才是當下的）
                sigs = futures_day.step(st1, ts, p, cfg1, closes[-10:], *(exch[i] if exch else (None, None)))
                if sigs:
                    record(st1, sigs, cfg1, "day1", log_path)
            refresh(st1, cfg1, "day1", True, log_path)
            data = load(log_path)
            for x in data["sessions"]:
                if x["date"] == day and x["session"] == "day1":
                    x["source"] = "影子重播"
            save(data, log_path)
            added += 1
        if ticks[-1][0].hour * 60 + ticks[-1][0].minute >= 13 * 60 + 15:
            closes.append(ticks[-1][1])
    return added


# ---------------------------------------------------------------- 即時記錄

def record(st: dict, sigs: list[dict], cfg: dict, session: str = "day", path: Path | None = None) -> None:
    """這一筆報價觸發了訊號：把訊號和這一場目前的損益記下來。重複送同一筆不會重複記。"""
    if not sigs:
        return
    data = load(path)
    s = _session(data, st, session)
    s.setdefault("rules", futures_day.rules_snapshot(cfg))          # 這一場用的規則參數：中途改過，報表會標出來
    seen = {(e.get("ts"), e["kind"], e.get("price")) for e in s["events"]}
    snap = futures_day.snapshot(st, cfg)
    for g in sigs:
        k = (g.get("ts"), g["kind"], g.get("price"))
        if k in seen:
            continue
        seen.add(k)
        s["events"].append({"ts": g.get("ts"), "time": g["time"], "kind": g["kind"], "price": g["price"], "text": g["text"],
                            "lots_after": st["lots"], "pts_after": snap["pts"]})
    s["summary"] = snap
    s["trades"] = trade_details(st, s["events"], snap.get("dir"))
    save(data, path)


def refresh(st: dict, cfg: dict, session: str = "day", finished: bool = True, path: Path | None = None) -> None:
    """收盤（或想更新損益）時：只更新這一場的損益數字。這一場一次觸發都沒有就不記。"""
    data = load(path)
    for s in data["sessions"]:
        if s["date"] == st["date"] and s["session"] == session:
            s["summary"] = futures_day.snapshot(st, cfg)
            if s.get("source") != "補錄":
                s["trades"] = trade_details(st, s["events"], s["summary"].get("dir"))
            s["finished"] = finished
            s.setdefault("rules", futures_day.rules_snapshot(cfg))
            save(data, path)
            return


def safe(fn, *a, **kw) -> None:
    """記錄失敗不能影響訊號發送，只留一行警告。"""
    try:
        fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        log.warning("微台觸發紀錄寫入失敗：%s", e)


# ---------------------------------------------------------------- 歷史補錄（只有觸發代號、沒有訊號全文）

def _bar_time(key: str) -> str:
    """5 分 K 代號 '20261105-0920' → 這根 K 收完的時間 '09:25'。"""
    hh, mm = int(key[-4:-2]), int(key[-2:])
    mm += 5
    return f"{hh + mm // 60:02d}:{mm % 60:02d}"


def events_from_keys(st: dict, cfg: dict) -> list[dict]:
    """用當天存檔裡的觸發代號（依發生順序）推回事件清單。價格與多數時間沒留下來，留空；只在代號本身帶時間時填「約」。"""
    word = {"long": "多", "short": "空"}.get(st["dir"], "")
    out: list[dict] = []
    for key in st["alerts"]:
        e: dict = {"ts": None, "time": "", "kind": "", "price": None, "text": ""}
        if key == "qualified":
            e.update(kind="盤面", text="🟢 盤面合格（振幅達加碼合格線）")
        elif key.startswith("enter"):
            n = int(key[5:])
            e.update(kind="進場", text=f"{'🔺 做多' if st['dir'] == 'long' else '🔻 做空'}試單（第 {n} 次進場）")
            if n == st["entries"] and st.get("entry_bar"):
                e["time"] = f"約 {st['entry_bar'][-4:-2]}:{st['entry_bar'][-2:]}～{_bar_time(st['entry_bar'])}（那根 5 分 K 內）"
        elif key.startswith("add:"):
            e.update(kind="加碼", time="約 " + _bar_time(key[4:]), text=f"➕ 拉回加碼（{key[-4:-2]}:{key[-2:]} 的 5 分 K 收完後）")
        elif key.startswith("ext:"):
            lots = int(key.split(":")[2])
            e.update(kind="加碼", text=f"➕ 順勢加碼（做{word}，累計 {lots} 口）")
        elif key.startswith("exit_half"):
            e.update(kind="出場", text="⏰ 分批出場（出一半）")
        elif key == "exit_final":
            e.update(kind="出場", text="⏰ 收盤前出場（剩下全出）")
        elif key == "blowoff":
            e.update(kind="出場", text="⚠️ 提早出場（連漲／連跌日型、行情亂跳）")
        elif key == "dailyloss":
            e.update(kind="停損", text="🛑 當日虧損達上限，全出、不再做")
        elif key.startswith("stop"):
            e.update(kind="停損", text="🛑 停損全出")
        else:
            continue
        out.append(e)
    return out


def backfill(st: dict, cfg: dict, session: str = "day", path: Path | None = None, finished: bool = True) -> bool:
    """把一天已存的最終狀態補進紀錄（只補紀錄裡還沒有的場次、而且要有進場才算「觸發」）。回傳有沒有補。"""
    if not st.get("entries"):
        return False
    data = load(path)
    if any(s["date"] == st["date"] and s["session"] == session for s in data["sessions"]):
        return False
    data["sessions"].append({"date": st["date"], "session": session, "source": "補錄", "finished": finished,
                             "events": events_from_keys(st, cfg), "summary": futures_day.snapshot(st, cfg)})
    save(data, path)
    return True


# ---------------------------------------------------------------- 排成人看的

KINDS = ("day", "day1", "night")
STRAT = {"day": "日盤", "day1": "A1 一口版（影子）", "night": "夜盤策略N1"}      # 日盤、夜盤各自獨立記帳（2026-12-24 起）：累計、勝率、月結、年度都分開算，不再加在一起


def only(data: dict, kind: str) -> dict:
    """只留某一種場次（日盤或夜盤）的資料：獨立記帳用。其他欄位（settled…）原樣帶著。"""
    return {**data, "sessions": [s for s in data["sessions"] if s["session"] == kind]}


def _has(data: dict, kind: str) -> bool:
    return any((s.get("summary") or {}).get("entries") for s in data["sessions"] if s["session"] == kind)


def _name(s: dict) -> str:
    return {"night": "夜盤", "day1": "一口版"}.get(s["session"], "日盤")


def _day_label(s: dict) -> str:
    return s["date"].rstrip("N")


def stats(data: dict) -> dict:
    """總計（只算有進場的場次）。"""
    rows = [s for s in data["sessions"] if s.get("summary", {}).get("entries")]
    twd = [s["summary"]["twd"] for s in rows]
    cum, peak, dd = 0, 0, 0
    for x in twd:
        cum += x
        peak = max(peak, cum)
        dd = min(dd, cum - peak)
    return {"n": len(rows), "win": sum(1 for x in twd if x > 0), "lose": sum(1 for x in twd if x < 0),
            "pts": round(sum(s["summary"]["pts"] for s in rows), 1), "twd": cum, "max_dd": dd,
            "fee": sum(s["summary"].get("fee", 0) for s in rows), "tax": sum(s["summary"].get("tax", 0) for s in rows)}


def rule_changes(data: dict) -> list[dict]:
    """規則參數（停損、合格線、加碼、口數…）在同一種場次（日盤、夜盤各比各的：夜盤本來就用不同的時段與門檻）之間改過幾次：
    每次改動回（從哪一場起、哪些參數 舊→新）。只比對有記錄 rules 的場次（2026-11-23 起才記；更早的場次沒記，當時用的規則見 git 紀錄與 knowledge/methods）。"""
    out, prev = [], {}
    for s in data["sessions"]:
        r = s.get("rules")
        if not r:
            continue
        kind = s["session"]
        if kind in prev and r != prev[kind]:
            out.append({"date": _day_label(s), "session": _name(s),
                        "changes": [(k, prev[kind].get(k), r.get(k)) for k in sorted(set(prev[kind]) | set(r)) if prev[kind].get(k) != r.get(k)]})
        prev[kind] = r
    return out


def _changes_text(changes: list[tuple]) -> str:
    return "、".join(f"{k} {old}→{new}" for k, old, new in changes)


def segments(data: dict) -> list[dict]:
    """依規則改動的日期把有進場的場次切成幾段（日盤、夜盤一起算，同一天改的算同一個切點；沒記規則的舊場次歸第一段），各段小計。
    沒改過規則只有一段。"""
    cuts = sorted({c["date"] for c in rule_changes(data)})
    groups: dict[int, list[dict]] = {}
    for s in data["sessions"]:
        if (s.get("summary") or {}).get("entries"):
            groups.setdefault(sum(1 for d in cuts if d <= _day_label(s)), []).append(s)
    out = []
    for k in sorted(groups):
        rows = groups[k]
        out.append({"from": cuts[k - 1] if k else _day_label(rows[0]), "rows": rows, **stats({"sessions": rows})})
    return out


def _rules_lines(data: dict, who: str = "") -> list[str]:
    """報表裡的規則改動提醒（沒改過規則回空：報表和以前逐字相同）。who＝策略名（日盤、夜盤分開時標出是哪個）。"""
    ch = rule_changes(data)
    if not ch:
        return []
    out = [f"> ⚠️ **{who}規則參數在中途改過**：下面的累計損益、勝率跨越不同規則，不能直接相加比較；請看各段小計。（沒記規則的舊場次歸第一段）"]
    out += [f"> - {c['date']} {c['session']}起：{_changes_text(c['changes'])}" for c in ch]
    out += ["", "**各段小計**："]
    for i, g in enumerate(segments(data), 1):
        out.append(f"- 第 {i} 段（{g['from']} 起）：{g['n']} 場有進場，賺 {g['win']}／賠 {g['lose']}，合計 {g['pts']:+,.0f} 點（{g['twd']:+,} 元）")
    return out + [""]


def _fee_note() -> str:
    c = _cost_cfg()
    rate, tax = float(c.get("fee_per_side") or 0), float(c.get("tax_rate") or 0)
    parts = ([f"手續費單邊每口 {rate:g} 元"] if rate else []) + ([f"期交稅十萬分之 {tax * 100000:g}"] if tax else [])
    return f"（{'、'.join(parts)}，開倉、平倉各收一次）" if parts else ""


def _twd_txt(twd: int, fee: int = 0, tax: int = 0) -> str:
    """「+1,234 元」；有交易成本時註明已扣多少：「+1,234 元，已扣手續費 120 元、期交稅 30 元」。"""
    cost = ([f"手續費 {fee:,} 元"] if fee else []) + ([f"期交稅 {tax:,} 元"] if tax else [])
    return f"{twd:+,} 元" + (f"，已扣{'、'.join(cost)}" if cost else "")


def render_md(data: dict) -> str:
    sess = data["sessions"]
    st = stats(data)
    lines = ["# 微台計畫帳 — 觸發紀錄（模擬、不下單）", "",
             "> 日盤＋夜盤每次觸發（進場、加碼、出場、停損）與每場損益，累積存放。元 ＝ 點數 × 每點 10 元（微台）− 交易成本" + _fee_note() + "。",
             "> 「補錄」＝記錄功能上線前的場次（日盤 11/4～11/12、夜盤 11/12 前半場）：當時沒存訊號全文，只剩觸發順序與損益（損益是當時存檔的數字）；事件時間只在代號帶得出來時才寫。",
             "> 另外 11/16 日盤也是補錄：當天的存檔步驟失敗（已修正），只剩收盤推播的彙總數字（進場、加碼次數與損益），沒有逐筆訊號與方向。",
             "> 夜盤的門檻是暫定值，尚未校準；以上只是模擬計畫帳，不是真實成交，也不是投資建議。",
             "> 每月結算與年度績效表：state/futures_yearly.md。", ""]
    if not st["n"]:
        return "\n".join(lines + ["（還沒有觸發紀錄）", ""])
    lines += ["> 日盤、夜盤是兩個獨立策略，**分開記帳**（累計、勝率、回落、月結都各算各的，不加總）。", ""]
    for k in KINDS:
        sk = stats(only(data, k))
        if sk["n"]:
            lines += [f"**{STRAT[k]}累計**：{sk['n']} 場有進場，賺 {sk['win']}／賠 {sk['lose']}，合計 {sk['pts']:+,.0f} 點（{_twd_txt(sk['twd'], sk['fee'], sk['tax'])}）；"
                      f"累計損益曲線最大回落 {sk['max_dd']:,} 元。", ""]
    ts = trade_stats(data)
    if ts["n"]:
        lines += [f"**逐筆交易**（有明細的 {ts['n']} 筆）：賺 {ts['win']}／賠 {ts['lose']}，平均賺 {ts['avg_win']:+,.0f} 點、平均賠 {ts['avg_lose']:+,.0f} 點；"
                  f"賠單平均曾浮盈 {ts['lose_mfe']:,.0f} 點（{ts['lose_had_profit']}／{ts['lose']} 筆曾浮盈 30 點以上）；平均持有 賺單 {ts['hold_win']:.0f} 分、賠單 {ts['hold_lose']:.0f} 分。", ""]
    for k in KINDS:
        lines += _rules_lines(only(data, k), STRAT[k] if _has(data, "day") and _has(data, "night") else "")
    lines += ["## 總表", "", "| 日期 | 場次 | 方向 | 進場 | 加碼 | 點數 | 元 | 該策略累計元 | 備註 |", "|---|---|---|---|---|---:|---:|---:|---|"]
    cum_k = {k: 0 for k in KINDS}
    for s in sess:
        m = s.get("summary") or {}
        if not m.get("entries"):
            continue
        cum_k[s["session"]] = cum = cum_k.get(s["session"], 0) + m["twd"]
        note = []
        if s.get("source") == "補錄":
            note.append("補錄")
        if not s.get("finished"):
            note.append("進行中（含未平倉）" if m.get("lots_left") else "進行中")
        d = {"long": "做多", "short": "做空"}.get(m.get("dir"), "—")
        lines.append(f"| {_day_label(s)} | {_name(s)} | {d} | {m['entries']} | {m['adds']} | {m['pts']:+,.0f} | {m['twd']:+,} | {cum:+,} | {'、'.join(note)} |")
    lines += ["", "## 逐場明細（新到舊）", ""]
    for s in reversed(sess):
        m = s.get("summary") or {}
        if not s["events"] and not m.get("entries"):
            continue
        d = {"long": "做多", "short": "做空"}.get(m.get("dir"), "")
        head = f"### {_day_label(s)} {_name(s)}" + (f"｜{d}" if d else "")
        if m:
            head += f"｜{m.get('pts', 0):+,.0f} 點（{_twd_txt(m.get('twd', 0), m.get('fee', 0), m.get('tax', 0))}）"
        lines += [head, ""]
        if m and m.get("open") is not None:
            lines.append(f"開 {m['open']:,.0f}、高 {m['high']:,.0f}、低 {m['low']:,.0f}、收／最新 {m['close']:,.0f}，振幅 {m['range_pct']:.2f}%"
                         f"{'；來源：補錄' if s.get('source') == '補錄' else ''}")
            lines.append("")
        for e in s["events"]:
            t = e["time"] or "時間未留存"
            if e.get("ts") and e["ts"][:10] != _day_label(s):
                t = "隔天 " + t            # 夜盤跨午夜
            px = f" {e['price']:,.0f}" if e.get("price") is not None else ""
            lines.append(f"- {t}{px}｜{e['text']}")
        if s.get("trades"):
            lines += ["", "| 進場 | 出場 | 原因 | 點數 | 最大浮盈 | 最大浮虧 | 持有分 | 最多口 |", "|---|---|---|---:|---:|---:|---:|---:|"]
            for tr in s["trades"]:
                lines.append(f"| {(tr.get('entry_ts') or '')[11:16]} {tr.get('entry', 0):,.0f} | {(tr.get('exit_ts') or '')[11:16]} {tr.get('exit', 0):,.0f} | {tr.get('why', '')} | "
                             f"{tr.get('pts', 0):+,.0f} | {tr.get('mfe', 0):+,.0f} | {tr.get('mae', 0):+,.0f} | {tr.get('hold_min', 0):.0f} | {tr.get('lots_max', 1)} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------- 績效摘要（推播用）

def _is_done(s: dict, now: datetime) -> bool:
    """這一場結束了嗎：存檔有收盤旗標、或已過收盤時間（日盤 13:35、夜盤隔天 05:00）。"""
    if s.get("finished"):
        return True
    d = datetime.strptime(_day_label(s), "%Y-%m-%d").replace(tzinfo=now.tzinfo)
    end = d.replace(hour=13, minute=35) if s["session"] != "night" else (d + timedelta(days=1)).replace(hour=5, minute=0)
    return now >= end


def _line(s: dict) -> str:
    m = s["summary"]
    d = {"long": "做多", "short": "做空"}.get(m.get("dir"), "—")
    day = _day_label(s)[5:].replace("-", "/")
    tail = "（補錄）" if s.get("source") == "補錄" else ""
    return f"{day} {_name(s)} {d} {m['pts']:+,.0f} 點（{m['twd']:+,} 元）{tail}"


def performance_text(data: dict, now: datetime, live: list[dict] | None = None, last_n: int = 8, session: str | None = None) -> str:
    """日盤、夜盤分開算：每種場次一段（有進場紀錄的才顯示）；session 指定就只回那一種。"""
    kinds = [session] if session else [k for k in KINDS if _has(data, k) or any(lv["session"] == k and lv["summary"].get("entries") for lv in live or [])]
    if not kinds:
        kinds = ["day"]
    return "\n\n".join(_performance_one(only(data, k), now, [lv for lv in live or [] if lv["session"] == k], last_n, k) for k in kinds)


def _performance_one(data: dict, now: datetime, live: list[dict] | None, last_n: int, kind: str) -> str:
    """微台計畫帳績效（一種場次）：累計（只算已結束、有進場的場次）、勝率與平均賺賠、最近幾場、進行中的場次。
    live：存檔裡正在進行的場次的最新快照（[{date, session, summary}]），會取代紀錄裡同一場過期的數字。
    只是模擬計畫帳，不是真實成交，也不是投資建議。"""
    sess = [dict(s) for s in data["sessions"]]
    for lv in live or []:
        for s in sess:
            if s["date"] == lv["date"] and s["session"] == lv["session"]:
                s["summary"] = lv["summary"]
                break
        else:
            if lv["summary"].get("entries"):
                sess.append({**lv, "events": [], "source": "即時"})
    sess.sort(key=_sort_key)
    with_entry = [s for s in sess if (s.get("summary") or {}).get("entries")]
    done = [s for s in with_entry if _is_done(s, now)]
    running = [s for s in with_entry if not _is_done(s, now)]
    st = stats({"sessions": done})
    head = ("📊 微台計畫帳績效（模擬、不下單）" if kind == "day" else
            "📊 A1 一口版（影子）績效：同樣的進場條件，最多只持 1 口、不加碼；只記帳，不推訊號" if kind == "day1" else f"📊 {STRAT[kind]} 績效（獨立記帳，模擬、不下單）")
    if not st["n"]:
        return head + "\n還沒有已結束且有進場的場次。"
    twd = [s["summary"]["twd"] for s in done]
    wins = [x for x in twd if x > 0]
    losses = [x for x in twd if x < 0]
    flat = st["n"] - len(wins) - len(losses)
    lines = [head,
             f"累計 {st['n']} 場有進場：賺 {len(wins)}／賠 {len(losses)}" + (f"／平 {flat}" if flat else "") +
             f"，合計 {st['pts']:+,.0f} 點（{_twd_txt(st['twd'], st['fee'], st['tax'])}）",
             f"累計損益曲線最大回落 {st['max_dd']:,} 元"]
    changes = rule_changes({"sessions": sess})
    if changes:
        c = changes[-1]
        lines.append(f"⚠️ 規則參數在 {c['date'][5:].replace('-', '/')} {c['session']}起改過（{_changes_text(c['changes'])}），上面的累計跨越不同規則。")
    if wins and losses:
        lines.append(f"勝率 {len(wins) / (len(wins) + len(losses)) * 100:.0f}%（賺÷賺賠場數）｜平均賺 {sum(wins) / len(wins):+,.0f} 元、平均賠 {sum(losses) / len(losses):+,.0f} 元")
    lines += ["", f"最近 {min(last_n, len(done))} 場："] + [_line(s) for s in reversed(done[-last_n:])]
    if running:
        lines += ["", "進行中："]
        for s in running:
            m = s["summary"]
            lines.append(_line(s) + f"，未平 {m.get('lots_left', 0)} 口")
    n_fill = sum(1 for s in done if s.get("source") == "補錄")
    if n_fill:
        lines += ["", f"註：{n_fill} 場標「補錄」（記錄功能上線前，或當天存檔失敗、只剩收盤彙總數字的場次）。"]
    lines.append("只是模擬計畫帳，不是真實成交，也不是投資建議。")
    return "\n".join(lines)


# ---------------------------------------------------------------- 損益總結（每則推播附上）、每月結算、年度績效表
# 場次歸月份＝場次代號的日期（夜盤算開盤那天，例：2026-11-30 夜盤跨到 12/1 凌晨，仍算 11 月）。只算有進場的場次。

def _month(s: dict) -> str:
    return _day_label(s)[:7]


def _entered(sessions: list[dict]) -> list[dict]:
    return [s for s in sessions if (s.get("summary") or {}).get("entries")]


def _sum(sessions: list[dict]) -> tuple[float, int, int, int]:
    rows = _entered(sessions)
    return (round(sum(s["summary"]["pts"] for s in rows), 1), sum(s["summary"]["twd"] for s in rows),
            sum(s["summary"].get("fee", 0) for s in rows), sum(s["summary"].get("tax", 0) for s in rows))


def _money(pts: float, twd: int, fee: int = 0, tax: int = 0) -> str:
    return f"{pts:+,.0f} 點（{_twd_txt(twd, fee, tax)}）"


def _tag(s: dict) -> str:
    return f"{_day_label(s)[5:].replace('-', '/')} {_name(s)}"


def pnl_line(st: dict, cfg: dict, session: str = "day", path: Path | None = None) -> str:
    """每則推播附的損益總結：這一場（含未平倉浮動）、本月累計、今年累計。拿紀錄檔裡別場的數字，這一場用目前存檔的最新快照。
    出錯回空字串（損益總結不能擋住進出場訊號）。"""
    try:
        snap = futures_day.snapshot(st, cfg)
        sess = [s for s in load(path)["sessions"] if s["session"] == session and s["date"] != st["date"]]      # 日盤、夜盤各算各的
        sess.append({"date": st["date"], "session": session, "summary": snap, "events": []})
        month = st["date"].rstrip("N")[:7]
        year = month[:4]
        m_pts, m_twd, m_fee, m_tax = _sum([s for s in sess if _month(s) == month])
        y_pts, y_twd, y_fee, y_tax = _sum([s for s in sess if _month(s)[:4] == year])
        unreal = f"（含未平 {snap['lots_left']} 口浮動 {snap['open_pts']:+,.0f} 點）" if snap["lots_left"] else ""
        tag = "" if session == "day" else f"，{STRAT.get(session, session)}"
        return (f"💰 損益總結（模擬{tag}）：本場 {_money(snap['pts'], snap['twd'], snap.get('fee', 0), snap.get('tax', 0))}{unreal}\n"
                f"本月累計 {_money(m_pts, m_twd, m_fee, m_tax)}｜今年累計 {_money(y_pts, y_twd, y_fee, y_tax)}")
    except Exception as e:  # noqa: BLE001
        log.warning("微台損益總結計算失敗：%s", e)
        return ""


def monthly(data: dict, now: datetime | None = None) -> list[dict]:
    """每月結算：每個月一列（點數、元、賺賠場數、勝率、當月最大回落、最佳／最差一場）。給 now 就只算已結束的場次。"""
    sess = sorted((s for s in data["sessions"] if now is None or _is_done(s, now)), key=_sort_key)
    rows_all = _entered(sess)
    out = []
    for m in sorted({_month(s) for s in rows_all}):
        rows = [s for s in rows_all if _month(s) == m]
        st = stats({"sessions": rows})
        best = max(rows, key=lambda s: s["summary"]["twd"])
        worst = min(rows, key=lambda s: s["summary"]["twd"])
        out.append({"month": m, "n": st["n"], "win": st["win"], "lose": st["lose"], "flat": st["n"] - st["win"] - st["lose"],
                    "pts": st["pts"], "twd": st["twd"], "fee": st["fee"], "tax": st["tax"], "max_dd": st["max_dd"],
                    "best": {"tag": _tag(best), "twd": best["summary"]["twd"]},
                    "worst": {"tag": _tag(worst), "twd": worst["summary"]["twd"]}})
    return out


def _rate(win: int, lose: int) -> str:
    return f"{win / (win + lose) * 100:.0f}%" if win + lose else "—"


def yearly(data: dict, now: datetime | None = None) -> list[dict]:
    """年度績效：每年一列（含各月、全年最大回落、最佳／最差月）。"""
    sess = sorted((s for s in data["sessions"] if now is None or _is_done(s, now)), key=_sort_key)
    out = []
    for y in sorted({_month(s)[:4] for s in _entered(sess)}):
        rows = [s for s in sess if _month(s)[:4] == y]
        st = stats({"sessions": rows})
        months = monthly({"sessions": rows})
        best = max(months, key=lambda m: m["twd"])
        worst = min(months, key=lambda m: m["twd"])
        out.append({"year": y, "n": st["n"], "win": st["win"], "lose": st["lose"], "flat": st["n"] - st["win"] - st["lose"],
                    "pts": st["pts"], "twd": st["twd"], "fee": st["fee"], "tax": st["tax"], "max_dd": st["max_dd"], "months": months,
                    "best_month": {"month": best["month"], "twd": best["twd"]}, "worst_month": {"month": worst["month"], "twd": worst["twd"]}})
    return out


def render_yearly_md(data: dict, now: datetime) -> str:
    """state/futures_yearly.md：每月結算表＋年度績效表（只算已結束、有進場的場次；進行中的場次收盤後才計入）。日盤、夜盤各一份，分開記帳。"""
    lines = ["# 微台計畫帳 — 每月結算與年度績效表（模擬、不下單）", "",
             "> 由 state/futures_log.json 自動排出，每次紀錄更新就重寫。只算已結束、有進場的場次；元 ＝ 點數 × 每點 10 元（微台）− 交易成本" + _fee_note() + "，表內的元都是扣完手續費與期交稅的淨額。",
             "> 日盤、夜盤是兩個獨立策略，**分開記帳**（不加總）。場次歸月份＝場次代號的日期（夜盤算開盤那天）。含「補錄」場次（記錄功能上線前或當天存檔失敗，只剩收盤彙總數字）。",
             "> 只是模擬計畫帳，不是真實成交，也不是投資建議；門檻是暫定值，尚未校準。", ""]
    any_ = False
    for k in KINDS:
        d = only(data, k)
        if _has(d, k):
            any_ = True
            lines += _yearly_md_one(d, now, STRAT[k])
    if not any_:
        return "\n".join(lines + ["（還沒有已結束且有進場的場次）", ""])
    return "\n".join(lines).rstrip() + "\n"


def _yearly_md_one(data: dict, now: datetime, who: str) -> list[str]:
    lines: list[str] = []
    years = yearly(data, now)
    if not years:
        return [f"# {who}", "", "（還沒有已結束且有進場的場次）", ""]
    cur = f"{now:%Y-%m}"
    lines += [f"# {who}", "", "## 年度績效表", "", "| 年度 | 場次 | 賺／賠／平 | 勝率 | 點數 | 元（淨） | 手續費 | 期交稅 | 年內最大回落（元） | 最佳月 | 最差月 |", "|---|---:|---|---:|---:|---:|---:|---:|---:|---|---|"]
    for y in years:
        lines.append(f"| {y['year']} | {y['n']} | {y['win']}／{y['lose']}／{y['flat']} | {_rate(y['win'], y['lose'])} | {y['pts']:+,.0f} | {y['twd']:+,} | {y['fee']:,} | {y['tax']:,} | {y['max_dd']:,} | "
                     f"{y['best_month']['month']}（{y['best_month']['twd']:+,}） | {y['worst_month']['month']}（{y['worst_month']['twd']:+,}） |")
    for y in years:
        lines += ["", f"## {y['year']} 年每月結算", "",
                  "| 月份 | 場次 | 賺／賠／平 | 勝率 | 點數 | 元（淨） | 手續費 | 期交稅 | 累計元 | 當月最大回落（元） | 最佳一場 | 最差一場 | 備註 |",
                  "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|"]
        cum = 0
        for m in y["months"]:
            cum += m["twd"]
            note = "進行中（尚未結算）" if m["month"] >= cur else ("已結算" if m["month"] >= FIRST_SETTLE_MONTH else "")
            lines.append(f"| {m['month']} | {m['n']} | {m['win']}／{m['lose']}／{m['flat']} | {_rate(m['win'], m['lose'])} | {m['pts']:+,.0f} | {m['twd']:+,} | {m['fee']:,} | {m['tax']:,} | {cum:+,} | "
                         f"{m['max_dd']:,} | {m['best']['tag']}（{m['best']['twd']:+,}） | {m['worst']['tag']}（{m['worst']['twd']:+,}） | {note} |")
    return lines + [""]


def settle_text(m: dict, year_rows: list[dict], kind: str = "day") -> str:
    """月結算推播：這個月的成績＋今年累計。"""
    mon = int(m["month"][5:])
    ytd = [r for r in year_rows if r["month"] <= m["month"] and r["month"][:4] == m["month"][:4]]
    y_pts, y_twd = round(sum(r["pts"] for r in ytd), 1), sum(r["twd"] for r in ytd)
    y_fee, y_tax = sum(r.get("fee", 0) for r in ytd), sum(r.get("tax", 0) for r in ytd)
    return "\n".join([
        (f"🗓 微台計畫帳 {m['month'][:4]} 年 {mon} 月結算（模擬、不下單）" if kind == "day"
         else f"🗓 {STRAT[kind]} {m['month'][:4]} 年 {mon} 月結算（獨立記帳，模擬、不下單）"),
        f"共 {m['n']} 場有進場：賺 {m['win']}／賠 {m['lose']}／平 {m['flat']}，勝率 {_rate(m['win'], m['lose'])}",
        f"本月損益 {_money(m['pts'], m['twd'], m.get('fee', 0), m.get('tax', 0))}｜當月累計最大回落 {m['max_dd']:,} 元",
        f"最佳一場 {m['best']['tag']} {m['best']['twd']:+,} 元｜最差一場 {m['worst']['tag']} {m['worst']['twd']:+,} 元",
        f"今年累計（{ytd[0]['month'][5:].lstrip('0') or '1'}～{mon} 月）{_money(y_pts, y_twd, y_fee, y_tax)}",
        "年度績效表：傳「年度」看，或 state/futures_yearly.md。",
        "只是模擬計畫帳，不是真實成交，也不是投資建議。"])


def settle(data: dict, now: datetime) -> list[str]:
    """還沒結算的整月（FIRST_SETTLE_MONTH 起、早於本月、有已結束的進場場次）：回傳月結算文字，並記進 data["settled"]（日盤）／data["settled_night"]（夜盤）（呼叫端要 save）。
    日盤、夜盤各結各的。夜盤第一次結算（沒有 settled_night）時，本月以前的月份視為已結（它們是合併記帳時期、已經在合併的月結推過），只從之後的月份開始單獨結。"""
    texts = []
    cur = f"{now:%Y-%m}"
    for kind in ("day", "night"):                        # 影子帳（day1）不推月結，要看用「月結」「年度」指令或 state/futures_yearly.md
        key = "settled" if kind == "day" else "settled_night"
        d = only(data, kind)
        if kind == "night" and key not in data:
            data[key] = sorted({_month(x) for x in _entered(d["sessions"]) if _month(x) < cur and _is_done(x, now)})
            continue
        rows = monthly(d, now)
        done = set(data.get(key, []))
        running = {_month(s_) for s_ in _entered(d["sessions"]) if not _is_done(s_, now)}      # 還有場次沒結束（例：月底夜盤跨到下個月凌晨）的月份先不結
        new = False
        for m in rows:
            if FIRST_SETTLE_MONTH <= m["month"] < cur and m["month"] not in done and m["month"] not in running:
                texts.append(settle_text(m, rows, kind))
                done.add(m["month"])
                new = True
        if new:
            data[key] = sorted(done)
    return texts


def monthly_text(data: dict, now: datetime, session: str | None = None) -> str:
    kinds = [session] if session else [k for k in KINDS if _has(data, k)] or ["day"]
    cur = f"{now:%Y-%m}"
    blocks = []
    for k in kinds:
        rows = monthly(only(data, k), now)
        head = "🗓 微台計畫帳每月結算（模擬、不下單）" if k == "day" else f"🗓 {STRAT[k]} 每月結算（獨立記帳，模擬、不下單）"
        if not rows:
            blocks.append(head + "\n還沒有已結束且有進場的場次，沒有月結算。")
            continue
        lines = [head]
        for m in reversed(rows[-6:]):
            lines.append(f"{m['month']}{'（進行中）' if m['month'] >= cur else ''}：{m['n']} 場，賺 {m['win']}／賠 {m['lose']}／平 {m['flat']}，勝率 {_rate(m['win'], m['lose'])}，"
                         f"{_money(m['pts'], m['twd'], m.get('fee', 0), m.get('tax', 0))}，最大回落 {m['max_dd']:,} 元")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n只是模擬計畫帳，不是真實成交，也不是投資建議。"


def yearly_text(data: dict, now: datetime, session: str | None = None) -> str:
    kinds = [session] if session else [k for k in KINDS if _has(data, k)] or ["day"]
    blocks = []
    for k in kinds:
        years = yearly(only(data, k), now)
        head = "📆 微台計畫帳年度績效（模擬、不下單）" if k == "day" else f"📆 {STRAT[k]} 年度績效（獨立記帳，模擬、不下單）"
        if not years:
            blocks.append(head + "\n還沒有已結束且有進場的場次，沒有年度績效。")
            continue
        lines = [head]
        for y in reversed(years):
            lines += ["", f"{y['year']} 年：{y['n']} 場，賺 {y['win']}／賠 {y['lose']}／平 {y['flat']}，勝率 {_rate(y['win'], y['lose'])}，{_money(y['pts'], y['twd'], y.get('fee', 0), y.get('tax', 0))}",
                      f"年內累計最大回落 {y['max_dd']:,} 元｜最佳月 {y['best_month']['month']} {y['best_month']['twd']:+,} 元｜最差月 {y['worst_month']['month']} {y['worst_month']['twd']:+,} 元",
                      "月別：" + "；".join(f"{int(m['month'][5:])} 月 {m['twd']:+,}" for m in y["months"])]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n\n完整表格：state/futures_yearly.md。只是模擬計畫帳，不是真實成交，也不是投資建議。"


# ---------------------------------------------------------------- 微台機器人的指令回覆

HELP = """微台機器人指令（直接傳文字）：
績效（或：微台）：日盤、夜盤（夜盤策略N1）各自的累計損益、勝率、平均賺賠、最近 8 場（兩邊分開記帳，不加總）
日盤／夜盤：只看那一邊的績效
一口版：A1 一口版（影子帳，只記帳不推訊號）的績效
今天（或：進行中）：今天各場次的損益
明細（或：紀錄）：最近一場的觸發紀錄（時間、價格、訊號）
月結（或：月報）：每月結算（最近 6 個月）
年度（或：年報）：年度績效表
說明：這份說明
日盤／夜盤的進出場訊號、收盤彙總也都從這個機器人推送。損益的「元」都已扣掉手續費與期交稅（開倉、平倉各收一次）。
注意：進行中的場次要等收盤後才會存進紀錄，盤中看到的是上一場結束時的數字。
只是模擬計畫帳，不是真實成交，也不是投資建議。"""

_PERF = {"績效", "微台", "績效報告", "報告", "performance", "perf", "累計"}
_TODAY = {"今天", "今日", "進行中", "狀態", "今天績效"}
_DETAIL = {"明細", "紀錄", "記錄", "最近", "訊號"}
_MONTH = {"月結", "月報", "月結算", "每月", "本月", "月績效"}
_YEAR = {"年度", "年報", "年度績效", "今年", "年績效", "年表"}
_NIGHT = {"夜盤", "夜盤績效", "n1", "夜盤策略n1"}
_DAYK = {"日盤", "日盤績效"}
_ONE = {"一口版", "一口", "影子", "影子帳", "a1一口版"}
_HELP = {"說明", "help", "/help", "/start", "start", "?", "？", "指令", "怎麼用"}


def reply(text: str, data: dict, now: datetime, live: list[dict] | None = None) -> str:
    """微台機器人收到一則文字的回覆（績效、今天、明細、說明）。看不懂回說明的提示，不會當成下單。"""
    t = (text or "").strip().lower().replace("　", " ")
    if t in _HELP:
        return HELP
    if t in _NIGHT:
        return performance_text(data, now, live, session="night")
    if t in _DAYK:
        return performance_text(data, now, live, session="day")
    if t in _ONE:
        return performance_text(data, now, live, session="day1")
    if t in _PERF:
        return performance_text(data, now, live)
    if t in _MONTH:
        return monthly_text(data, now)
    if t in _YEAR:
        return yearly_text(data, now)
    if t in _TODAY:
        today = f"{now:%Y-%m-%d}"
        yday = f"{now - timedelta(days=1):%Y-%m-%d}"
        sess = [s for s in data["sessions"] if (s["session"] != "night" and s["date"] == today)
                or (s["session"] == "night" and s["date"].rstrip("N") in (today, yday))]
        for lv in live or []:
            for s in sess:
                if s["date"] == lv["date"] and s["session"] == lv["session"]:
                    s["summary"] = lv["summary"]
        sess = [s for s in sess if (s.get("summary") or {}).get("entries")]
        if not sess:
            return f"今天（{now:%m/%d}）到目前還沒有進場紀錄（進行中的場次要等收盤後才會存進紀錄）。"
        return "📌 今天的場次\n" + "\n".join(_line(s) + ("" if _is_done(s, now) else "（進行中）") for s in sess)
    if t in _DETAIL:
        ev = [s for s in data["sessions"] if s.get("events")]
        if not ev:
            return "還沒有觸發紀錄。"
        s = ev[-1]
        head = f"🧾 {_day_label(s)[5:].replace('-', '/')} {_name(s)} 觸發紀錄"
        rows = []
        for e in s["events"][-12:]:
            when = e.get("time") or "時間未留存"
            px = f" {e['price']:,.0f}" if e.get("price") is not None else ""
            rows.append(f"- {when}{px}｜{e['text']}")
        return head + "\n" + "\n".join(rows)
    return "看不懂這則。傳「績效」看累計、「今天」看今天、「月結」看每月結算、「年度」看年度績效、「明細」看最近一場、「說明」看全部指令。"
