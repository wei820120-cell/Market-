# 題材研究：供需事件：OpenAI GPT-Ada稱同樣流量的GPU硬體支出可從1億美元降到2,800萬美元（Podcast說法求證；費半12月22日 −4.57%）

> 🤖 AI 研究（2026-12-27 03:39），僅供參考，台股代號已和上市櫃清單核對。
> 狀態：**混合**｜時間軸：**中期（3-12個月）**

**一句話**：OpenAI 12/21 宣布 Voyager 計畫，GPT-Ada 是第一個模型，邀請制預覽、沒有公開價格；OpenAI 估計用 GPT-Ada 寫的 GPU 軟體可讓同樣流量的硬體帳單由 1 億美元降到最低約 2,800 萬美元（算術 −72%，是上限，取決於目標生成速度，OpenAI 稱 1 億美元是示意數字，SemiAnalysis 據報導驗證）。Podcast 轉述大意相符，費半 −4.57% 只差在小數位（報導寫跌逾 4.5%）。沒有證據顯示 GPT-Ada 是 12/22 賣壓的主因：多數來源歸給晶片出口法案與 S&P 調降輝達評級，GPT-Ada 只被當附帶因素。延伸：SemiAnalysis 據報導稱它繞過輝達大部分的軟體護城河，AMD MI355X 程式碼每美元 token 數最高比最好的公開 GB300 NVL72 實作高 2.09 倍（單一來源）；RISC-V 結果只是模擬。主持人的傑文斯悖論是他的看法，沒有需求彈性資料。全是二手報導，OpenAI 與 SemiAnalysis 原文沒讀到；沒有台廠證據，不標個股。

## 台股供應鏈總表

| 環節 | 代號 | 名稱 | 角色 | 影響 | 股票期貨 |
|---|---|---|---|---|---|

<details><summary>觸發來源</summary>

2026-12-23 待檢視清單（Threads @ai.podcast.summarist，2026-12-23 09:34～09:35 台北時間發文、09:38 入列；https://www.threads.com/@ai.podcast.summarist/post/DhRdbBxEqn9 與 https://www.threads.com/@ai.podcast.summarist/post/DhRdfEzknvE ；標籤『OpenAI』；摘要《游庭皓的財經皓角》12/23 早晨財經速解讀）：稱 OpenAI 新模型 ADA 宣稱同樣任務的硬體支出從 1 億美元降到 2800 萬美元、費半單日跌 4.57%，游庭皓認為這類看似利空的事反而是利多（傑文斯悖論）；Podcast 摘要帳號的轉述，未證實，本檔逐項求證。

</details>

---

# 供需事件：OpenAI GPT-Ada稱同樣流量的GPU硬體支出可從1億美元降到2,800萬美元（Podcast說法求證；費半12月22日 −4.57%）｜GPT-Ada 與 1 億→2,800 萬美元屬實但是 OpenAI 自己的上限估計、邀請制預覽；沒有證據顯示它是 12/22 賣壓主因（主因敘述是晶片法案與 S&P 調降輝達）；不標個股（2026-12-23）

> 資料說明：寫於 **2026-12-23（週三）台北時間 21:52 輪補跑**，來源是待檢視清單的 Threads @ai.podcast.summarist 兩則 Podcast 摘要（《游庭皓的財經皓角》12/23 早晨節目；轉述，**未證實**）。以下全是媒體與部落格的標題與搜尋摘要，OpenAI 原文與 SemiAnalysis 原文沒讀到；『算術』『推論』是本檔判斷。**這是軟體效率與成本事件，不是實體供需缺口**；多數數字出自 OpenAI 自己的公告，沒有獨立驗證。

## 0. 一句話
**一句話**：OpenAI 12/21 宣布 **Voyager 計畫**，GPT-Ada 是第一個模型，**邀請制、沒有公開價格**；OpenAI 估計用 GPT-Ada 寫的 GPU 軟體，可讓**同樣流量**的硬體帳單由 1 億美元降到最低約 2,800 萬美元（算術 −72%，是**上限**、取決於目標生成速度，OpenAI 稱 1 億美元是示意數字，SemiAnalysis 據報導驗證）。Podcast 的轉述大意相符，『費半單日 −4.57%』只差在小數位（報導寫跌逾 4.5%）。**沒有證據顯示 GPT-Ada 是 12/22 賣壓的主因**：多數來源歸給晶片出口法案（見《供需事件：美通過AI晶片禁令法案 川普保留簽署態度憂重創美》）與 S&P 調降輝達評級，GPT-Ada 只被當附帶因素。延伸：SemiAnalysis 據報導稱它『繞過輝達大部分的軟體護城河』，AMD MI355X 的程式碼每美元 token 數最高比目前最好的公開 GB300 NVL72 實作高 2.09 倍（單一來源）；RISC-V 結果只是模擬。主持人的傑文斯悖論論點是他的看法，沒有需求彈性資料。**沒有台廠證據，不標個股。**

## 1. 觸發與核對
- **觸發**：待檢視清單 Threads @ai.podcast.summarist 兩則 Podcast 摘要（12/23 09:34～09:35 發文）。
- **本檔回答**：①逐項核對（表一）；②時間線（表二）；③數字怎麼讀（表三，算術與推論）；④擴產與稼動檢核（表四）。
- **庫內現況**：庫內沒有這題；相鄰檔見《供需事件：AI算力價格與供過於求風險（Ken Griffin：GPU像航空座位）》《供需事件：SemiAnalysis下修AI加速器出貨與資本支出預測》《供需事件：OpenAI推出GPT-6.3 Astra：持久模式與跑分評價（M觀點EP362說法求證）》《供需事件：Token價格崩跌引爆連鎖風險 新雲端業者承壓、》《供需事件：CSP資本支出見頂時點（Threads說法求證）》。

## 2. 逐項核對
**表一：Podcast 說法逐項核對（外加兩項相關說法）**

| 說法 | 查到什麼 | 判斷與限制 | 來源 |
|---|---|---|---|
| OpenAI 新模型 ADA | 屬實：OpenAI 12/21 宣布 Voyager 計畫（讓少數企業與研究機構提早取得最先進的模型與能力），GPT-Ada 是第一個模型；安全附錄稱它是限量、需受邀的預覽，對象是受信任的企業 | 沒有公開價格；條款依合作專案各別訂定；OpenAI 原文沒讀到（只有標題與搜尋摘要） | OpenAI 官網（標題）、BlueWillow、cellcog、hol.org、BigGo |
| 同樣任務的硬體支出從 1 億美元降到 2,800 萬美元 | 屬實但有前提：OpenAI 估計用 GPT-Ada 寫的 GPU 軟體，可讓同樣流量的硬體帳單由 1 億美元降到最低約 2,800 萬美元，取決於目標生成速度；OpenAI 稱 1 億美元是示意數字；SemiAnalysis 據報導驗證過；算術 1−28/100＝72%，是上限 | 一次搜尋沒找到這個數字，另兩次找到且口徑一致；數字全出自 OpenAI，適用被測的工作負載與硬體，不是一般 AI 成本 | pbxscience、huggingnews、besthub、搜尋摘要 |
| 費半單日跌 4.57% | 費半 12/22 跌逾 4.5%，輝達 −4.6% 收 134.93 美元；4.57% 這個精確數字只在 Podcast 摘要出現 | 精確數字沒有第二來源（差別在小數位） | Motley Fool、GuruFocus、Threads |
| 市場怕訂單消失 | 多數來源把 12/22 賣壓歸給晶片出口法案與 S&P 調降輝達評級（見《供需事件：美通過AI晶片禁令法案 川普保留簽署態度憂重創美》）；一則搜尋摘要稱 GPT-Ada 的報導引發對未來 AI 晶片需求的疑問，另一則稱它是附帶壓力；沒有來源把主因歸給 GPT-Ada | 同一天至少四個因素，拆不出 GPT-Ada 的貢獻 | GuruFocus、Kalshi、搜尋摘要 |
| 成本下降可能刺激更多企業導入 AI（傑文斯悖論），但新增需求不一定超過省下的資源 | 這是節目主持人的觀點；沒有需求彈性的資料 | 本檔不當事實、也不否定；算術見表三 | Threads |
| （延伸）繞過輝達的軟體護城河 | SemiAnalysis 據報導稱 GPT-Ada『繞過輝達大部分的軟體護城河』；一則摘要稱它為 AMD MI355X 寫的程式碼，在每美元 token 數上最高比目前最好的公開 GB300 NVL72 實作高 2.09 倍；另一則稱它也會優化輝達 GPU | 2.09 倍是單一來源；比較的是『軟體實作對軟體實作』，不是 AMD 硬體對輝達硬體；『公開實作』不含輝達自家未公開的優化 | Futu、Archynewsy（標題）、搜尋摘要 |
| （延伸）晶片設計與基準分數 | GPT-Ada 從零產生 64 位元亂序 RISC-V CPU 的 RTL，模擬吞吐量為參考核心的 5.0 倍；SemiAnalysis GDPx 的晶片設計部分 GPT-Ada 37.1（持久模式）對 Claude Fable 5.2 的 15.6（算術約 2.4 倍）；整體 GDPx 33.6% 對 11 月初 Opus 5.5 的 11.9%（算術約 2.8 倍） | RISC-V 結果只是模擬，5 倍是由每週期指令數與假設的最高時脈估算，沒有流片；基準數字出自 OpenAI 與轉載 | Minerka、BlueWillow、搜尋摘要 |

> 註：核對結果：GPT-Ada 與 1 億→2,800 萬美元的說法屬實但是 OpenAI 自己的估計、上限情境、邀請制；Podcast 的 4.57% 只差在小數位；沒有證據顯示 GPT-Ada 是 12/22 賣壓的主因。

## 3. 時間線
**表二：時間線**

| 日期 | 事件 | 限制 | 來源 |
|---|---|---|---|
| 11 月初 | SemiAnalysis GDPx 基準：Opus 5.5 整體 11.9% | OpenAI 轉載的比較基準 | 搜尋摘要 |
| 12/21（週一） | OpenAI 宣布 Voyager 計畫與 GPT-Ada（邀請制預覽） | 報導多在 12/22 轉載；OpenAI 原文沒讀到 | OpenAI 官網（標題）、Sulat |
| 12/22（週二） | 美股重挫：輝達 −4.6%、費半跌逾 4.5%；同日 S&P 調降輝達評級、晶片出口法案餘波；GPT-Ada 報導被部分來源列為附帶因素 | 多因素 | Motley Fool、GuruFocus、investinglive |
| 12/23（週三）09:34 | 《游庭皓的財經皓角》早晨節目摘要上 Threads：稱 ADA 令硬體支出從 1 億降到 2,800 萬美元、費半單日 −4.57%，主持人認為是利多 | Podcast 摘要帳號的轉述 | Threads |

> 註：核對結果：GPT-Ada 的宣布早於 12/22 賣壓一天，但賣壓的主因敘述指向法案與評級調降。

## 4. 數字怎麼讀（算術與推論）
**表三：數字怎麼讀（算術與推論）**

| 項目 | 算術 | 含意（推論） | 限制 |
|---|---|---|---|
| 72% 上限 | 1 − 28/100 ＝ 72%；同樣流量只要 28% 的硬體，等於每美元硬體可服務的流量約 100/28 ≈ 3.57 倍 | 若流量不變，硬體支出可降最多 72%；若流量成長超過 3.57 倍，硬體支出反而增加（傑文斯悖論的臨界點；推算） | 需求彈性沒有資料；72% 是最好情境、取決於目標生成速度 |
| 2.09 倍 | 每美元 token 數 ×2.09 ⇒ 每 token 成本 1 − 1/2.09 ≈ −52.2% | 是特定模型與基準上的軟體對軟體差距，不能直接推到 GPU 市占 | 單一來源 |
| 採用範圍 | Voyager 為邀請制、沒有公開價格 | 短期內只有少數企業能用 GPT-Ada 改寫優化程式；擴散速度沒有資料 | 沒有資料 |
| 輝達對 AMD | 『護城河被繞過』是 SemiAnalysis 據報導的措辭 | 對輝達的軟體生態是負面訊號，但 AMD 需要實際放量與客戶採用才有財務意義（推論） | 沒有出貨或訂單資料 |

> 註：核對結果：72% 與 2.09 倍都是特定情境的上限或單一基準，不能直接換算成『GPU 需求少 72%』。

## 5. 擴產與稼動檢核
**表四：擴產與稼動檢核（軟體與成本事件；沒有廠商層級資料，寫沒有資料或不適用）**

| 公司 | 瓶頸環節 | 現況稼動 | 擴產與資本支出 | 投產或放量時點 | 主要限制 | 證據等級 |
|---|---|---|---|---|---|---|
| OpenAI（泛稱） | GPT-Ada 的推理與優化服務 | 沒有資料 | 沒有資料 | Voyager 為邀請制預覽，沒有一般上市時點 | 沒有公開價格；數字全出自 OpenAI | 媒體報導 |
| 輝達與 AMD（泛稱） | GPU 軟體優化與生態 | 沒有資料 | 沒有資料 | 沒有時程 | 2.09 倍與『護城河』措辭是單一來源 | 媒體報導 |
| 台灣供應鏈（泛稱） | 沒有直接證據 | 不適用 | 不適用 | 不適用 | 沒有台廠受影響的報導 | 沒有證據 |

> 註：逐列檢查：①稼動：不適用；②擴產：沒有資料；③單一客戶專供：不適用；④設計產能不等於可出貨：本事件是軟體效率與成本，不是產能問題。

## 6. 產業鏈因果（垂直）

**傳導路徑**：前沿模型能寫出更有效率的 GPU 程式 → 同樣流量需要的硬體減少（OpenAI：最多 −72%）→ 單位成本下降 → 兩種結果：流量成長不足則硬體支出下降，流量成長夠大則支出不減反增（傑文斯悖論，推論）；另一條是軟體層的競爭：GPU 軟體生態（CUDA）的護城河被削弱，AMD 等替代方案更容易追上（SemiAnalysis 據報導的措辭）。**瓶頸在『這類優化能多快、多廣地被採用』與『流量成長速度』**，兩者都沒有資料；對台灣供應鏈沒有直接傳導。

## 7. 相關推進力（水平）
- **同日市場事件**：晶片出口法案、S&P 調降輝達評級（見《供需事件：美通過AI晶片禁令法案 川普保留簽署態度憂重創美》），使賣壓歸因不單純。
- **算力價格與供過於求**：庫內《供需事件：AI算力價格與供過於求風險（Ken Griffin：GPU像航空座位）》《供需事件：Token價格崩跌引爆連鎖風險 新雲端業者承壓、》談的是價格端。
- **資本支出預測**：庫內《供需事件：SemiAnalysis下修AI加速器出貨與資本支出預測》《供需事件：CSP資本支出見頂時點（Threads說法求證）》談的是需求端的見頂爭論；GPT-Ada 是另一條成本端的壓力（推論）。
- **模型迭代**：庫內《供需事件：OpenAI推出GPT-6.3 Astra：持久模式與跑分評價（M觀點EP362說法求證）》是 OpenAI 上一個模型的評價。

## 8. 慣性、痛點與限制（思辯）

**供需缺口怎麼來的**：本事件不是實體供需缺口，是軟體效率與成本；缺口大小沒有資料。

**慣性**：
1. **把 72% 當『GPU 需求少 72%』**：它是同樣流量下的上限、特定工作負載與硬體。
2. **把當天跌幅歸給單一新聞**：12/22 同日有晶片法案與 S&P 調降。
3. **把 OpenAI 自己的估計當獨立驗證**：數字全出自 OpenAI，SemiAnalysis 驗證是『據報導』。
4. **把邀請制預覽當市場已採用**：沒有公開價格與時程。
5. **把低可信度二手貼文的細節當事實**：DEV Community 等貼文的『95% Chrome 漏洞』等細節沒有其他來源佐證，不採用。

**痛點與最快的解法**（標時點與卡點）：
- **OpenAI 與 SemiAnalysis 原文**：看 1 億→2,800 萬美元的假設、工作負載與基準；卡點是原文沒讀到。
- **採用擴散**：Voyager 是否擴大、GPT-Ada 是否公開價格；卡點是沒有時程。
- **需求端**：看雲端大廠下季資本支出與流量成長；卡點是沒有資料。

**限制**：全是二手報導；數字多出自 OpenAI；一次搜尋沒找到 1 億→2,800 萬美元（另兩次找到）。

**擴產與稼動檢核**：見第 5 節表四（軟體與成本事件，沒有廠商資料）。

**敘事陷阱自查**：
1. **上限≠平均**。
2. **公司自估≠獨立驗證**。
3. **同日多事件≠單一原因**。
4. **邀請制預覽≠市場採用**。
5. **單一來源倍數≠市占變化**。

## 9. 誰受惠、誰受傷
- **台股**：沒有直接證據，不標個股。
- **國際（不標個股）**：若優化普及且流量成長不足，GPU 出貨與資本支出承壓（輝達最敏感）；若流量成長夠大，需求不減反增（傑文斯悖論）；AMD 的軟體劣勢縮小（皆為推論）。
- **條件式反轉**：OpenAI 公布可複製的獨立基準、價格或擴大採用，或雲端大廠下修資本支出。

## 10. 怎麼驗證
1. **OpenAI Voyager 公告與 SemiAnalysis 報告原文**：1 億→2,800 萬美元的假設、工作負載、基準與 2.09 倍的比較對象。
2. **採用擴散**：Voyager 名單、GPT-Ada 是否對外開放與定價。
3. **需求端**：雲端大廠法說或財報的資本支出與流量成長。
4. **GPU 軟體競爭**：AMD 與輝達的新版軟體堆疊是否縮小差距。
5. **市場歸因**：12/22 賣壓拆解，GPT-Ada 的貢獻。

## 11. 舉一反三：和研究庫相鄰題材對照
- **晶片出口法案**：《供需事件：美通過AI晶片禁令法案 川普保留簽署態度憂重創美》（12/22 賣壓的主要敘述）。
- **算力價格**：《供需事件：AI算力價格與供過於求風險（Ken Griffin：GPU像航空座位）》《供需事件：Token價格崩跌引爆連鎖風險 新雲端業者承壓、》。
- **資本支出預測**：《供需事件：SemiAnalysis下修AI加速器出貨與資本支出預測》《供需事件：CSP資本支出見頂時點（Threads說法求證）》。
- **OpenAI 模型**：《供需事件：OpenAI推出GPT-6.3 Astra：持久模式與跑分評價（M觀點EP362說法求證）》。
- **共通點**：2027 年的需求爭論（資本支出見頂、算力供過於求、軟體效率提升）都是需求端的疑慮，沒有一項被實際訂單證實或推翻。

## 12. 傳聞與未證實
- **『費半單日跌 4.57%』的精確小數**：只在 Podcast 摘要，報導寫跌逾 4.5%。
- **『95% Chrome 漏洞』『Erdős 問題』等細節**：只在 DEV Community 類二手貼文，沒有其他來源，不採用。
- **『GPT-Ada 是 12/22 賣壓主因』**：沒有來源支持。
- **『2.09 倍』『護城河被繞過』**：單一來源措辭。

## 13. 風險與矛盾
- 全是二手報導；OpenAI 與 SemiAnalysis 原文沒讀到。
- **矛盾**：一次搜尋沒找到 1 億→2,800 萬美元，另兩次找到；GPT-Ada 對 12/22 賣壓的角色，有的稱附帶、有的稱引發需求疑問；72% 一說上限、一說條件式。
- **缺口**：獨立基準、採用範圍、需求彈性、台廠曝險。
- **與既有研究**：庫內沒有同題；與資本支出見頂與算力價格檔互補（需求端與價格端）。

## 資料來源
- [Threads 原文①@ai.podcast.summarist（Podcast 摘要；僅 inbox 文字，網頁沒讀到）](https://www.threads.com/@ai.podcast.summarist/post/DhRdbBxEqn9)
- [Threads 原文②@ai.podcast.summarist（Podcast 摘要；僅 inbox 文字，網頁沒讀到）](https://www.threads.com/@ai.podcast.summarist/post/DhRdfEzknvE)
- [OpenAI 官網（標題）：Introducing OpenAI Voyager（僅標題與搜尋摘要）](https://openai.com/index/voyager/)
- [GPT-Ada 報導①BlueWillow：OpenAI Voyager & GPT-Ada: RISC-V Automations and Kernel Edge — BlueWillow Intelligence（僅標題與搜尋摘要）](https://bluewillow.ai/briefings/openai-unveils-voyager-gpt-ada-automates-64-bit-chip-design-and-slashes-gpu)
- [GPT-Ada 報導②cellcog：OpenAI Voyager: Invite-Only Access to GPT-Ada（僅標題與搜尋摘要）](https://cellcog.ai/blog/openai-voyager-gpt-ada/)
- [GPT-Ada 報導③hol.org：OpenAI's strongest model, GPT-Ada, is available only through its new Voyager program（僅標題與搜尋摘要）](https://hol.org/blog/openai-voyager-gpt-ada)
- [GPT-Ada 報導④BigGo Finance：OpenAI Opens Voyager Early-Access Program, Led by GPT-Ada, to Select Enterprises — BigGo Finance（僅標題與搜尋摘要）](https://finance.biggo.com/news/a715e131-a1ed-4d6a-af8c-a943462f465c)
- [GPT-Ada 報導⑤Minerka：OpenAI is offering GPT-Ada only to invited companies, and SemiAnalysis scores it 33.6 on a multi-domain agent test — Minerka（僅標題與搜尋摘要）](https://minerka.com/stories/openai-gpt-ada-voyager/)
- [GPT-Ada 報導⑥Sulat（12/22）：OpenAI launches Voyager with GPT-Ada as its first model - Sulat AI & Tech News（僅標題與搜尋摘要）](https://news.sulat.com/2026/12/22/openai-voyager/)
- [GPT-Ada 報導⑦XiaoHu.AI：OpenAI Launches Voyager: New GPT-Ada Model Is Invite-Only, Designs a CPU From Scratch at 5× Reference Throughput · XiaoHu.AI（僅標題與搜尋摘要）](https://xiaohu.ai/en/article/openai-voyager-gpt-ada/)
- [GPT-Ada 報導⑧Pasquale Pillitteri：OpenAI launches GPT-Ada, a new model you can only use by invitation（僅標題與搜尋摘要）](https://pasqualepillitteri.it/en/news/44974/openai-gpt-ada-voyager-invite-only-model)
- [成本說法①pbxscience：OpenAI’s GPT-Ada Could Cut AI Hardware Bills by Up to 72%（僅標題與搜尋摘要）](https://pbxscience.com/openais-gpt-ada-could-cut-ai-hardware-bills-by-up-to-72/)
- [成本說法②huggingnews：OpenAI's New GPT-Ada Model Can Design RISC-V CPUs and Slash GPU Costs（僅標題與搜尋摘要）](https://huggingnews.com/ai/openais-new-gpt-ada-model-can-design-risc-v-cpus-and-slash-gpu-costs-db997e5b)
- [成本說法③besthub：OpenAI GPT-Ada Designs RISC-V Core and Cuts GPU Costs 72%（僅標題與搜尋摘要）](https://www.besthub.dev/articles/openai-gpt-ada-designs-risc-v-core-and-cuts-gpu-costs-72-b13875fd40db)
- [軟體護城河①Futu：OpenAI breaches NVIDIA's "software moat," signaling a shift in GPU competition dynamics?（僅標題與搜尋摘要）](https://news.futunn.com/en/post/1007989111/openai-breaches-nvidia-s-software-moat-signaling-a-shift-in)
- [軟體護城河②Archynewsy：OpenAI's GPT-Ada Bypasses Nvidia Software Advantage, SemiAnalysis Says - Archynewsy（僅標題與搜尋摘要）](https://www.archynewsy.com/openais-gpt-ada-bypasses-nvidia-software-advantage-semianalysis/)
- [可信度較低的二手貼文（DEV Community）：OpenAI GPT-Ada Explained: The Model OpenAI Won't Sell You — 5 CPUs, 95% Chrome Exploits, and the Real Ways In - DEV Community（僅標題與搜尋摘要）](https://dev.to/aleksei_aleinikov/openai-gpt-ada-explained-the-model-openai-wont-sell-you-5x-cpus-95-chrome-exploits-and-the-1ddk)
- [美股 12/22①Motley Fool：Stock Market Today, Dec. 22: AI Stocks Tumble as Congress Passes Sweeping China Chip Restrictions（僅標題與搜尋摘要）](https://www.fool.com/coverage/stock-market-today/2026/12/22/stock-market-today-dec-22-ai-stocks-tumble-as-congress-passes-sweeping-china-chip-restrictions/)
- [美股 12/22②GuruFocus：NVDA Slides 4.6% as Chip Curbs, S&P Downgrade Weigh（僅標題與搜尋摘要）](https://www.gurufocus.com/news/9268208/nvda-slides-46-as-chip-curbs-sp-downgrade-weigh?r=4bf001661e6fdd88d0cd7a5659ff9748&mod=mw_quote_news)
- [美股 12/22③Kalshi：Perps roundup: AI chip export bill drags Nvidia, chip stocks as investors take profits on Anthropic（僅標題與搜尋摘要）](https://news.kalshi.com/p/perps-roundup-legislation-drags-nvidia-semiconductors)
- [S&P 調降輝達 investinglive：Nvidia downgraded to AA- by S&P Global Ratings. Outlook negative.（僅標題與搜尋摘要）](https://investinglive.com/news/nvidia-downgraded-to-aa-by-s-p-global-ratings-outlook-negative/)

