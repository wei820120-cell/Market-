"""強勢標的：同時看「資金流入」、「題材 / 新聞」、「漲價」、「法人買超」，並標示有沒有股票期貨。

分數（越高越強，每一項都列在表格裡，方便自己判斷）：
  量能   min(量比, 5) × 2          量比＝今日成交金額 ÷ 前 5 日均額（盤中用同時段步調）
  法人   外資＋投信買超金額每 5 億 1 分（-3 ~ +6）
  新聞   該股正面新聞分數加總（最多 8）
  漲價   有漲價相關新聞 +4；公司漲價信／正式公告再 +2
  族群漲價 上游漲價、所屬族群受惠 +2
  族群   所屬族群今天判讀為資金流入 +2
  當天下跌時總分打五折。

價量確認（2026-11-27）：新聞、漲價、漲價信、族群漲價這四項「故事分」要有價格（漲幅 ≥ 2%）或量能（量比 ≥ 1.5）支持才給足；
價量都有 ×1.0、只有一項 ×0.6、都沒有 ×0.3。原因：11/26 低軌衛星族群集體漲停，前 5 名卻被整天不變的題材／漲價標籤占滿，
有漲價信的股票不用漲也贏過漲停股。另外前 5 名保留名額給「漲幅 ≥ 5% 且量能達標」最強的（rank_picks 的 reserve）。

族群加權（2026-12-01，使用者要求 A＋B）：同一族群 ≥3 檔漲 ≥5%（analysis/group_surge.py 的偵測）時，
  A. 這組裡漲 ≥5% 的成員加分：base＋step×(拉升檔數−3)（預設 2.0＋0.5×，上限 4.0）；前 5 名至少保留 2 個給最強族群的領漲股（reserve_strong 的 leaders）。
  B. 這組裡漲停（漲幅 ≥ 9.4%）的成員，量比至少當 2.5 算，也不會被「量比 ≥ 1.2」的門檻篩掉。
原因：11/26～11/30 低軌衛星整組漲停，名單卻被量大的其他漲停股和題材標籤占滿，一字鎖死的成交量小、量比低；
舊規則只給「族群資金流入」固定 2 分，不分族群有多強。設定在 config/settings.yaml 的 picks.group_boost（可關），回測見 README。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from ..fetchers.stock_futures import label as futures_label


CONFIRM_PCT = 2.0       # 漲幅達這個值算價格確認
CONFIRM_RATIO = 1.5     # 量比／量能步調達這個值算量能確認
STORY_FACTOR = {2: 1.0, 1: 0.6, 0: 0.3}   # 價量確認幾項 → 故事分（新聞、漲價、漲價信、族群漲價）的係數
STRONG_PCT = 5.0        # 保留名額的門檻：漲幅 ≥ 5%（量比要達 rank_picks 的 min_ratio）
SLOTS = 5               # 推播列前幾名（picks_message 的預設）
RESERVE = 2             # 前 SLOTS 名裡最多保留幾個給量價最強的
MIN_SURGE = 3           # 同族群至少幾檔拉升才加權（和 group_surge.MIN_STOCKS 一致）
RESERVE_CAP = 3         # 有族群領漲股時，保留名額（領漲股＋量價最強）合計最多幾個
# 族群加權（A：group_bonus＋領漲股保留名額；B：lock_keep）；settings.yaml 的 picks.group_boost 可覆蓋
GROUP_BOOST = {"enabled": True, "group_bonus": True, "lock_keep": True, "base": 2.0, "step": 0.5, "max": 4.0,
               "reserve": 2, "lock_floor_ratio": 2.5, "lock_pct": 9.4}


# 隔天風險警示（2026-12-03 使用者：早上抓 6908 結果跌停）：6908 前一天漲停鎖死、量比 7.7 倍、近 5 日漲逾 34%、被列注意股，
# 12/3 開低走低收跌停（大盤 +791 點）。選股分數只看量比、法人、題材、族群，沒有「過熱」與「注意／處置」的概念。
# 這裡只標示、不扣分、不排除（門檻沒有回測過）：選股訊息與報告在這幾檔後面加 ⚠，XQ 匯入檔的說明列出來。
OVERHEAT = {"enabled": True, "ret5_pct": 30.0}
ALERT_ORDER = ("處置股", "注意累計將達處置", "注意股")


def overheat_conf(cfg: dict | None = None) -> dict:
    """預設值加上設定檔的覆蓋（只認 OVERHEAT 裡有的鍵）。"""
    return {**OVERHEAT, **{k: v for k, v in (cfg or {}).items() if k in OVERHEAT and v is not None}}


def risk_notes(ret5, alerts: list[str] | None = None, cfg: dict | None = None) -> list[str]:
    """隔天風險警示：處置股、注意累計將達處置、注意股（tw_daily.load_alerts 的說明文字），加上近 5 日漲幅過大。只標示，不影響分數。"""
    notes: list[str] = []
    kinds = set()
    for a in alerts or []:
        a = str(a)
        if a.startswith("處置"):
            kinds.add("處置股")
        elif "將達處置" in a:
            kinds.add("注意累計將達處置")
        elif "注意" in a:
            kinds.add("注意股")
    notes += [k for k in ALERT_ORDER if k in kinds]
    c = overheat_conf(cfg)
    try:
        r5 = None if ret5 is None else float(ret5)
    except (TypeError, ValueError):
        r5 = None
    if c["enabled"] and r5 is not None and r5 == r5 and r5 >= float(c["ret5_pct"]):
        notes.append(f"近5日+{r5:.0f}%")
    return notes


def boost_conf(cfg: dict | None = None) -> dict:
    """預設值加上設定檔的覆蓋（只認 GROUP_BOOST 裡有的鍵）。"""
    return {**GROUP_BOOST, **{k: v for k, v in (cfg or {}).items() if k in GROUP_BOOST}}


def group_bonus(n_up: int, conf: dict | None = None) -> float:
    """同族群拉升 n_up 檔時，漲 ≥5% 的成員加幾分；不到 MIN_SURGE 檔不加。"""
    conf = boost_conf(conf)
    if n_up < MIN_SURGE:
        return 0.0
    return min(float(conf["base"]) + float(conf["step"]) * (n_up - MIN_SURGE), float(conf["max"]))


@dataclass
class Candidate:
    code: str
    name: str
    pct: float | None = None
    ratio: float | None = None        # 量比（盤後）或量能步調（盤中）
    inst: float | None = None         # 外資＋投信買超（億）
    news_score: float = 0.0
    price_hike: bool = False
    price_letter: bool = False        # 公司發漲價信／正式公告調價
    theme_hike: bool = False          # 上游漲價，所屬族群受惠
    themes: list[str] = field(default_factory=list)
    theme_inflow: bool = False
    headline: str = ""
    surge_n: int = 0                  # 所屬族群拉升的檔數（只有自己也漲 ≥5% 的成員才設；0＝不在拉升族群裡）
    surge_theme: str = ""
    limit_up: bool = False            # 漲停（盤後用漲幅 ≥9.4% 近似；盤中用漲停價）
    ret5: float | None = None         # 近 5 個交易日漲幅（%）；盤後有日 K 才有，盤中沒有


def news_by_code(ranked: list, themes: dict[str, list] | None = None) -> dict[str, dict]:
    """把新聞依個股彙總：正面分數加總、是否有漲價／漲價信、族群是否受惠於漲價、代表標題。"""
    out: dict[str, dict] = {}

    def entry(c: str) -> dict:
        return out.setdefault(c, {"score": 0.0, "hike": False, "letter": False, "theme_hike": False, "headline": ""})

    for it in ranked:
        if it.score <= 0:
            continue
        codes = [c for c in it.codes if c[:1].isdigit()]  # 只彙總台股
        # 一篇文章列了很多檔（盤勢整理、族群懶人包）時分數平均分攤，也不算該股本身的漲價消息
        broad = len(codes) > 3
        weight = 3 / len(codes) if broad else 1.0
        letter = any(t.startswith(("漲價信", "公司公告漲價")) for t in it.tags)
        hike = letter or any(t.startswith("漲價") for t in it.tags)
        for c in codes:
            d = entry(c)
            d["score"] += it.score * weight
            if not broad and hike:
                d["hike"] = True
                d["letter"] = d["letter"] or letter
            if not d["headline"] or (not broad and d.get("broad")):
                d["headline"] = it.title[:40]
                d["broad"] = broad
        # 上游漲價：所屬族群的成分股標記「族群漲價」
        if hike and themes:
            for th in getattr(it, "themes", []) or []:
                for c in map(str, themes.get(th, [])):
                    d = entry(c)
                    d["theme_hike"] = True
                    if not d["headline"]:
                        d["headline"] = it.title[:40]
                        d["broad"] = True
    return out


def confirmations(c: Candidate) -> int | None:
    """價量確認幾項（價格、量能各一項）；漲幅和量比都沒有資料時回 None（不打折）。"""
    if c.pct is None and c.ratio is None:
        return None
    return int(c.pct is not None and c.pct >= CONFIRM_PCT) + int(c.ratio is not None and c.ratio >= CONFIRM_RATIO)


def score(c: Candidate, conf: dict | None = None) -> tuple[float, list[str]]:
    s, why = 0.0, []
    conf = boost_conf(conf)
    on = bool(conf.get("enabled", True))
    k = confirmations(c)
    f = 1.0 if k is None else STORY_FACTOR[k]     # 故事分的價量確認係數
    story = 0.0
    ratio = c.ratio
    if on and conf.get("lock_keep", True) and c.limit_up and c.surge_n >= MIN_SURGE and (ratio is None or ratio < conf["lock_floor_ratio"]):
        ratio = float(conf["lock_floor_ratio"])    # B：族群內漲停（鎖死的量很小），量比不能代表強度
        s += min(ratio, 5) * 2
        why.append("族群內漲停（量比不計）")
    elif ratio is not None:
        s += min(max(ratio, 0), 5) * 2
        if ratio >= 1.5:
            why.append(f"量{ratio:.1f}倍")
    if c.inst is not None:
        s += min(max(c.inst / 5, -3), 6)
        if c.inst >= 1:
            why.append(f"法人買{c.inst:.0f}億")
    if c.news_score > 0:
        story += min(c.news_score, 8)
        why.append("題材")
    if c.price_hike:
        story += 4
        why.append("漲價")
    if c.price_letter:
        story += 2
        why.append("漲價信")
    if c.theme_hike and not c.price_hike:
        story += 2
        why.append("族群漲價")
    s += story * f
    if story and f < 1.0:
        why.append("未價量確認")
    if c.theme_inflow:
        s += 2
        why.append("族群資金流入")
    if on and conf.get("group_bonus", True) and c.surge_n >= MIN_SURGE and c.pct is not None and c.pct >= STRONG_PCT:
        s += group_bonus(c.surge_n, conf)           # A：強勢族群裡也在漲的成員
        why.append(f"族群拉升{c.surge_n}檔")
    if c.pct is not None and c.pct < 0:
        s *= 0.5
    return round(s, 1), why


def reserve_strong(df: pd.DataFrame, slots: int = SLOTS, reserve: int = RESERVE, min_ratio: float = 1.2,
                   leaders: list[str] | None = None, leader_n: int = 2) -> pd.DataFrame:
    """前 slots 名保留名額給量價最強的（漲幅 ≥ STRONG_PCT 且量比 ≥ min_ratio，依漲幅、量比排序取前 reserve 檔），
    以及最強族群的領漲股（leaders：已依漲幅排好的代號，最多 leader_n 檔，不看量比）。
    這些股票若沒進前 slots 名，就換掉前 slots 名裡分數最低、又不在保留名單的幾檔；換進來的理由標「族群領漲」或「量價最強」。"""
    leaders = list(leaders or [])
    if df.empty or (reserve <= 0 and not leaders) or len(df) <= slots:
        return df
    pct = pd.to_numeric(df["漲跌%"], errors="coerce").fillna(-99)
    ratio = pd.to_numeric(df["量比"], errors="coerce").fillna(0)
    codes = df["代號"].astype(str)
    lead_idx = []
    for c in leaders:
        hit = list(df.index[codes == str(c)])
        if hit and hit[0] not in lead_idx:
            lead_idx.append(hit[0])
    lead_idx = lead_idx[:max(0, int(leader_n))]
    ok = (pct >= STRONG_PCT) & (ratio >= min_ratio)
    # 不用 df[ok].assign(...)：沒有任何一檔達標時 df[ok] 是空表，pandas 會把整條 Series 的索引接過去，變成「全部都是量價最強」
    strong_idx = list(pd.DataFrame({"_p": pct[ok], "_r": ratio[ok]}).sort_values(["_p", "_r"], ascending=False)
                      .head(max(reserve, 0)).index)
    keep = lead_idx + [i for i in strong_idx if i not in lead_idx]
    if lead_idx:
        keep = keep[:max(reserve, RESERVE_CAP)]
    head = list(df.index[:slots])
    missing = [i for i in keep if i not in head]
    if not missing:
        return df
    moved = []
    for i in reversed(head[:]):
        if not missing:
            break
        if i in keep:
            continue
        head.remove(i)
        take = missing.pop(0)
        head.append(take)
        moved.append(take)
    head.sort(key=lambda i: -float(df.at[i, "分數"]))
    rest = [i for i in df.index if i not in head]
    out = df.loc[head + rest].copy()
    for i in moved:
        why = str(out.at[i, "理由"])
        out.at[i, "理由"] = (why + "、" if why else "") + ("族群領漲" if i in lead_idx else "量價最強")
    return out.reset_index(drop=True)


def rank_picks(cands: list[Candidate], futures: dict[str, dict], top: int = 20,
               min_ratio: float = 1.2, slots: int = SLOTS, reserve: int = RESERVE,
               group_leaders: list[str] | None = None, conf: dict | None = None,
               alerts: dict | None = None, risk_conf: dict | None = None) -> pd.DataFrame:
    conf = boost_conf(conf)
    on = bool(conf.get("enabled", True))
    lock_keep = on and bool(conf.get("lock_keep", True))
    rows = []
    for c in cands:
        # 至少要有資金（量增或法人買）或題材，且當天沒有明顯下跌；B：拉升族群裡的漲停（量小）也算有資金
        has_money = (c.ratio or 0) >= min_ratio or (c.inst or 0) >= 1 or (lock_keep and c.limit_up and c.surge_n >= MIN_SURGE)
        if not (has_money or c.news_score > 0 or c.price_letter) or (c.pct is not None and c.pct < -1):
            continue
        sc, why = score(c, conf)
        rows.append({
            "代號": c.code,
            "名稱": c.name,
            "漲跌%": None if c.pct is None else round(c.pct, 2),
            "量比": None if c.ratio is None else round(c.ratio, 2),
            "法人(億)": None if c.inst is None else round(c.inst, 1),
            "族群": "、".join(c.themes),
            "漲價": "漲價信" if c.price_letter else ("✅" if c.price_hike else ("族群" if c.theme_hike else "")),
            # 清單抓不到時標「未知」，不要誤標成「無」而錯過機會
            "股票期貨": futures_label(futures.get(c.code)) if futures else "未知",
            "分數": sc,
            "理由": "、".join(why),
            "新聞": c.headline,
            "近5日%": None if c.ret5 is None else round(c.ret5, 1),
            "警示": "、".join(risk_notes(c.ret5, (alerts or {}).get(c.code), risk_conf)),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df.sort_values("分數", ascending=False).reset_index(drop=True)
    leaders = list(group_leaders or []) if (on and conf.get("group_bonus", True)) else []
    return reserve_strong(df, slots, reserve, min_ratio, leaders=leaders,
                          leader_n=int(conf.get("reserve", 2))).head(top).reset_index(drop=True)


VOLUME_COLUMNS = ["成交量(張)", "成交(億)"]


def _bar_date(h) -> str | None:
    """日 K 最後一根的日期（YYYY-MM-DD，台北時間）；索引不是日期、或沒有資料就回傳 None（＝沒有日期可比）。"""
    idx = getattr(h, "index", None)
    if not isinstance(idx, pd.DatetimeIndex) or not len(idx):
        return None
    ts = idx[-1]
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Taipei")
    return ts.strftime("%Y-%m-%d")


def add_volume_columns(df: pd.DataFrame, day: pd.DataFrame | None, hist: dict | None = None) -> pd.DataFrame:
    """盤後強勢標的表尾端加「成交量(張)」「成交(億)」（2026-12-30 使用者：情報中心選股組要能看當日成交量）。
    只是顯示：不進分數、不影響排名；推播與 XQ 匯入檔不讀這兩欄，加在最後面也不會移動既有欄位。
    來源：官方盤後行情 day 的成交股數、成交金額（張＝股數÷1000、億＝金額÷1e8）；行情表裡沒有這檔
    （例如上櫃行情抓失敗）才退到日 K 最後一根（量、收盤×量）；兩邊都沒有就留空，不估、不補。
    日期要對得上：證交所的全市場行情比櫃買晚約一天公布（2026-12-30 查到，同一時間上市還是前一個交易日），
    所以先看手上資料裡最新的交易日（官方各列的 date 欄、選股名單的日 K 最後一根），只採用日期等於它的數字；
    官方那一列是前一天的就不拿來充當今天，改用日 K 最後一根（日期也要對）；都對不上就留空。
    沒有日期可比的（舊資料、少了日期欄）照舊採用。"""
    if df is None or df.empty:
        return df
    official: dict[str, tuple[float | None, float | None, str | None]] = {}
    if day is not None and not day.empty and "code" in day:
        none = [None] * len(day)
        vols = day["volume"] if "volume" in day else none
        vals = day["value"] if "value" in day else none
        dates = day["date"] if "date" in day else none
        for code, v, a, d in zip(day["code"], vols, vals, dates):
            official[str(code)] = (_num(v), _num(a), d if isinstance(d, str) and d else None)
    hist = hist or {}
    known = [d for _, _, d in official.values() if d]
    known += [_bar_date(hist.get(c)) for c in df["代號"] if hist.get(c) is not None]
    on = max((d for d in known if d), default=None)       # 手上資料裡最新的交易日＝「今天」
    lots: list[int | None] = []
    amt: list[float | None] = []
    for code in df["代號"]:
        shares, value, d = official.get(str(code), (None, None, None))
        if on and d and d != on:
            shares = value = None                           # 官方這一列是前一天的：不當今天的成交量用
        if shares is None:
            h = hist.get(code)
            hd = _bar_date(h) if h is not None else None
            if h is not None and len(h) and "volume" in h and not (on and hd and hd != on):
                shares = _num(h["volume"].iloc[-1])
                close = _num(h["close"].iloc[-1]) if "close" in h else None
                if value is None and shares is not None and close is not None:
                    value = shares * close
        lots.append(None if shares is None else int(round(shares / 1000)))
        amt.append(None if value is None else round(value / 1e8, 2))
    out = df.copy()
    out[VOLUME_COLUMNS[0]] = pd.Series(lots, index=out.index, dtype=object)       # object：缺值留 None，markdown 不會印成 nan／12345.0
    out[VOLUME_COLUMNS[1]] = pd.Series(amt, index=out.index, dtype=object)
    return out


def apply_group_surge(cands: list[Candidate], groups: list[dict], conf: dict | None = None) -> list[str]:
    """把拉升族群（group_surge.detect／detect_pcts 的結果，已去重、檔數多的在前）標到候選股上，回傳領漲股代號。
    只有「自己也漲 ≥ 門檻」的成員（group 裡 up＝True）才標 surge_n；同一檔在多個族群時取拉升檔數最多的。
    領漲股＝最強族群（第一個）的成員，依漲幅、量比由高到低。關閉（enabled＝False）時什麼都不標、回傳空清單。"""
    conf = boost_conf(conf)
    if not conf.get("enabled", True):
        return []
    by_code = {c.code: c for c in cands}
    leaders: list[str] = []
    for gi, g in enumerate(groups):
        up = [by_code[m["code"]] for m in g["members"] if m.get("up") and m["code"] in by_code]
        for c in up:
            if c.surge_n < g["n_up"]:
                c.surge_n, c.surge_theme = g["n_up"], g["theme"]
        if gi == 0 and up:
            leaders = [c.code for c in sorted(up, key=lambda c: (-(c.pct or 0), -(c.ratio or 0)))]
    return leaders


def themes_of(themes: dict[str, list]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for theme, codes in themes.items():
        for c in map(str, codes):
            out.setdefault(c, []).append(theme)
    return out


HIKE_KIND = {"漲價信": "漲價信", "✅": "漲價", "族群": "族群漲價"}


def hike_alert_message(r: dict) -> str:
    """「漲價＋資金湧入」即時提醒：只放代號、漲幅、量能步調、股票期貨與漲價類型；不附新聞標題（選股機器人不放新聞，使用者 2026-12-03）。"""
    fut = {"無": "無股票期貨", "未知": "股票期貨未知"}.get(r["股票期貨"], f"股票期貨 {r['股票期貨']}")
    kind = HIKE_KIND.get(r.get("漲價"), "漲價")
    return f"🎯 漲價＋資金湧入：{r['代號']} {r['名稱']} {r['漲跌%']:+.2f}% 步調{r['量比']}倍｜{fut}｜{kind}"


def picks_message(df: pd.DataFrame, title: str, n: int = 5) -> str:
    lines = [title]
    for r in df.head(n).to_dict("records"):
        fut = {"無": "無股期", "未知": "股期未知"}.get(r["股票期貨"], f"股期{r['股票期貨']}")
        pct = "" if r["漲跌%"] is None else f"{r['漲跌%']:+.1f}% "
        warn = r.get("警示")
        warn = warn if isinstance(warn, str) else ""
        lines.append(f"・{r['代號']} {r['名稱']} {pct}{fut}｜{r['理由']}" + (f" ⚠{warn}" if warn else ""))
    return "\n".join(lines)


# ---------- 大跌日逆勢榜（只列名單供觀察，不影響上面的分數；要不要加分先回測） ----------
# 2026-11-25 加權指數 −4.80%，逆勢收紅的個股至少有三種來源：獲利兌現（金像電、川湖）、事件／內需輪動（資安股漲停）、
# 反彈後沒回吐。三種的持續性不同，所以名單要附「類型」，不要混在一起加分。

WEAK_DAY_PCT = -2.0     # 加權指數跌幅達這個門檻 → 大跌日
LIMIT_UP_PCT = 9.4      # 漲幅達這個值視為漲停（一般股 ±10%）
HELD_PCT = 5.0          # 前一天漲幅達這個值、大跌日還沒回吐 → 守住前日漲幅
MIN_VALUE = 3e8         # 成交值至少 3 億元（太小的沒有參考性，也不好進出）
MIN_YOY = 20.0          # 最新月營收年增達這個值 → 營收有成長（獲利兌現型候選）

TYPE_REV = "營收有成長"
TYPE_LIMIT_REV = "漲停・營收有成長"
TYPE_LIMIT = "漲停・營收沒跟上（輪動？）"
TYPE_OTHER = "營收未達標／無資料"
WEAK_DAY_COLUMNS = ["代號", "名稱", "漲跌%", "相對大盤(pp)", "前日漲跌%", "量比", "成交(億)", "法人(億)",
                    "月營收年增%", "類型", "備註", "族群"]


def _num(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def is_weak_day(idx_pct, thr: float = WEAK_DAY_PCT) -> bool:
    """大跌日：加權指數當天跌幅達門檻（抓不到指數就當不是，不要亂列名單）。"""
    v = _num(idx_pct)
    return v is not None and v <= thr


def weak_day_leaders(day: pd.DataFrame, idx_pct: float, prev_pct: dict | None = None, ratio: dict | None = None,
                     inst: dict | None = None, revenue: dict | None = None, alerts: dict | None = None,
                     themes: dict | None = None, min_value: float = MIN_VALUE, min_yoy: float = MIN_YOY,
                     top: int = 30) -> pd.DataFrame:
    """大跌日逆勢榜：收紅，或跌幅不到大盤一半（抗跌）、成交值夠大的一般股（4 碼，不含 ETF、權證、特別股）。

    day     全市場日行情（code、name、pct、value〔元〕）
    prev_pct／ratio／inst  {代號: 前一天漲跌%／量比／外資＋投信買超億元}，沒有的欄位留空
    revenue {代號: {"yoy": 最新月營收年增%}}（tw_daily.load_revenue）　alerts {代號: [處置／注意說明]}
    排序：營收有成長的在前，其次相對大盤強度、成交值。每檔附類型與備註，不評分。"""
    idx = _num(idx_pct)
    if day is None or day.empty or idx is None:
        return pd.DataFrame(columns=WEAK_DAY_COLUMNS)
    prev_pct, ratio, inst = prev_pct or {}, ratio or {}, inst or {}
    revenue, alerts, themes = revenue or {}, alerts or {}, themes or {}
    half = idx / 2
    rows = []
    for r in day.itertuples():
        code = str(r.code)
        if not (code.isdigit() and len(code) == 4) or code.startswith("0"):
            continue
        pct, value = _num(getattr(r, "pct", None)), _num(getattr(r, "value", None))
        if pct is None or value is None or value < min_value:
            continue
        if not (pct > 0 or pct >= half):          # 收紅，或跌幅不到大盤的一半
            continue
        yoy = _num((revenue.get(code) or {}).get("yoy"))
        strong_rev = yoy is not None and yoy >= min_yoy
        limit_up = pct >= LIMIT_UP_PCT
        kind = (TYPE_LIMIT_REV if strong_rev else TYPE_LIMIT) if limit_up else (TYPE_REV if strong_rev else TYPE_OTHER)
        prev = _num(prev_pct.get(code))
        notes = []
        if prev is not None and prev >= HELD_PCT and pct >= 0:
            notes.append("守住前日漲幅")
        ratio_v = _num(ratio.get(code))
        if ratio_v is not None and ratio_v >= 1.5:
            notes.append(f"量{ratio_v:.1f}倍")
        inst_v = _num(inst.get(code))
        if inst_v is not None and inst_v >= 1:
            notes.append(f"法人買{inst_v:.0f}億")
        if alerts.get(code):
            notes.append("⚠" + "、".join(alerts[code]))
        rows.append({
            "代號": code, "名稱": getattr(r, "name", "") or code, "漲跌%": round(pct, 2),
            "相對大盤(pp)": round(pct - idx, 2),
            "前日漲跌%": None if prev is None else round(prev, 2),
            "量比": None if ratio_v is None else round(ratio_v, 2),
            "成交(億)": round(value / 1e8, 1),
            "法人(億)": None if inst_v is None else round(inst_v, 1),
            "月營收年增%": None if yoy is None else round(yoy, 1),
            "類型": kind, "備註": "　".join(notes), "族群": "、".join((themes.get(code) or [])[:3]),
            "_rank": (0 if strong_rev else 1, -(pct - idx), -value),
        })
    if not rows:
        return pd.DataFrame(columns=WEAK_DAY_COLUMNS)
    rows.sort(key=lambda x: x["_rank"])
    return pd.DataFrame(rows).drop(columns="_rank").head(top).reset_index(drop=True)[WEAK_DAY_COLUMNS]
