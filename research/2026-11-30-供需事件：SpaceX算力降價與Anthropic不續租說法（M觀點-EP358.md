# 題材研究：供需事件：SpaceX算力降價與Anthropic不續租說法（M觀點 EP358 23:49求證）

> 🤖 AI 研究（2026-11-30 18:11），僅供參考，台股代號已和上市櫃清單核對。
> 狀態：**傳聞**｜時間軸：**短期（3個月內）**

**一句話**：M觀點 EP358（11/30）說 SemiAnalysis 付費筆記稱 SpaceX 小型 Blackwell cluster 現貨報價由每 GPU 小時 15～15.5 美元降到 10～12 美元，且據說 Anthropic 在 Colossus I 租的約 5 萬顆 H100／H200 將在 90 天後不續租。核對：降價與不續租都沒找到公開報導或原文（未證實）；但 90 天書面通知終止條款對得上（Anthropic 5/6 契約與 10/26 S-1 轉述），Colossus 1 是 H100／H200 混合架構、報導稱不再增加 GPU，『不續租部分舊 GPU』在機制上說得通（推論）。不支持『AI 需求變弱』：Anthropic S-1 預計 12 月全部契約容量交付、月付約 31 億美元（較最初每月 12.5 億美元 2.48 倍，契約範圍已擴大）；Ornn B200 指數 11 月中約 9.84 美元（10 月中到 11 月中 +32%、10 月底到 11 月中只 +0.8%）；降到 10～12 美元只是指數的 1.02～1.22 倍（舊報價 1.52～1.58 倍）。5 萬顆約占 Colossus 1 的 22.7%、以 7.78 美元估約 2.84 億美元每月，占 12 月預期月付的 9.2%（算術）。算力價格與租約事件，不是供給缺口；台股標的一律標中性。全部是搜尋摘要，沒有讀到筆記與契約原文。

## 台股供應鏈總表

| 環節 | 代號 | 名稱 | 角色 | 影響 | 股票期貨 |
|---|---|---|---|---|---|
| 台灣 AI 供應鏈（評價與需求節奏） | 2330 | 台積電 | 輝達先進製程與封裝核心供應商；沒有訂單變動的證據，影響是需求預期（推論） | 中性 | CDF／小型QFF／夜盤 |
| 台灣 AI 供應鏈（評價與需求節奏） | 2317 | 鴻海 | AI 伺服器 ODM；曝險比例沒查到 | 中性 | DHF |
| 台灣 AI 供應鏈（評價與需求節奏） | 2382 | 廣達 | AI 伺服器 ODM；曝險比例沒查到 | 中性 | DKF |
| 台灣 AI 供應鏈（評價與需求節奏） | 3231 | 緯創 | AI 伺服器 ODM；曝險比例沒查到 | 中性 | DXF |
| 台灣 AI 供應鏈（評價與需求節奏） | 6669 | 緯穎 | 雲端資料中心伺服器 ODM；曝險比例沒查到 | 中性 | PVF／小型PWF |

<details><summary>觸發來源</summary>

2026-11-30 待檢視清單（未證實）：Podcast M觀點 EP358『SPCX 算力降價傳言、谷歌最近很厲害、巨頭要收 Agent 過路費』00:00 開場提要與 23:49 起的第一主題（score 5，系統 2026-11-30 16:48 看到）——主持人轉述 SemiAnalysis 付費筆記：SpaceX 小型 Blackwell cluster 的現貨報價由每 GPU 小時 15～15.5 美元降到 10～12 美元，且『據說』Anthropic 在 Colossus I 租的約 5 萬顆 H100／H200 將在 90 天後不續租、SpaceX 把這批 GPU 放到市場上（逐字稿為語音轉文字，可能有同音錯字；個人說法，沒核對，不要當成事實）｜https://player.soundon.fm/p/b8f5a471-f4f7-4763-9678-65887beda63a/episodes/dcb9f173-b156-4103-af5c-5e176b5bf7af

</details>

---

# SpaceX 算力降價與 Anthropic 不續租 5 萬顆 Hopper GPU 的說法求證——降價與不續租都沒找到報導（只有 M觀點 轉述 SemiAnalysis 付費筆記），但 90 天通知條款對得上；市場指數仍在高檔、Anthropic 契約容量仍在擴大，沒有需求變弱的證據（2026-11-30）

> 資料說明：寫於 **2026-11-30 傍晚（台北時間，17:52 輪）**。說法來自 Podcast 主持人（M觀點 EP358，2026-11-30 發布，逐字稿為語音轉文字，可能有同音錯字），是個人說法、**未證實**；以下全是搜尋摘要，沒有讀到 SemiAnalysis 付費筆記、SpaceX 與 Anthropic 的契約原文與紐約時報原文；不是投資建議。

## 0. 一句話
**一句話**：M觀點 EP358（11/30）說 SemiAnalysis 付費筆記稱 **SpaceX 小型 Blackwell cluster 的現貨報價由每 GPU 小時 15～15.5 美元降到 10～12 美元**，且**據說 Anthropic 在 Colossus I 租的約 5 萬顆 H100／H200 將在 90 天後不續租**。**核對**：降價與不續租**都沒找到公開報導或原文**（未證實）；但 **90 天書面通知終止條款對得上**（Anthropic 5/6 契約與 10/26 S-1 轉述），Colossus 1 是 H100／H200 等混合架構、報導稱不再增加 GPU、也不適合前沿訓練，所以『不續租部分舊 GPU』在機制上說得通（推論）。**不支持『AI 需求變弱』的資料**：Anthropic S-1 預計 12 月全部契約容量交付、月付約 31 億美元（較最初的每月 12.5 億美元 **2.48 倍**，算術；契約範圍已擴及 Colossus 2，只能當量級）；Ornn B200 指數 11 月中約 9.84 美元（10 月中到 11 月中 +32%，10 月底到 11 月中只 +0.8%，漲勢走完、持平在高檔）；即使降到 10～12 美元也只是市場指數的 **1.02～1.22 倍**（舊報價為 1.52～1.58 倍，算術）。**5 萬顆的金額**：約占 Colossus 1 的 22.7%，以 7.78 美元估約 2.84 億美元每月，占 12 月預期月付 31 億美元的 9.2%（算術）。這是**算力價格與租約事件，不是供給缺口**；需求節奏與資本成本傳導，台股標的一律標中性。

## 1. 觸發與要核的說法
- **觸發**：待檢視清單（未證實）：Podcast M觀點 EP358『SPCX 算力降價傳言、谷歌最近很厲害、巨頭要收 Agent 過路費』（11/30 發布），00:00 開場提要與 23:49 起的第一主題。
- **主持人的說法**：（1）SemiAnalysis 付費筆記：SpaceX 小型 Blackwell cluster 現貨報價由 15～15.5 美元降到 10～12 美元；（2）據說 Anthropic 在 Colossus I 租的約 5 萬顆 H100／H200 在 90 天後不續租（前六個月不能毀約、之後 90 天通知）；（3）主持人自己的判斷：這是小規模 cluster 的報價回到市價，大型叢集仍供不應求；馬斯克說 Google 又要租。
- **本檔做法**：逐項核對（表一）、換算價格（表二）、整理契約時間軸（表三）；**不給價格預測**。與庫內舊研究的關係：11/25 的《長料漲價故事滅失與資料中心建置推遲（股癌 EP717 說法求證）》當時寫『xAI 降價沒找到報導』；本檔補上新說法與契約條款。

## 2. 說法逐項核對
**表一：說法逐項核對（M觀點 EP358 對查到的資料）**

| 說法 | 節目原話（摘要） | 查到的資料 | 判讀 |
|---|---|---|---|
| SpaceX 現貨降價 | SemiAnalysis 付費筆記稱 SpaceX 小型 Blackwell cluster（約百台、兩百台）的現貨報價由每 GPU 小時 15～15.5 美元降到 10～12 美元 | 沒找到公開報導或 SemiAnalysis 原文（付費內容）；SemiAnalysis 有公開的 GPU 指數方法頁，讀數沒取得；11 月中其他指數：Ornn B200 約 9.84 美元、Nebius 8.50、CoreWeave 8.60 | 未證實；若屬實，降到 10～12 美元只是接近市場指數（見表二） |
| Anthropic 不續租 5 萬顆 | 據說 Anthropic 在 Colossus I 租的約 5 萬顆 H100／H200 將在 90 天後不續租，SpaceX 把這批 GPU 放到市場上降價出租 | 沒找到報導；S-1 與多家轉述：契約是每月 12.5 億美元到 2029 年 5 月，任一方可在容量交付後以 90 天書面通知終止；Colossus 1 為 H100／H200 等混合架構、報導稱不再增加 GPU | 條款對得上、事實沒證實；與 Anthropic 契約容量仍在擴大（見下列）的資料不一致 |
| 『前六個月不能毀約』 | 前六個月不能毀約，之後 90 天通知即可 | 只找到 90 天書面通知條款；『前六個月鎖定』沒找到 | 部分對上 |
| Anthropic 需求在變弱？ | 節目問：算力供不應求為什麼 Anthropic 不租、為什麼降價 | Anthropic 10/26 S-1：預計 2026 年 12 月全部契約容量交付、月付約 31 億美元、對 SpaceX 的承諾上限 1,205 億美元（2029 年前）；整體 AI 基礎建設支出約 5,180 億美元、約八成不可取消（網址 slug） | 契約付款由 12.5 億升到約 31 億美元（2.48 倍，算術；範圍擴及 Colossus 2，只能當量級）；沒有需求變弱的證據 |
| 市場平均租金 | 市面 Blackwell 平均約 9～10 美元每 GPU 小時 | Ornn B200 指數 11 月中約 9.84 美元（+32%，對上月）；SemiAnalysis B200 隨選 9 月底 8.01 美元（+79%）；Nebius 8.50、CoreWeave 8.60（11/18） | 對得上；價格仍在高檔 |
| 每 GW 年租金 | 15 美元約等於每 GW 每年 600 億美元、12 美元約 500 億美元 | 15 × 8,760 小時 = 131,400 美元每 GPU 年；600 億 ÷ 131,400 ≈ 45.7 萬顆 GPU 每 GW，約 2.19 kW 每顆（算術反推）；12 美元線性縮放為 480 億 | 量級合理；無法核對來源 |
| Google 又要租 | 馬斯克稱 Google 最近又要跟他們租各種算力 | Google 6/5 簽約：2026 年 10 月到 2029 年 6 月每月 9.2 億美元、約 11 萬顆 GPU（約 11.46 美元每 GPU 小時，算術）；『最近又要租』沒找到 | 舊約對得上；新增需求沒找到 |
| 算力規模 | SpaceX 今年底約 3 GW、明年底 13 GW；Colossus III 亞利桑那明年春季動工、約 6 GW | 13 GW 為公司 2027 年底目標（Q2 財報說法）；Q3 底額定約 1.7 GW（一則摘要）；亞利桑那 Cochise 園區約 500 億美元、最多 6 GW、2027 年 3 月預計動工（待核准）；『Colossus III』名稱沒找到 | 『3 GW』與 1.7 GW 不同；13 GW 與 6 GW 對得上 |
| 紐時專題 | 紐約時報稱 SpaceX 內部把討論群組改名為『Sell Compute because we can't compete』 | 沒找到 | 未證實 |

> 註：全部是搜尋摘要與節目逐字稿；SemiAnalysis 付費筆記、SpaceX 與 Anthropic 契約原文、紐約時報原文本輪都沒讀到；節目逐字稿是語音轉文字，可能有同音錯字。

## 3. 每 GPU 小時價格與契約換算
**表二：每 GPU 小時價格與契約換算（美元；算術）**

| 項目 | 數字 | 來源 | 算術與備註 |
|---|---|---|---|
| SpaceX 現貨報價（說法） | 15～15.5 → 10～12 | 節目轉述 SemiAnalysis（未證實） | 降幅 −20%～−35%（12 ÷ 15 − 1、10 ÷ 15.5 − 1）；舊報價是 Ornn B200 指數 9.84 的 1.52～1.58 倍，新報價是 1.02～1.22 倍 |
| Ornn B200 指數 | 7 月下旬約 6.58；10/11 約 7.45；10 月底約 9.76；11 月中約 9.84 | Crypto Briefing、FourWeekMBA（搜尋摘要） | 7 月下旬到 10 月底 +48.3%；10 月中到 11 月中 +32.1%；10 月底到 11 月中只 +0.8%（算術）：漲勢在 10 月底前已走完，近三週持平在高檔 |
| 其他指數與報價 | SemiAnalysis B200 隨選 9 月底 8.01；AIMultiple 11 月 H100 隨選中位 3.92；Nebius H100 4.50／B200 8.50、CoreWeave H100 6.16／B200 8.60（11/18） | FourWeekMBA、AIMultiple（搜尋摘要） | H100 與 B200 不可直接比較；Ornn 與 SemiAnalysis 方法不同 |
| Anthropic 契約隱含 | 每月 12.5 億美元 ÷（22 萬 GPU × 730 小時）= 7.78；÷（32.5 萬 × 730）= 5.27 | S-1 轉述；FourWeekMBA、Live in the Future（搜尋摘要） | GPU 數用 22 萬或 32.5 萬差距大；後續契約已修訂、每 GPU 價格沒公開 |
| Google 契約隱含 | 每月 9.2 億美元 ÷（11 萬 GPU × 730 小時）= 11.46（以 720 小時計為 11.62，庫內研究用 11.6） | Reuters、The Next Web（搜尋摘要） | 33 個月 × 9.2 億 = 約 304 億美元，與『約 300 億美元』的報導標題相符（算術） |
| 5 萬顆不續租的金額 | 50,000 ÷ 220,000 = 22.7%；× 7.78 × 730 ≈ 2.84 億美元每月（約 34 億美元每年） | 本檔算術（用 7.78 美元估） | 約占 12.5 億美元月付的 22.7%、占 12 月預期月付 31 億美元的 9.2%（算術）；若 5 萬顆是舊 H100／H200，實際單價應低於平均（推論） |

> 註：契約數字與每 GPU 小時單價都是第三方估算，不是 SpaceX 或 Anthropic 公布的價格；Colossus 1 的 GPU 組合與契約修訂後的容量沒有公開細節。

## 4. 契約時間軸
**表三：SpaceX 與 Anthropic、Google 的契約時間軸（搜尋摘要）**

| 日期 | 事件 | 來源狀態 | 備註 |
|---|---|---|---|
| 2026-05-06 | Anthropic 租用 SpaceX 的 Colossus 1（孟菲斯，約 22 萬顆 NVIDIA GPU、300 MW 以上）；S-1：每月 12.5 億美元到 2029 年 5 月（約 450 億美元、三年）；任一方可 90 天書面通知終止 | Bloomberg、Tom's Hardware（搜尋摘要） | Musk 稱是短期合約；5～6 月容量爬坡、費率較低 |
| 2026-06-05 | Google 與 SpaceX 簽多年合約：2026 年 10 月到 2029 年 6 月每月 9.2 億美元、約 11 萬顆 GPU | Reuters、The Next Web（搜尋摘要） | 資料中心與終止權日期各家說法不同 |
| 2026 年 5～10 月 | Anthropic 與 SpaceX.AI 多次簽訂與修訂協議，後來擴及 Colossus 2 | Fortune、Gizmodo 摘要 | 修訂後每 GPU 價格沒公開 |
| 2026-10-26 | Anthropic S-1：對 SpaceX 算力承諾上限 1,205 億美元（2029 年前）；預計 12 月全部容量交付、月付約 31 億美元；交付後任一方 90 天通知可取消 | Fortune、FourWeekMBA、Teslanorth（搜尋摘要） | 1,205 億美元是上限；整體 AI 基礎建設支出約 5,180 億美元 |
| 2026-11-09 | Musk 在 X 回覆：算力若變得充裕又便宜，SpaceX 營收會下降（條件式說法） | Teslanorth（單一來源） | 不是降價或不續租的確認 |
| 2026-11-12 | SpaceX 宣布德州與亞利桑那約 740 億美元資料中心計畫；亞利桑那 Cochise 園區約 500 億美元、最多 6 GW | Bisnow、Inside（搜尋摘要） | 2027 年 3 月預計動工（待核准） |
| 2026-11-28～29 | SemiAnalysis 付費筆記傳出 SpaceX 降價與 Anthropic 不續租（節目轉述） | M觀點 EP358（個人說法） | 沒找到原文 |

> 註：日期以搜尋摘要為準；契約金額是上限、估算與不同範圍的數字並存，不可直接相加。

## 5. 產業鏈因果（垂直）

**一行鏈**：NVIDIA GPU 與電力／資料中心 → 算力出租方（SpaceX、新興雲端、超大規模雲端）→ 前沿模型公司（Anthropic、Google、OpenAI）→ 模型與應用收入。**瓶頸在電力與大型連續叢集**（主持人與 Musk 的說法：超大叢集稀缺、小叢集不稀缺）；現貨價格反映的是短期、小規模的供需，長約反映的是大叢集的取得。

- **價格層**：SpaceX 現貨 15 美元是市場指數的 1.5 倍以上，降到 10～12 美元後只比指數高 2%～22%（算術）；若屬實是『報價回歸市價』（推論），不等於需求下降。
- **契約層**：Anthropic 的契約是長約加 90 天終止權；Colossus 1 的老舊混合 GPU 是最先被替換的（推論）。
- **規模層**：SpaceX 目標 2027 年底 13 GW，對 Q3 底額定約 1.7 GW 是 7.65 倍（算術）；供給大幅增加時，租金下行壓力是長期風險（推論，非本事件）。

## 6. 相關推進力（水平）
- **租金指數**：Ornn、SemiAnalysis、AIMultiple 的 H100／B200 指數 10 月前大漲、11 月高檔；12 月讀數是真正的驗證點。
- **新興雲端融資**：庫內《新興雲端 Nebius、CoreWeave 重挫》與《長料漲價故事滅失…（EP717）》的生死線約 4～5 美元；SpaceX 若降價，錨點下移。
- **Anthropic 與 SpaceX 的關係**：Musk 11/9 稱算力若充裕又便宜，SpaceX 營收會下降（條件式）；Anthropic 對 SpaceX 的依賴與契約修訂。
- **NVIDIA**：庫內《輝達未來 3 天四場關鍵事件》與財報：FY2027 Q3 營收 1,158 億美元、Q4 指引 1,300 億美元（庫內研究）。

## 7. 慣性、痛點與限制（思辯）

**供需缺口怎麼來的**：這不是供給缺口事件，而是**價格與租約的傳聞**：（1）SpaceX 小型 Blackwell 現貨降價——可能是報價回歸市價（15 美元本來比指數高 52%～58%）；（2）Anthropic 不續租 5 萬顆 Hopper——可能是舊 GPU 汰換、轉到 Colossus 2 的 Blackwell，而不是總需求下降（推論，無證據）。

**慣性**：
1. **把『SpaceX 降價』當全市場降價**：Ornn、SemiAnalysis 等指數沒有顯示下跌。
2. **把『不續租』當需求崩**：Anthropic 的契約容量與月付還在往上；5 萬顆只占 Colossus 1 的 22.7%、12 月月付的 9.2%（算術）。
3. **把『價格仍高於市價』當供不應求**：SpaceX 報價長期是市價的 1.5 倍，可能反映的是急用溢價（主持人說法，推論）。
4. **把付費筆記的二手轉述當事實**：本輪沒找到原文。
5. **把 SpaceX 的算力規模目標當現況**：1.7 GW 對 13 GW。

**痛點與最快的解法**（標時點與卡點）：
- **SemiAnalysis 筆記原文與指數讀數**：卡點是付費；公開的 GPU 指數頁可看後續讀數。
- **12 月 Ornn／SemiAnalysis 指數**：連續數週下跌才算趨勢，單週不算（推論）。
- **Anthropic 12 月容量交付與月付**：S-1 預期 12 月全部交付、月付約 31 億美元；若出現下修，才是需求面的證據。
- **SpaceX 財報與 8-K**：客戶集中度、契約修訂、不續租通知；卡點是公開時點。

**限制**：搜尋摘要層級；沒有契約與筆記原文；單價是第三方估算；SpaceX 的 GPU 組合與修訂後容量沒有細節。

**擴產與稼動檢核**：見第 8 節表四。

**敘事陷阱自查**：
1. **『算力降價＝AI 泡沫』**：價格仍在高檔、指數漲幅集中在 7～10 月，目前是持平，不是下跌。
2. **『Anthropic 不續租＝需求變弱』**：契約總額由約 450 億美元（最初 Colossus 1）升到上限 1,205 億美元（S-1，範圍擴及 Colossus 2），月付 2.48 倍（算術，範圍不同，只能當量級）。
3. **『付費筆記＝事實』**：二手轉述，沒有原文。
4. **『90 天條款＝一定會走』**：只是終止權。
5. **『SpaceX 賣算力＝對 AI 看衰』**：Musk 的說法是條件式（算力充裕又便宜才會降營收）。

## 8. 擴產與稼動檢核
**表四：擴產與稼動檢核（AI 算力租賃；稼動與價格取代產能數字）**

| 公司 | 瓶頸環節 | 現況稼動 | 擴產與資本支出 | 投產或放量時點 | 主要限制 | 證據等級 |
|---|---|---|---|---|---|---|
| SpaceX（Colossus 1，孟菲斯） | H100／H200 等混合架構，報導稱無法有效用於前沿訓練 | 報導稱全部租給 Anthropic（約 22 萬顆 GPU、300 MW）；不續租的說法未證實 | 報導稱不再增加 GPU | — | 架構效率低；90 天通知條款 | S-1 與媒體轉述 |
| SpaceX（Colossus 2 與亞利桑那園區） | 電力、建設與融資 | 沒查到 | 亞利桑那約 500 億美元、最多 6 GW、2027 年 3 月預計動工（待核准）；全公司 2027 年底目標 13 GW（Q3 底額定約 1.7 GW） | 2027 年 | 核准、電力與融資；目標與現況差 7.65 倍（算術） | 公司說法與媒體 |
| Anthropic（承租方） | 算力取得 | S-1 預計 12 月全部契約容量交付、月付約 31 億美元 | 整體 AI 基礎建設支出約 5,180 億美元、約八成不可取消（網址 slug） | 2026 年 12 月 | 契約有 90 天通知終止權 | S-1（媒體轉述） |
| 新興雲端（Nebius、CoreWeave） | 融資成本與租金 | 沒查到 | 沒查到 | — | 租金生死線約 4～5 美元（庫內研究） | 庫內研究 |

> 註：逐列檢查四項：稼動滿載卻沒擴廠——SpaceX 與 Anthropic 都在擴；擴產但上游材料沒擴——電力與融資是風險；產能被單一客戶專供——Colossus 1 據報導全部租給 Anthropic，單一客戶；設計產能不等於可出貨——Colossus 1 架構混合、效率低。

## 9. 誰受惠、誰受傷
- **台積電、鴻海、廣達、緯創、緯穎標中性**：沒有訂單或出貨變動的證據；傳導是 AI 算力價格預期與新興雲端的融資環境（推論）。與庫內《長料漲價故事滅失與資料中心建置推遲》《GPU 租金下滑與東南亞日本資料中心說法》的標記一致。
- **情境（推論）**：若降價與不續租屬實並擴大：SpaceX 的現貨定價與營收、新興雲端（租金生死線約 4～5 美元）先承壓；算力買方成本下降。若只是舊 GPU 汰換與報價回歸，對 AI 供應鏈沒有實質影響。

## 10. 怎麼驗證
1. **SemiAnalysis 筆記與公開指數**：筆記原文（付費）與 gpu-index.semianalysis.com 的後續讀數。
2. **Ornn B200／H100 指數與 Nebius、CoreWeave 公告價**：12 月是否連續下跌。
3. **Anthropic 與 SpaceX 的後續文件**：S-1 修正、10-Q、SpaceX 的 8-K 與季報（客戶集中度、契約修訂、終止通知）。
4. **Anthropic 12 月容量交付**：月付是否達約 31 億美元。
5. **紐約時報原文**：群組名稱與『賣算力』的上下文。

## 11. 舉一反三：和研究庫相鄰題材對照
- **《長料漲價故事滅失與資料中心建置推遲（股癌 EP717 說法求證）》**：11/25 當時『xAI 降價沒找到報導』，SpaceX–Google 換算約 11.6 美元每 GPU 小時；本檔補上新的降價說法與 90 天條款。
- **《GPU 租金下滑與東南亞日本資料中心說法（M觀點 EP356）》《AI 算力價格與供過於求風險（Ken Griffin：GPU 像航空座位）》**：同一個『算力價格』題材的更早說法。
- **《新興雲端 Nebius、CoreWeave 重挫》**：租金生死線與融資成本。
- **《SpaceX 與特斯拉合併談判進入最終條款階段》**：SPCX 的公司面背景。

## 12. 傳聞與未證實
- **『SemiAnalysis 稱 SpaceX 現貨降到 10～12 美元』**：主持人轉述付費筆記；沒找到公開報導或原文。
- **『Anthropic 不續租約 5 萬顆 H100／H200』**：『據說』；沒找到報導。
- **『前六個月不能毀約』**：沒找到。
- **『紐約時報：Sell Compute because we can't compete 群組』**：沒找到。
- **『Google 最近又要租』**：沒找到新增合約；只有 6/5 的舊約。
- **『SpaceX 今年底 3 GW』**：與 Q3 底額定約 1.7 GW 的說法不同。

## 13. 風險與矛盾
- 全是搜尋摘要；沒有契約、筆記與紐約時報原文；節目逐字稿可能有同音錯字（例如公司名）。
- Anthropic 契約金額多版本並存：每月 12.5 億美元（約 450 億美元，最初 Colossus 1）、較早報導的上限 845 億美元、S-1 上限 1,205 億美元（含 Colossus 2）與 12 月月付約 31 億美元；範圍與日期不同，不可相加。
- 每 GPU 小時單價有 5.27、7.78、7.92、10.81 等不同估算，取決於 GPU 數與計算方式。
- Anthropic 占 SpaceX 營收比重有 16% 與 34.5% 兩說，無法調和。
- Ornn 指數『+32%』的比較期間是 10 月中到 11 月中；10 月底到 11 月中只 +0.8%（算術）。
- SpaceX 的算力規模：今年底 3 GW（節目）對 Q3 底額定約 1.7 GW（一則摘要）。
- 台廠標中性是推論：沒有訂單變動資料。

## 資料來源
- [M觀點 EP358. SPCX 算力降價傳言、谷歌最近很厲害、巨頭要收 Agent 過路費 ｜ M觀點（2026-11-30 發布；逐字稿 00:00 開場提要與 23:49 起第一主題；個人說法，語音轉文字可能有錯字）](https://player.soundon.fm/p/b8f5a471-f4f7-4763-9678-65887beda63a/episodes/dcb9f173-b156-4103-af5c-5e176b5bf7af)
- [Anthropic to Pay SpaceX Nearly $45 Billion for Computing Deal（Bloomberg Government；僅搜尋摘要）](https://news.bgov.com/artificial-intelligence/anthropic-to-pay-spacex-nearly-45-billion-for-computing-deal)
- [Anthropic to Pay SpaceXAI Up to $120.5B for Nvidia Compute（FourWeekMBA；僅搜尋摘要）](https://fourweekmba.com/ai-anthropic-to-pay-spacexai-up-to-120-5b-for-nvidia-compute/)
- [anthropics s1 ipo reveals the inner workings of its fast evolving compute strategy（Fortune；2026-10-26；標題取自網址；僅搜尋摘要）](https://fortune.com/2026/10/26/anthropics-s1-ipo-reveals-the-inner-workings-of-its-fast-evolving-compute-strategy/)
- [Anthropic Reveals It Will Pay SpaceX Up to $120.5B for AI Compute（Teslanorth；2026-10-26；僅搜尋摘要）](https://teslanorth.com/2026/10/26/anthropic-s1-spacex-120b-compute/)
- [Anthropic's landmark IPO filing shows 12-fold revenue jump, $518B compute bill（InvestmentNews；僅搜尋摘要）](https://investmentnews.com/equities/anthropics-landmark-ipo-filing-shows-12-fold-revenue-jump-518b-compute-bill/268391)
- [By Echo Wang and Sabrina Valle（BusinessDay／Reuters；網址 2026-09-29-anthropic-plans-518bn-ai-infrastructure-spend-80-non-cancellable；標題顯示為作者署名，約八成不可取消的說法取自網址，內容沒讀到）](https://www.businessday.co.za/world/international-companies/2026-09-29-anthropic-plans-518bn-ai-infrastructure-spend-80-non-cancellable/)
- [Get the newsletter（Teslanorth；網址日期 2026/11/09、slug 為 cheaper-ai-compute-spacex-revenue；Musk 在 X 回覆『算力若變得充裕又便宜，SpaceX 營收會下降』的說法可能出自它，單一來源，對應未確認）](https://teslanorth.com/2026/11/09/cheaper-ai-compute-spacex-revenue/)
- [musks colossus 1 ai supercomputers inefficient mixed architecture design couldnt be used to train grok so anthropics using it for inference instead musk readies unified blackwell only colossus 2 for frontier training and potential ipo（Tom's Hardware；標題取自網址；僅搜尋摘要）](https://www.tomshardware.com/tech-industry/artificial-intelligence/musks-colossus-1-ai-supercomputers-inefficient-mixed-architecture-design-couldnt-be-used-to-train-grok-so-anthropics-using-it-for-inference-instead-musk-readies-unified-blackwell-only-colossus-2-for-frontier-training-and-potential-ipo)
- [musks spacex has rented out access to its supercomputers 220 000 nvidia gpus and 300 megawatts of ai compute power to rival anthropic musk says no one set off my evil detector antrhropic also interested in orbital data centers（Tom's Hardware；標題取自網址；僅搜尋摘要）](https://www.tomshardware.com/tech-industry/artificial-intelligence/musks-spacex-has-rented-out-access-to-its-supercomputers-220-000-nvidia-gpus-and-300-megawatts-of-ai-compute-power-to-rival-anthropic-musk-says-no-one-set-off-my-evil-detector-antrhropic-also-interested-in-orbital-data-centers)
- [SpaceX Rents Nvidia GPUs to Anthropic at About $5.27 an Hour（FourWeekMBA；僅搜尋摘要）](https://fourweekmba.com/ai-spacex-rents-nvidia-gpus-to-anthropic-at-about-5-27-an-hour/)
- [← Back to Live in the Future（liveinthefuture.org；網址 stories/anthropic-xai-compute-rental；每 GPU 小時 7.78 美元的估算可能出自它，對應未確認）](https://liveinthefuture.org/stories/anthropic-xai-compute-rental)
- [Datacenter / supercomputer（ActuIA；網址 anthropic-rents-colossus-1-for-125-billionmonth-on-an-xai-park-capped-at-11-capacity；僅搜尋摘要）](https://www.actuia.com/index.php/en/news/anthropic-rents-colossus-1-for-125-billionmonth-on-an-xai-park-capped-at-11-capacity/)
- [Published June 07, 2026（Geo News；網址 elon-musks-spacex-rents-its-super-computing-powers-to-google-in-30-billion-deal；標題取自網址，約 300 億美元的說法來自此網址；僅搜尋摘要）](https://www.geo.tv/latest/667605-elon-musks-spacex-rents-its-super-computing-powers-to-google-in-30-billion-deal)
- [SpaceX lands Google AI compute deal after Anthropic pact ahead of IPO（The Star／Reuters；2026-06-06；僅搜尋摘要）](https://www.thestar.com.my/tech/tech-news/2026/06/06/spacex-signs-cloud-deal-with-google)
- [google spacex 920 million month compute deal（The Next Web；標題取自網址；僅搜尋摘要）](https://thenextweb.com/news/google-spacex-920-million-month-compute-deal)
- [ornn exchange gpu rental prices rising（Crypto Briefing；標題取自網址；僅搜尋摘要）](https://cryptobriefing.com/ornn-exchange-gpu-rental-prices-rising/)
- [Nvidia B200 Rent Jumped 30% in Two Weeks to $9.70 an Hour（FourWeekMBA；僅搜尋摘要）](https://fourweekmba.com/ai-nvidia-b200-rent-jumped-30-in-two-weeks-to-9-70-an-hour/)
- [Nvidia Says GPU Rents Rose; 8-GPU H100s List at $4.50-$6.16（FourWeekMBA；僅搜尋摘要）](https://fourweekmba.com/ai-nvidia-says-gpu-rents-rose-8-gpu-h100s-list-at-4-50-6-16/)
- [gpu index（AIMultiple；僅搜尋摘要）](https://aimultiple.com/gpu-index)
- [GPU Spot-Contract Composite Index methodology（SemiAnalysis；公開的指數方法頁；僅搜尋摘要，讀數沒取得）](https://gpu-index.semianalysis.com/)
- [spacex 10gw in 2027 why its real（SemiAnalysis newsletter；標題取自網址；僅搜尋摘要）](https://newsletter.semianalysis.com/p/spacex-10gw-in-2027-why-its-real?open=false)
- [How SpaceX’s AI Compute Strategy Works, From 1.7 GW to Orbit（FourWeekMBA；僅搜尋摘要）](https://fourweekmba.com/ai-how-spacexs-ai-compute-strategy-works-from-1-7-gw-to-orbit/)
- [SpaceX Unveils $74B Data Center Plans In Texas, Arizona（Bisnow；僅搜尋摘要）](https://www.bisnow.com/news/national/data-center-development/elon-musk-spacex-unveils-74b-data-center-build-out-texas-arizona)
- [SpaceX 砸 500 億美元布局亞利桑那州超級運算園區,6 GW 電力需求引發地方爭議（Inside；僅搜尋摘要）](https://www.inside.com.tw/article/42903-spacex-arizona-supercomputer-tombstone)

