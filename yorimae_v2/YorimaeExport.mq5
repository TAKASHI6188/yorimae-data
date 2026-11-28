//+------------------------------------------------------------------+
//| YorimaeExport v1.0 (2026-11-28)                                  |
//| 寄り前マップ専用：価格データをCSVに書き出すだけ。注文は出さない。      |
//| 書き出し先：このMT5の MQL5\Files\yorimae\                          |
//+------------------------------------------------------------------+
#property strict
#property version "1.00"

input string Symbols   = "USTEC,USTECm";   // 銘柄（最初に見つかったものを使う）
input int    EverySec  = 60;               // 何秒ごとに書くか

string g_sym = "";
ENUM_TIMEFRAMES TF[] = {PERIOD_W1, PERIOD_D1, PERIOD_H4, PERIOD_H1, PERIOD_M15, PERIOD_M5, PERIOD_M1};
string          TN[] = {"W1","D1","H4","H1","M15","M5","M1"};
int             NB[] = {300, 600, 1500, 3000, 4000, 4000, 4000};

string PickSymbol()
{
   string parts[];
   int n = StringSplit(Symbols, ',', parts);
   for(int i=0;i<n;i++)
   {
      string s = parts[i];
      StringTrimLeft(s); StringTrimRight(s);
      if(s!="" && SymbolSelect(s,true)) return s;
   }
   return "";
}

int OnInit()
{
   g_sym = PickSymbol();
   if(g_sym=="") { Print("YorimaeExport: 銘柄が見つかりません ", Symbols); return INIT_FAILED; }
   EventSetTimer(MathMax(10,EverySec));
   WriteAll();
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason){ EventKillTimer(); }
void OnTimer(){ WriteAll(); }
void OnTick(){}

void WriteAll()
{
   for(int i=0;i<ArraySize(TF);i++) WriteTF(TF[i], TN[i], NB[i]);
   int h = FileOpen("yorimae\\status.txt", FILE_WRITE|FILE_TXT|FILE_ANSI);
   if(h!=INVALID_HANDLE)
   {
      FileWrite(h, "updated_server=" + TimeToString(TimeCurrent(), TIME_DATE|TIME_SECONDS));
      FileWrite(h, "updated_local="  + TimeToString(TimeLocal(),   TIME_DATE|TIME_SECONDS));
      FileWrite(h, "symbol=" + g_sym);
      FileWrite(h, "login=" + (string)AccountInfoInteger(ACCOUNT_LOGIN));
      FileWrite(h, "server=" + AccountInfoString(ACCOUNT_SERVER));
      FileWrite(h, "currency=" + AccountInfoString(ACCOUNT_CURRENCY));
      FileWrite(h, "balance=" + DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE),0));
      FileWrite(h, "equity="  + DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY),0));
      FileWrite(h, "trade_mode=" + (string)AccountInfoInteger(ACCOUNT_TRADE_MODE)); // 0=デモ
      FileWrite(h, "bid=" + DoubleToString(SymbolInfoDouble(g_sym,SYMBOL_BID),(int)SymbolInfoInteger(g_sym,SYMBOL_DIGITS)));
      FileWrite(h, "ask=" + DoubleToString(SymbolInfoDouble(g_sym,SYMBOL_ASK),(int)SymbolInfoInteger(g_sym,SYMBOL_DIGITS)));
      FileWrite(h, "volume_min=" + DoubleToString(SymbolInfoDouble(g_sym,SYMBOL_VOLUME_MIN),2));
      FileWrite(h, "volume_step=" + DoubleToString(SymbolInfoDouble(g_sym,SYMBOL_VOLUME_STEP),2));
      FileWrite(h, "contract=" + DoubleToString(SymbolInfoDouble(g_sym,SYMBOL_TRADE_CONTRACT_SIZE),2));
      FileWrite(h, "tick_value=" + DoubleToString(SymbolInfoDouble(g_sym,SYMBOL_TRADE_TICK_VALUE),4));
      FileWrite(h, "tick_size=" + DoubleToString(SymbolInfoDouble(g_sym,SYMBOL_TRADE_TICK_SIZE),4));
      FileWrite(h, "exec_mode=" + (string)SymbolInfoInteger(g_sym,SYMBOL_TRADE_EXEMODE));
      FileClose(h);
   }
}

void WriteTF(ENUM_TIMEFRAMES tf, string name, int nbars)
{
   MqlRates r[];
   ArraySetAsSeries(r,false);
   int got = CopyRates(g_sym, tf, 0, nbars, r);
   if(got<=0) return;
   string tmp = "yorimae\\" + name + ".tmp";
   int h = FileOpen(tmp, FILE_WRITE|FILE_CSV|FILE_ANSI, ',');
   if(h==INVALID_HANDLE) return;
   FileWrite(h, "time","open","high","low","close","tick_volume","spread");
   int digits = (int)SymbolInfoInteger(g_sym,SYMBOL_DIGITS);
   for(int i=0;i<got;i++)   // 最後の1本は形成中の足
      FileWrite(h, (long)r[i].time, DoubleToString(r[i].open,digits), DoubleToString(r[i].high,digits),
                DoubleToString(r[i].low,digits), DoubleToString(r[i].close,digits), (long)r[i].tick_volume, r[i].spread);
   FileClose(h);
   string dst = "yorimae\\" + name + ".csv";
   FileDelete(dst);
   FileMove(tmp, 0, dst, FILE_REWRITE);
}
