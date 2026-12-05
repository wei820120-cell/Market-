# 題材研究：供需事件：AWS re:Invent 2026：Trainium3SR、Trainium4上修10倍、Ergo開放權重模型與Claude進企業機房（M觀點 EP359 56:13）

> 🤖 AI 研究（2026-12-05 11:59），僅供參考，台股代號已和上市櫃清單核對。
> 狀態：**混合**｜時間軸：**中期（3-12個月）**

**一句話**：主持人說的 AWS re:Invent 四項發表大致屬實（Amazon 官網與多家報導，12/1 前後）：①Amazon Ergo 開放權重模型（1.1 兆參數 MoE、Artificial Analysis 指數 38，美國開放權重第一、世界仍落後 Kimi K3.1 Pro 的 47）；②Trainium3SR 不是『把 HBM 換成 SRAM』，而是 Trainium3 做 prefill、搭配新的 SRAM 晶片做 decode，有限預覽，Ergo 最高 2,200 tokens/s（只用 Trainium3 為 400 多，約 5.5 倍），SRAM 容量與頻寬沒公布、沒有獨立基準；③Trainium4 2027 下半年，算力目標由至少 6 倍上修到 10 倍（5 倍記憶體頻寬、2 倍容量）；④AWS AI Factory 讓 Claude 進企業機房（首次本地部署，即將推出，價格與規模未公布）。客戶承諾：Anthropic 最多 5 GW、OpenAI 2027 起 2 GW 的 Trainium 容量（Amazon 說法）。沒查到：『FP4 效能 10 倍』（摘要只說整體算力 10 倍）、『3SR 價格約兩倍』、Inkling 2 的 31 分；『Trainium 慢輝達一年』是主持人觀點。對台股：世芯-KY、緯穎、台積電是庫內與較早外資報導的受惠名單，但這次發表沒有新的訂單或設計案公告，SRAM 晶片的設計與製造夥伴沒查到——是路線圖與目標上修，不是新訂單。廠商發表與開放模型事件，不是供需缺口；全是標題與搜尋摘要。

## 台股供應鏈總表

| 環節 | 代號 | 名稱 | 角色 | 影響 | 股票期貨 |
|---|---|---|---|---|---|
| 先進製程、封裝與記憶體：台積電、HBM 與 SRAM | 2330 | 台積電 | Trainium 晶圓與先進封裝（外資說法）；長期受惠 | 受惠 | CDF／小型QFF／夜盤 |
| 台灣 ASIC 設計、機櫃與板卡（題材受惠層；證據是 2025 年底外資預估） | 3661 | 世芯-KY | Trainium3、4 ASIC 設計（外資與庫內）；客戶集中 | 受惠 | UMF／小型UOF |
| 台灣 ASIC 設計、機櫃與板卡（題材受惠層；證據是 2025 年底外資預估） | 6669 | 緯穎 | Trainium3 機櫃組裝（法人估） | 受惠 | PVF／小型PWF |
| 台灣 ASIC 設計、機櫃與板卡（題材受惠層；證據是 2025 年底外資預估） | 2368 | 金像電 | Trainium3 UBB 板主要供應商（大摩） | 中性 | RKF／小型VGF |
| 台灣 ASIC 設計、機櫃與板卡（題材受惠層；證據是 2025 年底外資預估） | 2345 | 智邦 | 網通（大摩名單） | 中性 | OPF／小型SEF |
| 台灣 ASIC 設計、機櫃與板卡（題材受惠層；證據是 2025 年底外資預估） | 2059 | 川湖 | 伺服器滑軌（大摩名單） | 中性 | FGF／小型SVF |
| 台灣 ASIC 設計、機櫃與板卡（題材受惠層；證據是 2025 年底外資預估） | 3017 | 奇鋐 | 散熱（大摩名單） | 中性 | RAF／小型UHF |
| 台灣 ASIC 設計、機櫃與板卡（題材受惠層；證據是 2025 年底外資預估） | 3665 | 貿聯-KY | 線材（大摩名單） | 中性 | VEF／小型VFF |
| 台灣 ASIC 設計、機櫃與板卡（題材受惠層；證據是 2025 年底外資預估） | 2308 | 台達電 | 電源（大摩名單） | 中性 | FRF／小型RVF |

<details><summary>觸發來源</summary>

2026-12-05 11:52 輪｜待檢視清單：M觀點 EP359（2026-12-03 發布，t=56:13～1:08:01）｜https://player.soundon.fm/p/b8f5a471-f4f7-4763-9678-65887beda63a/episodes/5db76f7b-b9d4-4068-b9e2-1f0f5e338cf6｜未證實（節目主持人說法）：『AWS re:Invent 這次有三個一個模型兩個晶片：推出開放權重模型 Amazon Ergo（歐美最強開源模型，1.1 兆參數 MoE、每次啟用 550 億、AA 指數 38 分）；Trainium3 SR（用 SRAM 取代 HBM 的推論系統）；Trainium4 明年下半年推出、FP4 效能是 Trainium3 的 10 倍、支援 NVLink Fusion；另與 Anthropic 合作，透過 AWS AI Factory 讓 Claude 模型搬到企業自己的機房』

</details>

---

# 供需事件：AWS re:Invent 2026：Trainium3SR、Trainium4上修10倍、Ergo開放權重模型與Claude進企業機房（M觀點 EP359 56:13）——12/1 前後 AWS 發表的四項事大致屬實且比主持人說的更具體；台廠（世芯-KY、緯穎、台積電）是舊名單，這次沒有新訂單證據（2026-12-05）

> 資料說明：寫於 **2026-12-05 中午（台北時間，11:52 輪）**。待檢視清單的 M觀點 EP359（12/3 發布）t=56:13～1:08:01 主持人說法是**未證實**的節目說法，不當成事實；本檔用英文與中文搜尋摘要核對（Amazon 官網、Forbes、VentureBeat、TechCrunch 等，僅標題與搜尋摘要，原文多數讀不到）。台灣個股只有庫內與較早的外資報導；本檔不是投資建議。語音轉文字有同音錯字（Trainion＝Trainium）。

## 0. 一句話
**一句話**：主持人說的 AWS re:Invent 四項發表**大致屬實**（Amazon 官網與多家報導，12/1 前後）：①**Amazon Ergo** 開放權重模型（1.1 兆參數 MoE、Artificial Analysis 指數 38，美國開放權重第一、世界仍落後 Kimi K3.1 Pro 的 47）；②**Trainium3SR**——不是『把 HBM 換成 SRAM』，而是 **Trainium3 做 prefill、搭配新的 SRAM 晶片做 decode**，有限預覽，Ergo 在組合上最高 2,200 tokens/s（只用 Trainium3 為 400 多，約 5.5 倍），SRAM 容量與頻寬沒公布、沒有獨立基準；③**Trainium4** 2027 下半年，算力目標由至少 6 倍**上修到 10 倍**（5 倍記憶體頻寬、2 倍容量）；④**AWS AI Factory 讓 Claude 進企業機房**（首次本地部署，『即將推出』，價格與規模未公布）。另有客戶承諾：Anthropic 最多 5 GW、OpenAI 2027 年起 2 GW 的 Trainium 容量（Amazon 說法）。**沒查到的**：『FP4 效能 10 倍』（摘要只說整體算力 10 倍）、『3SR 價格約兩倍』、Inkling 2 的 31 分；『Trainium 比輝達慢一年』是主持人觀點。**對台股**：世芯-KY（Trainium3、4 設計）、緯穎（機櫃）、台積電是庫內與較早外資報導的受惠名單，但**這次發表沒有新的訂單或設計案公告**，SRAM 晶片的設計與製造夥伴也沒查到——這是『路線圖與目標上修』，不是新訂單。**這是廠商發表與開放模型事件，不是供需缺口；狀態：混合（發表本身屬實、有多家報導；台廠受惠與細節是推論）。**

## 1. 觸發與核對
- **觸發**：待檢視清單 M觀點 EP359（12/3 發布）t=56:13～1:08:01：主持人說這次 re:Invent『一個模型兩個晶片』：Amazon Ergo 開放權重模型、Trainium3 SR（SRAM 推論系統）、Trainium4 明年下半年推出，並與 Anthropic 合作用 AI Factory 讓 Claude 進企業機房；他決定加碼亞馬遜股票。
- **本檔核對的結果**：①四項發表都有 Amazon 官網或多家報導（表一）；②Trainium3SR 的架構與主持人的簡化說法不同（表一）；③Trainium4 目標上修到 10 倍，FP4 口徑未確認（表一、表二）；④沒有新的台廠訂單證據（表三）。

## 2. 四項發表逐項對照
**表一：re:Invent 2026 四項發表與主持人說法逐項對照（以下全部出自標題與搜尋摘要）**

| 項目 | 主持人說法（EP359） | 查到的證據 | 沒查到的 | 判斷 |
|---|---|---|---|---|
| Amazon Ergo 開放權重模型 | 歐美最強開源模型；總參數 1.1 兆、MoE、每次啟用 550 億；Artificial Analysis 指數 38 分，歐美第二名 Inkling 2 為 31 分；同分於 GPT 6.1 Terra；贏過 DeepSeek V4.1 Flash 與 GLM 5.3，但不如 Kimi K3.1 Pro | Amazon 12/1 發表（官網、TechCrunch、VentureBeat、GeekWire）；搜尋摘要：1.1 兆參數 MoE、約 550 億啟用（一則報導）、AA 指數 38（次級整理 OrcaRouter、AlphaSignal）、美國開放權重第一、35 個開放權重模型中第二、Kimi K3.1 Pro 為 47；Amazon 稱 7 項程式基準的美國開放權重第一；AA 實測每任務輸出約 139,000 token（GPT-6.1 Terra 同分約 11,000，約 12.6 倍）；Amazon 宣稱超過 400 tokens/s，AA 實測約 164 tokens/s | Inkling 2 的 31 分沒查到；AA 官網數字沒讀到；有標題稱 Ergo 在程式基準勝過 Claude Opus 5.5，只有單一標題 | 屬實（多家報導）；分數來自次級整理 |
| Trainium3 SR | 用 SRAM 取代 HBM 的推論系統，速度快很多但較貴、容量較低，類似輝達買下的 Groq LPU；一般推論用 Trainium3，要極快回覆的客戶願意付約兩倍價錢用 3SR | Amazon 12/1：Trainium3 搭配新的 SRAM 晶片，Trainium3 做 prefill、SRAM 晶片做 decode，有限預覽、未來幾個月再加容量；Ergo 在組合上最高 2,200 tokens/s，只用 Trainium3 為 400 多（約 5.5 倍，下限算術）；Amazon 沒公布 SRAM 容量與頻寬，也沒有獨立基準；一則媒體估計每顆約 40 GB SRAM，明說是推測；今年 3 月 AWS 與 Cerebras 已合作做分離式推論（Trainium 與 CS-3） | 『價格約兩倍』沒有來源；SRAM 晶片的設計與製造夥伴沒查到 | 方向屬實；『把 HBM 換成 SRAM』是簡化，Amazon 說的是 Trainium3 搭配另一顆 SRAM 晶片 |
| Trainium4 | 明年下半年推出；FP4 效能是 Trainium3 的 10 倍；支援新量化技術（CPTC）、用更少記憶體；支援 NVLink Fusion；已有 AI agent 幫忙設計 | Amazon：2027 下半年；算力目標由至少 6 倍上修到 10 倍（5 倍記憶體頻寬、2 倍記憶體容量、2 倍 NeuronLink 頻寬）；CPTC 四位元量化有效精度 98%（均勻量化 78%、非均勻 84%）；NVLink Fusion 是 2025 re:Invent 已宣布（The Register、TechCrunch 2025/12/2 標題） | 『FP4 效能 10 倍』摘要只說整體算力 10 倍，口徑未確認；『AI agent 幫忙設計』沒查到 | 大致屬實；FP4 口徑未確認 |
| AWS AI Factory 讓 Claude 進企業機房 | 與 Anthropic 合作，企業提供機櫃空位，AWS 裝 Trainium 伺服器與 AI Factory 管理平台並代管，資料不出機房；算『半套主權 AI』 | 多家報導（Let’s Data Science、Dealroom、Unite.AI）12/1：企業可在自己設施透過 AWS AI Factories 與 Bedrock 跑 Claude，是首次本地部署；供貨為『即將推出』、價格與最小規模未公布、可用模型未說；Nitro v7 隔離是 Amazon 的描述；AI Factories 是 2025 re:Invent 已發表的產品（Nvidia GPU 加 Trainium） | 機架裡裝的是 Trainium 還是 Nvidia GPU 沒查到；『AWS 派人代管』的細節沒讀到 | 屬實（細節未公布） |

> 註：主持人的『Trainium 比輝達慢了快一年』『加碼亞馬遜』是他的觀點，沒有查證；本檔只核對發表的事實。

## 3. Trainium 路線與客戶承諾
**表二：Trainium 路線與客戶承諾（搜尋摘要；不同世代的口徑分開看）**

| 項目 | 數字或說法 | 對照與算術 | 來源與備註 |
|---|---|---|---|
| Trainium3 | 2025 re:Invent 發表；2026 年量產（較早的外資預估：台廠 UBB 板與機櫃 2026 Q2、Q3 量產） | — | 經濟日報大摩報導（較早，僅標題與搜尋摘要） |
| Trainium3SR | 2026/12/1 有限預覽；Ergo 最高 2,200 tokens/s，只用 Trainium3 為 400 多 | 2,200÷400＝5.5 倍（400 是下限，倍數是上限的量級感） | Amazon 官網、VentureBeat（搜尋摘要）；沒有獨立基準 |
| Trainium4 | 2027 下半年；算力目標 10 倍（原至少 6 倍）、記憶體頻寬 5 倍（原 4 倍）、記憶體容量 2 倍、NeuronLink 頻寬 2 倍 | 算力目標上修 10÷6＝約 1.67 倍 | Amazon、Nasdaq 標題（搜尋摘要）；以上都是對 Trainium3 的倍數 |
| 客戶承諾 | Anthropic 承諾最多 5 GW 的現在與未來世代 Trainium；OpenAI 自 2027 年起 2 GW | 合計 7 GW（5＋2，算術；兩者口徑不同，不能直接相加當同時間容量） | Amazon 2026 文章（搜尋摘要） |
| 電力與規模（舊資料） | Jassy 2025/12：過去 12 個月新增 3.8 GW、2027 年前再翻倍；Trainium2 是數十億美元事業 | 舊資料，本次發表沒有更新數字 | TechCrunch 2025/12（搜尋摘要） |
| 台廠營收預估（舊資料） | 世芯-KY 2026 年 Trainium3 營收外資估約 23 億美元；緯穎 2026 年 T3 出貨法人估 120 萬～180 萬顆 | 舊預估，非本次發表 | 經濟日報、104 部落格（較早，搜尋摘要） |

> 註：本次發表是『路線圖與目標上修』與『新產品預覽』，不是新增台廠訂單；GW 與營收預估是不同時點、不同口徑的數字。

## 4. 台灣供應鏈的對應
**表三：台灣供應鏈的對應（庫內與較早的外資報導；本次發表沒有新的台廠訂單證據）**

| 公司 | 與 Trainium 的關係（較早報導與庫內） | 本次發表帶來的新證據 | 影響標記 |
|---|---|---|---|
| 世芯-KY（3661） | Trainium3 運算晶片與 CoWoS-R 設計；Trainium4（2 奈米）設計服務（外資說法）；AWS 占營收約 7 成（庫內《世芯-KY（3661）題材與產業》） | Trainium4 算力目標上修到 10 倍、時程 2027 下半年；沒有新的設計案公告 | 受惠（推論；客戶集中） |
| 緯穎（6669） | Trainium3 機櫃組裝；2026 年 T3 出貨法人估 120～180 萬顆 | Trainium3SR 機櫃與供應沒查到 | 受惠（推論） |
| 台積電（2330） | Trainium3 為 3 奈米、Trainium4 為 2 奈米（外資說法） | 沒有新證據；SRAM 晶片的製造夥伴沒查到 | 受惠（長期，推論） |
| 金像電（2368） | Trainium3 UBB 板主要供應商（大摩） | 沒有新證據 | 中性 |
| 智邦（2345）、川湖（2059）、奇鋐（3017）、貿聯-KY（3665）、台達電（2308） | 大摩 2025 年底的受惠名單 | 沒有新證據 | 中性 |

> 註：庫內《供需事件：AWS與TPU 2027～2028年下修及東南亞算力說法（Threads小道消息求證）》（11/27 傳聞）說『AWS 下修 2027／2028 年』沒有證據；本次 Amazon 把 Trainium4 目標上修、客戶承諾 GW 級，與該傳聞方向相反，但兩者口徑不同，不能互相證偽。庫內《供需事件：南亞拿下AWS訂單或認證（傳聞求證）》《供需事件：台燿掉AWS訂單 南亞接單（傳聞求證）》是 AWS 平台 CCL 供應鏈（南亞、台燿、台光電）的傳聞，本次發表沒有新證據。

## 5. 產業鏈因果（垂直）

**一行鏈**：雲端客戶（Anthropic、OpenAI、企業）的推論與訓練需求 → AWS 自研晶片路線（Trainium3 → 3SR 的 prefill／decode 分離 → Trainium4 2027 下半年）與開放權重模型 Ergo（自家晶片上最高 2,200 tokens/s）→ 先進製程與封裝（台積電 3 奈米／2 奈米、CoWoS）、記憶體（HBM 與 SRAM）→ ASIC 設計服務（世芯-KY）、機櫃與板卡（緯穎、金像電）→ 營收認列。**瓶頸在『SRAM 晶片能不能量產與誰做』與『先進製程與封裝的分配』**，不在需求（客戶承諾 GW 級）（推論）。

- **需求端**：Anthropic 最多 5 GW、OpenAI 2027 起 2 GW 的 Trainium 承諾；企業本地部署 Claude（AI Factory）。
- **供給端**：Trainium3 量產中、3SR 有限預覽、Trainium4 2027 下半年；台積電與記憶體供給。
- **競爭端**：與輝達（NVLink Fusion 讓 Trainium4 可與輝達 GPU 協作，2025 已宣布）、Google TPU、Cerebras（AWS 3 月已合作做分離式推論）並存。

## 6. 相關推進力（水平）
- **AWS 與 ASIC 的庫內背景**：《供需事件：AWS與TPU 2027～2028年下修及東南亞算力說法（Threads小道消息求證）》（11/27 傳聞：AWS 下修 2027／2028；沒有證據，本次發表方向相反）、《世芯-KY（3661）題材與產業》《創意（3443）題材與產業》（ASIC 設計服務）。
- **AWS 平台的 CCL 供應鏈傳聞**：《供需事件：南亞拿下AWS訂單或認證（傳聞求證）》《供需事件：台燿掉AWS訂單 南亞接單（傳聞求證）》（南亞、台燿；本次沒有新證據）。
- **Anthropic 相關**：《供需事件：Anthropic主動踩煞車！新模型延至明年推出》（Anthropic 自己踩煞車、延後新模型）、《供需事件：SpaceX算力降價與Anthropic不續租說法（M觀點 EP358 23:49求證）》（算力降價說法）、《供需事件：Anthropic 格密碼論文與後量子加密疑慮、比特幣暴跌與資安股飆漲（M觀點 EP359）》（同一集的加密事件）；Claude 進企業機房是 Anthropic 與 AWS 的合作延伸。

## 7. 慣性、痛點與限制（思辯）

**供需缺口怎麼來的**：本事件不是缺貨題材；是雲端業者自研晶片路線與開放模型策略的發表，需求面（客戶承諾 GW 級）與供給面（先進製程、封裝、記憶體）都是長期變數（推論）。

**慣性**：
1. **把主持人的簡化當發表原文**：3SR 不是『HBM 換成 SRAM』，是 Trainium3 加另一顆 SRAM 晶片、prefill 與 decode 分工。
2. **把『10 倍』當 FP4 專屬**：摘要只說整體算力 10 倍。
3. **把目標上修當訂單**：Trainium4 目標上修是公司自己的路線圖；沒有新的台廠訂單。
4. **把二手 AA 分數當官方榜單**：38 分來自次級整理。
5. **把舊名單當新證據**：世芯、緯穎、金像電的名單是 2025 年底外資預估。
6. **把台廠受惠當確定**：SRAM 晶片的設計與製造夥伴沒查到。

**痛點與最快的解法**（標時點與卡點）：
- **SRAM 晶片的夥伴與量產**：卡點是 Amazon 沒公布；解法是看 3SR 正式供貨（未來幾個月）與台廠法說。
- **Trainium4 如期**：卡點是 2 奈米與先進封裝；解法是看 2027 上半年的 tape-out 與量產報導。
- **台廠訂單證據**：卡點是公司少公告單一客戶；解法是看世芯 11 月營收（12/10 前）與 Q4 法說、緯穎月營收。

**限制**：只有標題與搜尋摘要；Amazon 官網全文、AA 官網、台廠法說都沒讀到；台廠名單是較早外資預估。

**擴產與稼動檢核**：見第 8 節表四。

**敘事陷阱自查**：
1. **簡化≠原文**：3SR 架構。
2. **目標上修≠訂單**。
3. **二手分數≠榜單原文**。
4. **舊名單≠新證據**。
5. **事件≠供需缺口**。

## 8. 擴產與稼動檢核
**表四：擴產與稼動檢核（AWS 自研晶片與開放模型）**

| 公司 | 瓶頸環節 | 現況稼動 | 擴產與資本支出 | 投產或放量時點 | 主要限制 | 證據等級 |
|---|---|---|---|---|---|---|
| AWS（Trainium3、3SR、4） | 先進製程與先進封裝（台積電 3 奈米／2 奈米、CoWoS）、記憶體（HBM 與 SRAM）、電力 | 沒公布 | Anthropic 最多 5 GW、OpenAI 2027 起 2 GW 的承諾；2025 年說 12 個月新增 3.8 GW（舊） | 3SR 有限預覽（12/1）、未來幾個月再加容量；Trainium4 2027 下半年 | SRAM 容量與頻寬沒公布、沒有獨立基準；價格與規模未公布 | 公司說法（二手報導） |
| 台積電（Trainium 晶圓與封裝） | 3 奈米產能與 CoWoS（庫內） | 沒查到 | 沒查到 | 沒查到 | 與輝達、其他 ASIC 客戶共用產能 | 推論 |
| 世芯-KY、緯穎（設計與機櫃） | 設計案量產與機櫃組裝 | 沒查到 | 沒查到 | Trainium3 2026 年放量（較早報導） | 客戶集中；SRAM 晶片的設計夥伴沒查到 | 法人與外資說法（較早） |
| HBM 供應商（SK 海力士、三星、美光） | HBM 容量 | 沒查到 | 沒查到 | 沒查到 | decode 改用 SRAM 對 HBM 單位需求的影響沒有數字（推論） | 推論 |

> 註：稼動沒有公布；真正的檢查點是『SRAM 晶片能不能量產與誰做』『Trainium4 能否 2027 下半年如期』，兩者目前都只有公司說法。

## 9. 誰受惠、誰受傷
- **AWS／Amazon**：自研晶片、開放模型與本地部署三線並進，客戶承諾 GW 級；風險是 SRAM 晶片與 Trainium4 的量產時程（推論）。
- **台灣 ASIC 與機櫃（世芯-KY、緯穎）與台積電**：長期受惠（推論），但 Trainium 客戶集中（Anthropic、OpenAI），世芯對 AWS 依賴高；沒有新訂單證據。
- **輝達與 HBM 供應商**：ASIC 與 SRAM decode 分食推論需求，是競爭壓力（推論）；Trainium4 支援 NVLink Fusion 也代表與輝達並存。
- **開放權重模型生態**：Ergo 讓美國有一個接近一線的開放模型；對硬體與雲端平台有利（主持人觀點）。
- **條件式風險**：若 3SR 量產延後、SRAM 夥伴不是台廠、或 Anthropic 與 OpenAI 的承諾降低，受惠敘事縮水（推論）。

## 10. 怎麼驗證
1. **Amazon 官網全文與簡報**：3SR 的 SRAM 容量與頻寬、供貨時程；Trainium4 的 FP4 口徑；Ergo 的授權與模型卡。
2. **Artificial Analysis 官網**：Ergo 的指數、速度與 token 用量；Inkling 2 的分數。
3. **台廠 11 月營收（12/10 前）與 Q4 法說**：世芯-KY、緯穎、金像電是否提到 Trainium3 放量與 3SR、Trainium4 的專案。
4. **SRAM 晶片的設計與製造夥伴**：Amazon 或供應鏈報導是否揭露。
5. **AI Factory 的 Claude 本地部署**：價格、最小規模與機架內晶片（Trainium 或 Nvidia）。

## 11. 舉一反三：和研究庫相鄰題材對照
- **《供需事件：AWS與TPU 2027～2028年下修及東南亞算力說法（Threads小道消息求證）》**：AWS 下修的傳聞與本次上修目標的方向相反，但口徑不同；本檔補上 re:Invent 路線圖（該檔列為待補）。
- **《世芯-KY（3661）題材與產業》《創意（3443）題材與產業》**：ASIC 設計服務；世芯的 Trainium 敘事，本檔提供目標上修的公司說法。
- **《供需事件：南亞拿下AWS訂單或認證（傳聞求證）》《供需事件：台燿掉AWS訂單 南亞接單（傳聞求證）》**：AWS 平台 CCL 供應鏈傳聞，本次沒有新證據。
- **《供需事件：Anthropic主動踩煞車！新模型延至明年推出》**：Anthropic 與 AWS 的承諾（5 GW）與其自身節奏的對照。

## 12. 傳聞與未證實
- **『Trainium4 FP4 效能是 Trainium3 的 10 倍』**：摘要只說整體算力 10 倍，FP4 口徑未確認。
- **『3SR 價格約兩倍』**：主持人說法，沒有來源。
- **『Inkling 2 為 31 分』**：沒查到；AA 官網數字沒讀到。
- **『Ergo 勝過 Claude Opus 5.5 的程式基準』**：單一標題，沒有基準原文。
- **『Trainium 比輝達慢了快一年』**：主持人觀點，沒有查證。
- **『AI Factory 機架裝 Trainium 伺服器』**：主持人說法；摘要沒說機架內是 Trainium 還是 Nvidia GPU。

## 13. 風險與矛盾
- 全是標題與搜尋摘要；Amazon 官網全文、AA 官網與台廠法說沒讀到；有些搜尋回報『找不到 Ergo 與 AI Factory』，換查詢後才找到，摘要之間有出入。
- Ergo 的 AA 分數、速度與 token 用量來自次級整理（OrcaRouter、AlphaSignal），Amazon 宣稱的 400 tokens/s 與 AA 實測約 164 tokens/s 是不同的量測。
- Trainium3SR 的 EFA 連接與 SRAM 容量沒有 Amazon 證實（一則搜尋說 EFA 是 AWS 與 Cerebras 合作的做法），本檔不採用。
- 台廠名單與營收預估是 2025 年底的外資與法人預估，不是本次發表的證據；『Trainium4 為 2 奈米、世芯承接』是外資說法，Amazon 沒公布。
- 同一集的其他段落（Leopold 的 Situational Awareness 投資信、Meta 與亞馬遜談判商品搜尋與廣告呈現、三星 eSIM 與廣告）本輪看過、沒有研究：Leopold 的信只找到次級與聚合網站的整理，其 1 兆美元 ARR 說法只在標題出現。
- 與既有研究是否衝突：庫內《供需事件：AWS與TPU 2027～2028年下修及東南亞算力說法（Threads小道消息求證）》的『AWS 下修』傳聞沒有證據，與本檔方向相反但不互相證偽；沒有其他衝突。

## 資料來源
- [M觀點 EP359. 少年 AI 股神投資信、亞馬遜加大 AI 戰力、股神巴菲特 RIP（Podcast，2026-12-03 發布；逐字稿 t=56:13～1:08:01 的主持人說法，語音轉文字、名稱可能有同音錯字，Trader／Trainion＝Trainium、Ergo 原文如此）](https://player.soundon.fm/p/b8f5a471-f4f7-4763-9678-65887beda63a/episodes/5db76f7b-b9d4-4068-b9e2-1f0f5e338cf6)
- [Amazon Trainium3SR AI inference chip（Amazon 官網 Key takeaways；僅標題與搜尋摘要：12/1 有限預覽、Trainium3 做 prefill、新的 SRAM 晶片做 decode、Ergo 最高 2,200 tokens/s 對只用 Trainium3 的 400 多）](https://aboutamazon.com/news/aws/aws-trainium3sr-ai-inference-chip)
- [2026 AWS re:Invent News Briefing: AI innovations, AWS news and launches（Amazon 官網；僅標題與搜尋摘要）](https://www.aboutamazon.com/news/aws/aws-re-invent-2026-ai-news-updates)
- [Amazon Trainium Chips Grow Up Big Time, with Trn4 and Trn3SR（Forbes Karl Freund，2026-12-02；僅標題與搜尋摘要）](https://www.forbes.com/sites/karlfreund/2026/12/02/amazon-trainium-chips-grow-up-big-time/)
- [Amazon.com Speeds Data Center Builds, Boosts Trainium4 AI Chip Target at AWS re:Invent（Nasdaq；僅標題與搜尋摘要：Trainium4 目標 10 倍算力，原為 6 倍）](https://www.nasdaq.com/articles/amazoncom-speeds-data-center-builds-boosts-trainium4-ai-chip-target-aws-re-invent)
- [AWS at re:Invent 2026: betting on faster AI infrastructure（Investing.com；僅標題與搜尋摘要）](https://in.investing.com/news/stock-market-news/aws-at-reinvent-2026-betting-on-faster-ai-infrastructure-93CH-5738577)
- [Amazon debuts open weights AI model Ergo, running at up to 2,200 tokens per second on its Trainium chips（VentureBeat；僅標題與搜尋摘要）](https://venturebeat.com/technology/amazon-debuts-open-weights-ai-model-ergo-running-at-up-to-2-200-tokens-per-second-on-its-trainium-chips)
- [Amazon shifts AI strategy with new open weights Ergo model and faster Trainium3SR system（GeekWire，2026；僅標題與搜尋摘要）](https://geekwire.com/2026/amazon-shifts-ai-strategy-with-new-open-weights-ergo-model-and-faster-trainium3sr-system)
- [Amazon releases its first open-weight model, Ergo, to protect enterprise ‘exhaust’（TechCrunch，2026-12-01；僅標題）](https://techcrunch.com/2026/12/01/amazon-releases-its-first-open-weight-model-ergo-to-protect-enterprise-exhaust/)
- [Amazon Ergo（Amazon 官網；僅標題）](https://aboutamazon.com/amazon-ergo)
- [Amazon Ergo Artificial Analysis 38（OrcaRouter；次級整理，僅標題與搜尋摘要：Intelligence Index v5.0.2 得 38、35 個開放權重模型中第二、Kimi K3.1 Pro 47、每任務輸出約 139,000 token 對 GPT-6.1 Terra 約 11,000、AA 實測約 164 tokens/s）](https://www.orcarouter.ai/blog/amazon-ergo-artificial-analysis-38)
- [Amazon’s Ergo beats every U.S. open weights model with 1.1 trillion parameters（AlphaSignal；次級整理，僅標題）](https://alphasignal.ai/news/amazon-s-ergo-beats-every-u-s-open-weights-model-with-1-1-trillion-parameters)
- [AWS and Anthropic bring Claude on-premises through AI Factories（Let’s Data Science；僅標題與搜尋摘要：首次本地部署、價格與規模未公布）](https://letsdatascience.com/news/aws-and-anthropic-bring-claude-on-premises-through-ai-factor-4d72de51)
- [AWS puts Anthropic’s Claude in customer data centres for first time（Dealroom；僅標題與搜尋摘要：Claude Managed Agents）](https://dealroom.co/news/177644-aws-puts-anthropic-s-claude-in-customer-data-centres-for-first-time/)
- [Claude on-prem 與 Nitro v7 隔離說明（Unite.AI；僅搜尋摘要：本地部署為『即將推出』、隔離是 Amazon 的描述）](https://www.unite.ai/?p=542435)
- [AWS and Cerebras collaboration aims to set a new standard for AI inference speed and performance in the cloud（Amazon，2026-03；僅標題與搜尋摘要：Trainium 與 CS-3 以 EFA 連接的分離式推論）](https://press.aboutamazon.com/aws/2026/3/aws-and-cerebras-collaboration-aims-to-set-a-new-standard-for-ai-inference-speed-and-performance-in-the-cloud)
- [Amazon primed to fuse Nvidia’s NVLink into 4th-gen Trainium accelerators（The Register，2025-12-02；僅標題與搜尋摘要）](https://www.theregister.com/2025/12/02/amazon_nvidia_trainium/)
- [AWS Trainium3 掀 AI 新浪潮！大摩點名：這八大台廠將受惠（經濟日報；較早的報導，僅標題與搜尋摘要）](https://money.udn.com/money/amp/story/5607/9189980)
- [亞馬遜AI晶片挑戰輝達！世芯股價飆、緯穎吃大單，盤點台廠亞馬遜晶片供應鏈（104 部落格；較早的報導，僅標題與搜尋摘要）](https://blog.104.com.tw/?p=222177)

