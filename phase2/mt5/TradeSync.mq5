#property strict
#property version   "2.1"
#property description "IMARA Capital TradeSync - multi-account MT5 trade history sync"

input string InpApiBase = "https://YOUR-IMARA-API";
input string InpTerminalToken = "PASTE_ONE_TERMINAL_TOKEN";
input int    InpSyncSeconds = 30;
input int    InpHistoryDays = 90;
input bool   InpSyncOpenPositions = true;
input bool   InpSyncClosedDeals = true;
input bool   InpAllowExecution = false; // Execution stays OFF until the separate guarded execution module is deployed.

string JsonEscape(string s)
{
   StringReplace(s, "\\", "\\\\");
   StringReplace(s, "\"", "\\\"");
   StringReplace(s, "\r", "");
   StringReplace(s, "\n", "\\n");
   return s;
}

string IsoUtc(datetime server_time)
{
   // Convert broker-server time to UTC using the current server/GMT offset.
   datetime utc_time = server_time - (TimeCurrent() - TimeGMT());
   string out = TimeToString(utc_time, TIME_DATE|TIME_SECONDS);
   StringReplace(out, ".", "-");
   StringReplace(out, " ", "T");
   return out + "Z";
}

string Num(double v, int digits=8) { return DoubleToString(v, digits); }

bool HttpPost(string path, string body)
{
   string url = InpApiBase + path;
   string headers = "Content-Type: application/json\r\nX-IMARA-Token: " + InpTerminalToken + "\r\n";
   char data[], result[];
   StringToCharArray(body, data, 0, WHOLE_ARRAY, CP_UTF8);
   if(ArraySize(data)>0) ArrayResize(data, ArraySize(data)-1);
   string response_headers;
   ResetLastError();
   int code = WebRequest("POST", url, headers, 15000, data, result, response_headers);
   if(code == -1)
   {
      Print("TradeSync WebRequest failed: ", GetLastError(),
            ". Add API host to MT5 Tools > Options > Expert Advisors > Allow WebRequest.");
      return false;
   }
   string response = CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
   if(code < 200 || code >= 300)
   {
      Print("TradeSync API error HTTP ", code, ": ", response);
      return false;
   }
   Print("TradeSync sync OK HTTP ", code, " | ", response);
   return true;
}

bool AddJsonRow(string &buffer, bool &first, string row)
{
   if(!first) buffer += ",";
   buffer += row;
   first = false;
   return true;
}

string OpenPositionsJson()
{
   string rows = "";
   bool first = true;
   long login = AccountInfoInteger(ACCOUNT_LOGIN);

   if(!InpSyncOpenPositions) return rows;

   for(int i=0; i<PositionsTotal(); i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket)) continue;

      long type = PositionGetInteger(POSITION_TYPE);
      string side = (type == POSITION_TYPE_BUY ? "LONG" : "SHORT");
      long posid = PositionGetInteger(POSITION_IDENTIFIER);
      string symbol = PositionGetString(POSITION_SYMBOL);
      double entry = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL);
      double tp = PositionGetDouble(POSITION_TP);
      double volume = PositionGetDouble(POSITION_VOLUME);
      datetime opened = (datetime)PositionGetInteger(POSITION_TIME);
      double risk = 0.0;
      if(sl > 0)
      {
         double calc = 0.0;
         ENUM_ORDER_TYPE order_type = (type == POSITION_TYPE_BUY ? ORDER_TYPE_BUY : ORDER_TYPE_SELL);
         if(OrderCalcProfit(order_type, symbol, volume, entry, sl, calc))
            risk = MathAbs(calc);
      }
      double r = 0.0;
      if(risk > 0) r = PositionGetDouble(POSITION_PROFIT) / risk;

      string row = StringFormat(
         "{\"fingerprint\":\"mt5_%I64d_%I64d\",\"position_id\":%I64d,\"symbol\":\"%s\",\"side\":\"%s\",\"volume\":%s,\"open_time\":\"%s\",\"entry_price\":%s,\"initial_sl\":%s,\"sl\":%s,\"tp\":%s,\"commission\":0,\"swap\":%s,\"profit\":%s,\"risk_amount\":%s,\"r_multiple\":%s}",
         login, posid, posid, JsonEscape(symbol), side, Num(volume),
         IsoUtc(opened), Num(entry,10), Num(sl,10), Num(sl,10), Num(tp,10),
         Num(PositionGetDouble(POSITION_SWAP),2), Num(PositionGetDouble(POSITION_PROFIT),2),
         Num(risk,2), Num(r,4));
      AddJsonRow(rows, first, row);
   }
   return rows;
}

string ClosedPositionsJson()
{
   string rows = "";
   bool first = true;
   if(!InpSyncClosedDeals) return rows;

   datetime to_time = TimeCurrent();
   datetime from_time = to_time - (InpHistoryDays * 86400);
   if(!HistorySelect(from_time, to_time))
   {
      Print("TradeSync: HistorySelect failed: ", GetLastError());
      return rows;
   }

   long position_ids[];
   ArrayResize(position_ids, 0);

   // Build unique list of position identifiers which have an exit deal.
   for(int i=0; i<HistoryDealsTotal(); i++)
   {
      ulong deal = HistoryDealGetTicket(i);
      if(deal == 0) continue;
      ENUM_DEAL_ENTRY entry_type = (ENUM_DEAL_ENTRY)HistoryDealGetInteger(deal, DEAL_ENTRY);
      if(entry_type != DEAL_ENTRY_OUT && entry_type != DEAL_ENTRY_OUT_BY && entry_type != DEAL_ENTRY_INOUT) continue;
      long pid = HistoryDealGetInteger(deal, DEAL_POSITION_ID);
      bool found = false;
      for(int j=0; j<ArraySize(position_ids); j++)
         if(position_ids[j] == pid) { found = true; break; }
      if(!found)
      {
         int n = ArraySize(position_ids);
         ArrayResize(position_ids, n+1);
         position_ids[n] = pid;
      }
   }

   long login = AccountInfoInteger(ACCOUNT_LOGIN);
   for(int p=0; p<ArraySize(position_ids); p++)
   {
      long pid = position_ids[p];
      string symbol = "";
      string side = "";
      double volume_in = 0.0, volume_out = 0.0;
      double entry_value = 0.0, exit_value = 0.0;
      double profit = 0.0, commission = 0.0, swap = 0.0;
      datetime opened = 0, closed = 0;
      double initial_sl = 0.0, initial_tp = 0.0;

      for(int i=0; i<HistoryDealsTotal(); i++)
      {
         ulong deal = HistoryDealGetTicket(i);
         if(deal == 0 || HistoryDealGetInteger(deal, DEAL_POSITION_ID) != pid) continue;

         ENUM_DEAL_ENTRY et = (ENUM_DEAL_ENTRY)HistoryDealGetInteger(deal, DEAL_ENTRY);
         ENUM_DEAL_TYPE dt = (ENUM_DEAL_TYPE)HistoryDealGetInteger(deal, DEAL_TYPE);
         if(dt != DEAL_TYPE_BUY && dt != DEAL_TYPE_SELL) continue;

         string dsymbol = HistoryDealGetString(deal, DEAL_SYMBOL);
         if(symbol == "") symbol = dsymbol;

         double dv = HistoryDealGetDouble(deal, DEAL_VOLUME);
         double price = HistoryDealGetDouble(deal, DEAL_PRICE);
         profit += HistoryDealGetDouble(deal, DEAL_PROFIT);
         commission += HistoryDealGetDouble(deal, DEAL_COMMISSION);
         swap += HistoryDealGetDouble(deal, DEAL_SWAP);

         if(et == DEAL_ENTRY_IN || et == DEAL_ENTRY_INOUT)
         {
            if(opened == 0 || (datetime)HistoryDealGetInteger(deal, DEAL_TIME) < opened)
               opened = (datetime)HistoryDealGetInteger(deal, DEAL_TIME);
            volume_in += dv;
            entry_value += dv * price;
            if(side == "") side = (dt == DEAL_TYPE_BUY ? "LONG" : "SHORT");

            ulong order_ticket = (ulong)HistoryDealGetInteger(deal, DEAL_ORDER);
            if(order_ticket > 0)
            {
               double order_sl = HistoryOrderGetDouble(order_ticket, ORDER_SL);
               double order_tp = HistoryOrderGetDouble(order_ticket, ORDER_TP);
               if(initial_sl == 0 && order_sl > 0) initial_sl = order_sl;
               if(initial_tp == 0 && order_tp > 0) initial_tp = order_tp;
            }
         }
         if(et == DEAL_ENTRY_OUT || et == DEAL_ENTRY_OUT_BY || et == DEAL_ENTRY_INOUT)
         {
            datetime deal_time = (datetime)HistoryDealGetInteger(deal, DEAL_TIME);
            if(deal_time > closed) closed = deal_time;
            volume_out += dv;
            exit_value += dv * price;
         }
      }

      if(opened == 0 || closed == 0 || volume_in <= 0 || volume_out <= 0) continue;

      double entry_price = entry_value / volume_in;
      double exit_price = exit_value / volume_out;
      double risk = 0.0;
      if(initial_sl > 0)
      {
         double calc = 0.0;
         ENUM_ORDER_TYPE ot = (side == "LONG" ? ORDER_TYPE_BUY : ORDER_TYPE_SELL);
         if(OrderCalcProfit(ot, symbol, volume_in, entry_price, initial_sl, calc))
            risk = MathAbs(calc);
      }
      double net = profit + commission + swap;
      double r = (risk > 0 ? net / risk : 0.0);

      string row = StringFormat(
         "{\"fingerprint\":\"mt5_%I64d_%I64d\",\"position_id\":%I64d,\"symbol\":\"%s\",\"side\":\"%s\",\"volume\":%s,\"open_time\":\"%s\",\"close_time\":\"%s\",\"entry_price\":%s,\"exit_price\":%s,\"initial_sl\":%s,\"sl\":%s,\"tp\":%s,\"commission\":%s,\"swap\":%s,\"profit\":%s,\"risk_amount\":%s,\"r_multiple\":%s}",
         login, pid, pid, JsonEscape(symbol), side, Num(volume_out),
         IsoUtc(opened), IsoUtc(closed), Num(entry_price,10), Num(exit_price,10),
         Num(initial_sl,10), Num(initial_sl,10), Num(initial_tp,10),
         Num(commission,2), Num(swap,2), Num(net,2), Num(risk,2), Num(r,4));
      AddJsonRow(rows, first, row);
   }
   return rows;
}

string BuildPayload()
{
   long login = AccountInfoInteger(ACCOUNT_LOGIN);
   string server = JsonEscape(AccountInfoString(ACCOUNT_SERVER));
   string currency = JsonEscape(AccountInfoString(ACCOUNT_CURRENCY));
   string trades = OpenPositionsJson();
   string closed = ClosedPositionsJson();
   if(trades != "" && closed != "") trades += ",";
   trades += closed;

   return StringFormat(
      "{\"mt5_login\":%I64d,\"mt5_server\":\"%s\",\"balance\":%s,\"equity\":%s,\"margin\":%s,\"free_margin\":%s,\"currency\":\"%s\",\"trades\":[%s]}",
      login, server, Num(AccountInfoDouble(ACCOUNT_BALANCE),2),
      Num(AccountInfoDouble(ACCOUNT_EQUITY),2), Num(AccountInfoDouble(ACCOUNT_MARGIN),2),
      Num(AccountInfoDouble(ACCOUNT_MARGIN_FREE),2), currency, trades);
}

void SyncNow()
{
   if(StringFind(InpApiBase, "YOUR-IMARA-API") >= 0 || StringLen(InpTerminalToken) < 20)
   {
      Print("Configure InpApiBase and InpTerminalToken before syncing.");
      return;
   }
   HttpPost("/v1/tradesync/sync", BuildPayload());
}

int OnInit()
{
   int interval = InpSyncSeconds < 10 ? 10 : InpSyncSeconds;
   EventSetTimer(interval);
   Print("IMARA TradeSync started for MT5 login ", AccountInfoInteger(ACCOUNT_LOGIN),
         " @ ", AccountInfoString(ACCOUNT_SERVER),
         " | execution enabled: ", (InpAllowExecution ? "YES - module must be installed" : "NO"));
   SyncNow();
   return INIT_SUCCEEDED;
}
void OnDeinit(const int reason) { EventKillTimer(); }
void OnTimer() { SyncNow(); }
void OnTick() {}
