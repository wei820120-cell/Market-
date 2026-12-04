// ============================================================================
// 0 號：編譯測試（最小版）——先貼這一支，確認你的 XQ 看得懂最基本的語法
//   會用到：input、settotalbar、GetField("Close","D")[1]、Average(...)、ret = 1、retmsg = text(...numtostr(...))
//   不用「估計量」與「漲停價」兩個欄位，所以 1、2、3 號編譯不過時，能用這支分辨問題在哪。
//   量能只是「今天累計量 >= 5 日均量的 VolMult 倍」，開盤初期不容易達標；這支只拿來測編譯與警示訊息，不是正式雷達。
// 腳本類型選「警示」。編譯通過後，把 PctMin 調成 0.1、VolMult 調成 0，盤中加進雷達，應該會有很多股票跳出來（測完改回去或刪掉）。
// ============================================================================
input: PctMin(5, "漲幅下限(%)");
input: VolMult(0.5, "今日累計量 / 5日均量 下限(倍)");

settotalbar(10);

value1 = GetField("Close", "D");
value2 = GetField("Close", "D")[1];
value3 = GetField("Volume", "D");
value4 = Average(GetField("Volume", "D")[1], 5);

condition1 = value2 > 0 and (value1 - value2) / value2 * 100 >= PctMin;
condition2 = value4 > 0 and value3 >= value4 * VolMult;

if condition1 and condition2 then begin ret = 1; retmsg = text("測試 漲", numtostr((value1 - value2) / value2 * 100, 1), "% 累計量", numtostr(value3, 0), "張"); end;
