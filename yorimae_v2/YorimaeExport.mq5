//+------------------------------------------------------------------+
//| YorimaeExport v1.1 (2026-11-28 5銘柄・銘柄別フォルダ)             |
//| 寄り前マップ専用：価格データをCSVに書き出すだけ。注文は出さない。      |
//| 書き出し先：このMT5の MQL5\Files\yorimae\<キー>\                  |
//+------------------------------------------------------------------+
#property strict
#property version "1.10"

input string Pairs     = "nq=USTEC,nikkei=JP225,dow=US30,dax=DE30,gold=XAUUSD";   // キー=銘柄
input int    EverySec  = 60;               // 何秒ごとに書くか

string g_sym = "", g_dir = "";
string KEYS[], SYMS[];
ENUM_TIMEFRAMES TF[] = {PERIOD_W1, PERIOD_D1, PERIOD_H4, PERIOD_H1, PERIOD_M15, PERIOD_M5, PERIOD_M1};
string          TN[] = {"W1","D1","H4","H1","M15","M5","M1"};
int             NB[] = {300, 600, 1500, 3000, 4000, 4000, 4000};


int OnInit()
{
   string parts[]; int n=StringSplit(Pairs,',',parts);
   ArrayResize(KEYS,0); ArrayResize(SYMS,0);
   for(int i=0;i<n;i++)
   {
      string kv[]; if(StringSplit(parts[i],'=',kv)!=2) continue;
      StringTrimLeft(kv[0]); StringTrimRight(kv[0]); StringTrimLeft(kv[1]); StringTrimRight(kv[1]);
      if(!SymbolSelect(kv[1],true)) { Print("YorimaeExport: 銘柄が見つかりません ", kv[1]); continue; }
      int k=ArraySize(KEYS); ArrayResize(KEYS,k+1); ArrayResize(SYMS,k+1); KEYS[k]=kv[0]; SYMS[k]=kv[1];
   }
   if(ArraySize(KEYS)==0) return INIT_FAILED;
   EventSetTimer(MathMax(10,EverySec));
   WriteAll();
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason){ EventKillTimer(); }
void OnTimer(){ WriteAll(); }
void OnTick(){}

void WriteAll()
{
   for(int k=0;k<ArraySize(KEYS);k++){ g_sym=SYMS[k]; g_dir="yorimae\\"+KEYS[k]+"\\"; WriteOne(); }
}

void WriteOne()
{
   for(int i=0;i<ArraySize(TF);i++) WriteTF(TF[i], TN[i], NB[i]);
   int h = FileOpen(g_dir+"status.txt", FILE_WRITE|FILE_TXT|FILE_ANSI);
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
   string tmp = g_dir + name + ".tmp";
   int h = FileOpen(tmp, FILE_WRITE|FILE_CSV|FILE_ANSI, ',');
   if(h==INVALID_HANDLE) return;
   FileWrite(h, "time","open","high","low","close","tick_volume","spread");
   int digits = (int)SymbolInfoInteger(g_sym,SYMBOL_DIGITS);
   for(int i=0;i<got;i++)   // 最後の1本は形成中の足
      FileWrite(h, (long)r[i].time, DoubleToString(r[i].open,digits), DoubleToString(r[i].high,digits),
                DoubleToString(r[i].low,digits), DoubleToString(r[i].close,digits), (long)r[i].tick_volume, r[i].spread);
   FileClose(h);
   string dst = g_dir + name + ".csv";
   FileDelete(dst);
   FileMove(tmp, 0, dst, FILE_REWRITE);
}
