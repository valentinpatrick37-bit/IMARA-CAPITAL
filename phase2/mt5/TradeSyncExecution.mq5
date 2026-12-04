#property strict
#property version   "2.2"
#property description "IMARA TradeSync + guarded DEMO-only execution module"
#include <Trade/Trade.mqh>
CTrade trade;

input string InpApiBase = "https://YOUR-IMARA-API";
input string InpTerminalToken = "PASTE_ONE_TERMINAL_TOKEN";
input bool   InpAllowExecution = false;       // MUST remain false until demo sign-off
input bool   InpEmergencyKillSwitch = true;   // fail-closed default
input double InpDayStartEquity = 0.0;         // Set from verified start-of-day equity; 0 = block
input double InpEquityHighWatermark = 0.0;    // Set from verified account high-watermark; 0 = block
input int    InpMaxSpreadPoints = 50;         // Broker points; tune per symbol after demo tests
input int    InpMaxDeviationPoints = 20;
input int    InpPollSeconds = 5;
input int    InpCommandMaxAgeSeconds = 60;

// Values refreshed from the authenticated IMARA app policy endpoint. Fail closed until loaded.
double gRiskPerTradePct=0.50, gMaxDailyLossPct=2.00, gMaxDrawdownPct=4.00;
double gRiskEmaPullbackPct=0.50, gRiskAsianBreakoutPct=0.50;
double gRiskAsianReintegrationPct=0.50, gRiskWickImpulsePct=0.50;
int gMaxPositions=5, gMaxTradesPerDay=5;
string gAllowedSymbols="";
string gPairStrategyPolicyJson="";
bool gRemoteExecutionEnabled=false, gRemoteKillSwitch=true, gFondaEnabled=true, gConfigLoaded=false;

string Trim(string s) { StringTrimLeft(s); StringTrimRight(s); return s; }
string UrlEncode(string s)
{
   StringReplace(s,"%","%25"); StringReplace(s," ","%20");
   StringReplace(s,"#","%23"); StringReplace(s,"+","%2B");
   StringReplace(s,"/","%2F"); StringReplace(s,"&","%26");
   return s;
}
string FindAllowedBase(string symbol)
{
   if(!gConfigLoaded) return "";
   string bases[5]={"XAUUSD","EURUSD","GBPUSD","USDJPY","EURJPY"};
   string csv=","+gAllowedSymbols+",";
   for(int i=0;i<5;i++)
   {
      string base=bases[i];
      if(StringFind(csv,","+base+",")>=0 &&
         StringSubstr(symbol,0,StringLen(base))==base)
         return base;
   }
   return "";
}
bool IsAllowedSymbol(string symbol)
{
   return FindAllowedBase(symbol)!="";
}
string JsonEscape(string s)
{
   StringReplace(s,"\\","\\\\"); StringReplace(s,"\"","\\\"");
   StringReplace(s,"\r",""); StringReplace(s,"\n","\\n"); return s;
}
string JsonString(string json,string key)
{
   string needle="\""+key+"\""; int p=StringFind(json,needle); if(p<0) return "";
   p=StringFind(json,":",p+StringLen(needle)); if(p<0) return ""; p++;
   while(p<StringLen(json) && StringGetCharacter(json,p)==' ') p++;
   if(p>=StringLen(json) || StringGetCharacter(json,p)!=34) return "";
   int e=StringFind(json,"\"",p+1); if(e<0) return ""; return StringSubstr(json,p+1,e-p-1);
}
double JsonNumber(string json,string key)
{
   string needle="\""+key+"\""; int p=StringFind(json,needle); if(p<0) return 0;
   p=StringFind(json,":",p+StringLen(needle)); if(p<0) return 0; p++;
   while(p<StringLen(json) && StringGetCharacter(json,p)==' ') p++;
   int e=p; while(e<StringLen(json)) { ushort c=StringGetCharacter(json,e); if((c>='0'&&c<='9')||c=='-'||c=='.') e++; else break; }
   if(e==p) return 0; return StringToDouble(StringSubstr(json,p,e-p));
}

bool JsonBool(string json,string key,bool default_value=false)
{
   string needle="\""+key+"\"";
   int p=StringFind(json,needle);
   if(p<0) return default_value;
   p=StringFind(json,":",p+StringLen(needle));
   if(p<0) return default_value;
   p++;
   while(p<StringLen(json) && StringGetCharacter(json,p)==' ') p++;
   string tail=StringSubstr(json,p,5);
   if(StringSubstr(tail,0,4)=="true") return true;
   if(StringSubstr(tail,0,5)=="false") return false;
   return default_value;
}

string JsonObject(string json,string key)
{
   string needle="\""+key+"\"";
   int p=StringFind(json,needle);
   if(p<0) return "";
   p=StringFind(json,":",p+StringLen(needle));
   if(p<0) return "";
   p++;
   while(p<StringLen(json) && StringGetCharacter(json,p)==' ') p++;
   if(p>=StringLen(json) || StringGetCharacter(json,p)!='{') return "";
   int depth=0,end=-1;
   bool quoted=false,escaped=false;
   for(int i=p;i<StringLen(json);i++)
   {
      ushort c=StringGetCharacter(json,i);
      if(quoted)
      {
         if(escaped) escaped=false;
         else if(c=='\\\\') escaped=true;
         else if(c=='\"') quoted=false;
      }
      else
      {
         if(c=='\"') quoted=true;
         else if(c=='{') depth++;
         else if(c=='}')
         {
            depth--;
            if(depth==0) { end=i; break; }
         }
      }
   }
   if(end<0) return "";
   return StringSubstr(json,p,end-p+1);
}

bool ResolvePairStrategyRisk(string symbol,string strategy,double legacy_risk,
                             double &effective_risk,string &reason)
{
   effective_risk=legacy_risk;
   reason="";
   string base=FindAllowedBase(symbol);
   if(base=="") { reason="Instrument not allowed by IMARA account policy"; return false; }

   // Old accounts without a pair matrix retain their legacy strategy risk
   // until the user saves the new matrix in the app.
   if(gPairStrategyPolicyJson=="") return true;
   string pair=JsonObject(gPairStrategyPolicyJson,base);
   if(pair=="") { reason="No pair policy configured for "+base; return false; }
   string policy_strategy=strategy;
   if(strategy=="ema_pullback") policy_strategy="ema";
   else if(strategy=="asian_range_reintegration") policy_strategy="asian_reint";
   else if(strategy=="asian_range_breakout") policy_strategy="asian_brk";
   else if(strategy=="wick_impulse") policy_strategy="wick";
   string rule=JsonObject(pair,policy_strategy);
   if(rule=="") { reason="No strategy rule configured for "+base+"/"+strategy; return false; }
   if(!JsonBool(rule,"enabled",false))
   {
      reason="Strategy disabled for "+base+"/"+strategy;
      return false;
   }
   double pair_risk=JsonNumber(rule,"risk_pct");
   if(pair_risk<=0 || pair_risk>2)
   {
      reason="Invalid pair strategy risk for "+base+"/"+strategy;
      return false;
   }
   effective_risk=MathMin(legacy_risk,pair_risk);
   return true;
}
bool HttpRequest(string method,string path,string body,string &response,int &http_code)
{
   string headers="Content-Type: application/json\r\nX-IMARA-Token: "+InpTerminalToken+"\r\n";
   char data[],result[]; if(body!="") { StringToCharArray(body,data,0,WHOLE_ARRAY,CP_UTF8); if(ArraySize(data)>0) ArrayResize(data,ArraySize(data)-1); }
   string response_headers; ResetLastError();
   if(method=="GET") http_code=WebRequest("GET",InpApiBase+path,headers,12000,data,result,response_headers);
   else http_code=WebRequest(method,InpApiBase+path,headers,12000,data,result,response_headers);
   if(http_code==-1) { Print("IMARA HTTP error ",GetLastError()); return false; }
   response=CharArrayToString(result,0,WHOLE_ARRAY,CP_UTF8);
   return (http_code>=200 && http_code<300);
}
void Ack(string id,string status,string detail)
{
   string body="{\"status\":\""+status+"\",\"result\":{\"detail\":\""+JsonEscape(detail)+"\",\"terminal_login\":\""+IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN))+"\"}}";
   string response; int code;
   string path="/v1/tradesync/commands/"+id+"/ack?mt5_login="+IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN))+"&mt5_server="+UrlEncode(AccountInfoString(ACCOUNT_SERVER));
   if(!HttpRequest("POST",path,body,response,code)) Print("IMARA ack failed: ",code," ",response);
}
int CountPositions()
{
   int n=0; for(int i=0;i<PositionsTotal();i++) { ulong t=PositionGetTicket(i); if(t>0) n++; } return n;
}
int CountTodayEntries()
{
   MqlDateTime now; TimeToStruct(TimeCurrent(),now);
   now.hour=0; now.min=0; now.sec=0;
   datetime day_start=StructToTime(now);
   if(!HistorySelect(day_start,TimeCurrent())) return -1;
   int n=0;
   for(int i=0;i<HistoryDealsTotal();i++) {
      ulong ticket=HistoryDealGetTicket(i);
      if(ticket==0) continue;
      if((long)HistoryDealGetInteger(ticket,DEAL_ENTRY)==DEAL_ENTRY_IN) n++;
   }
   return n;
}
bool RiskStateOK(string &reason)
{
   if(!gConfigLoaded) { reason="IMARA app execution policy not loaded"; return false; }
   double equity=AccountInfoDouble(ACCOUNT_EQUITY);
   if(InpDayStartEquity<=0 || InpEquityHighWatermark<=0) { reason="Risk baselines not configured: set verified day-start equity and equity high-watermark"; return false; }
   if(InpEquityHighWatermark+0.01<equity) { reason="Equity high-watermark is below current equity; verify baseline"; return false; }
   if(equity<=InpDayStartEquity*(1.0-gMaxDailyLossPct/100.0)) { reason="Daily loss limit reached"; return false; }
   if(equity<=InpEquityHighWatermark*(1.0-gMaxDrawdownPct/100.0)) { reason="Maximum drawdown reached"; return false; }
   if(CountPositions()>=gMaxPositions) { reason="Maximum simultaneous positions reached"; return false; }
   int today_entries=CountTodayEntries();
   if(today_entries<0) { reason="Unable to verify daily trade count"; return false; }
   if(today_entries>=gMaxTradesPerDay) { reason="Maximum trades per day reached"; return false; }
   return true;
}
bool ExecuteOpenMarket(string command_id,string payload,string &reason)
{
   if(!InpAllowExecution || !gRemoteExecutionEnabled) { reason="Execution disabled locally or in IMARA app"; return false; }
   if(InpEmergencyKillSwitch || gRemoteKillSwitch) { reason="Emergency kill switch active"; return false; }
   if(AccountInfoInteger(ACCOUNT_TRADE_MODE)!=ACCOUNT_TRADE_MODE_DEMO) { reason="Demo account required; live execution blocked"; return false; }
   string symbol=JsonString(payload,"symbol"), side=JsonString(payload,"side");
   string strategy=JsonString(payload,"strategy");
   double strategyRisk=0.0;
   if(strategy=="ema_pullback") strategyRisk=gRiskEmaPullbackPct;
   else if(strategy=="asian_range_breakout") strategyRisk=gRiskAsianBreakoutPct;
   else if(strategy=="asian_range_reintegration") strategyRisk=gRiskAsianReintegrationPct;
   else if(strategy=="wick_impulse") strategyRisk=gRiskWickImpulsePct;
   else { reason="Missing or unknown strategy ID; order rejected"; return false; }
   double pairRisk=0.0;
   if(!ResolvePairStrategyRisk(symbol,strategy,strategyRisk,pairRisk,reason)) return false;
   // The global per-trade ceiling always remains the final hard cap.
   strategyRisk=MathMin(pairRisk,gRiskPerTradePct);
   double sl=JsonNumber(payload,"stop_loss"), tp=JsonNumber(payload,"take_profit");
   if(!IsAllowedSymbol(symbol)) { reason="Symbol outside IMARA allowlist"; return false; }
   if(side!="BUY" && side!="SELL") { reason="Invalid side"; return false; }
   if(sl<=0 || tp<=0) { reason="Mandatory stop-loss and take-profit missing"; return false; }
   if(!SymbolSelect(symbol,true)) { reason="Symbol unavailable on broker"; return false; }
   MqlTick tick; if(!SymbolInfoTick(symbol,tick)) { reason="No current tick"; return false; }
   double point=SymbolInfoDouble(symbol,SYMBOL_POINT);
   long spread=(long)SymbolInfoInteger(symbol,SYMBOL_SPREAD);
   if(point<=0 || spread>InpMaxSpreadPoints) { reason="Spread above configured maximum"; return false; }
   double entry=(side=="BUY" ? tick.ask : tick.bid);
   int digits=(int)SymbolInfoInteger(symbol,SYMBOL_DIGITS);
   sl=NormalizeDouble(sl,digits); tp=NormalizeDouble(tp,digits);
   if(side=="BUY" && !(sl<entry && tp>entry)) { reason="BUY SL/TP geometry invalid"; return false; }
   if(side=="SELL" && !(tp<entry && sl>entry)) { reason="SELL SL/TP geometry invalid"; return false; }
   long stops_level=SymbolInfoInteger(symbol,SYMBOL_TRADE_STOPS_LEVEL);
   if(MathAbs(entry-sl)<stops_level*point || MathAbs(tp-entry)<stops_level*point) { reason="SL/TP inside broker stop-distance"; return false; }
   if(!RiskStateOK(reason)) return false;
   double loss_one_lot=0; ENUM_ORDER_TYPE ot=(side=="BUY"?ORDER_TYPE_BUY:ORDER_TYPE_SELL);
   if(!OrderCalcProfit(ot,symbol,1.0,entry,sl,loss_one_lot)) { reason="Cannot calculate stop-loss risk"; return false; }
   loss_one_lot=MathAbs(loss_one_lot); if(loss_one_lot<=0) { reason="Invalid calculated risk"; return false; }
   double risk_cash=AccountInfoDouble(ACCOUNT_BALANCE)*strategyRisk/100.0;
   double raw_volume=risk_cash/loss_one_lot;
   double vmin=SymbolInfoDouble(symbol,SYMBOL_VOLUME_MIN), vmax=SymbolInfoDouble(symbol,SYMBOL_VOLUME_MAX), step=SymbolInfoDouble(symbol,SYMBOL_VOLUME_STEP);
   if(step<=0 || vmin<=0) { reason="Broker volume constraints unavailable"; return false; }
   double volume=MathFloor(raw_volume/step+1e-10)*step;
   volume=MathMin(volume,vmax); int vdigits=2; if(step<0.01) vdigits=3; if(step<0.001) vdigits=4;
   volume=NormalizeDouble(volume,vdigits);
   if(volume<vmin) { reason="Risk-based volume is below broker minimum; order rejected"; return false; }
   double actual_loss=0; if(!OrderCalcProfit(ot,symbol,volume,entry,sl,actual_loss) || MathAbs(actual_loss)>risk_cash+0.01) { reason="Calculated risk exceeds configured IMARA risk cap"; return false; }
   // At-most-once guard: persist before send. Ambiguous timeout is never auto-retried.
   string gv="IMARA_DONE_"+command_id;
   if(GlobalVariableCheck(gv)) { reason="Duplicate command id already processed"; return false; }
   GlobalVariableSet(gv,(double)TimeCurrent());
   trade.SetDeviationInPoints(InpMaxDeviationPoints);
   trade.SetTypeFillingBySymbol(symbol);
   bool sent=(side=="BUY" ? trade.Buy(volume,symbol,0,sl,tp,"IMARA "+command_id) : trade.Sell(volume,symbol,0,sl,tp,"IMARA "+command_id));
   if(!sent) { reason="Order send failed: "+trade.ResultRetcodeDescription(); return false; }
   reason=StringFormat("DEMO order sent; ticket=%I64u volume=%s estimated_SL_loss=%s",trade.ResultOrder(),DoubleToString(volume,vdigits),DoubleToString(MathAbs(actual_loss),2));
   return true;
}
bool RefreshExecutionConfig()
{
   string path="/v1/tradesync/execution-config?mt5_login="+IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN))+"&mt5_server="+UrlEncode(AccountInfoString(ACCOUNT_SERVER));
   string response; int code;
   if(!HttpRequest("GET",path,"",response,code)) { gConfigLoaded=false; return false; }
   double risk=JsonNumber(response,"risk_per_trade_pct"), daily=JsonNumber(response,"max_daily_loss_pct"), dd=JsonNumber(response,"max_drawdown_pct");
   double risk_ema=JsonNumber(response,"risk_ema_pullback_pct");
   double risk_breakout=JsonNumber(response,"risk_asian_range_breakout_pct");
   double risk_reintegration=JsonNumber(response,"risk_asian_range_reintegration_pct");
   double risk_wick=JsonNumber(response,"risk_wick_impulse_pct");
   int positions=(int)JsonNumber(response,"max_simultaneous_positions");
   int trades_day=(int)JsonNumber(response,"max_trades_per_day");
   string symbols=JsonString(response,"allowed_symbols_csv");
   if(risk<=0 || risk>2 || risk_ema<=0 || risk_ema>2 || risk_breakout<=0 || risk_breakout>2 ||
      risk_reintegration<=0 || risk_reintegration>2 || risk_wick<=0 || risk_wick>2 ||
      daily<=0 || daily>10 || dd<=0 || dd>20 || positions<1 || positions>20 || trades_day<1 || trades_day>50 || symbols=="") { gConfigLoaded=false; return false; }
   gRiskPerTradePct=risk; gRiskEmaPullbackPct=risk_ema; gRiskAsianBreakoutPct=risk_breakout;
   gRiskAsianReintegrationPct=risk_reintegration; gRiskWickImpulsePct=risk_wick;
   gMaxDailyLossPct=daily; gMaxDrawdownPct=dd; gMaxPositions=positions; gMaxTradesPerDay=trades_day; gAllowedSymbols=symbols;
   gPairStrategyPolicyJson=JsonObject(response,"pair_strategy_policy");
   gFondaEnabled=(StringFind(response,"\\"fonda_enabled\\":false")<0);
   gRemoteExecutionEnabled=(StringFind(response,"\"execution_enabled\":true")>=0);
   gRemoteKillSwitch=(StringFind(response,"\"kill_switch\":true")>=0);
   gConfigLoaded=true; return true;
}

void PollExecution()
{
   if(InpApiBase=="https://YOUR-IMARA-API" || StringLen(InpTerminalToken)<20) return;
   if(!RefreshExecutionConfig()) { Print("IMARA execution config unavailable; fail-closed"); return; }
   string path="/v1/tradesync/commands/next?mt5_login="+IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN))+"&mt5_server="+UrlEncode(AccountInfoString(ACCOUNT_SERVER));
   string response; int code; if(!HttpRequest("GET",path,"",response,code)) { if(code!=204) Print("IMARA command poll: ",code," ",response); return; }
   if(StringFind(response,"\"demo_tests_passed\":true")<0) return; // server-side demo sign-off is mandatory
   string id=JsonString(response,"id");
   if(id=="") return; // no queued command
   string type=JsonString(response,"command_type");
   // Payload is a nested JSON object. Locate it and balance braces to preserve its full content.
   int p=StringFind(response,"\"payload\""); p=StringFind(response,":",p)+1;
   while(p<StringLen(response) && StringGetCharacter(response,p)==' ') p++;
   if(p>=StringLen(response) || StringGetCharacter(response,p)!='{') { Ack(id,"rejected","Malformed command payload"); return; }
   int depth=0,end=-1; bool quoted=false,escaped=false;
   for(int i=p;i<StringLen(response);i++) { ushort c=StringGetCharacter(response,i); if(quoted) { if(escaped) escaped=false; else if(c=='\\') escaped=true; else if(c=='\"') quoted=false; } else { if(c=='\"') quoted=true; else if(c=='{') depth++; else if(c=='}') { depth--; if(depth==0) { end=i; break; } } } }
   if(end<0) { Ack(id,"rejected","Unclosed payload JSON"); return; }
   string payload=StringSubstr(response,p,end-p+1);
   if(type!="OPEN_MARKET") { Ack(id,"rejected","Only OPEN_MARKET is enabled in this execution build"); return; }
   string reason; bool ok=ExecuteOpenMarket(id,payload,reason);
   Ack(id,ok?"executed":"rejected",reason);
   Print("IMARA command ",id," => ",reason);
}
int OnInit()
{
   Print("Execution policy is controlled from the IMARA app; remote config must load before execution.");
   EventSetTimer(MathMax(2,InpPollSeconds));
   Print("IMARA Execution module started. EXECUTION=",InpAllowExecution," KILL_SWITCH=",InpEmergencyKillSwitch,
         " ACCOUNT_MODE=",AccountInfoInteger(ACCOUNT_TRADE_MODE),". Live accounts are always blocked in this build.");
   return INIT_SUCCEEDED;
}
void OnDeinit(const int reason) { EventKillTimer(); }
void OnTimer() { PollExecution(); }
void OnTick() {}
