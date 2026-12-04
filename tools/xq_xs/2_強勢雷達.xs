// ============================================================================
// 2 號：強勢雷達——對應選股組盤中強勢標的的價量規則（漲幅 >= 5%、量能步調 >= 1.5）
//   條件：漲幅 >= PctMin（5%）、量能步調 >= PaceMin（1.5 倍）、目前成交金額 >= MinNowYi、預估全日成交金額 >= MinEstYi
//   量能步調 = XQ 估計量 / 近 BaseDays 日均量。選股組的算法是「目前成交 /（昨量 x 同時段正常比例）」，
//   兩者都是把今天推算成全日量、再跟平常比；差別只在推算用的時段曲線（這裡用 XQ 自己的）。
// 1 號先跳（+3%），2 號是確認（+5%）；兩支各自「每檔每天只跳一次」，所以同一檔會先後各跳一次。
// 用法：腳本類型選「警示」→ 編譯 → 加入雷達；雷達頻率選「日」、勾「逐筆洗價」、觸發設定選「K棒內單次觸發」（頻率日＝每檔每天只跳一次）。
// 沒有的功能：族群拉升加分、新聞、漲價、法人（XS 讀不到這些，仍然看選股組的推播）。
// ============================================================================
input: PctMin(5, "漲幅下限(%)");
input: PaceMin(1.5, "量能步調下限(倍)");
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

if condition1 then begin ret = 1; retmsg = text("強勢 漲", numtostr(chg, 1), "% 步調", numtostr(pace, 1), "倍 目前", numtostr(curYi, 1), "億 預估", numtostr(estYi, 1), "億"); end;
