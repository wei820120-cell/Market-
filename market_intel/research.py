"""題材研究員：一出現新題材，就用 AI＋網路搜尋研究整條供應鏈。

流程
1. 找題材：股癌等頻道新貼文、當天重點新聞（AI 判斷哪些是「還沒研究過的新題材」），或你在 Telegram 傳「研究 XXX」
2. 研究：Claude 搜尋網路，寫出供應鏈報告（是什麼、為什麼現在、上中下游、台股受惠／受傷、時間軸、風險、來源）
3. 整理：再擷取成結構化資料；台股代號逐一和上市櫃清單比對，不存在的剔除，並標上一般／小型股票期貨
4. 輸出：報告存到 research/、推播摘要；受惠股自動加入族群監控（research/auto_themes.yaml）

研究結果是 AI 產出，可能有錯，僅供參考。
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta

import yaml

from . import ai, config, events
from .fetchers import stock_futures
from .utils import ROOT, now_tw

log = logging.getLogger(__name__)

RESEARCH_DIR = ROOT / "research"
INDEX_PATH = RESEARCH_DIR / "index.json"
AUTO_THEMES_PATH = RESEARCH_DIR / "auto_themes.yaml"
INBOX_DIR = ROOT / "state" / "inbox"
QUEUE_DIR = ROOT / "state" / "research_queue"  # 資金流入但還沒研究過的題材，等有 API 金鑰時研究
RELATED_PATH = ROOT / "state" / "research_related.json"  # 被視為「同一事件」而略過的後續新聞（既有研究的後續報導）
PENDING_DIR = RESEARCH_DIR / "pending"  # 已寫好、等待發布的研究（JSON：REPORT_SCHEMA 欄位＋report＋trigger）
ENTRY_PATH = RESEARCH_DIR / "entry_prices.json"  # 發布研究當下記錄的個股價格與加權指數（研究成績單用）
EVIDENCE_LEVELS = ("官方公告", "數據報告", "媒體報導", "社群傳聞")  # 研究的證據等級（最強來源）：公司／政府公告、海關／TrendForce 等數據、主流媒體、個人與社群說法

SYSTEM = """你是台股產業研究員，專門把一個新題材拆解成完整的供應鏈地圖，給做波段的投資人參考。
原則：
- 一律使用繁體中文。
- 先用網路搜尋查證，優先引用公司公告、法說會、產業研究機構（TrendForce、DIGITIMES 等）與主要財經媒體。
- 台股公司一定要寫「代號 名稱」，只寫你確定是台灣上市櫃的公司；不確定的寫「（待確認）」，不要猜代號。
- 分清楚「已證實」（公司公告、法說會、出貨數據）和「傳聞」（媒體消息、券商推測、社群）。
- 同一家公司可能同時受惠與受傷（例如新技術取代舊材料），要講清楚。
- 受惠／受傷／中性的標法：『受傷』只用在成本上升、需求被取代或失去訂單的公司；搶同一份訂單的同業（競爭者）標『中性』並在角色寫『競爭者』；
  沒有證據顯示與這個題材有供貨關係的產業相關公司，標『中性』並寫『產業相關，供貨關係待確認』，不要標『受惠』（受惠股會被自動加進族群監控）。
- 思考方法（先垂直再水平）：垂直＝把題材放回完整產業鏈，由上游到下游排出因果順序，標出瓶頸在哪一段；水平＝同一個載體上還放了什麼，相鄰的零組件與技術會對它造成什麼推進力或限制。
- 再做思辯：慣性（交期延遲或缺貨→往上游找供給瓶頸；技術升級→往下游找有能力承接與認證的公司）→痛點（要解決什麼；最快的解法通常是擴產，也可能是替代、轉單、漲價）→限制（建廠週期、設備交期、資金、認證時間、原料，不能硬打破）。
- 檢查「擴產」有沒有真的發生：誰有資本支出與投產時點；誰稼動已滿載卻沒有擴廠（那就不能期待明年緩解）；上游材料有沒有跟著擴；產能是否被單一客戶專供；設計產能不等於可出貨。
- 公司的一方說法與分析報告的預估，要和獨立數據（海關、TrendForce、月營收、資本支出公告、設備訂單）分開寫；只有單一來源就明說。
- 不給買賣建議，只做產業與供應鏈分析。"""

# ---------- 利空題材研究（2026-12-23 使用者：研究組要有利空題材研究）----------
# 方向只靠題材名稱：以「利空：」開頭＝研究誰會受傷（空方）。佇列、Telegram 指令、待發布檔都不用另外帶欄位，
# 報告、索引、日報、推播的每個地方也直接看得出來。一般題材（誰受惠）的提示、存檔、監控一律照舊。
BEARISH_PREFIX = "利空："

BEARISH_SYSTEM = """

這次是「利空題材」研究（題材名稱以「利空：」開頭）：要找出誰會因為這件事變差，而不是誰受惠。
- 先講利空怎麼傳導：需求下滑、報價下跌、庫存去化、成本上升、法規或關稅限制、被取代、失去訂單，是哪一種、從哪一段開始、多久會反映到營收與毛利。
- 受傷的公司要寫「代號 名稱」、受傷的機制與幅度（有數字就寫數字），impact 標『受傷』；因為這件事相對受惠的公司（買方、替代方案、拿到轉單的競爭者）標『受惠』，沒有證據的標『中性』。
- 證據要比一般題材更嚴：只有公司公告、法說會、海關／TrendForce 等數據能寫「已證實」；單一媒體或社群說法一律標「傳聞」。
- 一定要寫反方觀點：利空是不是已經反映在股價與評價、是不是只影響一季、有沒有被誤判的可能。
- 不給放空建議，只做產業與供應鏈分析。"""

BEARISH_PROMPT = "【利空研究】請聚焦在「誰會受傷、為什麼、什麼時候反映在財報」；受傷的台股公司要列完整，受惠的只列有明確證據的。\n\n"


def is_bearish(topic: str | None) -> bool:
    """題材名稱以「利空：」（半形冒號也算）開頭＝利空題材研究。"""
    return str(topic or "").strip().startswith(("利空：", "利空:"))


def bearish_core(topic: str | None) -> str:
    """去掉前面的「利空：」（半形冒號、冒號後的空白也算）：給訊息標題用。"""
    return re.sub(r"^利空[：:]\s*", "", str(topic or "").strip())


def bearish_topic(name: str) -> str:
    """題材名稱 → 利空題材名稱，前綴統一用全形冒號（已經是利空題材就只是統一格式，再套一次也一樣）：
    「記憶體跌價」→「利空：記憶體跌價」、「利空:記憶體跌價」→「利空：記憶體跌價」。"""
    return f"{BEARISH_PREFIX}{bearish_core(name)}"


REPORT_TEMPLATE = """請研究這個題材：「{topic}」

觸發來源（可能是新聞或社群貼文，僅供理解背景）：
{trigger}

{knowledge}

請寫一份研究報告（Markdown），包含：
# {topic}
## 一句話重點
## 這是什麼？為什麼現在？
（技術或產品是什麼、解決什麼問題、這次被討論的契機）
## 技術細項（要像產業懶人包一樣具體）
- 規格比較表：關鍵材料／產品的規格數字比較（例如 PCB 材料的 Dk、Df、Tg、成本；光模組的速率、功耗、雷射種類），附單位與數值範圍
- 世代演進：每一代的組成、關鍵規格、典型應用（例如 FR-4 → 改性 PPO → M8 → M9 → 無布 HC／Hybrid PTFE）
- 關鍵概念解說：2～4 個讀者一定要懂的技術問題（例如「為什麼要拿掉玻纖布：Glass Weave Effect」），每個寫 3～5 點，講原因、影響、代價
- 結論：怎麼判斷誰勝出（不是單看一個規格，而是性能、成本、良率、量產可行性的平衡）
## 細項產業與供應鏈地圖
（把題材拆成細項產業，由上游到下游排列。例如「被動元件」拆成：上游材料（陶瓷粉、電極漿料）→ MLCC → 晶片電阻 → 電感 → 鉭質／鋁質電容 → 通路。
每個細項產業寫：這段做什麼、現在的景氣與報價（漲價、缺貨、稼動率）、全球主要廠商、台股公司（代號 名稱：在這個細項的角色、受惠或受傷、理由）。
同一家公司橫跨多個細項時，放在營收占比最高或受惠最大的那一項。）
## 痛點、限制與擴產檢核
（先用一行寫出產業鏈因果與瓶頸位置，例如「T-glass 玻纖布 → ABF 載板 → 先進封裝 → AI 加速器；瓶頸在載板與玻纖布」；
再寫同一載體上相鄰零組件對它的推進力或限制（水平）；再依「慣性→痛點→限制」說明：缺貨或升級的反射動作往哪一段找、最快的解法是什麼、卡在建廠週期／設備交期／資金／認證的哪一項。
最後用表格逐家檢核：公司｜瓶頸環節｜現況稼動｜擴產與資本支出｜投產或放量時點｜主要限制｜證據等級（官方公告／數據報告／媒體報導／社群傳聞）。
特別標出「稼動滿載但沒擴廠」「擴產但上游材料沒擴」「產能被單一客戶專供」「設計產能不等於可出貨」。）
## 受惠與受傷總表
## 時間軸與催化劑
（何時量產、何時放量、接下來要看的事件）
## 風險與反方觀點
## 已證實 vs 傳聞
## 資料來源
（列出標題與網址）"""

REPORT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["topic", "one_line", "status", "horizon", "layers", "keywords", "catalysts", "risks",
                 "spec_tables", "evolution", "concepts", "conclusion", "sources"],
    "properties": {
        "topic": {"type": "string"},
        "one_line": {"type": "string"},
        "status": {"type": "string", "enum": ["已證實", "傳聞", "混合"]},
        "evidence": {"type": "string", "enum": list(EVIDENCE_LEVELS)},     # 選填：這份研究最主要的證據來源等級
        "horizon": {"type": "string", "enum": ["短期（3個月內）", "中期（3-12個月）", "長期（1年以上）"]},
        "layers": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["layer", "description", "global_players", "tw_stocks"],
                "properties": {
                    "layer": {"type": "string"},
                    "description": {"type": "string"},
                    "global_players": {"type": "array", "items": {"type": "string"}},
                    "tw_stocks": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["code", "name", "role", "impact"],
                            "properties": {
                                "code": {"type": "string"},
                                "name": {"type": "string"},
                                "role": {"type": "string"},
                                "impact": {"type": "string", "enum": ["受惠", "受傷", "中性"]},
                            },
                        },
                    },
                },
            },
        },
        "keywords": {"type": "array", "items": {"type": "string"}},
        "catalysts": {"type": "array", "items": {"type": "string"}},
        "risks": {"type": "array", "items": {"type": "string"}},
        "spec_tables": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "columns", "rows", "note"],
                "properties": {
                    "title": {"type": "string"},
                    "columns": {"type": "array", "items": {"type": "string"}},
                    "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
                    "note": {"type": "string"},
                },
            },
        },
        "evolution": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "composition", "spec", "application"],
                "properties": {"name": {"type": "string"}, "composition": {"type": "string"},
                               "spec": {"type": "string"}, "application": {"type": "string"}},
            },
        },
        "concepts": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "points"],
                "properties": {"title": {"type": "string"}, "points": {"type": "array", "items": {"type": "string"}}},
            },
        },
        "conclusion": {"type": "array", "items": {"type": "string"}},
        "sources": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "url"],
                "properties": {"title": {"type": "string"}, "url": {"type": "string"}},
            },
        },
    },
}

EXTRACT_INSTRUCTION = """把下面這份研究報告整理成 JSON。
- layers 依報告的細項產業分層，由上游到下游（layer 寫細項產業名稱，description 寫這段的景氣與報價）；
  tw_stocks 只放報告中明確寫出代號的台股，代號只要數字（例如 "2383"），同一檔只放一次。
- spec_tables：報告裡的規格比較表，原樣搬過來（columns 是欄名，rows 每列是字串陣列，數字帶單位）。
- evolution：世代演進，由舊到新；concepts：關鍵概念解說，每個 3～5 點；conclusion：結論 3～6 點。
- keywords 放 5-15 個之後在新聞中辨識這個題材用的關鍵字（中英文都可，例如 M9、石英布、Q布、Low-Dk）。
- 報告裡的「擴產與稼動檢核」表也放進 spec_tables；concepts 優先放「產業鏈因果（垂直）」「相關推進力（水平）」「慣性、痛點與限制（思辯）」這幾組（報告有寫才放）。
- 報告沒寫的欄位給空陣列，不要自己補。"""

TOPICS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["topics"],
    "properties": {
        "topics": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["topic", "reason", "importance"],
                "properties": {
                    "topic": {"type": "string"},
                    "reason": {"type": "string"},
                    "importance": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
                },
            },
        }
    },
}

TOPICS_INSTRUCTION = """以下是今天的新聞標題與產業社群貼文。請找出值得深入研究的「投資題材」：
有產業或供應鏈意義的技術、產品、材料、規格、政策或報價變化（例如「玻纖布 Q布缺貨」「1.6T 光模組」「CoWoP」「HBM4」），
不要列單一公司的一般新聞、大盤行情或人事消息。
漲價類只留供應鏈上的：原料、零組件、代工與運價報價，以及資金流入的族群有沒有帶動漲價的線索；
餐飲、飲料、零售、票價、民生規費這類消費端漲價（例如手搖飲、連鎖餐廳調價）跟供應鏈無關，不要列。
已經研究過或已在追蹤的題材如下，相同或高度重疊的不要再列：
{known}
每個題材用簡短名稱（10 字內），附上為什麼值得研究，importance 1-5（5 = 可能影響多家台股、具波段機會）。最多列 5 個，沒有就回傳空陣列。"""


# ---------- 研究索引 ----------

def data_dir():
    """每份研究的結構化資料（供應鏈分層），題材卡畫圖用。"""
    return RESEARCH_DIR / "data"



def load_index() -> dict:
    if INDEX_PATH.exists():
        try:
            return json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    return {}


def save_index(index: dict) -> None:
    RESEARCH_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def slug(topic: str) -> str:
    s = re.sub(r"[\\/:*?\"<>|\s]+", "-", topic.strip()).strip("-")
    return s[:40] or "topic"


def recently_researched(topic: str, index: dict, days: int = 14) -> bool:
    key = topic.strip().lower()
    cutoff = (now_tw() - timedelta(days=days)).strftime("%Y-%m-%d")
    for name, meta in index.items():
        if is_bearish(name) != is_bearish(topic):      # 利空研究和一般研究各算各的：研究過利多不擋利空，反過來也一樣
            continue
        if (name.lower() == key or key in name.lower() or name.lower() in key) and meta.get("date", "") >= cutoff:
            return True
    return False


def relevant_knowledge(topic: str, index: dict, max_chars: int = 12000) -> str:
    """把研究庫裡和這個題材相關的筆記附進提示，讓新研究建立在既有知識上。"""
    words = {w.lower() for w in re.findall(r"[A-Za-z0-9.]+|[一-鿿]{2,}", topic)}
    picked = []
    for name, meta in index.items():
        kws = {k.lower() for k in meta.get("keywords", [])} | {name.lower()}
        if words & kws or any(w in k for w in words for k in kws):
            path = RESEARCH_DIR / meta.get("file", "")
            if path.exists():
                picked.append(path.read_text(encoding="utf-8"))
    if not picked:
        return ""
    body = "\n\n---\n\n".join(picked)[:max_chars]
    return f"研究庫中相關的既有筆記（可參考、補充或修正）：\n<knowledge>\n{body}\n</knowledge>"


# ---------- 驗證台股代號、標股期 ----------

def validate_layers(data: dict, listings: dict, futures: dict) -> tuple[list[dict], list[str]]:
    """逐一核對代號是否為上市櫃公司；名稱以官方清單為準。回傳（整理後的分層, 被剔除的項目）。"""
    dropped: list[str] = []
    layers = []
    for layer in data.get("layers", []):
        stocks = []
        for s in layer.get("tw_stocks", []):
            code = re.sub(r"\D", "", str(s.get("code", "")))[:6]
            info = listings.get(code) if code else None
            if not info:
                dropped.append(f"{s.get('code')} {s.get('name')}")
                continue
            stocks.append({
                "code": code,
                "name": info.get("name") or s.get("name", ""),
                "ai_name": s.get("name", ""),
                "role": s.get("role", ""),
                "impact": s.get("impact", "中性"),
                "futures": stock_futures.label(futures.get(code)) if futures else "未知",
            })
        layers.append({**layer, "tw_stocks": stocks})
    return layers, dropped


# ---------- 輸出 ----------

def render_markdown(data: dict, layers: list[dict], dropped: list[str], report: str, trigger: str,
                    usage: ai.Usage) -> str:
    lines = [
        f"# 題材研究：{data.get('topic')}",
        "",
        f"> 🤖 AI 研究（{now_tw():%Y-%m-%d %H:%M}），僅供參考，台股代號已和上市櫃清單核對。",
        f"> 狀態：**{data.get('status')}**｜時間軸：**{data.get('horizon')}**",
        "",
        f"**一句話**：{data.get('one_line')}",
        "",
        "## 台股供應鏈總表",
        "",
        "| 環節 | 代號 | 名稱 | 角色 | 影響 | 股票期貨 |",
        "|---|---|---|---|---|---|",
    ]
    for layer in layers:
        for s in layer["tw_stocks"]:
            lines.append(f"| {layer['layer']} | {s['code']} | {s['name']} | {s['role']} | {s['impact']} | {s['futures']} |")
    if dropped:
        lines += ["", f"_以下 AI 列出的代號不在上市櫃清單，已剔除：{'、'.join(dropped)}_"]
    if trigger:
        lines += ["", "<details><summary>觸發來源</summary>", "", trigger[:2000], "", "</details>"]
    lines += ["", "---", "", report]
    if usage.calls:
        lines += ["", "---", f"_用量：輸入 {usage.input_tokens:,} tokens、輸出 {usage.output_tokens:,} tokens、"
                             f"網路搜尋 {usage.web_searches} 次，約 US${usage.usd():.2f}_"]
    return "\n".join(lines) + "\n"


def summary_message(data: dict, layers: list[dict], url: str) -> str:
    bearish = is_bearish(data.get("topic"))
    title = f"🔻 利空題材研究：{bearish_core(data.get('topic'))}" if bearish else f"🔬 題材研究：{data.get('topic')}"
    lines = [title, f"{data.get('status')}｜{data.get('horizon')}", "", data.get("one_line", ""), ""]
    for layer in layers:
        gain = [s for s in layer["tw_stocks"] if s["impact"] == "受惠"]
        hurt = [s for s in layer["tw_stocks"] if s["impact"] == "受傷"]
        if not gain and not hurt:
            continue
        lines.append(f"【{layer['layer']}】")
        # 利空題材：受傷的是主角（最多 6 檔排前面），相對受惠的只列 3 檔；一般題材照舊
        for mark, group, n in ((("▼", hurt, 6), ("▲", gain, 3)) if bearish else (("▲", gain, 6), ("▼", hurt, 3))):
            for s in group[:n]:
                fut = "" if s["futures"] in ("無", "未知") else f"｜股期 {s['futures']}"
                lines.append(f"  {mark} {s['code']} {s['name']}：{s['role'][:40]}{fut}")
    if data.get("catalysts"):
        lines += ["", "📅 催化劑：" + "；".join(data["catalysts"][:3])]
    if data.get("risks"):
        lines.append("⚠️ 風險：" + "；".join(data["risks"][:3]))
    lines += ["", "🤖 AI 研究，僅供參考", url]
    return "\n".join(lines)


def report_url(fname: str) -> str:
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        return str(RESEARCH_DIR / fname)
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    return f"{server}/{repo}/blob/main/research/{fname}"


def update_auto_themes(topic: str, layers: list[dict], keywords: list[str]) -> None:
    """受惠股加入族群監控，關鍵字加入頻道／新聞的族群對應。"""
    data = {}
    if AUTO_THEMES_PATH.exists():
        data = yaml.safe_load(AUTO_THEMES_PATH.read_text(encoding="utf-8")) or {}
    data.setdefault("tw", {})
    data.setdefault("topic_themes", {})
    name = f"研究:{topic}"[:20]
    codes = list(dict.fromkeys(s["code"] for layer in layers for s in layer["tw_stocks"] if s["impact"] == "受惠"))
    if codes:
        data["tw"][name] = codes
        for kw in keywords[:15]:
            if len(kw) >= 2:
                data["topic_themes"].setdefault(kw, [])
                if name not in data["topic_themes"][kw]:
                    data["topic_themes"][kw].append(name)
    RESEARCH_DIR.mkdir(parents=True, exist_ok=True)
    AUTO_THEMES_PATH.write_text(
        "# 題材研究員自動產生：研究過的題材的受惠股（族群監控）與辨識關鍵字。可手動修改或刪除。\n"
        + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


# ---------- 主流程 ----------

def _save_report(topic: str, data: dict, report: str, trigger: str, listings: dict, futures: dict,
                 usage: ai.Usage, auto: bool) -> dict:
    """核對代號、存報告、更新索引與族群監控，回傳 {data, layers, file, message}。"""
    data["topic"] = topic  # 一律用佇列／指令的題材名稱，模型改寫的名稱會讓索引、檔名與推播對不上
    layers, dropped = validate_layers(data, listings, futures)
    fname = f"{now_tw():%Y-%m-%d}-{slug(topic)}.md"
    RESEARCH_DIR.mkdir(parents=True, exist_ok=True)
    (RESEARCH_DIR / fname).write_text(render_markdown(data, layers, dropped, report, trigger, usage), encoding="utf-8")
    index = load_index()
    bearish = is_bearish(topic)
    # codes＝做多這一側會用到的成分（題材監控、B 帳題材優先、量增價未漲…都讀它）；利空題材不放：受傷的股票不能變成「題材成分」被優先做多，
    # 研究判定受傷的記在 hurt_codes（AI 判斷放空的研究背景、研究完成的可放空名單、B 帳空單優先都讀這個）。一般題材 codes 照舊放全部。
    index[topic] = {"file": fname, "date": f"{now_tw():%Y-%m-%d}", "keywords": data.get("keywords", []),
                    "codes": [] if bearish else [s["code"] for layer in layers for s in layer["tw_stocks"]],
                    "status": data.get("status"), "usd": round(usage.usd(), 3), "auto": auto}
    hurt = list(dict.fromkeys(s["code"] for layer in layers for s in layer["tw_stocks"] if s["impact"] == "受傷"))
    if hurt:
        index[topic]["hurt_codes"] = hurt
    if bearish:
        index[topic]["direction"] = "利空"
    if data.get("evidence") in EVIDENCE_LEVELS:
        index[topic]["evidence"] = data["evidence"]
    save_index(index)
    if not bearish:      # 利空題材的受惠股只是「相對受惠」，不加進族群監控（監控會多出推播）
        update_auto_themes(topic, layers, data.get("keywords", []))
    qfile = QUEUE_DIR / f"{slug(topic)}.json"
    try:
        depth = int(json.loads(qfile.read_text(encoding="utf-8")).get("depth", 0))
    except (OSError, ValueError):
        depth = 0
    qfile.unlink(missing_ok=True)  # 研究完成就移出佇列
    data_dir().mkdir(parents=True, exist_ok=True)
    keep = ("topic", "one_line", "status", "horizon", "keywords", "catalysts", "risks", "spec_tables", "evolution",
            "concepts", "conclusion", "sources")
    if data.get("evidence") in EVIDENCE_LEVELS:
        keep = keep + ("evidence",)
    (data_dir() / f"{slug(topic)}.json").write_text(json.dumps(
        {**{k: data.get(k) for k in keep}, "layers": [
            {"layer": l.get("layer"), "description": l.get("description", ""),
             "global_players": l.get("global_players", []),
             "tw_stocks": [{k: s[k] for k in ("code", "name", "role", "impact")} for s in l["tw_stocks"]]}
            for l in layers]}, ensure_ascii=False, indent=1), encoding="utf-8")
    try:  # 連動預研：看到 A 就把 B、C 和上下游先排進研究；失敗不影響這份研究（利空題材不預研：預研排的是受惠股，會多出沒人要的研究工作）
        from . import prefetch
        if not bearish:
            prefetch.expand(topic, layers, listings, depth=depth)
    except Exception as e:  # noqa: BLE001
        log.warning("連動預研失敗：%s", e)
    return {"data": data, "layers": layers, "file": fname,
            "message": summary_message(data, layers, report_url(fname))}


def research_topic(topic: str, trigger: str, listings: dict, futures: dict, auto: bool = False) -> dict:
    """研究一個題材，存檔並回傳 {data, layers, file, message}。失敗時丟出 ai.AIUnavailable。"""
    ai.check_budget()
    usage = ai.research_usage()
    prompt = REPORT_TEMPLATE.format(topic=topic, trigger=trigger[:3000] or "（手動指定）",
                                    knowledge=relevant_knowledge(topic, load_index()))
    system = SYSTEM
    if is_bearish(topic):      # 利空題材：換成「誰受傷」的研究提示；一般題材的提示一個字都沒動
        system, prompt = SYSTEM + BEARISH_SYSTEM, BEARISH_PROMPT + prompt
    log.info("開始研究題材：%s", topic)
    try:
        report = ai.web_research(system, prompt, usage)
        data = ai.extract_json(EXTRACT_INSTRUCTION, report, REPORT_SCHEMA, usage)
    finally:
        if usage.calls:
            ai.record_usage(usage, topic)
    out = _save_report(topic, data, report, trigger, listings, futures, usage, auto)
    log.info("研究完成：%s（約 US$%.2f）", out["file"], usage.usd())
    return out


def record_entry_prices(topic: str, layers: list[dict], listings: dict, fetch=None, now: datetime | None = None) -> dict | None:
    """發布研究當下，記下這份研究點名的個股最新價與加權指數（research/entry_prices.json），成績單用它當基準價。

    失敗（抓不到價格）就略過，不影響發布。fetch(symbols) → {符號: 日K DataFrame}，預設用 Yahoo；測試時給假的。
    """
    from .fetchers import yahoo
    codes = sorted({s["code"] for layer in layers for s in layer.get("tw_stocks", []) if s.get("code")})
    if not codes:
        return None
    fetch = fetch or (lambda syms: yahoo.fetch_many(syms, range_="5d"))
    syms = {c: yahoo.yahoo_symbol(c, (listings.get(c) or {}).get("market")) for c in codes}
    try:
        hist = fetch(list(syms.values()) + ["^TWII"])
    except Exception as e:  # noqa: BLE001
        log.warning("記錄研究基準價失敗：%s", e)
        return None

    def last(sym):
        df = hist.get(sym)
        return round(float(df["close"].dropna().iloc[-1]), 2) if df is not None and not df.empty and not df["close"].dropna().empty else None

    px = {c: v for c, sym in syms.items() if (v := last(sym)) is not None}
    if not px:
        return None
    rec = {"asof": (now or now_tw()).isoformat(timespec="seconds"), "bench": last("^TWII"), "px": px}
    try:
        data = json.loads(ENTRY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[topic] = rec
    ENTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    ENTRY_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return rec


PUBLISHED_PATH = ROOT / "state" / "published_pending.json"


def publish_pending(listings: dict, futures: dict) -> list[dict]:
    """發布 research/pending/ 裡已寫好的研究（不需要 API 金鑰），發布後刪除該檔。

    研究檔可能從開發分支複製過來，同一份內容（依雜湊）只發布一次。
    """
    import hashlib
    published = json.loads(PUBLISHED_PATH.read_text(encoding="utf-8")) if PUBLISHED_PATH.exists() else []
    outs = []
    for p in sorted(PENDING_DIR.glob("*.json")) if PENDING_DIR.exists() else []:
        digest = hashlib.sha1(p.read_bytes()).hexdigest()
        if digest in published:
            p.unlink()
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            report, trigger = d.pop("report", ""), d.pop("trigger", "")
            outs.append(_save_report(d["topic"], d, report, trigger, listings, futures, ai.Usage(), False))
        except (ValueError, KeyError) as e:
            log.warning("待發布研究 %s 格式錯誤：%s", p.name, e)
            continue
        p.unlink()
        published = (published + [digest])[-200:]
        PUBLISHED_PATH.parent.mkdir(parents=True, exist_ok=True)
        PUBLISHED_PATH.write_text(json.dumps(published), encoding="utf-8")
    return outs


def detect_topics(texts: list[str]) -> list[dict]:
    """從新聞標題／貼文找出還沒研究過的新題材（依重要性排序）。"""
    if not texts:
        return []
    ai.check_budget()
    index = load_index()
    known = sorted(set(index) | set((config.themes().get("tw") or {}).keys()))
    usage = ai.Usage()
    try:
        out = ai.extract_json(TOPICS_INSTRUCTION.format(known="、".join(known) or "（無）"),
                              "\n".join(f"- {t[:300]}" for t in texts[:120]), TOPICS_SCHEMA, usage, "detect")
    finally:
        if usage.calls:
            ai.record_usage(usage, "題材偵測")
    topics = [t for t in out.get("topics", []) if not recently_researched(t["topic"], index)]
    return sorted(topics, key=lambda t: t["importance"], reverse=True)


def researched_today() -> int:
    today = f"{now_tw():%Y-%m-%d}"
    return sum(1 for meta in load_index().values() if meta.get("date") == today and meta.get("auto"))


# ---------- 頻道貼文收件匣（channels 寫入、research 處理） ----------

def add_to_inbox(channel: str, post_id: int, text: str, url: str) -> None:
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    (INBOX_DIR / f"{channel}-{post_id}.json").write_text(
        json.dumps({"channel": channel, "text": text, "url": url}, ensure_ascii=False), encoding="utf-8")


def read_inbox() -> list[tuple[os.PathLike, dict]]:
    if not INBOX_DIR.exists():
        return []
    out = []
    for p in sorted(INBOX_DIR.glob("*.json")):
        try:
            out.append((p, json.loads(p.read_text(encoding="utf-8"))))
        except (ValueError, OSError):
            p.unlink(missing_ok=True)
    return out


# ---------- Telegram 指令：「研究 玻纖布」 ----------

COMMAND_STATE = ROOT / "state" / "telegram_commands.json"
COMMAND_RE = re.compile(r"^\s*/?(研究|research)\s*[:：]?\s*(.+)$", re.I | re.S)


def parse_command(text: str) -> str | None:
    m = COMMAND_RE.match(text or "")
    if not m:
        return None
    topic = m.group(2).strip().splitlines()[0].strip()[:40]
    if is_bearish(topic):      # 「研究 利空:XXX」（半形冒號）統一成「利空：XXX」，索引、檔名、去重才會是同一個名字
        core = bearish_core(topic).strip(" 　:：")
        return bearish_topic(core)[:40] if core else None
    return topic or None


BEARISH_RE = re.compile(r"^\s*/?(利空研究|空方研究|bearish)\s*[:：]?\s*(.+)$", re.I | re.S)      # 「利空研究 記憶體跌價」＝「研究 利空：記憶體跌價」
CARD_RE = re.compile(r"^\s*/?(題材|族群|卡片?|目標價|card)\s*[:：]?\s*(.+)$", re.I)
DIGEST_RE = re.compile(r"^\s*/?(研究日報|日報|摘要|digest)\s*$", re.I)      # 「日報」：立刻補發研究日報（要排在「研究 XXX」之前，免得「研究日報」被當成題材）
INTEL_RE = re.compile(r"^\s*/?(情報|消息|傳聞|爆料|intel)\s*[:：]?\s*(.+)$", re.I | re.S)


def parse_request(text: str) -> tuple[str, str] | None:
    """「研究 XXX」→ ("research", XXX)；「利空研究 XXX」→ ("research", "利空：XXX")；「題材 XXX」「族群 XXX」「目標價 XXX」→ ("card", XXX)；「日報」→ ("digest", "")。"""
    if DIGEST_RE.match(text or ""):
        return "digest", ""
    t = parse_command(text)
    if t:
        return "research", t
    mb = BEARISH_RE.match(text or "")
    if mb:
        first = (mb.group(2).strip().splitlines() or [""])[0].strip()
        core = bearish_core(first).strip(" 　:：")[:37]      # 題材名稱上限 40 字（加上「利空：」）；只剩標點或空白＝沒有題材，不當指令
        return ("research", bearish_topic(core)) if core else None
    mi = INTEL_RE.match(text or "")
    if mi and len(mi.group(2).strip()) >= 4:
        return "intel", mi.group(2).strip()[:1500]  # 轉傳的情報（供應鏈換料、轉單…），整段文字交給早期訊號偵測
    m = CARD_RE.match(text or "")
    if m:
        q = m.group(2).strip().splitlines()[0].strip()[:40]
        return ("card", q) if q else None
    return None


def pending_requests(updates: list[dict], owner_chat: str | None,
                     offset: int | None, free_text=None) -> tuple[list[tuple[str, str]], int | None]:
    """從 getUpdates 取出主人傳的指令，回傳（[(種類, 內容)], 下一次的 offset）。

    free_text：沒有加指令詞的訊息，這個函式回傳 True 就當成情報（例如「台燿掉AWS，訂單去南亞」）。
    """
    out = []
    for u in updates:
        offset = max(offset or 0, int(u.get("update_id", 0)) + 1)
        msg = u.get("message") or {}
        if owner_chat and str((msg.get("chat") or {}).get("id")) != str(owner_chat):
            continue
        req = parse_request(msg.get("text", ""))
        if not req and free_text and free_text(msg.get("text", "")):
            req = ("intel", (msg.get("text") or "").strip()[:1500])
        if req:
            out.append(req)
    return out, offset


def find_for_codes(codes: list[str], min_overlap: int = 2) -> str | None:
    """族群成分股和哪一份研究重疊最多（至少 2 檔、且過半），回傳研究題材名稱。"""
    best, best_n = None, 0
    want = set(codes)
    for topic, e in load_index().items():
        n = len(want & set(e.get("codes", [])))
        if n >= min_overlap and n * 2 >= len(want) and n > best_n:
            best, best_n = topic, n
    return best


def related_for_codes(codes: list[str], limit: int = 5) -> list[tuple[str, str]]:
    """成分股出現在哪些研究裡：回傳 [(研究題材, 日期)]，重疊檔數多的在前、同檔數日期新的在前（最多 limit 份）。"""
    want = {str(c) for c in codes}
    rows = []
    for topic, e in load_index().items():
        n = len(want & {str(c) for c in e.get("codes", [])})
        if n:
            rows.append((n, str(e.get("date", "")), topic))
    rows.sort(reverse=True)
    return [(t, d) for _, d, t in rows[:limit]]


def pending_commands(updates: list[dict], owner_chat: str | None, offset: int | None) -> tuple[list[str], int | None]:
    """從 getUpdates 結果取出主人傳的「研究 XXX」指令，回傳（題材清單, 下一次的 offset）。"""
    topics = []
    for u in updates:
        offset = max(offset or 0, int(u.get("update_id", 0)) + 1)
        msg = u.get("message") or {}
        if owner_chat and str((msg.get("chat") or {}).get("id")) != str(owner_chat):
            continue  # 只接受自己的指令
        topic = parse_command(msg.get("text", ""))
        if topic:
            topics.append(topic)
    return topics, offset


def _bot_key(token: str | None) -> str:
    # 每個機器人的訊息編號各自獨立，記錄要分開；只用 token 冒號前的機器人編號，不存密鑰
    return (token or "none").split(":")[0]


def load_offset(token: str | None) -> int | None:
    if COMMAND_STATE.exists():
        try:
            return json.loads(COMMAND_STATE.read_text(encoding="utf-8")).get(_bot_key(token))
        except (ValueError, OSError):
            pass
    return None


def save_offset(token: str | None, offset: int | None) -> None:
    if offset is None:
        return
    data = {}
    if COMMAND_STATE.exists():
        try:
            data = json.loads(COMMAND_STATE.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            data = {}
    data[_bot_key(token)] = offset
    COMMAND_STATE.parent.mkdir(parents=True, exist_ok=True)
    COMMAND_STATE.write_text(json.dumps(data) + "\n", encoding="utf-8")


# ---------- 研究佇列（資金流入的題材） ----------

def queue_research(topic: str, trigger: str, *, depth: int = 0, origin: str = "", priority: int = 1,
                   cause: str | None = None, dedupe: bool = True, dry_run: bool = False) -> bool:
    """把題材排入研究佇列；14 天內研究過或已在佇列就略過。回傳是否新排入。
    dry_run：只做同樣的重複檢查、不寫佇列檔，回傳「現在排的話會不會排進去」（今日研究額度已滿時，用來判斷這則還要不要通知）。

    連動預研（prefetch）排進來的會多帶：depth（從 A 往外第幾層）、origin（是為了哪個 A 排的，同一個 A 的一起研究）、
    priority（預設 1；已經動起來的相關個股 2、一般預研 0）。
    事件類題材（供需事件：…、XXX供需）另外做「同一事件」比對（events.py）：不同標題講同一件事，近期已研究或已在佇列就略過，
    只把新聞記在 state/research_related.json（dedupe=False 可關掉，重大事件清單用）。
    """
    index = load_index()
    if recently_researched(topic, index):
        return False
    p = QUEUE_DIR / f"{slug(topic)}.json"
    if p.exists():
        return False
    if dedupe and events.is_event_topic(topic):
        dup = events.find_duplicate(topic, trigger, index, _queued_items(), cause=cause, now=now_tw())
        if dup:
            log.info("事件重複，略過研究：%s ≈ %s（%s）", topic, dup["name"], dup["by"])
            events.note_related(RELATED_PATH, dup["name"], trigger, f"{now_tw():%Y-%m-%d}")
            if dup["kind"] == "queue":
                _add_related_to_queue(dup["name"], trigger)
            return False
    if dry_run:
        return True
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    item = {"topic": topic, "trigger": trigger, "time": f"{now_tw():%Y-%m-%d %H:%M}"}
    if depth:
        item["depth"] = depth
    if origin:
        item["origin"] = origin
    if priority != 1:
        item["priority"] = priority
    if cause:
        item["cause"] = cause
    p.write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
    return True


def _queued_items() -> list[dict]:
    out = []
    for p in sorted(QUEUE_DIR.glob("*.json")) if QUEUE_DIR.exists() else []:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if isinstance(d, dict) and d.get("topic"):
            out.append(d)
    return out


def _add_related_to_queue(name: str, trigger: str) -> None:
    """已在佇列的事件又出現相似新聞：把新聞標題附在佇列項目的 related 裡，研究時一起參考。"""
    p = QUEUE_DIR / f"{slug(name)}.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return
    lines = (trigger or "").split("\n")
    url = next((x.strip() for x in reversed(lines) if x.strip().startswith("http")), "")
    rel = d.setdefault("related", [])
    row = {"title": events._title_of(trigger)[:120], "url": url}
    if row not in rel:
        rel.append(row)
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def read_queue() -> list[tuple[os.PathLike, dict]]:
    """待研究的題材；14 天內已研究過的直接移出，預研排太久沒人研究的也丟掉。

    順序：整組優先度高的先（動起來的 2、一般 1、預研 0），同一個 A 和它排出來的 B、C 排在一起，一起研究。
    """
    out = []
    index = load_index()
    expire = (now_tw() - timedelta(days=int(((config.settings().get("research") or {}).get("prefetch") or {})
                                            .get("expire_days", 3)))).strftime("%Y-%m-%d")
    for p in sorted(QUEUE_DIR.glob("*.json")) if QUEUE_DIR.exists() else []:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            p.unlink(missing_ok=True)
            continue
        if recently_researched(d.get("topic", ""), index):
            p.unlink(missing_ok=True)
            continue
        if d.get("origin") and d.get("time", "9999") < expire:  # 預研沒人研究就別讓它一直佔著
            p.unlink(missing_ok=True)
            continue
        out.append((p, d))
    group = lambda d: d.get("origin") or d.get("topic", "")  # noqa: E731
    top: dict[str, int] = {}
    for _, d in out:
        top[group(d)] = max(top.get(group(d), 0), d.get("priority", 1))
    out.sort(key=lambda pd_: (-top[group(pd_[1])], group(pd_[1]), -pd_[1].get("priority", 1), pd_[1].get("time", "")))
    return out


def topic_for_theme(theme: str, codes: list[str]) -> str | None:
    """族群對應的研究題材：同名、或成分股和某份研究重疊過半。"""
    index = load_index()
    if theme in index:
        return theme
    if theme.startswith("研究:"):
        hit = next((t for t in index if f"研究:{t}"[:20] == theme), None)
        if hit:
            return hit
    return find_for_codes(codes)


def research_age_days(topic: str) -> int:
    d = (load_index().get(topic) or {}).get("date")
    try:
        return (now_tw().date() - datetime.strptime(d, "%Y-%m-%d").date()).days
    except (TypeError, ValueError):
        return 999


def status_of(theme: str, codes: list[str]) -> str:
    """族群的研究狀態：已研究（日期）／排隊中／未研究。"""
    index = load_index()
    topic = theme if theme in index else find_for_codes(codes)
    if topic:
        return f"已研究 {index[topic].get('date', '')}"
    if (QUEUE_DIR / f"{slug(theme)}.json").exists():
        return "排隊研究中"
    return "未研究"
