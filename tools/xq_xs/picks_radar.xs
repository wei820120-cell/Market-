// ============================================================================
// 強勢標的雷達（XQ 策略雷達／警示腳本）——對應選股組的盤中強勢標的規則
//   ① 漲幅 >= PctMin（5%）、量能步調 >= PaceMin（1.5 倍）、成交金額夠大  → 收
//   ② 漲停（鎖死時量縮、量能步調會很低）且有一點成交金額                → 照樣收
// 量能步調 = XQ 估計量 / 基準均量。選股組的算法是「目前成交 /（昨量 x 同時段正常比例）」，
// 兩者都是把今天推算成全日量、再跟平常比；差別只在推算用的時段曲線（這裡用 XQ 自己的）。
// 用法：腳本類型選「警示」→ 編譯 → 加入雷達；雷達頻率選「日」並勾「逐筆洗價」。
// 沒有的功能：族群拉升加分、新聞、漲價、法人（XS 讀不到這些，仍然看選股組的推播）。
// 語法來自 XQ 論壇的寫法，沒有在 XQ 裡實際跑過；編譯報錯時請把錯誤訊息貼回來。
// ============================================================================
input: PctMin(5, "漲幅下限(%)");
input: PaceMin(1.5, "量能步調下限(倍)");
input: BaseDays(5, "基準均量天數(不含今日)");
input: LimitPct(9.4, "視為漲停的漲幅(%)");
input: MinEstYi(1, "預估全日成交金額下限(億元)");
input: MinNowYi(0.3, "目前累計成交金額下限(億元)");
input: LockMinYi(0.1, "漲停股目前成交金額下限(億元)");

settotalbar(BaseDays + 5);

variable: nowPx(0), prevPx(0), chg(0), todayVol(0), estVol(0), baseVol(0), pace(0), estYi(0), curYi(0), limitPx(0);

nowPx = GetField("收盤價", "D");
prevPx = GetField("收盤價", "D")[1];
todayVol = GetField("成交量", "D");
estVol = GetField("估計量", "D");
baseVol = Average(GetField("成交量", "D")[1], BaseDays);
limitPx = GetField("漲停價", "D");

chg = 0;
if prevPx > 0 then chg = (nowPx - prevPx) / prevPx * 100;
pace = 0;
if baseVol > 0 then pace = estVol / baseVol;
estYi = estVol * nowPx * 1000 / 100000000;
curYi = todayVol * nowPx * 1000 / 100000000;

condition1 = chg >= PctMin and pace >= PaceMin and estYi >= MinEstYi and curYi >= MinNowYi;
condition2 = (chg >= LimitPct or (limitPx > 0 and nowPx >= limitPx)) and curYi >= LockMinYi;

// 除錯用：拿掉下一行前面的 // ，到 XQ 的輸出視窗看數值
// Print("漲幅", chg, "估計量", estVol, "均量", baseVol, "步調", pace);

if condition1 or condition2 then ret = 1;
