// ============================================================================
// 強勢標的雷達：最小版（只用最基本的語法）
// 先貼這一支確認你的 XQ 看得懂 GetField("收盤價","D")[1]、Average(GetField(...)[1], 5)、ret = 1；
// 沒有估計量、沒有漲停價，所以量能只是「今天累計量 >= 5 日均量的 VolMult 倍」，時段越早越不容易達標。
// 這支能編譯、主版（picks_radar.xs）不能時，問題就在估計量或漲停價那兩個欄位。
// ============================================================================
input: PctMin(5, "漲幅下限(%)");
input: VolMult(0.5, "今日累計量 / 5日均量 下限(倍)");

settotalbar(10);

value1 = GetField("收盤價", "D");
value2 = GetField("收盤價", "D")[1];
value3 = GetField("成交量", "D");
value4 = Average(GetField("成交量", "D")[1], 5);

condition1 = value2 > 0 and (value1 - value2) / value2 * 100 >= PctMin;
condition2 = value4 > 0 and value3 >= value4 * VolMult;

if condition1 and condition2 then ret = 1;
