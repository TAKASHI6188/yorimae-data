//+------------------------------------------------------------------+
//| YorimaeTrader v1.3 (2026-12-01 サイト用ファイルをGitHubへ送る) 寄り前マップ専用・デモ口座だけ |
//| 計画ファイル（MQL5\Files\yorimae\plan.txt）の帯で、5分足のPA      |
//| （リバーサルロー／リバーサルハイ）を待って逆指値で入る。          |
//| 損切り3,000円・利確①で半分→建値→利確②・1日の負け上限5%。      |
//| 約定・決済はCSVに記録し、Discordへ画像付きで送る。                 |
//+------------------------------------------------------------------+
#property strict
#property version "1.32"
#include <Trade\Trade.mqh>

input double RiskYen      = 3000;    // 1回の損切り額（円）
input double DailyLossPct = 5.0;     // 1日の負け上限（残高の％）
input int    CloseHourJST = 5;       // 強制決済の時刻（日本時間）
input string Key          = "nq";    // 銘柄キー：nq / nikkei / dow / dax / gold（MQL5\Files\yorimae\<キー>\ を使う）
input string SymName      = "ナスダック"; // 通知に出す名前
input long   Magic        = 2611280;
string Dir(){ return "yorimae\\"+Key+"\\"; }
bool QueueOwner(){ return Key=="nq"; }   // LINEの送信待ちと「1日の負け上限」のLINEは nq のEAだけが受け持つ

CTrade trade;
struct Cand {
   string id; int dir; double lo, hi, tp1, tp2; string tf;
   double stopPx; int stopDir;      // 15分足の終値でこの価格を抜けたら中止（stopDir: +1=上抜け -1=割れ）
   double needPx; int needDir; bool needOk;
   bool reached, done, cancelled; ulong pending; datetime pendingBar;
   double paHi, paLo; bool tp1Done;
};
Cand C[];
string   g_date="", g_expiresStr="";
datetime g_expiresJST=0, g_planMtime=0;
datetime g_lastBar=0, g_last15=0;
string   g_webhook="";
string   g_dayKey="";
double   g_dayStartBal=0;
bool     g_haltDay=false;

datetime JST(){ return TimeGMT()+9*3600; }
string DayKey(){ MqlDateTime m; TimeToStruct(JST()-6*3600,m); return StringFormat("%04d%02d%02d",m.year,m.mon,m.day); }   // 朝6時で日付を切り替える
string   JSTs(datetime t){ return TimeToString(t,TIME_DATE|TIME_MINUTES); }

//──────── 記録 ────────
void Log(string id,string ev,double px,double lot,double sl,double pnl,string memo)
{
   string f=Dir()+"orders_"+DayKey()+".csv";
   bool exists=FileIsExist(f);
   int h=FileOpen(f,FILE_READ|FILE_WRITE|FILE_CSV|FILE_ANSI,',');
   if(h==INVALID_HANDLE) return;
   if(!exists || FileSize(h)==0) FileWrite(h,"time_jst","id","event","price","lot","sl","pnl_yen","memo");
   FileSeek(h,0,SEEK_END);
   int d=_Digits;
   FileWrite(h,JSTs(JST())+":"+StringFormat("%02d",TimeSeconds(JST())),id,ev,DoubleToString(px,d),DoubleToString(lot,2),DoubleToString(sl,d),DoubleToString(pnl,0),memo);
   FileClose(h);
}
int TimeSeconds(datetime t){ MqlDateTime m; TimeToStruct(t,m); return m.sec; }

//──────── Discord ────────
void LoadWebhook()
{
   g_webhook="";
   int h=FileOpen("yorimae\\discord.txt",FILE_READ|FILE_TXT|FILE_ANSI);
   if(h==INVALID_HANDLE) return;
   g_webhook=FileReadString(h); StringTrimLeft(g_webhook); StringTrimRight(g_webhook);
   FileClose(h);
}
void AddStr(uchar &dst[],string s)
{
   uchar t[]; int n=StringToCharArray(s,t,0,WHOLE_ARRAY,CP_UTF8);   // n は終わりの0を含む
   if(n>1) ArrayCopy(dst,t,ArraySize(dst),0,n-1);
}
void Discord(string text,bool shot)
{
   if(g_webhook=="") return;
   string boundary="----yorimae"+IntegerToString(GetTickCount());
   uchar body[];
   string payload="{\"content\":\""+JsonEsc(text)+"\"}";
   string part1="--"+boundary+"\r\nContent-Disposition: form-data; name=\"payload_json\"\r\nContent-Type: application/json\r\n\r\n"+payload+"\r\n";
   AddStr(body,part1);
   if(shot)
   {
      string fn=Dir()+"shot.png";
      ChartRedraw();
      if(ChartScreenShot(0,fn,1280,720,ALIGN_RIGHT))
      {
         Sleep(500);
         int h=FileOpen(fn,FILE_READ|FILE_BIN);
         if(h!=INVALID_HANDLE)
         {
            uchar img[]; FileReadArray(h,img); FileClose(h);
            string p2="--"+boundary+"\r\nContent-Disposition: form-data; name=\"files[0]\"; filename=\"chart.png\"\r\nContent-Type: image/png\r\n\r\n";
            AddStr(body,p2);
            ArrayCopy(body,img,ArraySize(body));
            AddStr(body,"\r\n");
         }
      }
   }
   AddStr(body,"--"+boundary+"--\r\n");
   uchar res[]; string rh;
   int code=WebRequest("POST",g_webhook,"Content-Type: multipart/form-data; boundary="+boundary+"\r\n",8000,body,res,rh);
   if(code<200 || code>=300)
   {
      string rb=CharArrayToString(res,0,WHOLE_ARRAY,CP_UTF8); StringReplace(rb,",",";"); StringReplace(rb,"\n"," ");
      Log("-","DISCORD_NG",0,0,0,0,"code="+IntegerToString(code)+" err="+IntegerToString(GetLastError())+" len="+IntegerToString(ArraySize(body))+" "+StringSubstr(rb,0,160));
   }
}
//──────── LINE（トラブルだけ）────────
// 鍵：yorimae\line_token.txt。クラウドの予約は yorimae\line_queue.txt（UTF-8）に文を置く → ここで送って消す
string LineToken()
{
   int h=FileOpen("yorimae\\line_token.txt",FILE_READ|FILE_TXT|FILE_ANSI);
   if(h==INVALID_HANDLE) return "";
   string t=FileReadString(h); FileClose(h); StringTrimLeft(t); StringTrimRight(t); return t;
}
bool LineSend(string text)
{
   string tok=LineToken(); if(tok=="") return false;
   string js="{\"messages\":[{\"type\":\"text\",\"text\":\""+JsonEsc(text)+"\"}]}";
   uchar body[]; StringToCharArray(js,body,0,WHOLE_ARRAY,CP_UTF8); ArrayResize(body,ArraySize(body)-1);
   uchar res[]; string rh;
   int code=WebRequest("POST","https://api.line.me/v2/bot/message/broadcast","Content-Type: application/json\r\nAuthorization: Bearer "+tok+"\r\n",8000,body,res,rh);
   if(code<200 || code>=300){ Log("-","LINE_NG",0,0,0,0,"code="+IntegerToString(code)+" err="+IntegerToString(GetLastError())); return false; }
   return true;
}
void LineQueue()
{
   string f="yorimae\\line_queue.txt";
   if(!FileIsExist(f)) return;
   int h=FileOpen(f,FILE_READ|FILE_BIN); if(h==INVALID_HANDLE) return;
   uchar a[]; FileReadArray(h,a); FileClose(h);
   string t=CharArrayToString(a,0,WHOLE_ARRAY,CP_UTF8);
   if(StringLen(t)>0 && StringGetCharacter(t,0)==0xFEFF) t=StringSubstr(t,1);
   StringTrimLeft(t); StringTrimRight(t);
   if(t=="" || LineSend(t)) FileDelete(f);
}

//──────── GitHub（サイトのデータ置き場 yorimae-data へ送る。nq のEAだけ）────────
// 予約は yorimae\publish\ にファイルと list.txt（1行＝「ファイル名|リポジトリ内の場所」UTF-8）を置く。
// ここで1つずつ GitHub に上書きし、全部送れたら消す。結果は yorimae\publish_result.txt。鍵は yorimae\github_token.txt
datetime g_pubNext=0;
string GhToken()
{
   int h=FileOpen("yorimae\\github_token.txt",FILE_READ|FILE_TXT|FILE_ANSI);
   if(h==INVALID_HANDLE) return "";
   string t=FileReadString(h); FileClose(h); StringTrimLeft(t); StringTrimRight(t); return t;
}
string GhSha(string tok,string path)
{
   uchar body[]; uchar res[]; string rh;
   string hd="Authorization: Bearer "+tok+"\r\nAccept: application/vnd.github+json\r\nUser-Agent: yorimae-mt5\r\n";
   int code=WebRequest("GET","https://api.github.com/repos/TAKASHI6188/yorimae-data/contents/"+path+"?ref=main",hd,15000,body,res,rh);
   if(code!=200) return "";
   string js=CharArrayToString(res,0,WHOLE_ARRAY,CP_UTF8);
   int i=StringFind(js,"\"sha\":\""); if(i<0) return "";
   i+=7; int j=StringFind(js,"\"",i); if(j<0) return "";
   return StringSubstr(js,i,j-i);
}
int GhPut(string tok,string path,uchar &data[])
{
   uchar b64[], key[];
   if(CryptEncode(CRYPT_BASE64,data,key,b64)<=0 && ArraySize(data)>0) return -2;
   string c=CharArrayToString(b64,0,WHOLE_ARRAY,CP_ACP);
   StringReplace(c,"\r",""); StringReplace(c,"\n","");
   string sha=GhSha(tok,path);
   string js="{\"message\":\"MT5から公開 "+path+"\",\"branch\":\"main\",\"content\":\""+c+"\""+(sha!=""?",\"sha\":\""+sha+"\"":"")+"}";
   uchar body[]; StringToCharArray(js,body,0,WHOLE_ARRAY,CP_UTF8); ArrayResize(body,ArraySize(body)-1);
   uchar res[]; string rh;
   string hd="Authorization: Bearer "+tok+"\r\nAccept: application/vnd.github+json\r\nUser-Agent: yorimae-mt5\r\nContent-Type: application/json\r\n";
   int code=WebRequest("PUT","https://api.github.com/repos/TAKASHI6188/yorimae-data/contents/"+path,hd,20000,body,res,rh);
   if(code==409 || code==422){ Sleep(1500); sha=GhSha(tok,path);   // 古いshaのときはもう1回
      js="{\"message\":\"MT5から公開 "+path+"\",\"branch\":\"main\",\"content\":\""+c+"\""+(sha!=""?",\"sha\":\""+sha+"\"":"")+"}";
      ArrayFree(body); StringToCharArray(js,body,0,WHOLE_ARRAY,CP_UTF8); ArrayResize(body,ArraySize(body)-1);
      code=WebRequest("PUT","https://api.github.com/repos/TAKASHI6188/yorimae-data/contents/"+path,hd,20000,body,res,rh); }
   return code;
}
void PubResult(string t)
{
   int h=FileOpen("yorimae\\publish_result.txt",FILE_WRITE|FILE_TXT|FILE_ANSI);
   if(h!=INVALID_HANDLE){ FileWrite(h,JSTs(JST())+" "+t); FileClose(h); }
}
void Publish()
{
   string lf="yorimae\\publish\\list.txt";
   if(!FileIsExist(lf) || TimeLocal()<g_pubNext) return;
   string tok=GhToken(); if(tok==""){ PubResult("NG 鍵なし"); g_pubNext=TimeLocal()+600; return; }
   int h=FileOpen(lf,FILE_READ|FILE_BIN); if(h==INVALID_HANDLE) return;
   uchar a[]; FileReadArray(h,a); FileClose(h);
   string t=CharArrayToString(a,0,WHOLE_ARRAY,CP_UTF8);
   if(StringLen(t)>0 && StringGetCharacter(t,0)==0xFEFF) t=StringSubstr(t,1);
   StringReplace(t,"\r","");
   string lines[]; int n=StringSplit(t,'\n',lines);
   int ok=0, ng=0; string err="", left="";
   for(int k=0;k<n;k++)
   {
      string ln=lines[k]; StringTrimLeft(ln); StringTrimRight(ln); if(ln=="") continue;
      string p[]; if(StringSplit(ln,'|',p)!=2){ ng++; err+=" 形式:"+ln; continue; }
      string local="yorimae\\publish\\"+p[0], path=p[1];
      int fh=FileOpen(local,FILE_READ|FILE_BIN);
      if(fh==INVALID_HANDLE){ ng++; err+=" ない:"+p[0]; continue; }
      uchar d[]; FileReadArray(fh,d); FileClose(fh);
      int code=GhPut(tok,path,d);
      if(code==200 || code==201){ ok++; FileDelete(local); }
      else { ng++; err+=" "+path+"="+IntegerToString(code)+"/"+IntegerToString(GetLastError()); left+=ln+"\n"; }
   }
   if(ng==0){ FileDelete(lf); PubResult("OK "+IntegerToString(ok)+"件"); }
   else
   {
      int wh=FileOpen(lf,FILE_WRITE|FILE_BIN);
      if(wh!=INVALID_HANDLE){ uchar o[]; StringToCharArray(left,o,0,WHOLE_ARRAY,CP_UTF8); ArrayResize(o,(int)MathMax(0,ArraySize(o)-1)); FileWriteArray(wh,o); FileClose(wh); }
      PubResult("NG 送れた"+IntegerToString(ok)+"件・失敗"+IntegerToString(ng)+"件"+err);
      Log("-","PUBLISH_NG",0,0,0,0,err);
      g_pubNext=TimeLocal()+300;
   }
}
string JsonEsc(string s){ StringReplace(s,"\\","\\\\"); StringReplace(s,"\"","\\\""); StringReplace(s,"\n","\\n"); return s; }

void CopyCand(Cand &d,const Cand &s)
{
   d.id=s.id; d.dir=s.dir; d.lo=s.lo; d.hi=s.hi; d.tp1=s.tp1; d.tp2=s.tp2; d.tf=s.tf;
   d.stopPx=s.stopPx; d.stopDir=s.stopDir; d.needPx=s.needPx; d.needDir=s.needDir; d.needOk=s.needOk;
   d.reached=s.reached; d.done=s.done; d.cancelled=s.cancelled; d.pending=s.pending; d.pendingBar=s.pendingBar;
   d.paHi=s.paHi; d.paLo=s.paLo; d.tp1Done=s.tp1Done;
}

//──────── 計画ファイル ────────
bool LoadPlan()
{
   string f=Dir()+"plan.txt";
   if(!FileIsExist(f)) return false;
   datetime mt=(datetime)FileGetInteger(f,FILE_MODIFY_DATE);
   if(mt==g_planMtime) return true;
   int h=FileOpen(f,FILE_READ|FILE_TXT|FILE_ANSI);
   if(h==INVALID_HANDLE) return false;
   Cand nc[]; string date="",exp="";
   while(!FileIsEnding(h))
   {
      string ln=FileReadString(h); StringTrimLeft(ln); StringTrimRight(ln);
      if(ln=="" || StringGetCharacter(ln,0)=='#') continue;
      int eq=StringFind(ln,"="); if(eq<0) continue;
      string k=StringSubstr(ln,0,eq), v=StringSubstr(ln,eq+1);
      string p[]; int n=StringSplit(v,',',p);
      if(k=="date") date=v;
      else if(k=="expires") exp=v;
      else if(k=="cand" && n>=7)
      {
         int i=ArraySize(nc); ArrayResize(nc,i+1);
         nc[i].id=p[0]; nc[i].dir=(p[1]=="buy"?1:-1);
         nc[i].lo=StringToDouble(p[2]); nc[i].hi=StringToDouble(p[3]);
         nc[i].tp1=StringToDouble(p[4]); nc[i].tp2=(p[5]==""?0:StringToDouble(p[5])); nc[i].tf=p[6];
         nc[i].stopPx=0; nc[i].stopDir=0; nc[i].needPx=0; nc[i].needDir=0; nc[i].needOk=true;
         nc[i].reached=false; nc[i].done=false; nc[i].cancelled=false; nc[i].pending=0; nc[i].pendingBar=0; nc[i].tp1Done=false;
      }
      else if((k=="stop" || k=="need") && n>=3)
      {
         string ids[]; int m=StringSplit(p[0],'/',ids);
         for(int j=0;j<ArraySize(nc);j++)
            for(int q=0;q<m;q++) if(ids[q]==nc[j].id || ids[q]=="ALL")
            {
               int dd=(p[1]=="above"?1:-1); double px=StringToDouble(p[2]);
               if(k=="stop"){ nc[j].stopPx=px; nc[j].stopDir=dd; }
               else { nc[j].needPx=px; nc[j].needDir=dd; nc[j].needOk=false; }
            }
      }
   }
   FileClose(h);
   // 同じ日付のまま読み直したときは、進み具合を引き継ぐ
   if(date==g_date)
      for(int j=0;j<ArraySize(nc);j++) for(int q=0;q<ArraySize(C);q++) if(C[q].id==nc[j].id)
      { nc[j].reached=C[q].reached; nc[j].done=C[q].done; nc[j].cancelled=C[q].cancelled; nc[j].pending=C[q].pending; nc[j].pendingBar=C[q].pendingBar; nc[j].tp1Done=C[q].tp1Done; nc[j].needOk=C[q].needOk||nc[j].needOk; }
   ArrayResize(C,ArraySize(nc)); for(int j=0;j<ArraySize(nc);j++) CopyCand(C[j],nc[j]);
   g_date=date; g_expiresStr=exp; g_expiresJST=StringToTime(exp);
   g_planMtime=mt;
   Log("-","PLAN",0,0,0,0,date+" expires="+exp+" cands="+IntegerToString(ArraySize(C)));
   DrawPlan();
   return true;
}

void DrawPlan()
{
   ObjectsDeleteAll(0,"YM_");
   datetime t0=TimeCurrent()-86400, t1=TimeCurrent()+86400;
   for(int i=0;i<ArraySize(C);i++)
   {
      string n="YM_band_"+C[i].id;
      ObjectCreate(0,n,OBJ_RECTANGLE,0,t0,C[i].lo,t1,C[i].hi);
      ObjectSetInteger(0,n,OBJPROP_COLOR,C[i].dir>0?clrSeaGreen:clrIndianRed);
      ObjectSetInteger(0,n,OBJPROP_FILL,true); ObjectSetInteger(0,n,OBJPROP_BACK,true);
      string l="YM_lbl_"+C[i].id;
      ObjectCreate(0,l,OBJ_TEXT,0,t1,C[i].hi);
      ObjectSetString(0,l,OBJPROP_TEXT,(C[i].dir>0?"買":"売")+C[i].id);
      ObjectSetInteger(0,l,OBJPROP_COLOR,clrWhite);
      double tps[2]={C[i].tp1,C[i].tp2};
      for(int k=0;k<2;k++) if(tps[k]>0)
      {
         string t="YM_tp"+IntegerToString(k+1)+"_"+C[i].id;
         ObjectCreate(0,t,OBJ_HLINE,0,0,tps[k]);
         ObjectSetInteger(0,t,OBJPROP_COLOR,clrGold); ObjectSetInteger(0,t,OBJPROP_STYLE,STYLE_DOT);
      }
   }
   ChartRedraw();
}

//──────── 日ごとの負け上限 ────────
void DayCheck()
{
   string key=DayKey();
   if(key!=g_dayKey){ g_dayKey=key; g_dayStartBal=AccountInfoDouble(ACCOUNT_BALANCE); g_haltDay=false; }
   double loss=g_dayStartBal-AccountInfoDouble(ACCOUNT_EQUITY);
   if(!g_haltDay && loss>=g_dayStartBal*DailyLossPct/100.0)
   {
      g_haltDay=true; Log("-","HALT_DAY",0,0,0,-loss,"1日の負け上限に達した"); if(QueueOwner()) LineSend("⚠️寄り前マップ：口座全体の1日の負けが上限（5%）に達したので、今日の売買を止めました。");
      Discord("⛔【"+SymName+"｜寄り前マップ】今日の負けが上限（残高の"+DoubleToString(DailyLossPct,0)+"%）に達したので、今日はもう入りません",false);
      CancelAllPending("1日の負け上限");
   }
}

//──────── 小道具 ────────
double LotFor(double dist)
{
   double tv=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_VALUE), ts=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
   double step=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP), mn=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MIN), mx=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MAX);
   if(tv<=0||ts<=0||dist<=0) return 0;
   double perLot=dist/ts*tv;
   double lot=MathFloor(RiskYen/perLot/(2*step))*(2*step);   // 半分に分けられるロット
   if(lot<mn*2) return 0;
   return MathMin(lot,mx);
}
double NP(double p){ double ts=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE); return NormalizeDouble(MathRound(p/ts)*ts,_Digits); }

void CancelAllPending(string why)
{
   for(int i=0;i<ArraySize(C);i++) if(C[i].pending>0)
   { if(OrderSelect(C[i].pending)) trade.OrderDelete(C[i].pending); Log(C[i].id,"CANCEL",0,0,0,0,why); C[i].pending=0; }
}

//──────── メイン ────────
int OnInit()
{
   if(AccountInfoInteger(ACCOUNT_TRADE_MODE)!=ACCOUNT_TRADE_MODE_DEMO){ Print("デモ口座ではないので止めます"); return INIT_FAILED; }
   trade.SetExpertMagicNumber(Magic); trade.SetTypeFillingBySymbol(_Symbol);
   LoadWebhook(); LoadPlan(); DayCheck();
   EventSetTimer(30);
   Log("-","START",0,0,0,0,_Symbol+" "+EnumToString((ENUM_TIMEFRAMES)_Period));
   return INIT_SUCCEEDED;
}
void OnDeinit(const int r){ EventKillTimer(); Log("-","STOP",0,0,0,0,"reason="+IntegerToString(r)); }
void DiscordTest()
{
   string f="yorimae\\discord_test.txt";
   if(!FileIsExist(f)) return;
   FileDelete(f);
   Discord("🔧【寄り前マップ】通知のテストです（MT5から）",true);
   Log("-","DISCORD_TEST",0,0,0,0,"sent");
}
void OnTimer(){ LoadWebhook(); LoadPlan(); DayCheck(); ForceClose(); if(QueueOwner()){ LineQueue(); Publish(); DiscordTest(); } Heartbeat(); }

void Heartbeat()
{
   int h=FileOpen(Dir()+"trader_status.txt",FILE_WRITE|FILE_TXT|FILE_ANSI);
   if(h==INVALID_HANDLE) return;
   FileWrite(h,"updated_jst="+JSTs(JST()));
   FileWrite(h,"plan_date="+g_date);
   FileWrite(h,"expires="+g_expiresStr);
   FileWrite(h,"cands="+IntegerToString(ArraySize(C)));
   FileWrite(h,"halt_day="+(g_haltDay?"1":"0"));
   FileWrite(h,"line="+(LineToken()!=""?"1":"0"));
   if(QueueOwner()) FileWrite(h,"github="+(GhToken()!=""?"1":"0"));
   FileWrite(h,"algo="+(TerminalInfoInteger(TERMINAL_TRADE_ALLOWED)?"1":"0"));
   FileWrite(h,"webhook="+(g_webhook==""?"0":"1"));
   FileWrite(h,"balance="+DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE),0));
   FileClose(h);
}

void ForceClose()
{
   MqlDateTime m; TimeToStruct(JST(),m);
   if(m.hour==CloseHourJST && m.min<10)
   {
      CancelAllPending("朝の強制決済");
      for(int i=PositionsTotal()-1;i>=0;i--)
      {
         ulong t=PositionGetTicket(i); if(!PositionSelectByTicket(t) || PositionGetInteger(POSITION_MAGIC)!=Magic) continue;
         trade.PositionClose(t);
      }
   }
}

void OnTick()
{
   datetime b=iTime(_Symbol,PERIOD_M5,0);
   if(b!=g_lastBar){ g_lastBar=b; OnNewBar(); }
   ManagePositions();
}

bool Active(){ return g_date!="" && g_expiresJST>0 && JST()<g_expiresJST && !g_haltDay; }

void OnNewBar()
{
   // 15分足の終値の合図（中止・条件）
   datetime b15=iTime(_Symbol,PERIOD_M15,0);
   if(b15!=g_last15)
   {
      g_last15=b15; double c15=iClose(_Symbol,PERIOD_M15,1);
      for(int i=0;i<ArraySize(C);i++)
      {
         if(C[i].done||C[i].cancelled) continue;
         if(C[i].stopDir!=0 && ((C[i].stopDir>0 && c15>C[i].stopPx)||(C[i].stopDir<0 && c15<C[i].stopPx)))
         { C[i].cancelled=true; if(C[i].pending>0){ trade.OrderDelete(C[i].pending); C[i].pending=0; }
           Log(C[i].id,"CANCEL",c15,0,0,0,"15分足の終値で"+DoubleToString(C[i].stopPx,_Digits)+(C[i].stopDir>0?"上抜け":"割れ")); }
         if(!C[i].needOk && ((C[i].needDir>0 && c15>C[i].needPx)||(C[i].needDir<0 && c15<C[i].needPx)))
         { C[i].needOk=true; Log(C[i].id,"NEED_OK",c15,0,0,0,"条件成立"); }
      }
   }
   // 前の足の逆指値は取り消す（次の1本だけ有効）
   for(int i=0;i<ArraySize(C);i++) if(C[i].pending>0 && OrderSelect(C[i].pending))
   { trade.OrderDelete(C[i].pending); Log(C[i].id,"CANCEL",0,0,0,0,"次の足で抜けず"); C[i].pending=0; }
   if(!Active()) return;

   double o1=iOpen(_Symbol,PERIOD_M5,1),h1=iHigh(_Symbol,PERIOD_M5,1),l1=iLow(_Symbol,PERIOD_M5,1),c1=iClose(_Symbol,PERIOD_M5,1);
   double o2=iOpen(_Symbol,PERIOD_M5,2),h2=iHigh(_Symbol,PERIOD_M5,2),l2=iLow(_Symbol,PERIOD_M5,2),c2=iClose(_Symbol,PERIOD_M5,2);
   double spread=SymbolInfoDouble(_Symbol,SYMBOL_ASK)-SymbolInfoDouble(_Symbol,SYMBOL_BID);
   for(int i=0;i<ArraySize(C);i++)
   {
      if(C[i].done||C[i].cancelled||!C[i].needOk) continue;
      bool touch=(l1<=C[i].hi && h1>=C[i].lo)||(l2<=C[i].hi && h2>=C[i].lo);
      if(touch && !C[i].reached){ C[i].reached=true; Log(C[i].id,"REACH",c1,0,0,0,"帯に到達"); }
      if(!touch) continue;
      bool pa=false; double entry=0,sl=0;
      if(C[i].dir>0 && c2<o2 && l1<l2 && c1>h2){ pa=true; entry=NP(h1+spread); sl=NP(l1); }        // リバーサルロー
      if(C[i].dir<0 && c2>o2 && h1>h2 && c1<l2){ pa=true; entry=NP(l1); sl=NP(h1+spread); }        // リバーサルハイ
      if(!pa) continue;
      double dist=MathAbs(entry-sl);
      double tp1=C[i].tp1, rr=(C[i].dir>0?(tp1-entry):(entry-tp1))/dist;
      if(rr<1.0){ Log(C[i].id,"SKIP",entry,0,sl,0,"RR1未満（利確①まで"+DoubleToString(MathAbs(tp1-entry),0)+"pt・損切りまで"+DoubleToString(dist,0)+"pt）"); continue; }
      double lot=LotFor(dist);
      if(lot<=0){ Log(C[i].id,"SKIP",entry,0,sl,0,"ロットが小さすぎる（損切り幅"+DoubleToString(dist,0)+"pt）"); continue; }
      double tpFull=(C[i].tp2>0?C[i].tp2:C[i].tp1);
      datetime exp=TimeCurrent()+300;
      bool ok=(C[i].dir>0)? trade.BuyStop(lot,entry,_Symbol,sl,NP(tpFull),ORDER_TIME_SPECIFIED,exp,"YM_"+C[i].id)
                          : trade.SellStop(lot,entry,_Symbol,sl,NP(tpFull),ORDER_TIME_SPECIFIED,exp,"YM_"+C[i].id);
      if(ok){ C[i].pending=trade.ResultOrder(); C[i].paHi=h1; C[i].paLo=l1;
              Log(C[i].id,"PLACE",entry,lot,sl,0,(C[i].dir>0?"リバーサルロー":"リバーサルハイ")+" RR① "+DoubleToString(rr,2)); }
      else Log(C[i].id,"SKIP",entry,lot,sl,0,"注文エラー "+IntegerToString(trade.ResultRetcode()));
   }
}

// 約定・決済の検知
void OnTradeTransaction(const MqlTradeTransaction &tr,const MqlTradeRequest &rq,const MqlTradeResult &rs)
{
   if(tr.type!=TRADE_TRANSACTION_DEAL_ADD) return;
   if(!HistoryDealSelect(tr.deal)) return;
   if(HistoryDealGetInteger(tr.deal,DEAL_MAGIC)!=Magic) return;
   string cm=HistoryDealGetString(tr.deal,DEAL_COMMENT);
   long entry=HistoryDealGetInteger(tr.deal,DEAL_ENTRY);
   double px=HistoryDealGetDouble(tr.deal,DEAL_PRICE), vol=HistoryDealGetDouble(tr.deal,DEAL_VOLUME);
   double pnl=HistoryDealGetDouble(tr.deal,DEAL_PROFIT)+HistoryDealGetDouble(tr.deal,DEAL_SWAP)+HistoryDealGetDouble(tr.deal,DEAL_COMMISSION);
   ulong pos=HistoryDealGetInteger(tr.deal,DEAL_POSITION_ID);
   string id=FindId(pos,cm);
   int k=Idx(id);
   if(entry==DEAL_ENTRY_IN)
   {
      if(k>=0){ C[k].done=true; C[k].pending=0; }
      Log(id,"FILL",px,vol,0,0,"約定");
      string side=(HistoryDealGetInteger(tr.deal,DEAL_TYPE)==DEAL_TYPE_BUY?"買い":"売り");
      Discord("📈【"+SymName+"｜寄り前マップ】"+side+id+" エントリー\n約定 "+DoubleToString(px,_Digits)+"／"+DoubleToString(vol,2)+"ロット",true);
   }
   else
   {
      string reason=(HistoryDealGetInteger(tr.deal,DEAL_REASON)==DEAL_REASON_SL?"損切り":(HistoryDealGetInteger(tr.deal,DEAL_REASON)==DEAL_REASON_TP?"利確":"決済"));
      if(k>=0 && reason=="決済" && C[k].tp1Done==false) reason="決済";
      Log(id,"CLOSE",px,vol,0,pnl,reason);
      Discord((pnl>=0?"✅":"❌")+"【"+SymName+"｜寄り前マップ】"+id+" "+reason+"\n決済 "+DoubleToString(px,_Digits)+"／損益 "+(pnl>=0?"+":"")+DoubleToString(pnl,0)+"円",true);
   }
}
string FindId(ulong pos,string cm)
{
   if(StringFind(cm,"YM_")==0) return StringSubstr(cm,3);
   if(HistorySelectByPosition(pos))
      for(int i=0;i<HistoryDealsTotal();i++){ ulong d=HistoryDealGetTicket(i); string c=HistoryDealGetString(d,DEAL_COMMENT); if(StringFind(c,"YM_")==0) return StringSubstr(c,3); }
   if(PositionSelectByTicket(pos)){ string c=PositionGetString(POSITION_COMMENT); if(StringFind(c,"YM_")==0) return StringSubstr(c,3); }
   return "?";
}
int Idx(string id){ for(int i=0;i<ArraySize(C);i++) if(C[i].id==id) return i; return -1; }

// 利確①で半分 → 残りの損切りを建値に
void ManagePositions()
{
   for(int p=PositionsTotal()-1;p>=0;p--)
   {
      ulong t=PositionGetTicket(p); if(!PositionSelectByTicket(t)) continue;
      if(PositionGetInteger(POSITION_MAGIC)!=Magic) continue;
      string id=PositionGetString(POSITION_COMMENT); if(StringFind(id,"YM_")==0) id=StringSubstr(id,3);
      int k=Idx(id); if(k<0 || C[k].tp1Done || C[k].tp2<=0) continue;
      long type=PositionGetInteger(POSITION_TYPE);
      double bid=SymbolInfoDouble(_Symbol,SYMBOL_BID), ask=SymbolInfoDouble(_Symbol,SYMBOL_ASK);
      bool hit=(type==POSITION_TYPE_BUY && bid>=C[k].tp1)||(type==POSITION_TYPE_SELL && ask<=C[k].tp1);
      if(!hit) continue;
      double vol=PositionGetDouble(POSITION_VOLUME), step=SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP);
      double half=MathFloor(vol/2/step)*step;
      if(half>0 && trade.PositionClosePartial(t,half))
      {
         C[k].tp1Done=true;
         double op=PositionGetDouble(POSITION_PRICE_OPEN);
         if(PositionSelectByTicket(t)) trade.PositionModify(t,NP(op),PositionGetDouble(POSITION_TP));
         Log(id,"TP1",(type==POSITION_TYPE_BUY?bid:ask),half,op,0,"利確①で半分。残りは建値に");
      }
   }
}
