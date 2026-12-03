# 題材研究：供需事件：輝達太空運算平台 Space Computing 與 SpaceX 合作（12/1 發表）

> 🤖 AI 研究（2026-12-03 08:11），僅供參考，台股代號已和上市櫃清單核對。
> 狀態：**混合**｜時間軸：**長期（1年以上）**

**一句話**：輝達 12/1 在 GTC 華府宣布與 SpaceX 共同設計的太空運算平台（官方標題：Vera Rubin NVL72 Space Computing 平台；媒體稱 Kyber Galaxy）：72 顆 Rubin GPU＋36 顆 Vera CPU、約地面機櫃 1/3 的大小與重量、太陽能供電、液冷加可展開散熱板輻射散熱、稱抗輻射，用於 SpaceX Starmind 衛星（FCC 11/25 附條件核准最多 100 萬顆）；2027 年首發（說法有 2027 年初原型、Q3、年底、Q4 入軌）、2028 年起擴大，目前只點名 SpaceX。台股 12/2 低軌衛星多檔逆勢，大摩點名台光電（單片 PCB 估超過 5,000 美元）、嘉澤（SOCAMM 連接器）、鴻海（有望獨家組裝，報導）。官方沒公開功耗、重量與成本，量產在 2027 年之後；懷疑者點出散熱、輻射、成本（每套晶片約 400 萬美元，100 萬顆約 4 兆美元，算術）與折舊（約 5 年）。官方頁面沒讀到，規格為搜尋摘要；是預期與題材事件，不是訂單。

## 台股供應鏈總表

| 環節 | 代號 | 名稱 | 角色 | 影響 | 股票期貨 |
|---|---|---|---|---|---|
| 運算酬載：輝達太空版機櫃（Vera Rubin NVL72 Space Computing／Kyber Galaxy） | 2330 | 台積電 | 晶片代工（一則報導） | 中性 | CDF／小型QFF／夜盤 |
| 運算酬載：輝達太空版機櫃（Vera Rubin NVL72 Space Computing／Kyber Galaxy） | 2317 | 鴻海 | 報導稱有望成為 SpaceX 獨家組裝夥伴；大摩優於大盤、目標價 310 元；未證實 | 受惠 | DHF |
| PCB 與連接器：高階 CCL、高層數 PCB、SOCAMM 連接器 | 2383 | 台光電 | 大摩點名高階 CCL 最受惠（券商評估） | 受惠 | PJF／小型SFF |
| PCB 與連接器：高階 CCL、高層數 PCB、SOCAMM 連接器 | 3533 | 嘉澤 | 大摩點名 SOCAMM 連接器受惠（券商評估） | 受惠 | JFF／小型RFF |
| 電力與散熱：太陽能與輻射散熱板 | 6443 | 元晶 | 太空太陽能題材漲停；與平台的供貨關係沒查到 | 中性 | RLF |
| 電力與散熱：太陽能與輻射散熱板 | 3131 | 弘塑 | 分析師提及，機制沒查到 | 中性 | 無 |
| 電力與散熱：太陽能與輻射散熱板 | 8996 | 高力 | 分析師提及，機制沒查到 | 中性 | 無 |
| 衛星本體與通訊：低軌衛星 PCB、射頻、地面終端（既有題材） | 2313 | 華通 | 低軌衛星 PCB；12/2 逆勢；沒有新訂單證據 | 中性 | FTF |
| 衛星本體與通訊：低軌衛星 PCB、射頻、地面終端（既有題材） | 3491 | 昇達科 | 衛星射頻與天線；上半年衛星占營收約 77%；沒有新訂單證據 | 中性 | 無 |
| 衛星本體與通訊：低軌衛星 PCB、射頻、地面終端（既有題材） | 3105 | 穩懋 | 砷化鎵與氮化鎵射頻；衛星占比一則估低於 10% | 中性 | NAF／小型QIF |
| 衛星本體與通訊：低軌衛星 PCB、射頻、地面終端（既有題材） | 6285 | 啟碁 | 地面通訊與用戶端設備；越南廠生產 Starlink 路由器（路透） | 中性 | KGF |

<details><summary>觸發來源</summary>

2026-12-02 股癌引用資料缺口：EP719（18:41）引用 NVIDIA 新聞編輯室的 Space Computing／Kyber Galaxy，全庫 0 篇專屬研究，而它是目前最強族群（低軌衛星）的催化。請查：①12/1 新聞稿原文（NVIDIA 官網與投資人關係頁）：平台規格、與 SpaceX 的整合方式、時程與『還在開發』的但書 ②台灣可能的供應鏈（衛星、PCB、散熱、電源、封裝），每一條都標證據等級（官方公告／媒體報導／傳聞）③市場風險（借貸方對太空抵押品的疑慮等）。整理見 knowledge/gooaye/引用資料/2026-12-02.md 第 6 節。

</details>

---

# 供需事件：輝達太空運算平台（Vera Rubin NVL72 Space Computing，媒體稱 Kyber Galaxy）與 SpaceX 合作——12/1 GTC 華府發表：72 顆 Rubin GPU＋36 顆 Vera CPU、約地面機櫃 1/3 的大小與重量、太陽能與輻射散熱，用於 SpaceX Starmind 衛星，2027 年首發；大摩點名台光電、嘉澤、鴻海（2026-12-03）

> 資料說明：寫於 **2026-12-03 早上（台北時間，07:52 輪）**。觸發是股癌 EP719（18:41、20:44）引用 NVIDIA 新聞編輯室的 Space Computing 發表；NVIDIA 新聞稿、產品頁與 Forbes、TechSpot、The Decoder 的原文因網路限制**沒讀到**，規格與台廠說法取自多家媒體與券商報導的**搜尋摘要**；本檔不是投資建議。

## 0. 一句話
**一句話**：輝達 12/1 在 GTC 華府宣布與 SpaceX 共同設計的太空運算平台——官方標題是『Vera Rubin NVL72 Space Computing 平台』，媒體稱 **Kyber Galaxy**：**72 顆 Rubin GPU＋36 顆 Vera CPU** 以 NVLink 組成單一系統，**約為地面機櫃 1/3 的大小與重量**，靠**太陽能供電、液冷迴路加可展開散熱板輻射散熱**，稱具抗輻射能力，用於 SpaceX **Starmind** 衛星（FCC 11/25 附條件核准最多 100 萬顆）；**2027 年首發**（說法有 2027 年初原型、2027 Q3、2027 年底與 Q4 入軌）、2028 年起擴大；輝達稱這是『太空等級輝達系統的參考架構』，目前只點名 SpaceX。**台股**：12/2 低軌衛星多檔逆勢，大摩點名**台光電（單片 PCB 估超過 5,000 美元）、嘉澤（SOCAMM 連接器）、鴻海（有望獨家組裝，報導）**。**這是預期與題材事件，不是訂單**：官方沒公開功耗、重量與成本，量產時點在 2027 年之後，懷疑者點出散熱、輻射、成本與折舊。**狀態：混合（發表本身多家一致；規格細節與台廠受惠是摘要與券商評估）。**

## 1. 觸發與節目說法
- **觸發**：股癌 EP719（18:41、20:44）（語音轉文字，未證實）。節目說法大意：這個東西就是先前聊到的『Kessel』，Call Name 與對外的正式名稱不同；供應鏈訊號他們早就追蹤到了，現在見報不一定是利多出盡，他只是依規劃調節部位。
- **本檔核對的結果**：『Kessel 就是這個平台』與庫內《供需事件：SpaceX Kessel太空機櫃與PCB midplane材料（傳聞）》的線索一致（FundaAI 稱太空版代號 Kessel）；發表確認了平台存在，但該傳聞的『84 層 midplane、M10+Q、100% 台光電、單板 2 萬美元』仍沒有佐證，大摩的估計是單片 PCB 超過 5,000 美元（表四、第 12 節）。

## 2. 發表內容與規格
**表一：12/1 發表內容與規格（官方頁面沒讀到；以下是多家媒體的搜尋摘要）**

| 項目 | 說法 | 來源 | 口徑差異或待釐清 |
|---|---|---|---|
| 發表時間與場合 | 12/1（GTC 華府）；投資人關係新聞稿標題：Launches Vera Rubin NVL72 Space Computing Platform in Partnership With SpaceX | NVIDIA 投資人關係網址標題、東森新聞標題、多家媒體 | 東森標題稱『沒黃仁勳的 GTC』，原因沒查證 |
| 名稱 | 官方標題為『Vera Rubin NVL72 Space Computing 平台』；媒體稱 Kyber Galaxy（太空等級機櫃） | HPCwire 與 NVIDIA 網址標題；TechSpot、Quartz | 『Kyber Galaxy』是否為官方產品名，官方頁面沒讀到 |
| 配置 | 72 顆 Rubin GPU＋36 顆 Vera CPU，以 NVLink 組成單一系統 | 多家一致（Techzine、Shattered、Newtalk 等） | 同地面 NVL72 的配置 |
| 尺寸與重量 | 約為地面 NVL72 機櫃的 1/3 大小與重量；一則稱功耗與地面相同 | TechSpot、Quartz（搜尋摘要） | 一則稱約半公噸，另一個查詢沒找到來源——不採用 |
| 電力與散熱 | 100% 太陽能供電；液冷迴路加可展開散熱板，把熱輻射到太空 | Techzine、Quartz、Engadget（搜尋摘要） | 散熱板的質量與面積沒有公開（一則整理列為開放問題） |
| 可靠度 | 稱具抗輻射能力（radiation-tolerant） | 一則整理（搜尋摘要） | 怎麼做到、測試到什麼程度沒資料 |
| 時程 | 2027 年首發；有稱 2027 Q4 入軌、2028 年起擴大；SpaceX 稱首次發射瞄準 2027 年底；另一則稱 2027 年初兩顆 AI1 原型 | Technology.org、Quartz、Engadget 等摘要 | 馬斯克 11/6 稱與輝達共同設計的運算衛星 2027 Q3 入軌（庫內《供需事件：馬斯克 Terafab 與太空資料中心（Baron 訪談；目標多為本人說法）》）——說法不一 |
| 客戶 | 只點名 SpaceX（Starmind 衛星）；輝達稱這是『太空等級輝達系統的參考架構』，讓其他太空公司可參考 | Techzine、Technology.org（搜尋摘要） | 沒有第二個客戶 |
| 官方未公開 | 實際功耗、重量與建置成本 | 一則報導（搜尋摘要） | 價格沒有；Startup Fortune 引 TechCrunch 估每套晶片約 400 萬美元 |

> 註：NVIDIA 新聞稿、產品頁與 Forbes、TechSpot、Decoder 的原文因網路限制都沒讀到；規格取自搜尋摘要，多家一致處才寫成事實。

## 3. Starmind 授權與衛星設計
**表二：Starmind 授權與衛星設計（FCC 授權見庫內另一份研究）**

| 項目 | 說法 | 來源 | 備註 |
|---|---|---|---|
| FCC 授權 | 11/25 附條件核准最多 100 萬顆；六個殼層約 500～1,002 公里；第一顆須在 2033-11-25 前部署營運，否則授權失效；2035 年 10 萬顆、2038 年 50 萬顆、2040 年 100 萬顆；駁回美國天文學會、Amazon、Viasat 的請願 | SiliconANGLE、CASRAI、GeekWire（搜尋摘要） | 細節見庫內《供需事件：FCC有條件批准SpaceX部署最多100萬顆太空資料中心衛星（Threads說法求證）》；10 萬顆＝10%、50 萬顆＝50%（算術） |
| AI1 衛星 | SpaceX 展示的一個設計：約 70 公尺、約一個輝達機櫃的算力；功率說法不一（設計功率 150 kW、平均運算功率最高 175 kW、太陽能板 210 kW） | Quartz、Engadget 等摘要 | 功率三個數字來源不同，沒有官方揭露 |
| 發射 | 靠星艦；投資人資料稱每艘可載 30～50 顆 Starmind 衛星；一則摘要稱 2030 年目標每天 30 次星艦發射 | Quartz、摘要 | 『每天 30 次』措辭可疑（可能是年或日），沒確認——不拿來換算 |
| 成本 | 每套晶片約 400 萬美元（TechCrunch 估，經 Startup Fortune）；100 萬顆約 4 兆美元（Quartz 引用的分析，與 400 萬×100 萬一致，算術） | Startup Fortune、Quartz | 估計值，只算晶片，不含衛星、發射與電力 |
| 與輝達的合作 | SpaceX 8 月稱與輝達合作、每顆搭載 Rubin GPU 與 Vera CPU（一則摘要）；12/1 發表對應的機櫃 | 摘要 | 8 月說法沒讀到原文 |

> 註：授權是長期事件（2033～2040 的里程碑），不是需求；功率與每次載量都是各家報導，沒有官方揭露。

## 4. 技術與經濟性疑慮
**表三：技術與經濟性疑慮（懷疑者的說法；不是否定，是待驗證）**

| 面向 | 疑慮 | 來源 | 狀態 |
|---|---|---|---|
| 散熱 | 太空沒有對流，只能靠輻射散熱，需要大面積散熱板；一則估計單一設施約 215 萬平方英尺；另一篇認為在約 100 kW 的規模是可管理的工程取捨、到 GW 級才棘手 | spacecomputer.io、Boing Boing 等摘要 | 規模不同（衛星級 vs 設施級），不能直接互相反駁 |
| 輻射 | 位元翻轉、記憶體錯誤、處理器不穩定 | 摘要 | 輝達稱抗輻射，測試資料沒有 |
| 成本與折舊 | 模型估初期成本約為地面資料中心的 3 倍，硬體約 5 年到壽命；連結到 Michael Burry 的批評 | Motley Fool（12/1） | 模型假設不是揭露 |
| 貸款方疑慮 | The Decoder 標題稱貸款方對軌道抵押品猶豫 | 標題；內文沒讀到 | 沒有內文，不採用細節 |
| 發射與碰撞 | 碰撞風險與成本是 Starmind 的障礙 | Quartz（摘要） | 沒有量化 |
| 天文與頻譜 | 歐洲南天天文台稱接近百萬顆的規模會超出光學天文的緩解上限；FCC 駁回天文學會等請願 | CASRAI、Watchers（摘要） | 與 FCC 附條件核准並存 |

> 註：懷疑者的說法也是搜尋摘要；散熱的規模差異（100 kW 衛星 vs GW 設施）要分開看。

## 5. 產業鏈因果（垂直）

**一行鏈**：FCC 授權與軌位（Starmind）→ 星艦發射量與衛星量產 → 太空版運算機櫃（Vera Rubin NVL72 的太空版）→ 電力（太陽能）與散熱（輻射散熱板）→ 衛星機構、PCB、連接器、射頻與雷射通訊 → 在軌算力的營運與融資。**瓶頸在發射量與運算酬載的經濟性（散熱板質量、輻射、折舊）**，不在授權，也不在機櫃本身。

- **授權環**：FCC 附條件核准；里程碑 2033～2040（庫內《供需事件：FCC有條件批准SpaceX部署最多100萬顆太空資料中心衛星（Threads說法求證）》）。
- **運算環**：輝達太空版機櫃；功耗、重量與成本官方沒公開。
- **供應環（台灣）**：高階 CCL 與高層數 PCB（台光電）、SOCAMM 連接器（嘉澤）、整機櫃組裝（鴻海）、晶片代工（台積電）——以上是券商與報導的點名，沒有訂單證據；衛星本體與射頻（華通、昇達科、穩懋、啟碁）是既有低軌衛星題材。
- **資金環**：以每套晶片約 400 萬美元估，100 萬顆約 4 兆美元（算術，只含晶片）；貸款方疑慮只看到標題。

## 6. 相關推進力（水平）
- **Terafab 與運算衛星時程**：庫內《供需事件：馬斯克 Terafab 與太空資料中心（Baron 訪談；目標多為本人說法）》：馬斯克 11/6 稱與輝達共同設計的運算衛星 2027 Q3 入軌；本次報導是 2027 Q4。
- **算力價格**：庫內《供需事件：SpaceX算力降價與Anthropic不續租說法（M觀點 EP358 23:49求證）》：算力租金與降價說法，影響太空算力的相對成本。
- **併購與融資**：庫內《供需事件：SpaceX與特斯拉合併談判進入最終條款階段（彭博、節目說法）》：SpaceX 與特斯拉的合併談判，與 Starmind 的資金安排有關（推論）。
- **輝達自身**：庫內輝達 Q3 研究（《供需事件：輝達 Q3 財年 2027 財報與 Q4 財測（11/17）》）：Q3 資料中心營收 1,076 億美元；太空平台目前只是參考架構與單一客戶。

## 7. 慣性、痛點與限制（思辯）

**供需缺口怎麼來的**：這裡沒有現貨缺口，而是**預期缺口**：AI 算力在地球上受電力、散熱與土地限制，SpaceX 與輝達主張把算力放到太空；但軌道算力的成本（初期約為地面的 3 倍，Motley Fool 模型）、折舊（約 5 年）與發射量尚未被驗證，供給端（機櫃、衛星、發射）還沒有任何量產數據。

**慣性**：
1. **把『發表』當成『訂單』**：輝達只發表平台，只點名 SpaceX，沒有訂單與出貨量。
2. **把券商點名當成已簽約**：大摩的供應鏈調查是評估，鴻海『獨家組裝』是報導稿；沒有公司公告。
3. **把 2028 當成爆發年**：SpaceX 的 IPO 文件稱軌道運算最快 2028 年啟用，Shotwell 稱 2027 開始發射，兩者可能是不同階段。
4. **把低軌衛星題材當成同一件事**：Starlink 寬頻衛星（既有訂單）與 Starmind 運算衛星（尚未量產）是不同的需求。
5. **把規格當成已驗證**：抗輻射、散熱與功耗都沒有測試資料。

**痛點與最快的解法**（標時點與卡點）：
- **散熱**：用可展開散熱板；卡點是散熱板質量與面積沒公開，在約 100 kW 級可管理、規模放大才棘手（spacecomputer.io 的說法）。
- **輻射**：抗輻射設計；卡點是測試資料沒有。
- **發射量與成本**：星艦；卡點是每次載量、發射頻率與成本沒有確認（『每天 30 次』措辭可疑）。
- **融資**：貸款方對軌道抵押品猶豫（只有標題）。

**限制**：官方頁面沒讀到；規格取自摘要；台廠說法是券商與媒體評估。

**擴產與稼動檢核**：新平台尚未量產，見第 8 節表六。

**敘事陷阱自查**：
1. **發表≠訂單**。
2. **券商點名≠簽約**。
3. **FCC 核准≠需求**：授權是長期里程碑。
4. **規格路線圖（2027 首發、2028 擴大）≠產能與良率到位**：沒有量產資料。
5. **題材電壓高≠預期撐得住**：成本、折舊與發射量尚未驗證。

## 8. 台股反應與擴產與稼動檢核
**表四：台股反應與題材股（12/2 加權盤中漲逾千點後翻黑，收 41,252、−288.03；券商與媒體說法，沒有訂單證據）**

| 公司 | 說法 | 來源 | 證據等級 | 影響標記 |
|---|---|---|---|---|
| 台光電（2383） | 大摩供應鏈調查：太空版設計採更高等級 CCL，單片 PCB 平均售價估超過 5,000 美元；列為最受惠 | 工商時報、聯合新聞網、FTNN（標題與搜尋摘要） | 媒體報導（券商評估） | 受惠 |
| 嘉澤（3533） | 大摩：與鴻騰精密（FIT）將是 SOCAMM 連接器的主要受惠廠商 | 同上 | 媒體報導（券商評估） | 受惠 |
| 鴻海（2317） | 報導稱有望成為 SpaceX 獨家組裝夥伴，大摩給優於大盤、目標價 310 元；另有稱鴻海負責伺服器組裝、台積電負責晶片 | CMoney 即時新聞、聯合新聞網（標題與摘要） | 媒體報導（獨家說法未證實） | 受惠 |
| 台積電（2330） | 晶片代工（一則報導） | 摘要 | 媒體報導 | 中性 |
| 華通（2313） | 最直接受惠的低軌衛星指標之一；庫內研究：衛星相關占營收約 22%、2026 年衛星營收法人預估約 185 億元；新聞另稱 2024 年衛星出貨逾 130 億元、約占營收 18%（口徑不同） | 庫內《供需事件：低軌衛星與SpaceX事件對台股供應鏈的影響》、Yam 新聞、風傳媒（摘要） | 媒體報導；有占比數字 | 中性 |
| 昇達科（3491） | 2026 上半年衛星業務占營收約 77%；庫內：手上訂單約 18 億元 | 庫內《供需事件：低軌衛星與SpaceX事件對台股供應鏈的影響》、Yam 新聞（摘要） | 媒體報導；有占比數字 | 中性 |
| 穩懋（3105） | 砷化鎵與氮化鎵射頻；衛星占比一則估低於 10%（未揭露） | 摘要 | 媒體報導 | 中性 |
| 啟碁（6285） | 地面通訊與終端設備；路透稱其越南廠生產 Starlink 路由器 | 摘要 | 媒體報導 | 中性 |
| 元晶（6443） | 太空太陽能題材，12/2 漲停；與 Kyber Galaxy 的實際供貨關係沒查到 | 鉅亨網（標題） | 媒體報導 | 中性 |
| 弘塑（3131）、高力（8996） | 分析師提及，機制與依據沒查到 | Newtalk（摘要） | 媒體報導 | 中性 |

> 註：『受惠』是大摩等券商與媒體的評估，沒有訂單或出貨證據；量產時點在 2027 年之後。低軌衛星股的股價反應與庫內 12/1 研究一致：授權與發表改變長期敘事，沒有新訂單。

**表五：時間軸**

| 日期 | 事件 | 來源 | 備註 |
|---|---|---|---|
| 2026-08 | SpaceX 稱與輝達合作，每顆衛星搭載 Rubin GPU 與 Vera CPU（一則摘要） | 摘要 | 原文沒讀到 |
| 2026-11-06 | 馬斯克在 Baron 訪談稱與輝達共同設計的運算衛星 2027 Q3 入軌 | 庫內《供需事件：馬斯克 Terafab 與太空資料中心（Baron 訪談；目標多為本人說法）》 | 本人說法 |
| 2026-11-12 | Threads 稱 SpaceX 客製機櫃 Kessel 的 PCB midplane 與台光電說法（未證實） | 庫內《供需事件：SpaceX Kessel太空機櫃與PCB midplane材料（傳聞）》 | FundaAI（單一來源）稱太空版代號 Kessel、約 9U |
| 2026-11-25 | FCC 附條件核准 Starmind（最多 100 萬顆） | SiliconANGLE、CASRAI | 庫內《供需事件：FCC有條件批准SpaceX部署最多100萬顆太空資料中心衛星（Threads說法求證）》 |
| 2026-12-01 | NVIDIA 在 GTC 華府發表 Vera Rubin NVL72 Space Computing 平台（Kyber Galaxy） | NVIDIA 投資人關係、多家媒體 | 股癌 EP719（18:41、20:44）引用，並說明這就是先前聽到的 Kessel 代號 |
| 2026-12-02 | 台股低軌衛星多檔逆勢；大摩點名台光電、嘉澤、鴻海（12/2～12/3 報導） | 聯合新聞網、工商時報 | 加權盤中漲逾千點後翻黑 |
| 2027 | 首發（2027 年初兩顆 AI1 原型的一則說法；SpaceX 稱首次發射瞄準 2027 年底；2027 Q4 入軌） | 摘要 | 與馬斯克的 2027 Q3 說法不一 |
| 2028 | SpaceX IPO 文件稱軌道運算最快 2028 年啟用；大規模部署起點（多家說法） | 摘要 | 與 Shotwell 稱 2027 年開始發射可能是不同階段 |
| 2033-11-25～2040 | FCC 里程碑：第一顆、10%、50%、全部 | FCC 摘要 | 錯過即授權失效 |

> 註：股癌 EP719 的說法（語音轉文字）：這次輝達發表的就是他們先前追蹤到的供應鏈訊號，不是『見報就利多出盡』，他只是依規劃調節部位；本檔不依此判斷。

**表六：擴產與稼動檢核（尚未量產的新平台；多數欄位『沒查到』，列出缺口）**

| 公司 | 瓶頸環節 | 現況稼動 | 擴產與資本支出 | 投產或放量時點 | 主要限制 | 證據等級 |
|---|---|---|---|---|---|---|
| 輝達（太空版機櫃） | 太空等級認證與量產 | 未揭露（尚未量產） | 未揭露 | 2027 首發、2028 擴大（多家說法） | 官方未公開功耗、重量與成本；輻射與散熱未驗證 | 媒體報導 |
| SpaceX（衛星製造與發射） | 星艦發射量、衛星量產與碎片計畫 | 未揭露 | 庫內：Terafab 首期約 168 億美元（單一來源的媒體轉述） | 首發 2027；FCC 里程碑 2033～2040 | FCC 附條件、天文與頻譜反對、發射量 | 媒體報導；本人說法 |
| 台光電（CCL） | 高階 CCL 與高層數 PCB | 沒查到 | 沒查到 | 沒查到 | 太空版 PCB 的用量、認證與價格只有券商估計；庫內 Kessel 傳聞的『84 層、M10+Q、100% 台光電、單板 2 萬美元』沒有佐證 | 券商說法；傳聞 |
| 嘉澤、鴻騰（連接器） | SOCAMM 連接器 | 沒查到 | 沒查到 | 沒查到 | 只有大摩的評估 | 券商說法 |
| 鴻海（整機櫃組裝） | 組裝與測試 | 沒查到 | 沒查到 | 沒查到 | 『獨家組裝』說法未證實 | 媒體報導（傳聞） |
| 華通、昇達科（衛星 PCB、射頻） | 衛星量產 | 沒查到 | 沒查到 | 沒查到 | 與 Starmind 的關係是題材，沒有新訂單證據 | 媒體報導 |

> 註：這個平台還沒量產，稼動與擴產談不上；表中是『誰說了什麼』與『還缺什麼證據』，量產與認證要看 2027 年的首發。

## 9. 誰受惠、誰受傷
- **受惠（券商評估，無訂單證據）**：台光電（高階 CCL 與高層數 PCB）、嘉澤與鴻騰精密（SOCAMM 連接器）、鴻海（整機櫃組裝，報導稱獨家）。
- **既有題材（沒有新訂單證據）**：華通、昇達科、穩懋、啟碁、萊德光電-KY——庫內 12/1 研究：授權改變長期敘事，沒有核准後的新訂單；12/1 的發表同樣沒有。
- **條件式風險**：散熱、輻射與成本若無法驗證，軌道算力的需求縮小；題材股在 12/2 盤中大漲後翻黑，波動大（推論）。
- **輝達與 SpaceX**：輝達多了太空客戶的敘事，SpaceX 多了算力供應的說法；兩者的財務影響沒有揭露。

## 10. 怎麼驗證
1. **NVIDIA 新聞稿與產品頁原文**：規格、名稱、合作條款與免責聲明。
2. **SpaceX IPO 文件與 FCC 命令**：軌道運算啟用時程、里程碑是『發射』還是『營運』。
3. **2027 年首發**：兩顆 AI1 原型與首批 Starmind 衛星是否如期發射。
4. **台廠法說與月營收**：台光電、嘉澤、鴻海對太空版產品的說法與出貨；昇達科、華通的衛星營收占比。
5. **獨立數據**：散熱板質量、輻射測試結果、每次發射的衛星數與成本。

## 11. 舉一反三：和研究庫相鄰題材對照
- **《供需事件：SpaceX Kessel太空機櫃與PCB midplane材料（傳聞）》**：發表確認了平台存在（Kessel 代號與 Vera Rubin NVL72 的軌道版），但 midplane 與單板價格的細節沒有佐證；大摩的估計與傳聞差四倍（超過 5,000 vs 2 萬美元以上）。
- **《供需事件：低軌衛星與SpaceX事件對台股供應鏈的影響》**：低軌衛星台廠的證據等級與 12/2 的反應一致：題材與資金，沒有新訂單。
- **《供需事件：FCC有條件批准SpaceX部署最多100萬顆太空資料中心衛星（Threads說法求證）》**：授權細節與里程碑。
- **《供需事件：馬斯克 Terafab 與太空資料中心（Baron 訪談；目標多為本人說法）》**：運算衛星 2027 Q3 的本人說法，與本次 Q4 報導的時程差。
- **《供需事件：SpaceX算力降價與Anthropic不續租說法（M觀點 EP358 23:49求證）》**：算力價格；太空算力的成本要與之比較。

## 12. 傳聞與未證實
- **『鴻海獨家組裝』**：報導稿，沒有公司公告。
- **『單片 PCB 超過 5,000 美元』**：大摩的供應鏈調查估計，沒有訂單。
- **『約半公噸』與『同功耗』**：單一來源，另一個查詢沒找到佐證，不採用。
- **『貸款方對軌道抵押品猶豫』**：只有標題。
- **『每天 30 次星艦發射（2030）』**：單一摘要，措辭可疑。
- **『Kessel 的 84 層 midplane、M10+Q、100% 台光電』**：庫內傳聞研究，仍沒有佐證。

## 13. 風險與矛盾
- 官方頁面與數篇主要報導沒讀到；規格取自搜尋摘要，只有多家一致才寫成事實。
- **時程矛盾**：馬斯克 11/6 稱 2027 Q3 入軌；本次報導稱 2027 Q4 入軌、2027 年底首發、或 2027 年初兩顆原型；SpaceX IPO 文件稱軌道運算最快 2028 年啟用——可能是不同階段，沒法對齊。
- **功率矛盾**：AI1 的功率有 150 kW、175 kW、210 kW 三個說法。
- **華通占比口徑**：庫內約 22%（2026 年衛星營收預估約 185 億元）、新聞稱 2024 年衛星出貨約占營收 18%、另一則稱 2026 Q3 航太約占 22%——口徑不同，不能直接比較。
- 與既有研究是否衝突：沒有衝突；《供需事件：SpaceX Kessel太空機櫃與PCB midplane材料（傳聞）》的 Kessel 代號與本次發表的平台一致，但價格與層數細節沒有佐證。

## 資料來源
- [NVIDIA Launches Vera Rubin NVL72 Space Computing Platform in Partnership With SpaceX（NVIDIA 投資人關係新聞稿；網址標題，頁面沒讀到）](https://investor.nvidia.com/news/press-release-details/2026/NVIDIA-Launches-Vera-Rubin-NVL72-Space-Computing-Platform-in-Partnership-With-SpaceX/default.aspx)
- [NVIDIA Space Computing（NVIDIA 產品頁；網址標題，頁面沒讀到）](https://www.nvidia.com/en-us/edge-computing/space-computing/)
- [NVIDIA Launches Vera Rubin NVL72 Space Computing Platform（HPCwire 轉載；僅標題）](https://www.hpcwire.com/off-the-wire/nvidia-launches-vera-rubin-nvl72-space-computing-platform/)
- [The heart of Starmind: NVIDIA announces new computing platform for SpaceX AI satellites（Space.com；僅搜尋摘要）](https://www.space.com/space-exploration/satellites/the-heart-of-starmind-nvidia-announces-new-computing-platform-for-spacex-ai-satellites)
- [Nvidia's Kyber Galaxy is a space-ready Vera Rubin NVL72 at one-third the size and weight（TechSpot；僅搜尋摘要）](https://www.techspot.com/news/114793-nvidia-kyber-galaxy-space-ready-vera-rubin-nvl72.html)
- [Nvidia and SpaceX are bringing Vera Rubin data centers into space（Techzine；僅搜尋摘要）](https://www.techzine.eu/news/infrastructure/146240/nvidia-and-spacex-are-bringing-vera-rubin-data-centers-into-space/)
- [Nvidia Kyber Galaxy Targets Orbital Data Centers（Technology.org，2026-12-02；僅搜尋摘要）](https://technology.org/2026/12/02/nvidia-kyber-galaxy-space-data-center-vera-rubin-spacex)
- [Nvidia Puts 72 Rubin GPUs in SpaceX 2027 Orbit Plan（Shattered；二手，僅搜尋摘要）](https://shattered.io/nvidia-72-rubin-gpus-spacex-starmind-orbital-ai-2027-plan-dec-2/)
- [SpaceX's Starmind orbital data-center plan now has Nvidia's Kyber Galaxy rack（Quartz；僅搜尋摘要）](https://qz.com/timeline-of-spacex-starmind-plan-from-fcc-filing-to-nvidia-kyber-galaxy-rack)
- [SpaceX's Starmind satellite plan faces hurdles from collisions to cost（Quartz；僅搜尋摘要）](https://qz.com/17-the-hurdles-facing-spacex-million-satellite-starmind-plan)
- [SpaceX Could Launch $19 Billion of Nvidia Chips Into Orbit Every Year（Startup Fortune；引用 TechCrunch 估計；僅搜尋摘要）](https://startupfortune.com/spacex-could-launch-19-billion-of-nvidia-chips-into-orbit-every-year/)
- [SpaceX to use NVIDIA GPUs for its Starmind project — Here's what they'll face in space（Engadget；僅搜尋摘要）](https://www.engadget.com/2243934/spacex-use-nvidia-gpu-for-starmind-project/)
- [FCC Grants SpaceX Conditional Approval for 1-Million Starmind Orbital Data Centers Amid Astronomy Warnings（CASRAI；僅搜尋摘要）](https://casrai.org/news/fcc-approves-spacex-starmind-orbital-data-center-constellation-astronomy-2026)
- [FCC clears SpaceX to put up to 1 million Starmind data centers in space - SiliconANGLE（2026-11-25；僅搜尋摘要）](https://siliconangle.com/2026/11/25/fcc-clears-spacex-to-put-up-to-1-million-starmind-data-centers-in-space/)
- [What We Now Know About SpaceX's Space Data Centers, aka the Million-Satellite Starmind（Motley Fool，2026-12-02；僅搜尋摘要）](https://www.fool.com/investing/2026/12/02/what-we-now-know-about-spacex-s-space-data-centers/)
- [SpaceX Gets Approval for 1 Million Orbital Data Centers. Here's My No. 1 Concern.（Motley Fool，2026-12-01；僅搜尋摘要）](https://www.fool.com/investing/2026/12/01/spacex-gets-approval-for-1-million-orbital-data-centers-here-s-my-no-1-concern/)
- [Orbital Data Centers: Cooling vs. Power Debate（spacecomputer.io 部落格；僅搜尋摘要）](https://blog.spacecomputer.io/orbital-data-center-cooling-vs-power/)
- [Nvidia will sell special space computers to folks betting on orbital data centers - Boing Boing（2026-12-01；僅標題）](https://boingboing.net/2026/12/01/nvidia-space-computers.html)
- [NVIDIA unveils Kyber Galaxy to put 72 Rubin GPUs on solar-powered SpaceX satellites while lenders balk at orbital collateral（The Decoder；僅標題，頁面沒讀到）](https://the-decoder.com/nvidia-unveils-kyber-galaxy-to-put-72-rubin-gpus-on-solar-powered-spacex-satellites-while-lenders-balk-at-orbital-collateral/)
- [沒黃仁勳的GTC！輝達宣布攜手SpaceX AI將上太空｜東森新聞（僅標題）](https://news.ebc.net.tw/news/business/583512)
- [輝達攜手SpaceX布局太空AI！分析師點名台股「這三檔」受惠（Newtalk，2026-12-02；僅搜尋摘要）](https://newtalk.tw/news/view/2026-12-02/1074941)
- [大摩按讚太空超級電腦 台光電、嘉澤、鴻海最受惠 - 日報 - 工商時報（2026-12-03；僅標題與搜尋摘要）](https://www.ctee.com.tw/news/20261203700094-439901)
- [輝達與SpaceX合作推出Kyber Galaxy 大摩看好台光電、嘉澤與鴻海（聯合新聞網；僅標題與搜尋摘要）](https://udn.com/news/story/7251/9916409)
- [大摩點名3檔「太空AI飆股」！輝達攜手SpaceX開闢新戰場 單片PCB估喊5000美元（FTNN；僅標題與搜尋摘要）](https://www.ftnn.com.tw/news/601892)
- [【即時新聞】鴻海有望成SpaceX獨家組裝夥伴，大摩看好給優於大盤評等與310元目標價！（CMoney 即時新聞；僅標題與搜尋摘要）](https://cmnews.com.tw/article/newsyoudeservetoknow-66d156c7-ee60-11f1-9236-f1b07b240b18)
- [台股強震逾1,300點！輝達攜 SpaceX 助攻 低軌衛星多檔注意股逆勢突圍（聯合新聞網；僅標題與搜尋摘要）](https://money.udn.com/money/story/5607/9915005)
- [〈焦點股〉輝達攜Space X打造太空AI平台 元晶搶攻太空太陽能飆漲停（鉅亨網；僅標題與搜尋摘要）](https://news.cnyes.com/news/id/6677993)
- [低軌衛星族群噴了「14檔漲停」！SpaceX百萬衛星獲准，華通、穩懋是誰先搶到供應鏈訂單（風傳媒；僅標題與搜尋摘要）](https://www.storm.mg/article/11185268)
- [SpaceX 百萬衛星計畫掀太空商機！昇達科營收七成靠低軌 華通、啟碁到光聖：台灣 58 檔供應鏈全解密（Yam 新聞；僅標題與搜尋摘要）](https://n.yam.com/Article/20261202253291)
- [台股開高走低！盤中漲千點、收盤反跌288點 台積電逆勢收漲30元（NOWnews；僅搜尋摘要）](https://www.nownews.com/news/6897546)

