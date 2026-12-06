# 題材研究：MicroLED顯示與光互連（Threads說法求證）

> 🤖 AI 研究（2026-12-06 11:13），僅供參考，台股代號已和上市櫃清單核對。
> 狀態：**混合**｜時間軸：**長期（1年以上）**

**一句話**：貼文說『MicroLED 過去十年從未來最強的顯示技術跌落神壇、又被搞光通訊的拾起希望』大致屬實：顯示端 Omdia 估 MicroLED 顯示營收 2025 年約 5,240 萬美元、2026 年約 1.05 億美元（約 2 倍，算術），動能是近眼、智慧手錶與公共顯示；光互連端 2026 年成形——TrendForce 估 Micro LED CPO 光收發模組 2028 下半年起放量、2030 年約 8.48 億美元；微軟 MOSAIC 與聯發科主動光纜、Avicena（與台積電合作、富采製造）、Credo 併購 Hyperlume、ams OSRAM 2027、Kopin 與 Fabric.AI（2027 年 CES）、友達整合富采與鼎元、錼創與光循合作。要分開的是：全是示範、送樣與合作宣布，沒有量產出貨或訂單，標準未定；節能數字比較對象與距離不同（銅纜 5%、10 公分內 5%～10%、比傳統光學降 30%～50%），沒有獨立量測；大立光董事長 10/8 質疑（走光纖陣列路線、立場不中立）、錼創董事長稱約 2 年商品化、富采稱生態系 2028 年左右成形；貼文的顯示面描述（錼創約 30 微米、4,500 nits）沒逐一核對，貼文光通訊段落被截斷沒看到。台股：富采、鼎元受惠（題材層級、尚無營收），其餘中性；新技術導入期，不是供需缺口；全是標題與搜尋摘要。

## 台股供應鏈總表

| 環節 | 代號 | 名稱 | 角色 | 影響 | 股票期貨 |
|---|---|---|---|---|---|
| 顯示應用層：電視、穿戴、車用、AR——營收小、預測分歧，動能在近眼、智慧手錶與公共顯示 | 2409 | 友達 | 面板本業；Micro LED 與 CPO 模組整合是長期選項、尚無營收 | 中性 | CHF |
| 顯示應用層：電視、穿戴、車用、AR——營收小、預測分歧，動能在近眼、智慧手錶與公共顯示 | 3481 | 群創 | 面板本業；傳透過先發電光取得 Micro LED 資源（未核對） | 中性 | DQF |
| Micro LED 晶粒與外延（上游）：GaN 外延與晶粒量產——光互連的元件來源 | 3714 | 富采 | Avicena 的 Micro LED 製造夥伴、光互連展示；題材層級、尚無營收 | 受惠 | QBF |
| 光接收器與模組整合：PD、CMOS、光纖耦合與 CPO 封裝——瓶頸在標準與量產 | 2426 | 鼎元 | 光接收器 PD；友達 CPO 模組的接收端夥伴；另有雷射光學 PD 缺貨的既有營收（庫內） | 受惠 | 無 |
| 光接收器與模組整合：PD、CMOS、光纖耦合與 CPO 封裝——瓶頸在標準與量產 | 8111 | 立碁 | 光電族群輪動；矽光子樣品 2026 Q4（庫內） | 中性 | 無 |
| 系統與晶片：微軟、聯發科、Avicena、Credo、Marvell＋Mojo Vision、Kopin＋Fabric.AI——示範與送樣階段 | 2454 | 聯發科 | 與微軟的 Micro LED 主動光纜合作（TrendForce 標題）；無營收證據 | 中性 | DVF／小型PUF |
| 系統與晶片：微軟、聯發科、Avicena、Credo、Marvell＋Mojo Vision、Kopin＋Fabric.AI——示範與送樣階段 | 2330 | 台積電 | 與 Avicena 合作（角色沒核對） | 中性 | CDF／小型QFF／夜盤 |
| 路線競爭：雷射（VCSEL、DFB、CW）與光纖陣列——主流缺貨路線，Micro LED 是短距補充 | 3008 | 大立光 | 質疑 Micro LED 光互連；走光纖陣列（FAU）路線 | 中性 | IJF／小型OLF |
| 路線競爭：雷射（VCSEL、DFB、CW）與光纖陣列——主流缺貨路線，Micro LED 是短距補充 | 3081 | 聯亞 | InP 磊晶與雷射（庫內）；Micro LED 分走短距市場的風險未證實 | 中性 | OTF |
| 路線競爭：雷射（VCSEL、DFB、CW）與光纖陣列——主流缺貨路線，Micro LED 是短距補充 | 4979 | 華星光 | 光收發模組與 CW 雷射（庫內）；同上 | 中性 | 無 |
| 路線競爭：雷射（VCSEL、DFB、CW）與光纖陣列——主流缺貨路線，Micro LED 是短距補充 | 3105 | 穩懋 | GaAs 代工（VCSEL 可能）；同上 | 中性 | NAF／小型QIF |

<details><summary>觸發來源</summary>

2026-12-06 09:52 輪｜待檢視清單：Threads @the_galeward 一則（2026-12-06 03:01 台北；標籤：蘋果、三星、谷歌、Meta）｜https://www.threads.com/@the_galeward/post/Dgk-6SQkrZX｜未證實（個人帳號的投資產業文）：『何去何從的 MicroLED 產業：過去十年從未來最強的顯示技術跌落神壇、又被搞光通訊的拾起希望；錼創量產晶粒約 30 微米、比 MiniLED 小一個量級；無機 GaN 比 OLED 更亮、更耐溫、壽命長、無烙印、反應快；電視持續推進但成本高；穿戴起初因亮度（4,500 nits）採用、OLED 追上後擱置』（內文在顯示面處被截斷，光通訊段落沒看到）

</details>

---

# MicroLED顯示與光互連（Threads說法求證）——『顯示神壇跌落、被光通訊拾起』大致屬實：顯示營收仍小（Omdia 2026 年約 1.05 億美元），光互連在 2026 年成形但還在示範與送樣（TrendForce 預估 2028 下半年起放量、2030 年約 8.48 億美元），節能數字與可行性有爭議（2026-12-06）

> 資料說明：寫於 **2026-12-06 上午（台北時間，09:52 輪）**。待檢視清單的 Threads @the_galeward 一則是**個人帳號的投資產業文（未證實）**，內文在顯示面處被截斷，光通訊段落沒看到；本檔用英文與中文搜尋摘要核對顯示面的說法，並補上光互連的現況（TrendForce、Digitimes、數位時代、UDN 等，僅標題與搜尋摘要）。標準搜尋第一次回報沒有 Avicena、微軟與錼創的資料，延伸搜尋才找到。本檔不是投資建議。

> **更正（2026-12-06 10:52 輪）**：09:52 版把『2～3 年內成熟』的說法歸給『富采董事長李允立』，這是錯的。李允立是**錼創**董事長（2026-03 稱 Micro LED 應用於網通 2～3 年有機會；2026-09-01 稱光通訊約 2 年商品化、先取代 10 公尺內銅線）；**富采董事長是彭双浪**（也是友達董事長），富采自己的說法是整體生態系要到 2028 年左右才成形、可靠度驗證需 3,000 小時以上。錯的原因是我把搜尋摘要裡的職稱當成事實、沒有回頭核對；已在表三、表四、第 0 節、第 7 節、第 12 節與結論改正。另補：12/2 Avicena 與富采宣布策略合作（代工製造、製程開發與量產，數量與時程未披露），見庫內《富采（3714）題材與產業》。

## 0. 一句話
**一句話**：**貼文說『MicroLED 過去十年從未來最強的顯示技術跌落神壇、又被搞光通訊的拾起希望』——大致屬實**：顯示端 Omdia 估 MicroLED 顯示營收 2025 年約 5,240 萬美元、2026 年約 1.05 億美元（約 2 倍，算術），動能是近眼、智慧手錶與公共顯示，大型電視牆仍是高價小量；**光互連端 2026 年成形**——TrendForce 估 Micro LED CPO 光收發模組 2028 下半年起明顯放量、2030 年約 8.48 億美元；微軟的 MOSAIC 架構與聯發科的主動光纜、Avicena（與台積電合作、富采製造）、Credo 併購 Hyperlume、ams OSRAM 目標 2027、Kopin 與 Fabric.AI（2027 年 CES 展示）、友達整合富采 Micro LED 與鼎元光接收器、錼創與光循合作。**要分開的是**：①**全是示範、送樣與合作宣布**，沒有量產出貨或客戶訂單；標準未定、沒有成熟的高量 BOM；②**節能數字比較對象與距離都不同**（媒體標題稱功耗只有銅纜的 5%、友達董事長稱 10 公分以內約 5%～10%、Kopin 稱比傳統光學降 30%～50%），沒有獨立量測；③**大立光董事長林恩平 10/8 公開質疑**（『我個人覺得 Micro LED 不太可能』，指功耗、尺寸與效率），但他走光纖陣列路線、立場不中立；錼創董事長稱約 2 年商品化（3 月稱 2～3 年有機會），富采則稱生態系要到 2028 年左右才成形；④貼文的顯示面描述（錼創約 30 微米量產、4,500 nits、OLED 追上）來自貼文，沒逐一核對；『手錶擱置』與 Omdia 把智慧手錶列為動能不完全一致。**台股**：富采、鼎元標『受惠（題材層級、尚無營收）』，友達、群創、聯發科、台積電、大立光、立碁與雷射路線廠中性。**這是新技術導入期，不是供需缺口。狀態：混合（光互連題材有多方報導，但全在示範階段；顯示面與貼文說法部分未核對）。**

## 1. 觸發與核對
- **觸發**：待檢視清單 Threads @the_galeward（12/6 03:01 台北）：『何去何從的 MicroLED 產業』——顯示面的歷史、錼創晶粒尺寸、GaN 對 OLED 的優點、電視與穿戴的現況，並說又被搞光通訊的拾起希望。
- **本檔核對的結果**：①顯示營收小、預測分歧（表一）；②光互連成形但在示範階段（表二）；③節能、時程與質疑並存（表三）；④貼文後半（光通訊）沒看到，本檔用公開報導補。

## 2. 貼文說法逐項核對
**表一：貼文說法逐項核對（貼文是個人帳號的投資產業文，內文只到顯示面；以下出自標題與搜尋摘要）**

| 說法 | 找到的證據 | 沒找到的 | 判斷 |
|---|---|---|---|
| 『過去十年 MicroLED 從未來最強的顯示技術跌落神壇』 | Omdia（2026-02）：MicroLED 顯示營收 2025 年約 5,240 萬美元、2026 年約 1.05 億美元（約 2 倍，算術），成長由近眼、智慧手錶與公共顯示帶動；大型 MicroLED 牆仍是高價小量；其他市場報告 2026 年規模約 7.7 億（Credence）、22.5 億（Fortune）、24 億美元（Persistence），是 Omdia 的 7.4、21.3、22.8 倍（算術） | 『神壇』是敘事；各報告口徑差一到兩個數量級 | 方向對（營收小）；市場規模口徑不一 |
| 『錼創量產的晶粒尺寸約 30 微米，比 MiniLED 小一個量級』 | 貼文說法；錼創法說標題（UDN）：下半年可望優於上半年、AI 眼鏡明年出貨、光通訊引領動能 | 30 微米與 MiniLED 尺寸對比沒逐一核對（MiniLED 約百微米級是通識，推論） | 未核對 |
| 『無機 GaN 比 OLED 更亮、耐溫、壽命長、無烙印、反應快』 | 貼文說法；一般技術通識 | 沒有獨立資料 | 通識，未核對 |
| 『電視持續推進但成本高；穿戴起初因亮度（4,500 nits）採用，OLED 追上後擱置』 | Omdia 與市場報告仍把智慧手錶、近眼、公共顯示列為 2026 年動能；大型電視牆仍是高價小量 | 手錶專案『擱置』沒找到確認；Omdia 把智慧手錶當動能，與貼文不完全一致（可能指特定品牌專案） | 部分對上；『擱置』未核對 |
| 『又被另一批搞光通訊的拾起希望』 | TrendForce、Digitimes、數位時代、經濟日報等多份報導（表二、表三）：微軟與聯發科、Avicena、Credo、ams OSRAM、Kopin、友達與富采等 | — | 屬實（光互連題材在 2026 年成形，但還在示範與送樣階段） |
| 『Apple、Samsung、Google、Meta 過去十年推動顯示應用』 | 貼文標籤；本輪沒查 | — | 未核對 |

> 註：貼文在顯示面處被截斷，光通訊段落沒看到；本檔的光互連部分是用搜尋摘要補的，不代表貼文作者的看法。

## 3. 光互連：誰在做、做到哪
**表二：Micro LED 光互連——誰在做、做到哪（搜尋摘要；多數是示範、送樣或宣布合作）**

| 公司或組合 | 角色與做法 | 時程 | 來源與備註 |
|---|---|---|---|
| 微軟＋聯發科 | 微軟的 MOSAIC Micro LED CPO 架構；聯發科提供整合的主動光纜（AOC） | 測試中 | TrendForce（2026-02、2026-06；搜尋摘要） |
| Avicena（與台積電、富采） | LightBundle：512 Gbps 方案，896 Gbps 版本 2026 Q2 推進；與台積電合作（2025 上半年受關注）；簽下富采製造 microLED（12/2 公告策略合作：代工製造、製程開發與量產，數量與時程未披露） | 2026 上半年；12/2 合作公告 | TrendForce、Digitimes（搜尋摘要）；庫內《富采（3714）題材與產業》 |
| Credo（併購 Hyperlume，2025 Q3） | 擴充光互連產品組合 | — | TrendForce（搜尋摘要） |
| Marvell＋Mojo Vision | 共同開發高密度 microLED 互連 | — | 搜尋摘要 |
| ams OSRAM | 與 AI 資料中心基礎設施夥伴簽開發協議；自家方案整合 Micro LED 晶片、光學元件與專用 ASIC | 2027 年 | TrendForce、Digitimes（搜尋摘要） |
| Kopin＋Fabric.AI | Neural I/O：1,500 萬美元訂單做示範晶片組；白皮書稱互連能耗降 30～50%（廠商估計） | 2027 年 CES 首次公開展示 | GlobeNewswire、Military Aerospace（搜尋摘要） |
| 友達＋富采＋鼎元 | 友達把富采的 Micro LED 與鼎元的光接收器整合進 CPO 模組；富采在 TouchTaiwan 2026 展示 10 公尺以內的超短距方案，並同時展示 VCSEL 與 DFB 雷射 | 展示階段 | TrendForce、Digitimes、數位時代（搜尋摘要）；庫內《鼎元（2426）題材與產業》 |
| 錼創＋光循（Brillink） | 2026/1 宣布合作，推進陣列式光互連；法說稱光通訊引領動能 | — | TrendForce、UDN（搜尋摘要）；錼創不在庫內上市櫃代號清單 |
| 群創 | 有望透過旗下先發電光取得 Micro LED 資源，逐步垂直整合 | — | 數位時代（搜尋摘要）；未核對 |
| 兆輝電子 | Computex 2026 展示 Micro LED 光互連，3.2 Tbps 以上 | 展示 | Digitimes 台灣（標題） |
| 思特威＋紫光展銳 | 合作 Micro LED 光互連（CMOS 感測器與晶片） | 2026-05-26 宣布 | Digitimes（標題） |

> 註：全是宣布、展示與合作；沒有量產出貨或客戶訂單的證據；TrendForce 稱產業鏈聯盟在 2026 年成形。

## 4. 節能、市場預測與質疑
**表三：節能、市場預測與質疑（來源立場不同；沒有獨立量測）**

| 項目 | 說法 | 來源 | 判讀 |
|---|---|---|---|
| 市場預測 | Micro LED CPO 光收發模組 2028 下半年起明顯放量、2030 年約 8.48 億美元；CPO 在 AI 資料中心光模組的滲透率 2026 年約 0.5% → 2030 年近 35%（70 倍，算術） | TrendForce（2026-05 新聞稿；搜尋摘要） | 預測，不是出貨；35% 是整個 CPO（含雷射），不是 Micro LED |
| 節能（媒體標題） | Micro LED 共同封裝光學的功耗只有銅纜的 5%（標題） | Semiconductor Today（2026-03；網址含 trendforce，內文的來源歸屬沒讀到） | 條件與距離沒讀到；比較對象是銅纜 |
| 節能（面板廠） | 友達董事長彭双浪：10 公分以內短距，約為傳統銅線能耗的 5%～10% | 人民報（搜尋摘要） | 公司端說法；距離只有 10 公分，不是機櫃尺度 |
| 節能（元件商） | Kopin 白皮書：互連能耗較傳統光學降 30%～50%、目標次皮焦耳每位元 | GlobeNewswire（廠商新聞稿） | 廠商目標；比較對象是傳統光學 |
| 質疑 | 大立光董事長林恩平（10/8 法說）：『我個人覺得 Micro LED 不太可能』；Micro LED 加多模光纖易組裝但有功耗、尺寸與效率問題；大立光選擇光纖陣列 | 人民報、數位時代（搜尋摘要） | 他的公司走光纖陣列路線，立場不中立 |
| 樂觀（錼創） | 錼創董事長李允立：2026-03 稱 Micro LED 應用於網通 2～3 年有機會；2026-09-01 稱光通訊約 2 年商品化、先取代 10 公尺內銅線（10～30 公尺用 VCSEL、30 公尺以上用連續波雷射） | 中央社（2026-03-27）、經濟日報（2026-09-01）搜尋摘要 | 光源晶片供應商的說法 |
| 保守（富采） | 富采認為整體生態系要到 2028 年左右才會成形，可靠度驗證需 3,000 小時以上 | 經濟日報與中央社報導（搜尋摘要；單篇歸屬沒核對） | 與 TrendForce『2028 下半年起明顯放量』一致；富采董事長是彭双浪（也是友達董事長） |
| 技術取捨 | 單顆 Micro LED 比雷射慢，靠數百條並行通道、簡化傳輸架構來降低系統功耗；標準未定、需要多供應商保證 | Digitimes（2026-10-20；搜尋摘要） | 取捨成立與否取決於並行通道的耦合、封裝與成本，沒有公開數據 |
| 現況 | 各元件單獨可行，但還不是成熟、標準化、高量的資料中心 BOM；Micro LED 是機櫃內或晶片間短距補充，雷射仍是 CPO 較成熟的主流光源 | Digitimes、數位時代（搜尋摘要） | 短距補充，不是取代 |

> 註：節能數字的比較對象不同（銅纜、傳統光學），距離也不同，不能互相換算；沒有看到獨立的實測。

## 5. 產業鏈因果（垂直）

**一行鏈**：GaN 外延與 Micro LED 晶粒（富采、錼創、ams OSRAM）→ 數百條並行通道的 LED 陣列與驅動 ASIC（Avicena、微軟、聯發科、Credo、Marvell＋Mojo Vision）→ 光接收器 PD 與 CMOS（鼎元、思特威）→ 光纖（多模或光纖陣列）與耦合 → 模組與 CPO 封裝（友達、台積電）→ AI 機櫃內與機櫃間的短距互連（取代部分銅纜，與雷射光學並存）。**瓶頸在『標準與量產』**：多通道並行的耦合、封裝、成本與多供應商保證，不是 LED 晶粒的產能。

- **需求端**：AI 機櫃內短距互連對低功耗的需求；TrendForce 估 CPO 在 AI 資料中心光模組的滲透率 2026 年約 0.5% → 2030 年近 35%（整個 CPO，含雷射）。
- **供給端**：Micro LED 晶粒在顯示端已有量產經驗（錼創、富采），但光互連要的是高並行、低速、高一致性的陣列，沒有公開的量產數據。
- **競爭端**：雷射（VCSEL、DFB、CW 雷射）與光纖陣列是庫內缺貨的主流路線（庫內《光通訊雷射InP》《供需事件：AI掀光纖搶貨潮！庫存水位剩1個月、價格飆5倍 》《CPO設備》）；Micro LED 定位在機櫃內或晶片間的短距補充。

## 6. 相關推進力（水平）
- **雷射與光通訊缺貨**：庫內《光通訊雷射InP》《Lumentum喊AI光通訊嚴重供不應求 台廠3Q26營收報佳音》《供需事件：AI掀光纖搶貨潮！庫存水位剩1個月、價格飆5倍 》——主流光學供給吃緊，是 Micro LED 被拿出來討論的背景。
- **CPO 與設備**：庫內《CPO設備》。
- **友達與鼎元、立碁的題材**：庫內《友達（2409）題材與產業》《鼎元（2426）題材與產業》《立碁（8111）題材與產業》——Micro LED CPO 題材與光電族群輪動。
- **AI 機櫃的銅纜限制**：沒有查到獨立數據；各家說法都是功耗訴求。

## 7. 慣性、痛點與限制（思辯）

**供需缺口怎麼來的**：本題沒有供需缺口；是**新技術導入期**——需求端是 AI 機櫃內短距互連的功耗，供給端是 Micro LED 光互連的標準與量產還沒成熟。

**慣性**：
1. **把示範與合作宣布當成訂單**：表二全是宣布與展示；TrendForce 的 8.48 億美元是 2030 年預測。
2. **把『功耗只有銅纜 5%』當成相對雷射的優勢**：比較對象是銅纜與 10 公分以內；對雷射光學的優勢是 Kopin 的 30%～50% 廠商目標。
3. **把供應商的樂觀或同業的質疑當結論**：錼創說約 2 年商品化、富采說生態系 2028 年左右成形、大立光說不太可能；各方都有路線利益。
4. **把顯示面的失敗當成光互連的結論**：晶粒相同但需求規格不同（並行陣列 vs 單顆亮度）。
5. **把題材股價走強當成營收證據**：庫內《立碁（8111）題材與產業》《鼎元（2426）題材與產業》標明光電族群輪動；Micro LED 光互連尚無出貨。
6. **把貼文截斷的部分腦補**：本檔只核對貼文實際寫到的顯示面。

**痛點與最快的解法**（標時點與卡點）：
- **標準與多供應商**：卡點是標準未定；解法是看 OCP 或業界標準組織的規範與多供應商宣布（時點不明）。
- **示範到驗證**：Kopin 與 Fabric.AI 的 CES 2027 展示、ams OSRAM 2027 方案、Avicena 896 Gbps 的實測；卡點是第三方量測。
- **成本與良率**：卡點是數百通道的陣列良率與耦合成本；解法是看富采、錼創的產能與客戶說明。

**限制**：只有標題與搜尋摘要；貼文光通訊段落沒看到；節能數字沒有獨立量測；錼創不在庫內上市櫃代號清單。

**擴產與稼動檢核**：見第 8 節表四。

**敘事陷阱自查**：
1. **展示≠訂單**。
2. **節能比較對象不同≠優於雷射**。
3. **立場人士的說法≠中立預測**。
4. **顯示失敗≠光互連失敗**。
5. **族群輪動≠營收**。

## 8. 擴產與稼動檢核
**表四：擴產與稼動檢核（技術導入期；沒有稼動率或擴產金額）**

| 公司 | 瓶頸環節 | 現況稼動 | 擴產與資本支出 | 投產或放量時點 | 主要限制 | 證據等級 |
|---|---|---|---|---|---|---|
| 富采（3714） | Micro LED 晶粒與外延的量產與良率；供 Avicena 製造 | 沒查到 | 沒查到 | 光互連 2028 下半年起明顯放量（TrendForce 預測）；富采稱生態系 2028 年左右成形 | 標準未定、送樣驗證；光互連營收尚未貢獻 | 媒體報導（搜尋摘要）；公司說法經轉述 |
| 錼創（非庫內上市櫃清單） | 晶粒量產（貼文稱約 30 微米）；與光循合作光互連 | 沒查到 | 沒查到 | 法說：AI 眼鏡明年出貨、光通訊引領動能（標題）；董事長稱光通訊約 2 年商品化（2026-09-01） | 上市櫃狀態沒核對；顯示端營收小 | 法說標題與董事長說法（UDN、中央社） |
| 友達（2409）、鼎元（2426） | CPO 模組整合與封裝（友達）；光接收器 PD（鼎元） | 沒查到 | 沒查到 | 展示階段 | 光通訊 PD 的另一條線（雷射光學）才是現有營收；Micro LED 部分尚無出貨 | 媒體報導；庫內《鼎元（2426）題材與產業》《友達（2409）題材與產業》 |
| Avicena、微軟、ams OSRAM、Kopin 等（海外） | 系統架構、驅動 ASIC、光學耦合與標準 | 不適用 | Kopin：1,500 萬美元示範晶片組訂單 | ams OSRAM 2027；Kopin CES 2027 展示；Avicena 896 Gbps 2026 Q2 | 標準未定；沒有高量 BOM | 廠商新聞稿與媒體（搜尋摘要） |
| 雷射與光纖陣列路線（聯亞、華星光、穩懋、大立光等） | InP／GaAs 雷射與 FAU 供給吃緊（庫內） | 庫內：雷射與光纖缺貨 | 庫內各檔 | 庫內各檔 | Micro LED 是否會分走短距市場未證實；大立光本身質疑 Micro LED | 庫內研究（搜尋摘要） |

> 註：逐列檢查：稼動滿載卻沒擴廠——沒查到；擴產但上游材料沒擴——沒查到；產能被單一客戶專供——Avicena 與富采的關係只有一則標題；設計產能不等於可出貨——Micro LED 光互連尚無高量出貨。

## 9. 誰受惠、誰受傷
- **受惠（題材層級、尚無營收，推論）**：**富采**（Avicena 的製造夥伴、TouchTaiwan 2026 展示）、**鼎元**（友達 CPO 模組的光接收器；另有雷射光學 PD 缺貨的既有營收，見庫內）。
- **中性**：**友達、群創**（面板本業；Micro LED 與 CPO 是長期選項）、**聯發科**（微軟 AOC 合作，無營收證據）、**台積電**（Avicena 合作的角色沒核對）、**大立光**（質疑者；走光纖陣列路線）、**立碁**（光電族群輪動）、**聯亞、穩懋、華星光**（雷射與 VCSEL 路線；Micro LED 分走短距市場的風險未證實）。
- **條件式反轉**：標準確立、Kopin 與 Avicena 的實測支持、客戶導入宣布 → 受惠標籤才有營收支持；若大廠把短距互連定在雷射或光纖陣列，Micro LED 回到小眾 → 題材降溫（推論）。

## 10. 怎麼驗證
1. **標準與規範**：OCP 或業界標準組織對 Micro LED 光互連的規範與多供應商宣布。
2. **示範的獨立量測**：Kopin 與 Fabric.AI（2027 年 CES）、Avicena 896 Gbps、ams OSRAM 2027 方案的實測功耗與距離。
3. **客戶導入**：微軟、輝達、博通等是否宣布導入；Credo、Marvell 的產品時程。
4. **台廠財報與法說**：富采、錼創、鼎元、友達對 Micro LED 光互連的營收時點與資本支出說法。
5. **TrendForce 後續預測**：2028 下半年放量的假設是否維持。

## 11. 舉一反三：和研究庫相鄰題材對照
- **《CPO設備》**：CPO 設備與光纖陣列；本題是光源與短距互連的另一條路線。
- **《光通訊雷射InP》《供需事件：AI掀光纖搶貨潮！庫存水位剩1個月、價格飆5倍 》《Lumentum喊AI光通訊嚴重供不應求 台廠3Q26營收報佳音》**：雷射與光纖缺貨；Micro LED 是主流路線的候補。
- **《鼎元（2426）題材與產業》《立碁（8111）題材與產業》《友達（2409）題材與產業》**：Micro LED CPO 題材的台股面。

## 12. 傳聞與未證實
- **『錼創量產晶粒約 30 微米、比 MiniLED 小一個量級』**：貼文說法，沒核對。
- **『穿戴擱置』**：與 Omdia 把智慧手錶列為動能不完全一致，沒找到確認。
- **『功耗只有銅纜的 5%』**：媒體標題與面板董事長的說法，條件與距離不同，沒有獨立量測。
- **『約 2 年商品化』（錼創）、『生態系 2028 年左右成形』（富采）與『不太可能』（大立光）**：路線利益者的說法。
- **『群創有望透過先發電光取得 Micro LED 資源』**：搜尋摘要，未核對。

## 13. 風險與矛盾
- 全是標題與搜尋摘要；貼文光通訊段落沒看到；標準搜尋第一次找不到，延伸搜尋才找到。
- 市場規模口徑差一到兩個數量級（Omdia 約 1.05 億、其他報告 7.7 億～24 億美元，算術 7.4～22.8 倍）；預測是 TrendForce 一家的 2030 年數字。
- 節能數字的比較對象（銅纜、傳統光學）與距離（10 公分、機櫃內）不同；質疑者與支持者都有路線利益。
- 錼創不在庫內上市櫃代號清單，本檔不列為標的；各台廠的 Micro LED 光互連營收都尚未貢獻。
- 與既有研究是否衝突：沒有；庫內《鼎元（2426）題材與產業》《友達（2409）題材與產業》《立碁（8111）題材與產業》提到的 Micro LED CPO 題材與本題一致（展示階段）。

## 資料來源
- [Threads @the_galeward：G's丨何去何從的MicroLED產業（2026-12-06 03:01 台北；個人帳號的投資產業文，內文被截斷）](https://www.threads.com/@the_galeward/post/Dgk-6SQkrZX)
- [Global Supply Chain Alliances Take Shape as Micro LED CPO Optical Transceiver Market Projected to Reach US$848 Million by 2030, Says TrendForce（TrendForce 新聞稿，2026-05-11；僅標題與搜尋摘要）](https://www.trendforce.com/presscenter/news/20260511-13039.html)
- [[News] Mapping the Micro LED Optical Interconnect Ecosystem（TrendForce，2026-06-29；僅標題與搜尋摘要）](https://www.trendforce.com/news/2026/06/29/news-mapping-the-micro-led-optical-interconnect-ecosystem/)
- [富采換帥!彭双浪出任富采董座,集中火力發展Micro LED（數位時代；僅標題與搜尋摘要：彭双浪出任富采董座、友達董事長）](https://www.bnext.com.tw/article/75456/ennostar-auo-chairman)
- [錼創：Micro LED光通訊2年商品化 AR眼鏡先上路（經濟日報，2026-09-01；僅標題與搜尋摘要：錼創董事長與富采的說法）](https://money.udn.com/money/story/5612/9727412)
- [錼創：Micro LED應用於網通產業 估計2、3年有機會（中央社，2026-03-27；僅標題：錼創稱 2、3 年有機會）](https://www.cna.com.tw/news/afe/202603270323.aspx)
- [[News] Micro LED Optical Interconnects Take Center Stage at CIOE 2026（TrendForce，2026-09-28；僅標題）](https://www.trendforce.com/news/2026/09/28/news-micro-led-optical-interconnects-take-center-stage-at-cioe-2026/)
- [[News] MediaTek Ventures into Micro LED Optical Communication（TrendForce，2026-02-12；僅標題）](https://www.trendforce.com/news/2026/02/12/news-mediatek-ventures-into-micro-led-optical-communication/)
- [Micro-LED co-packaged optics cut power consumption to just 5% that of copper cables（Semiconductor Today，2026-03；僅標題：銅纜的 5%）](https://www.semiconductor-today.com/news_items/2026/mar/trendforce-040326.shtml)
- [[Insight] AI Drives Cross-Domain Micro LED Adoption, with Display and Optical Interconnect Applications Open a Dual-Growth Curve（LEDinside；僅標題）](https://m.ledinside.com/node/view/36379.html)
- [Micro LED optical interconnect targets AI racks amid unsettled standards（Digitimes，2026-10-20；僅標題與搜尋摘要）](https://www.digitimes.com/news/a20261020PD220/demand-transmission-communications-copper-technology.html)
- [AUO eyes MicroLED for short-range optical interconnects, potentially shifting data center wiring and power dynamics（Digitimes，2026-05-22；僅標題與搜尋摘要）](https://www.digitimes.com/news/a20260522PD219/auo-microled-optics-communications-data-center-microsoft.html)
- [Largan chairman casts doubt on Micro LED links for AI data centers（Digitimes，2026-10-14；僅標題與搜尋摘要）](https://www.digitimes.com/news/a20261014PD227/largan-precision-microled-transmission-data-center-communications.html)
- [SmartSens, Unisoc team up on Micro LED optical interconnects for AI computing（Digitimes，2026-05-26；僅標題）](https://www.digitimes.com/news/a20260526PD233/unisoc-sensor-cmos-partnership-supplier.html)
- [Fabric.AI and Kopin Publish Joint White Paper on MicroLED Optical Interconnect Technology for Next-Generation AI Data Centers（GlobeNewswire，2026-08-03；廠商新聞稿，僅標題）](https://www.globenewswire.com/news-release/2026/08/03/3337571/0/en/fabric-ai-and-kopin-publish-joint-white-paper-on-microled-optical-interconnect-technology-for-next-generation-ai-data-centers.html)
- [Kopin, Fabric.AI partner on MicroLED optical interconnect for AI data centers（僅標題與搜尋摘要）](https://www.militaryaerospace.com/home/article/55374644/kopin-fabricai-partner-on-microled-optical-interconnect-for-ai-data-centers)
- [Micro LED跨出螢幕、攻進AI資料中心!微軟等3家大廠競相切入光互連布局（數位時代；僅標題）](https://www.bnext.com.tw/article/90984/micro-led-optical-interconnect)
- [台灣光電廠組隊搶AI資料中心CPO商機,誰能串起Micro LED完整方案?（數位時代；僅標題）](https://www.bnext.com.tw/article/90985/micro-led-cpo-taiwan-supply-chain)
- [大立光保守看、友達偏要做!4檔「泛友達」Micro LED CPO概念股一次看（數位時代；僅標題）](https://www.bnext.com.tw/article/92692/auo-group-micro-led-cpo-concept-stocks)
- [全球供應鏈聯盟成形 2030年估Micro LED CPO光收發模組產值8.48億美元（聯合新聞網；僅標題）](https://udn.com/news/story/7240/9495243)
- [Micro LED CPO全光互聯要角 台廠卡位新世代光通訊商機（經濟日報；僅標題）](https://money.udn.com/money/amp/story/5607/9543869)
- [錼創法說會/下半年可望優於上半年 AI眼鏡明年出貨、光通訊引領動能（聯合新聞網；僅標題：錼創法說）](https://udn.com/news/story/7253/9591200)
- [大立光變局3》不看好Micro LED攻光通訊 林恩平挑難做的生意（人民報；僅標題與搜尋摘要：大立光董事長 10/8 法說的說法）](https://www.peoplenews.tw/articles/economic-news/60315)
- [林恩平酸Micro LED光通訊 彭双浪反遞橄欖枝:友達、大立光可以合作（人民報；僅標題與搜尋摘要：友達董事長回應）](https://www.peoplenews.tw/?p=62092)
- [兆輝電子Micro LED光通訊技術亮相COMPUTEX 布局3.2Tbps以上高速光互連（Digitimes 台灣；僅標題）](https://www.digitimes.com.tw/tech/dt/n/shwnws.asp?CnlID=13&id=758240)
- [Omdia: Micro LED display revenue to double to $105 million in 2026 driven by near-eye smart watch and public display applications（Omdia 新聞稿，2026-02；僅標題與搜尋摘要）](https://omdia.tech.informa.com/pr/2026/feb/micro-led-display-revenue-to-double-to-105-million-dollars-in-2026-driven-by-near-eye-smart-watch-and-public-display-applications)
- [Micro-LED Display Market Size, Share, Growth Report, 2034（市場研究網頁；僅標題與搜尋摘要）](https://www.fortunebusinessinsights.com/micro-led-display-market-114268)
- [Micro LED Display Market to Reach USD 5.85 Billion by 2035 as Wearables and AR Displays Expand, Credence Research Finds（市場研究新聞稿；僅標題與搜尋摘要）](https://www.prnewswire.com/news-releases/micro-led-display-market-to-reach-usd-5-85-billion-by-2035-as-wearables-and-ar-displays-expand-credence-research-finds-302915905.html)
- [Micro LED Display Market Size, Share & Trends Analysis, 2031（市場研究網頁；僅標題與搜尋摘要）](https://www.persistencemarketresearch.com/market-research/micro-led-display-market.asp)

