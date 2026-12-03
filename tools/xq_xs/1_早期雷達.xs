// ============================================================================
// 1 號：早期雷達（題材清單用）——漲幅 +3% 且量能開始放大就先跳，比推播早幾分鐘
//   條件：漲幅 >= PctMin（3%）、量能步調 >= PaceMin（1.3 倍）、目前成交金額 >= MinNowYi、預估全日成交金額 >= MinEstYi
//   量能步調 = XQ 估計量 / 近 BaseDays 日均量。
// 為什麼門檻這麼低：它只掃「題材清單」（約 110 檔），不掃全市場，所以不會太吵。
// 2026-12-03 資通（2471）：08:59 試撮 +4.1%、09:15 +3.3%（量比 1.7）、09:21 +6.8% 才被推播、09:34 漲停；這支就是為了這種早期訊號。
// 用法：腳本類型選「警示」→ 編譯 → 加入雷達；雷達頻率選「日」、勾「逐筆洗價」、觸發設定選「K棒內單次觸發」（頻率日＝每檔每天只跳一次）。
// 警示訊息（retmsg）會出現在警示視窗、警示中心與策略雷達的警示紀錄；警示腳本不能用 OutputField。
// ============================================================================
input: PctMin(3, "漲幅下限(%)");
input: PaceMin(1.3, "量能步調下限(倍)");
input: BaseDays(5, "基準均量天數(不含今日)");
input: MinEstYi(1, "預估全日成交金額下限(億元)");
input: MinNowYi(0.3, "目前累計成交金額下限(億元)");

settotalbar(10);                // 資料筆數：BaseDays 預設 5，所以 10 夠用；把 BaseDays 調到超過 5 時，這個數字也要跟著調大（至少 BaseDays + 5）

variable: nowPx(0), prevPx(0), chg(0), todayVol(0), estVol(0), baseVol(0), pace(0), estYi(0), curYi(0);

nowPx = GetField("Close", "D");
prevPx = GetField("Close", "D")[1];
todayVol = GetField("Volume", "D");
estVol = GetField("估計量", "D");
baseVol = Average(GetField("Volume", "D")[1], BaseDays);

chg = 0;
if prevPx > 0 then chg = (nowPx - prevPx) / prevPx * 100;
pace = 0;
if baseVol > 0 then pace = estVol / baseVol;
estYi = estVol * nowPx * 1000 / 100000000;
curYi = todayVol * nowPx * 1000 / 100000000;

condition1 = chg >= PctMin and pace >= PaceMin and estYi >= MinEstYi and curYi >= MinNowYi;

if condition1 then begin ret = 1; retmsg = text("早期 漲", numtostr(chg, 1), "% 步調", numtostr(pace, 1), "倍 目前", numtostr(curYi, 1), "億 預估", numtostr(estYi, 1), "億"); end;
