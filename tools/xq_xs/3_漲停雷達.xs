// ============================================================================
// 3 號：漲停雷達——漲停（或漲幅 >= 9.4%）就跳
//   漲停鎖死時成交量很小、量能步調會很低，1、2 號不一定收得到，所以另外用這支，不看量能，只看有一點成交金額。
//   條件：漲幅 >= LimitPct（9.4%）或 現價 >= 漲停價，且目前成交金額 >= MinNowYi。
// 用法：腳本類型選「警示」→ 編譯 → 加入雷達；雷達頻率選「日」、勾「逐筆洗價」、觸發設定選「K棒內單次觸發」（頻率日＝每檔每天只跳一次）。
// 漲停價欄位取不到時（漲停價 = 0），只剩「漲幅 >= LimitPct」這個條件。
// ============================================================================
input: LimitPct(9.4, "視為漲停的漲幅(%)");
input: MinNowYi(0.1, "目前累計成交金額下限(億元)");

settotalbar(5);

variable: nowPx(0), prevPx(0), chg(0), todayVol(0), curYi(0), limitPx(0);

nowPx = GetField("Close", "D");
prevPx = GetField("Close", "D")[1];
todayVol = GetField("Volume", "D");
limitPx = GetField("漲停價", "D");

chg = 0;
if prevPx > 0 then chg = (nowPx - prevPx) / prevPx * 100;
curYi = todayVol * nowPx * 1000 / 100000000;

condition1 = (chg >= LimitPct or (limitPx > 0 and nowPx >= limitPx)) and curYi >= MinNowYi;

if condition1 then begin ret = 1; retmsg = text("漲停 ", numtostr(nowPx, 2), "（漲", numtostr(chg, 1), "%） 目前成交", numtostr(curYi, 1), "億"); end;
