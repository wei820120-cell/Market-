# 題材研究：供需事件：SpaceX算力降價與Anthropic不續租說法（M觀點 EP358 23:49求證）

> 🤖 AI 研究（2026-12-06 08:07），僅供參考，台股代號已和上市櫃清單核對。
> 狀態：**混合**｜時間軸：**短期（3個月內）**

**一句話**：M觀點 EP358（11/30）轉述的 SpaceX 小型 Blackwell 現貨降價（15～15.5 → 10～12 美元，−20%～−35%）與 Anthropic 不續租約 5 萬顆 Hopper，11/25～26 就有 Benzinga、Dataconomy 等多家媒體引述 SemiAnalysis 筆記報導（細節：不續租的是約 5 萬顆 H200，SpaceX 以約 5 美元對 2027 年初交付再租出；SpaceX 與 Anthropic 未證實）——本檔 11/30 版寫『沒找到報導』是錯的，12/6 更正。馬斯克：11/18 稱 Anthropic『極可能』續租、還想再租約 10 GW、Google 也要更多；11/28 在 X 稱大叢集租金漲、小叢集降（另有摘要寫 12/5）；SemiAnalysis 12/4：B300／GB300 合約價 11 月 −10%（首次月降），稱不是需求變弱。各說法口徑不同、可並存，沒有獨立價格資料能拆開；Anthropic 契約容量仍在擴大（12 月月付約 31 億美元），5 萬顆約占 Colossus 1 的 22.7%、12 月預期月付的 9.2%（算術）。算力價格與租約事件，不是供給缺口，台股一律中性；全是標題與搜尋摘要。

## 台股供應鏈總表

| 環節 | 代號 | 名稱 | 角色 | 影響 | 股票期貨 |
|---|---|---|---|---|---|
| 台灣 AI 供應鏈（評價與需求節奏） | 2330 | 台積電 | 輝達先進製程與封裝核心供應商；沒有訂單變動的證據，影響是需求預期（推論） | 中性 | CDF／小型QFF／夜盤 |
| 台灣 AI 供應鏈（評價與需求節奏） | 2317 | 鴻海 | AI 伺服器 ODM；曝險比例沒查到 | 中性 | DHF |
| 台灣 AI 供應鏈（評價與需求節奏） | 2382 | 廣達 | AI 伺服器 ODM；曝險比例沒查到 | 中性 | DKF |
| 台灣 AI 供應鏈（評價與需求節奏） | 3231 | 緯創 | AI 伺服器 ODM；曝險比例沒查到 | 中性 | DXF |
| 台灣 AI 供應鏈（評價與需求節奏） | 6669 | 緯穎 | 雲端資料中心伺服器 ODM；曝險比例沒查到 | 中性 | PVF／小型PWF |

<details><summary>觸發來源</summary>

2026-11-30 待檢視清單（未證實）：Podcast M觀點 EP358『SPCX 算力降價傳言、谷歌最近很厲害、巨頭要收 Agent 過路費』00:00 開場提要與 23:49 起的第一主題（score 5，系統 2026-11-30 16:48 看到）——主持人轉述 SemiAnalysis 付費筆記：SpaceX 小型 Blackwell cluster 的現貨報價由每 GPU 小時 15～15.5 美元降到 10～12 美元，且『據說』Anthropic 在 Colossus I 租的約 5 萬顆 H100／H200 將在 90 天後不續租、SpaceX 把這批 GPU 放到市場上（逐字稿為語音轉文字，可能有同音錯字；個人說法，沒核對，不要當成事實）｜https://player.soundon.fm/p/b8f5a471-f4f7-4763-9678-65887beda63a/episodes/dcb9f173-b156-4103-af5c-5e176b5bf7af｜2026-12-06 07:52 輪更新：待檢視清單 股癌 EP719 t=22:26（引用馬斯克 X 回文，score 7）、M觀點 EP358 t=45:54（Twitter 貼文）；延伸搜尋找到 11/25～26 的多家媒體報導（更正原檔『沒找到報導』）、馬斯克 11/18 與 11/28 的說法、SemiAnalysis 12/4 貼文（未證實；二手摘要）

</details>

---

# SpaceX 算力降價與 Anthropic 不續租 5 萬顆 Hopper GPU 的說法求證（2026-12-06 更新）——降價與不續租 11/25～26 就有多家媒體引述 SemiAnalysis 筆記（11/30 版『沒找到報導』是錯的）；馬斯克稱大叢集租金漲、小叢集降，Anthropic『極可能』續租並想再租約 10 GW；SemiAnalysis 12/4：B300／GB300 合約價 11 月 −10%、不是需求變弱

> **2026-12-06 更新（07:52 輪）**：待檢視清單的股癌 EP719 t=22:26 引用了馬斯克的 X 回文（算力價格仍在上漲）；追查時發現本檔 11/30 版寫『降價與不續租都沒找到公開報導』是**錯的**——標準搜尋當時沒找到，延伸搜尋才找到 11/25～26 的多家媒體報導。本次補上報導、馬斯克的三段說法、SemiAnalysis 12/4 的數據與紐約時報轉述，並更正表一、表三、表四與第 7、10、12、13 節。仍是標題與搜尋摘要；SemiAnalysis 筆記、The Information 與 SpaceX、Anthropic 契約原文沒讀到。

> 資料說明：寫於 **2026-11-30 傍晚（台北時間，17:52 輪）**。說法來自 Podcast 主持人（M觀點 EP358，2026-11-30 發布，逐字稿為語音轉文字，可能有同音錯字），是個人說法、**未證實**；以下全是搜尋摘要，沒有讀到 SemiAnalysis 付費筆記、SpaceX 與 Anthropic 的契約原文與紐約時報原文；不是投資建議。

## 0. 一句話
**一句話**：**M觀點 EP358（11/30）轉述的兩件事——SpaceX 把小型 Blackwell cluster 現貨報價由每 GPU 小時 15～15.5 美元降到 10～12 美元（−20%～−35%）、Anthropic 不續租約 5 萬顆 Hopper——並不是只有節目在講：11/25～26 就有 Benzinga、Dataconomy、Crypto Briefing、Longbridge 等多家媒體引述 SemiAnalysis 的筆記報導**，細節是不續租的是約 5 萬顆 H200（不是 H100）、SpaceX 以約 5 美元對 2027 年初交付再租出（Ornn H200 成交價約 6.53 美元，低約 23%，算術）；SpaceX 與 Anthropic 都沒有證實。**本檔 11/30 版寫『沒找到公開報導』是錯的。** **馬斯克有三段說法**：①11/18 紐約時報 DealBook：Anthropic 告訴他『極可能』繼續租、還想再租約 10 GW，Google 也要更多算力，契約可在 3～6 個月通知下終止（早於 11/25 的筆記，不是對筆記的回應）；②11/28 在 X：大型連續叢集的租金上漲、有時漲很多，小叢集（約 5,000 顆 GPU 以下）下降，沒給價格與客戶（另有摘要把日期寫成 12/5；Longbridge 標題另稱他說平均每 GPU 租金仍在漲）；③12/5 回覆 SemiAnalysis：SpaceX『極想』租外部算力給 Grok 推論，好讓 Colossus 2 專心訓練。**SemiAnalysis 12/4 的公開貼文**：B300、GB300 的 GPU 租賃合約價 11 月 −10%，許多合約是首次月降，但稱**不是需求變弱**——2026 年多數時間 3 年以下的租賃市場幾乎不運作、新供給幾乎都進了 5 年期的實驗室與超大規模雲端合約；SpaceX 在蓋 3 GW 要賣進短期市場，新增容量的租金可能低於現有合約（Yahoo 摘要）。**怎麼讀**：兩邊可以同時為真——小叢集與短約降價、大叢集連續算力仍緊、不續租的是舊 H200 同時要新的更大容量（推論）；Silicon Data 的 B200 指數 11/19 約 6.94 美元（自 9 月初 +23.5%），24 個月合約對現貨的折價由 5 月底 7.9% 擴大到 11/24 的 18.1%，現貨與短約相對緊、長約相對鬆（推論）。5 萬顆的金額與占比沿用原檔算術（約占 Colossus 1 的 22.7%、12 月預期月付 31 億美元的 9.2%）。這仍是**算力價格與租約事件，不是供給缺口**；需求節奏與資本成本傳導，台股標的一律標中性；狀態由『傳聞』改為『混合』。

## 0b. 更新（2026-12-06）：新找到的報導、馬斯克的回應與 SemiAnalysis 12/4 數據
**表 0a：更新後的時間線（報導、馬斯克的回應與 SemiAnalysis 數據；日期有衝突處已標明）**

| 日期 | 事件 | 內容 | 來源與備註 |
|---|---|---|---|
| 2026-11-18 | 馬斯克在紐約時報 DealBook 峰會 | 稱 Anthropic 告訴他『極可能』繼續租 SpaceX 的算力、還想再租約 10 GW；Google 也要更多算力；契約可在 3～6 個月通知下終止。X 上的貼文稱這是對『Anthropic 可能在 2027 年中後退出』報導的反駁 | Venture Atlas（網址日期）、dealroom、The AI Investor、Yahoo Finance（搜尋摘要）；Anthropic 沒證實 10 GW |
| 2026-11-25～26 | SemiAnalysis 筆記被多家媒體引述 | SpaceX 把小型 Blackwell（B200／B300）叢集的現貨報價由約 15～15.5 降到 10～12 美元每 GPU 小時（−20%～−35%）；Anthropic 不續租約 5 萬顆 H200（Ornn H200 成交價約 6.53 美元；SpaceX 以約 5 美元對 2027 年初交付再租出） | Benzinga、Dataconomy（網址日期 11/26）、Crypto Briefing、Longbridge、explainx、Michael Parekh（搜尋摘要）；筆記付費沒讀到；SpaceX 與 Anthropic 未證實 |
| 2026-11-28（一說 12/5） | 馬斯克在 X 的回應 | 大型連續叢集（高頻寬、可訓練）的租金在上漲、有時漲很多；小叢集（約 5,000 顆 GPU 以下）下降；沒給價格與客戶。Longbridge 標題另稱他說 SpaceX 的平均每 GPU 租金仍在漲（日期不明） | Crypto Briefing、FourWeekMBA、Longbridge（搜尋摘要）；日期兩說，股癌 EP719（12/2）已引用，所以不晚於 12/2 |
| 2026-11-30 | The Information（付費）；M觀點 EP358 | The Information 稱一位推論服務業者主管說某些多年期租賃報價降 30～40%（單一來源）；EP358 轉述 SemiAnalysis 筆記 | explainx（搜尋摘要）；The Information 原文沒讀到 |
| 2026-12-02 | 股癌 EP719 t=22:26 | 主持人引用馬斯克 X 回文（價格仍在上漲），說他傾向相信公司負責人（公開說謊要承擔責任），但對『漲得很兇的零組件』仍打問號 | 節目逐字稿（個人說法） |
| 2026-12-04 | SemiAnalysis 公開貼文 | B300 與 GB300 的 GPU 租賃合約價 11 月 −10% MoM（許多合約是首次月降）；稱不是需求變弱：2026 年多數時間 3 年以下的租賃市場幾乎不運作，新供給幾乎都進了 5 年期的實驗室與超大規模雲端合約 | X 貼文轉引、AGI Hunt、Yahoo Finance（搜尋摘要） |
| 2026-12-04～05 | SpaceX 蓋 3 GW 賣進短期市場；馬斯克再回覆 | Yahoo 摘要：SpaceX 蓋 3 GW『If you build it, they will come』，新增容量租金可能低於現有合約；馬斯克稱 SpaceX『極想』租外部算力給 Grok 推論，好讓 Colossus 2 專心訓練 | Yahoo Finance、FourWeekMBA、Digg、Teslanorth（搜尋摘要）；3 GW 與『Q3 底額定約 1.7 GW』口徑不同 |

> 註：全是二手報導與搜尋摘要；筆記、The Information 與契約原文沒讀到；各口徑（SpaceX 自己的平均與大叢集、B300／GB300 合約價、B200 現貨）不同，不能直接互相驗證。

**表 0b：更新後的逐項核對（11/30 版的結論 vs 12/6 新找到的資料）**

| 說法 | 11/30 版的結論 | 12/6 新找到的資料 | 更新後的判斷 |
|---|---|---|---|
| SpaceX 小型 Blackwell 現貨降到 10～12 美元 | 沒找到公開報導（未證實） | 多家媒體 11/25～26 引述 SemiAnalysis 筆記（−20%～−35%）；馬斯克也承認小叢集租金在降，但稱大叢集在漲 | 有出處（二手、筆記付費、SpaceX 未證實）；降價本身不再有爭議，爭議在整體價格方向 |
| Anthropic 不續租約 5 萬顆 H100／H200 | 沒找到報導 | 多家媒體引述 SemiAnalysis：不續租約 5 萬顆 H200；SpaceX 以約 5 美元對 2027 年初交付再租出（較 Ornn 成交價 6.53 美元低約 23%，算術）；一則搜尋摘要稱 Anthropic 高層對賣方分析師說交易不會延長到 2027 年中之後（指哪筆交易不明） | 有出處（二手），SpaceX 與 Anthropic 未證實；與馬斯克 11/18 說的『極可能續租、還要再租約 10 GW』並存——不續租的是舊 H200，續租的是新容量（推論） |
| 『前六個月不能毀約、之後 90 天通知』 | 90 天條款對得上；前六個月沒找到 | 馬斯克 DealBook：契約可在 3～6 個月通知下終止 | 與 S-1 的 90 天書面通知大致相容；『前六個月鎖定』仍沒找到 |
| 馬斯克說 Google 最近又要租 | 沒找到 | Yahoo Finance 標題：Musk says Google wants more compute…（DealBook，11/18）；Google 目前每月約 9.2 億美元（馬斯克）vs 約 8 億美元（紐約時報，搜尋摘要） | 有出處（標題層級）；金額口徑不同 |
| 紐約時報『Sell compute because we can't compete』群組 | 沒找到 | TechRadar 標題（網址）與 EdgeX、MLQ 摘要引述紐約時報：群組改名；SpaceX 租賃業務 Q3 營收約 75.6 億美元、約占總營收 52%（反推總營收約 145 億美元，算術） | 有出處（紐約時報轉述，二手） |
| 整體租金方向 | Ornn B200 近三週持平在高檔；沒有需求變弱的證據 | SemiAnalysis 12/4：B300／GB300 合約價 11 月 −10%、首次月降，稱不是需求變弱；Silicon Data B200 指數 11/19 約 6.94 美元（自 9 月初 5.62 美元 +23.5%，算術），24 個月合約對現貨折價由 5 月底 7.9% 擴大到 11/24 的 18.1%（+10.2 個百分點）；馬斯克：大叢集漲、小叢集降 | 各說法互相矛盾又可並存：現貨與短約偏緊、長約合約價首次下降、小叢集降價；沒有單一指數能驗證 SpaceX 的『平均價上漲』 |

> 註：11/30 版把『沒找到』當成『可能不存在』是錯的：標準搜尋漏掉，延伸搜尋才找到；上表的新資料仍全是二手摘要。

**怎麼讀這些更新**：
- **報導確實存在，但全是二手**：Benzinga、Dataconomy、Crypto Briefing、Longbridge 等引述同一份付費的 SemiAnalysis 筆記，SpaceX 與 Anthropic 都沒證實；11/30 版把『沒找到』當成『可能不存在』是錯的。
- **馬斯克的說法與筆記不一定矛盾**：他承認小叢集在降，講的是大叢集在漲；『Anthropic 極可能續租』是 11/18 說的，早於 11/25 的筆記；不續租舊 H200 與想再租新的約 10 GW 可以並存（推論）。
- **價格方向要看口徑**：SemiAnalysis 12/4 講 B300／GB300 的合約價（−10%）、Silicon Data 講 B200 現貨與期限折價、馬斯克講 SpaceX 自己的平均與大叢集——口徑不同，沒有獨立資料能互相驗證。
- **日期要小心**：馬斯克 X 回文有 11/28 與 12/5 兩說；股癌 EP719（12/2）已引用，所以不晚於 12/2；12/5 的說法可能是另一則回覆或轉載日。

## 1. 觸發與要核的說法
- **觸發**：待檢視清單（未證實）：Podcast M觀點 EP358『SPCX 算力降價傳言、谷歌最近很厲害、巨頭要收 Agent 過路費』（11/30 發布），00:00 開場提要與 23:49 起的第一主題。
- **主持人的說法**：（1）SemiAnalysis 付費筆記：SpaceX 小型 Blackwell cluster 現貨報價由 15～15.5 美元降到 10～12 美元；（2）據說 Anthropic 在 Colossus I 租的約 5 萬顆 H100／H200 在 90 天後不續租（前六個月不能毀約、之後 90 天通知）；（3）主持人自己的判斷：這是小規模 cluster 的報價回到市價，大型叢集仍供不應求；馬斯克說 Google 又要租。
- **本檔做法**：逐項核對（表一）、換算價格（表二）、整理契約時間軸（表三）；**不給價格預測**。與庫內舊研究的關係：11/25 的《長料漲價故事滅失與資料中心建置推遲（股癌 EP717 說法求證）》當時寫『xAI 降價沒找到報導』；本檔補上新說法與契約條款。

## 2. 說法逐項核對
**表一：說法逐項核對（M觀點 EP358 對查到的資料）**

| 說法 | 節目原話（摘要） | 查到的資料 | 判讀 |
|---|---|---|---|
| SpaceX 現貨降價 | SemiAnalysis 付費筆記稱 SpaceX 小型 Blackwell cluster（約百台、兩百台）的現貨報價由每 GPU 小時 15～15.5 美元降到 10～12 美元 | 11/25～26 多家媒體（Benzinga、Dataconomy、Crypto Briefing、Longbridge 等）引述 SemiAnalysis 筆記：SpaceX 把小型 Blackwell（B200／B300）叢集現貨由約 15～15.5 降到 10～12 美元（−20%～−35%）；馬斯克也說小叢集（約 5,000 顆以下）租金在降；11 月中其他指數：Ornn B200 約 9.84、Nebius 8.50、CoreWeave 8.60 | 有出處（二手，筆記付費，SpaceX 未證實）；若屬實，降到 10～12 美元只是接近市場指數（見表二） |
| Anthropic 不續租 5 萬顆 | 據說 Anthropic 在 Colossus I 租的約 5 萬顆 H100／H200 將在 90 天後不續租，SpaceX 把這批 GPU 放到市場上降價出租 | 多家媒體引述 SemiAnalysis：Anthropic 不續租約 5 萬顆 H200，SpaceX 以約 5 美元（Ornn H200 成交價約 6.53）對 2027 年初交付再租出；S-1 與多家轉述：契約每月 12.5 億美元到 2029 年 5 月、任一方可在容量交付後以 90 天書面通知終止；馬斯克 11/18：Anthropic 極可能續租並想再租約 10 GW；Colossus 1 為 H100／H200 等混合架構、報導稱不再增加 GPU | 有出處（二手），SpaceX 與 Anthropic 未證實；『不續租舊 H200』與『要更多新容量』可並存（推論）；與 Anthropic 契約容量仍在擴大的資料不衝突 |
| 『前六個月不能毀約』 | 前六個月不能毀約，之後 90 天通知即可 | 只找到 90 天書面通知條款（S-1 轉述）；馬斯克 DealBook 稱契約可在 3～6 個月通知下終止；『前六個月鎖定』沒找到 | 部分對上 |
| Anthropic 需求在變弱？ | 節目問：算力供不應求為什麼 Anthropic 不租、為什麼降價 | Anthropic 10/26 S-1：預計 2026 年 12 月全部契約容量交付、月付約 31 億美元、對 SpaceX 的承諾上限 1,205 億美元（2029 年前）；整體 AI 基礎建設支出約 5,180 億美元、約八成不可取消（網址 slug） | 契約付款由 12.5 億升到約 31 億美元（2.48 倍，算術；範圍擴及 Colossus 2，只能當量級）；沒有需求變弱的證據 |
| 市場平均租金 | 市面 Blackwell 平均約 9～10 美元每 GPU 小時 | Ornn B200 指數 11 月中約 9.84 美元（+32%，對上月）；SemiAnalysis B200 隨選 9 月底 8.01 美元（+79%）；Nebius 8.50、CoreWeave 8.60（11/18） | 對得上；價格仍在高檔 |
| 每 GW 年租金 | 15 美元約等於每 GW 每年 600 億美元、12 美元約 500 億美元 | 15 × 8,760 小時 = 131,400 美元每 GPU 年；600 億 ÷ 131,400 ≈ 45.7 萬顆 GPU 每 GW，約 2.19 kW 每顆（算術反推）；12 美元線性縮放為 480 億 | 量級合理；無法核對來源 |
| Google 又要租 | 馬斯克稱 Google 最近又要跟他們租各種算力 | Yahoo Finance 標題：Musk says Google wants more compute…（DealBook，11/18）；Google 6/5 簽約：2026 年 10 月到 2029 年 6 月每月 9.2 億美元、約 11 萬顆 GPU（約 11.46 美元每 GPU 小時，算術）；紐約時報的金額約 8 億美元（搜尋摘要，口徑不同） | 有出處（標題層級）；金額口徑不同 |
| 算力規模 | SpaceX 今年底約 3 GW、明年底 13 GW；Colossus III 亞利桑那明年春季動工、約 6 GW | 13 GW 為公司 2027 年底目標（Q2 財報說法）；Q3 底額定約 1.7 GW（一則摘要）；亞利桑那 Cochise 園區約 500 億美元、最多 6 GW、2027 年 3 月預計動工（待核准）；『Colossus III』名稱沒找到 | 『3 GW』與 1.7 GW 不同；13 GW 與 6 GW 對得上 |
| 紐時專題 | 紐約時報稱 SpaceX 內部把討論群組改名為『Sell Compute because we can't compete』 | TechRadar 標題（網址）與 EdgeX、MLQ 摘要引述紐約時報：群組改名；SpaceX 租賃業務 Q3 營收約 75.6 億美元、約占總營收 52%（反推總營收約 145 億美元，算術） | 有出處（紐約時報轉述，二手）；紐約時報原文沒讀到 |

> 註：全部是搜尋摘要與節目逐字稿；SemiAnalysis 付費筆記、The Information、SpaceX 與 Anthropic 契約原文、紐約時報原文都沒讀到；節目逐字稿是語音轉文字，可能有同音錯字。2026-12-06 更新：第 1、2、3、7、9 列已依新找到的報導更正。

## 3. 每 GPU 小時價格與契約換算
**表二：每 GPU 小時價格與契約換算（美元；算術）**

| 項目 | 數字 | 來源 | 算術與備註 |
|---|---|---|---|
| SpaceX 現貨報價（說法） | 15～15.5 → 10～12 | SemiAnalysis 筆記經多家媒體引述（11/25～26）；SpaceX 未證實 | 降幅 −20%～−35%（12 ÷ 15 − 1、10 ÷ 15.5 − 1）；舊報價是 Ornn B200 指數 9.84 的 1.52～1.58 倍，新報價是 1.02～1.22 倍 |
| Ornn B200 指數 | 7 月下旬約 6.58；10/11 約 7.45；10 月底約 9.76；11 月中約 9.84 | Crypto Briefing、FourWeekMBA（搜尋摘要） | 7 月下旬到 10 月底 +48.3%；10 月中到 11 月中 +32.1%；10 月底到 11 月中只 +0.8%（算術）：漲勢在 10 月底前已走完，近三週持平在高檔 |
| 其他指數與報價 | SemiAnalysis B200 隨選 9 月底 8.01；AIMultiple 11 月 H100 隨選中位 3.92；Nebius H100 4.50／B200 8.50、CoreWeave H100 6.16／B200 8.60（11/18） | FourWeekMBA、AIMultiple（搜尋摘要） | H100 與 B200 不可直接比較；Ornn 與 SemiAnalysis 方法不同 |
| Anthropic 契約隱含 | 每月 12.5 億美元 ÷（22 萬 GPU × 730 小時）= 7.78；÷（32.5 萬 × 730）= 5.27 | S-1 轉述；FourWeekMBA、Live in the Future（搜尋摘要） | GPU 數用 22 萬或 32.5 萬差距大；後續契約已修訂、每 GPU 價格沒公開 |
| Google 契約隱含 | 每月 9.2 億美元 ÷（11 萬 GPU × 730 小時）= 11.46（以 720 小時計為 11.62，庫內研究用 11.6） | Reuters、The Next Web（搜尋摘要） | 33 個月 × 9.2 億 = 約 304 億美元，與『約 300 億美元』的報導標題相符（算術） |
| 5 萬顆不續租的金額 | 50,000 ÷ 220,000 = 22.7%；× 7.78 × 730 ≈ 2.84 億美元每月（約 34 億美元每年） | 本檔算術（用 7.78 美元估） | 約占 12.5 億美元月付的 22.7%、占 12 月預期月付 31 億美元的 9.2%（算術）；報導稱 H200 再租價約 5 美元、Ornn H200 成交價約 6.53 美元，低於 7.78 美元的平均估算，與『舊 GPU 單價低於平均』的推論一致（推論） |

> 註：契約數字與每 GPU 小時單價都是第三方估算，不是 SpaceX 或 Anthropic 公布的價格；Colossus 1 的 GPU 組合與契約修訂後的容量沒有公開細節。

## 4. 契約時間軸
**表三：SpaceX 與 Anthropic、Google 的契約與報導時間軸（搜尋摘要；2026-12-06 更新）**

| 日期 | 事件 | 來源狀態 | 備註 |
|---|---|---|---|
| 2026-05-06 | Anthropic 租用 SpaceX 的 Colossus 1（孟菲斯，約 22 萬顆 NVIDIA GPU、300 MW 以上）；S-1：每月 12.5 億美元到 2029 年 5 月（約 450 億美元、三年）；任一方可 90 天書面通知終止 | Bloomberg、Tom's Hardware（搜尋摘要） | Musk 稱是短期合約；5～6 月容量爬坡、費率較低 |
| 2026-06-05 | Google 與 SpaceX 簽多年合約：2026 年 10 月到 2029 年 6 月每月 9.2 億美元、約 11 萬顆 GPU | Reuters、The Next Web（搜尋摘要） | 資料中心與終止權日期各家說法不同 |
| 2026 年 5～10 月 | Anthropic 與 SpaceX.AI 多次簽訂與修訂協議，後來擴及 Colossus 2 | Fortune、Gizmodo 摘要 | 修訂後每 GPU 價格沒公開 |
| 2026-10-26 | Anthropic S-1：對 SpaceX 算力承諾上限 1,205 億美元（2029 年前）；預計 12 月全部容量交付、月付約 31 億美元；交付後任一方 90 天通知可取消 | Fortune、FourWeekMBA、Teslanorth（搜尋摘要） | 1,205 億美元是上限；整體 AI 基礎建設支出約 5,180 億美元 |
| 2026-11-09 | Musk 在 X 回覆：算力若變得充裕又便宜，SpaceX 營收會下降（條件式說法） | Teslanorth（單一來源） | 不是降價或不續租的確認 |
| 2026-11-12 | SpaceX 宣布德州與亞利桑那約 740 億美元資料中心計畫；亞利桑那 Cochise 園區約 500 億美元、最多 6 GW | Bisnow、Inside（搜尋摘要） | 2027 年 3 月預計動工（待核准） |
| 2026-11-18 | 馬斯克在紐約時報 DealBook：Anthropic 極可能續租並想再租約 10 GW；Google 也要更多算力；契約可在 3～6 個月通知下終止 | Venture Atlas、dealroom、The AI Investor（搜尋摘要） | Anthropic 沒證實 10 GW；早於 11/25 的筆記 |
| 2026-11-25～26 | SemiAnalysis 付費筆記被多家媒體引述：SpaceX 小型 Blackwell 現貨 15～15.5 → 10～12 美元；Anthropic 不續租約 5 萬顆 H200 | Benzinga、Dataconomy、Crypto Briefing、Longbridge 等（搜尋摘要） | 筆記付費沒讀到；SpaceX 與 Anthropic 未證實（11/30 版寫『沒找到』是錯的） |
| 2026-11-28（一說 12/5） | 馬斯克在 X：大叢集租金上漲、小叢集下降；平均每 GPU 租金仍在漲 | Crypto Briefing、FourWeekMBA、Longbridge（搜尋摘要） | 日期兩說；沒給價格與客戶 |
| 2026-11-30 | M觀點 EP358 轉述降價與不續租；The Information（付費）稱某些多年期報價降 30～40%（單一主管說法） | M觀點（個人說法）、explainx（搜尋摘要） | The Information 原文沒讀到 |
| 2026-12-04 | SemiAnalysis 公開貼文：B300／GB300 合約價 11 月 −10%（首次月降），稱不是需求變弱 | X 貼文轉引、AGI Hunt、Yahoo Finance（搜尋摘要） | 口徑是合約價，不是 SpaceX 現貨 |
| 2026-12-05 | 馬斯克再回覆：SpaceX 極想租外部算力給 Grok 推論，讓 Colossus 2 專心訓練 | FourWeekMBA、Digg、Teslanorth（搜尋摘要） | 日期與前一則可能混淆 |

> 註：日期以搜尋摘要為準；契約金額是上限、估算與不同範圍的數字並存，不可直接相加。2026-12-06 更新：補上 11/18～12/5 的列，並更正原 11/28～29 列。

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

**供需缺口怎麼來的**：這不是供給缺口事件，而是**價格與租約的報導與反駁**：（1）SpaceX 小型 Blackwell 現貨降價——多家媒體引述 SemiAnalysis 筆記，馬斯克承認小叢集在降、稱大叢集在漲；可能是報價回歸市價（15 美元本來比指數高 52%～58%）；（2）Anthropic 不續租約 5 萬顆 H200——可能是舊 GPU 汰換、轉到更新更大的容量（馬斯克 11/18 稱還想再租約 10 GW），而不是總需求下降（推論）；（3）SemiAnalysis 12/4：B300／GB300 合約價 11 月 −10%、稱不是需求變弱，因為新供給幾乎都進了 5 年期合約、短約市場很薄。

**慣性**：
1. **把『SpaceX 降價』當全市場降價**：Ornn、SemiAnalysis 等指數沒有顯示下跌。
2. **把『不續租』當需求崩**：Anthropic 的契約容量與月付還在往上；5 萬顆只占 Colossus 1 的 22.7%、12 月月付的 9.2%（算術）。
3. **把『價格仍高於市價』當供不應求**：SpaceX 報價長期是市價的 1.5 倍，可能反映的是急用溢價（主持人說法，推論）。
4. **把付費筆記的二手轉述當事實**：多家媒體引述同一份付費筆記，原文沒讀到；SpaceX 與 Anthropic 都沒證實。
5. **把 SpaceX 的算力規模目標當現況**：1.7 GW 對 13 GW。
6. **把馬斯克的『價格上漲』當全市場事實**：他沒給價格與客戶；SemiAnalysis 同期稱合約價 −10%；兩者口徑不同。
7. **把『Anthropic 極可能續租』當對筆記的反駁**：那是 11/18 的說法，早於 11/25 的筆記；不續租的是舊 H200，續租的是新容量（推論）。
8. **把更正前的『沒找到報導』當結論**：11/30 版漏掉 11/25～26 的多家報導。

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
| SpaceX（Colossus 1，孟菲斯） | H100／H200 等混合架構，報導稱無法有效用於前沿訓練 | 報導稱全部租給 Anthropic（約 22 萬顆 GPU、300 MW）；SemiAnalysis 筆記（二手）稱 Anthropic 不續租約 5 萬顆 H200、SpaceX 以約 5 美元再租出（2027 年初交付）；馬斯克稱 Anthropic 極可能續租並要更多（11/18） | 報導稱不再增加 GPU | — | 架構效率低；90 天通知條款 | S-1 與媒體轉述 |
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
5. **紐約時報原文**：群組名稱、租賃營收（Q3 約 75.6 億美元，二手轉述）與『賣算力』的上下文。
6. **SemiAnalysis 後續月報與指數**：12 月 B300／GB300 合約價是否再降；Silicon Data B200 指數與 24 個月合約折價（11/24 為 18.1%）。
7. **馬斯克原貼文與官方說法**：X 貼文的日期（11/28 或 12/5）；Anthropic 與 SpaceX 對不續租與 10 GW 的正式說法或 8-K。

## 11. 舉一反三：和研究庫相鄰題材對照
- **《長料漲價故事滅失與資料中心建置推遲（股癌 EP717 說法求證）》**：11/25 當時『xAI 降價沒找到報導』，SpaceX–Google 換算約 11.6 美元每 GPU 小時；本檔補上新的降價說法與 90 天條款。
- **《GPU 租金下滑與東南亞日本資料中心說法（M觀點 EP356）》《AI 算力價格與供過於求風險（Ken Griffin：GPU 像航空座位）》**：同一個『算力價格』題材的更早說法。
- **《新興雲端 Nebius、CoreWeave 重挫》**：租金生死線與融資成本。
- **《SpaceX 與特斯拉合併談判進入最終條款階段》**：SPCX 的公司面背景。

## 12. 傳聞與未證實
- **『SemiAnalysis 稱 SpaceX 現貨降到 10～12 美元』**：多家媒體 11/25～26 引述筆記；筆記原文付費沒讀到；SpaceX 沒證實；馬斯克承認小叢集租金在降、但稱大叢集在漲。
- **『Anthropic 不續租約 5 萬顆 H200』**：多家媒體引述；SpaceX 與 Anthropic 沒證實；馬斯克 11/18 說 Anthropic 極可能續租並想再租約 10 GW（Anthropic 沒證實）。
- **『前六個月不能毀約』**：沒找到；馬斯克說可在 3～6 個月通知下終止。
- **『平均每 GPU 租金仍在上漲、大叢集漲得很多』（馬斯克）**：沒有價格、客戶或獨立數據；SemiAnalysis 同期稱合約價 −10%，口徑不同。
- **『某些多年期租賃報價降 30～40%』（The Information 引一位主管）**：單一來源、付費牆，原文沒讀到。
- **『SpaceX 今年底 3 GW』**：與 Q3 底額定約 1.7 GW 不同；Yahoo 摘要稱 SpaceX 在蓋 3 GW 要賣進短期市場。
- **馬斯克 X 回文的日期**：11/28 與 12/5 兩說，沒有原貼文可核。

## 13. 風險與矛盾
- 全是搜尋摘要；沒有契約、筆記與紐約時報原文；節目逐字稿可能有同音錯字（例如公司名）。
- Anthropic 契約金額多版本並存：每月 12.5 億美元（約 450 億美元，最初 Colossus 1）、較早報導的上限 845 億美元、S-1 上限 1,205 億美元（含 Colossus 2）與 12 月月付約 31 億美元；範圍與日期不同，不可相加。
- 每 GPU 小時單價有 5.27、7.78、7.92、10.81 等不同估算，取決於 GPU 數與計算方式。
- Anthropic 占 SpaceX 營收比重有 16% 與 34.5% 兩說，無法調和。
- Ornn 指數『+32%』的比較期間是 10 月中到 11 月中；10 月底到 11 月中只 +0.8%（算術）。
- SpaceX 的算力規模：今年底 3 GW（節目）對 Q3 底額定約 1.7 GW（一則摘要）。
- 台廠標中性是推論：沒有訂單變動資料。
- **更正**：本檔 11/30 版寫『降價與不續租都沒找到公開報導』是錯的——標準搜尋沒找到，延伸搜尋才找到 11/25～26 的多家媒體報導；這是搜尋方式造成的漏掉，不是報導不存在。
- **日期衝突**：馬斯克 X 回文 11/28 vs 12/5；SemiAnalysis 11/25 的付費筆記（SpaceX 降價與不續租）與 12/4 的公開貼文（B300／GB300 合約價 −10%）是兩份不同的東西。
- **互相矛盾又可並存**：大叢集租金漲 vs 合約價降；Anthropic 不續租舊 H200 vs 想再租約 10 GW；都沒有獨立價格資料可驗。
- **金額口徑**：Google 每月約 9.2 億美元（馬斯克）vs 約 8 億美元（紐約時報，搜尋摘要）。
- **來源品質**：多數是聚合網站與二手轉述（FourWeekMBA、Longbridge、Crypto Briefing、explainx 等）；SemiAnalysis 筆記與 The Information 原文付費沒讀到。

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
- [Elon Musk's SpaceX Slashes Nvidia Blackwell GPU Rental Rates by Up to 35%, While Anthropic May Not Renew - Benzinga（Benzinga，2026-11；僅標題與搜尋摘要）](https://www.benzinga.com/markets/tech/26/11/63668386/elon-musks-spacex-slashes-nvidia-blackwell-gpu-rental-rates-by-up-to-35-while-anthropic-may-not-renew-h200-deal-report)
- [SpaceX Cuts Blackwell GPU Spot Prices As Anthropic Exits H200 Deal - Dataconomy（Dataconomy，網址日期 2026-11-26；僅標題與搜尋摘要）](https://dataconomy.com/2026/11/26/spacex-cuts-blackwell-gpu-spot-prices-as-anthropic-exits/)
- [SpaceX Cuts Blackwell GPU Spot Prices to $10-$12 as Anthropic Exits H200 Cluster（KuCoin 快訊；僅標題）](https://www.kucoin.com/news/flash/spacex-cuts-blackwell-gpu-spot-prices-to-10-12-as-anthropic-exits-h200-cluster)
- [SpaceX reportedly slashes Blackwell GPU rents as Anthropic hands back 50,000 H200s（Crypto Briefing；僅標題與搜尋摘要）](https://cryptobriefing.com/spacex-reportedly-slashes-blackwell-gpu-rents-as-anthropic-hands-back-50000/)
- [SpaceX Reportedly Cuts Blackwell GPU Rental Rates by Up to 35% and Sublets Returned H200 Chips from Anthropic at Discoun…（Longbridge；僅標題：降價最多 35%、轉租 Anthropic 退回的 H200）](https://longbridge.com/en/news/306836236)
- [SpaceX Cuts Blackwell Spot to $10–12: What's Verified（explainx 的查證文章；僅標題）](https://explainx.ai/blog/spacex-blackwell-spot-price-cut-anthropic-h200-exit-claimed-vs-verified-november-2026)
- [AI: SpaceX, the First Canary in the AI Chip Rental Mine. AI-RTZ #1286（電子報；僅標題與搜尋摘要）](https://michaelparekh.substack.com/p/ai-spacex-the-first-canary-in-the)
- [SpaceX sees sharp rise in GPU rental prices for large clusters, says Musk（Crypto Briefing；僅標題與搜尋摘要：馬斯克稱大叢集租金上漲）](https://cryptobriefing.com/spacex-gpu-rental-prices-rise-musk/)
- [Musk: SpaceX Big-Cluster GPU Rents Rise as Small Ones Fall - FourWeekMBA（FourWeekMBA；聚合網站，僅標題與搜尋摘要）](https://fourweekmba.com/ai-musk-spacex-big-cluster-gpu-rents-rise-as-small-ones-fall/)
- [Elon Musk Says SpaceX's Average GPU Rental Price Is Rising Despite Reported Cuts of Up to 35%（Longbridge；僅標題：平均租金仍在漲、儘管報導降價最多 35%）](https://longbridge.com/news/307256107)
- [Musk Says SpaceX 'Desperately' Wants to Rent GPUs for Grok - FourWeekMBA（FourWeekMBA；聚合網站，僅標題與搜尋摘要）](https://fourweekmba.com/ai-musk-says-spacex-desperately-wants-to-rent-gpus-for-grok/)
- [SpaceX Seeks More GPU Capacity to Run Grok（Teslanorth，網址日期 2026-12-05；僅標題）](https://teslanorth.com/2026/12/05/spacex-rent-gpu-compute-grok-colossus-2/)
- [SpaceX Is Building 3GW on “If You Build It, They Will Come.” GPU Rents Just Eased 10%, per SemiAnalysis（Yahoo Finance；僅標題與搜尋摘要：SemiAnalysis 12/4、SpaceX 蓋 3 GW）](https://finance.yahoo.com/technology/ai/articles/spacex-building-3gw-build-come-143536935.html)
- [P Equity Research 📰 on X: "SemiAnalysis on Blackwell pricing: "GPU rental contract prices for B300s and GB300s eased 10% MoM in November. For many contracts, it’s the first time we’re seeing prices ease off MoM." "This isn’t weak demand. Demand remains strong. For most of 2026 the sub-3-year ren… / X（X 貼文轉引 SemiAnalysis；僅標題與搜尋摘要）](https://x.com/pequityresearch/status/2128884378486878267)
- [GPU Rental Prices: Large Clusters Up, Contracts Down?（explainx 的查證文章；僅標題與搜尋摘要：The Information 30～40%、Silicon Data、GPU Rental Prices 資料）](https://explainx.ai/blog/gpu-rental-prices-large-clusters-musk-the-information-claimed-vs-verified-december-2026)
- [The AI Investor on X: "Elon Musk said at the NYT DealBook Summit that Anthropic told him their most likely plan is to rent an extra 10 GW of compute from SpaceX. This pushes back against recent reports that Anthropic might walk away from the deal after mid-2027." / X（X 貼文；僅標題：DealBook 的 10 GW）](https://x.com/The_AI_Investor/status/2123225910052823544)
- [Musk at DealBook: SpaceX and Tesla 'probably' better together, Anthropic wants 10GW more SpaceX compute, and he regrets his midterm spending（dealroom；僅標題）](https://dealroom.co/news/x-2123214099199004964-musk-at-dealbook-spacex-and-tesla-probably-better-together-anthropic-wan/)
- [Elon Musk Says Anthropic 'Extremely Likely' to Expand SpaceX Compute Deal, Could Seek 10 Gigawatts More: 'That’s a Big Number'（Yahoo Finance；僅標題與搜尋摘要）](https://finance.yahoo.com/technology/ai/articles/elon-musk-says-anthropic-extremely-023013755.html)
- [Musk says Anthropic may want 10 more gigawatts from SpaceX - Venture Atlas（Venture Atlas，網址日期 2026-11-18；僅標題）](https://www.ventureatlas.org/news/2026-11-18-musk-dealbook-anthropic-compute)
- [Musk says Google wants more compute as SpaceX grows more reliant on its rivals（Yahoo Finance；僅標題）](https://finance.yahoo.com/technology/article/musk-says-google-wants-more-compute-as-spacex-grows-more-reliant-on-its-rivals-174256813.html)
- [Elon Musk warned SpaceX engineers that 'wasting GPUs' is a firing offense — because Anthropic and Google are paying billions to rent that exact capacity（TechRadar；僅標題與搜尋摘要：轉述紐約時報）](https://www.techradar.com/pro/sell-compute-because-we-cant-compete-elon-musk-warns-renting-out-spacexs-compute-might-be-more-profitable-than-developing-new-ai-capabilities)
- [SpaceX makes more money renting AI compute to Anthropic and Google than building Grok, Musk says（EdgeX；僅標題與搜尋摘要：轉述紐約時報的租賃營收）](https://pro.edgex.exchange/news/article/spacex-compute-rentals-anthropic-google-grok)
- [Nvidia B200 Rental Prices Jump 23.5% as GPU Credit Tightens（FourWeekMBA；聚合網站，僅標題與搜尋摘要：Silicon Data B200 指數）](https://fourweekmba.com/ai-b200-rents-rose-23-5-since-august-as-gpu-credit-tightened/)
- [Silicon Data：GPU 租金曲線與信用緊縮（頁面標題為『Bank of America and Citi Invest in Silicon DataRead the announcement』；僅搜尋摘要：24 個月合約對現貨折價）](https://www.silicondata.com/blog/gpu-rental-curves-credit-squeeze-b200-h100)

