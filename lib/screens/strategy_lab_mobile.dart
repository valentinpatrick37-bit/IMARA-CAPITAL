import 'dart:async';
import 'dart:io' show SocketException;
import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../app_language.dart';
import '../repo.dart';
import '../theme.dart';
import '../util.dart';
import '../widgets.dart';

class StrategyLabMobileScreen extends StatefulWidget {
  const StrategyLabMobileScreen({super.key});
  @override
  State<StrategyLabMobileScreen> createState() => _StrategyLabMobileScreenState();
}

class _StrategyLabMobileScreenState extends State<StrategyLabMobileScreen> {
  static const pairs=['XAUUSD','EURUSD','GBPUSD','USDJPY','EURJPY'];
  static const strategies={'ema':'EMA Pullback','asian_reint':'Asian Reintegration','asian_brk':'Asian Breakout','wick':'Wick Impulse'};
  Rows accounts=[],states=[],proposals=[],jobs=[],shadow=[],rawSignals=[];
  String? accountId;
  String symbol='XAUUSD', strategy='ema', shadowMode='LIVE-MIRROR';
  int section=0, months=12;
  bool showSeasonal=false;
  bool loading=true, sending=false;
  String? error;
  Timer? timer;

  @override void initState(){super.initState();load();timer=Timer.periodic(const Duration(seconds:8),(_)=>load(silent:true));}
  @override void dispose(){timer?.cancel();super.dispose();}
  String strat(String s)=>strategies[s]??s;
  double n(dynamic v)=>v is num?v.toDouble():double.tryParse(v.toString())??0;
  String f(dynamic v)=>v is num?v.toStringAsFixed(2):'—';

  Future<T> _withNetworkRetry<T>(Future<T> Function() operation) async {
    Object? lastError;
    for (var attempt = 0; attempt < 3; attempt++) {
      try {
        return await operation().timeout(const Duration(seconds: 18));
      } on SocketException catch (e) {
        lastError = e;
      } on TimeoutException catch (e) {
        lastError = e;
      }
      if (attempt < 2) {
        await Future<void>.delayed(Duration(seconds: attempt + 1));
      }
    }
    throw lastError ?? Exception('Connexion réseau indisponible.');
  }

  String _friendlyNetworkError(Object e) {
    final raw = e.toString();
    if (e is SocketException || raw.contains('Failed host lookup') ||
        raw.contains('No address associated with hostname')) {
      return AppLanguage.text(
        'Supabase est momentanément inaccessible depuis le téléphone (DNS/réseau). Vérifie la connexion Internet ou le DNS privé, puis réessaie. Les dernières données restent affichées.',
        'Supabase is temporarily unreachable from this phone (DNS/network). Check the Internet connection or Private DNS, then retry. The last available data remains visible.',
      );
    }
    return raw;
  }

  Future<void> load({bool silent=false}) async {
    if(!mounted||(silent&&loading))return;
    if(!silent)setState(()=>loading=true);
    try{
      final a=await _withNetworkRetry(Repo.accounts);
      final eligible=a.where((x)=>x['mt5_login']!=null&&x['mt5_server']!=null).toList();
      final selected=accountId??(eligible.isEmpty?null:eligible.first['id'].toString());
      if(selected==null){if(mounted)setState(() { accounts=eligible; loading=false; });return;}
      final since=DateTime.now().toUtc().subtract(Duration(days:months*31)).toIso8601String();
      final r=await _withNetworkRetry(() => Future.wait<dynamic>([
        Repo.sb.from('strategy_states').select().eq('account_id',selected).order('symbol'),
        Repo.sb.from('strategy_optimizer_proposals').select().eq('account_id',selected).order('created_at',ascending:false).limit(30),
        Repo.sb.from('strategy_lab_jobs').select().eq('account_id',selected).order('requested_at',ascending:false).limit(20),
      ]));
      final shadowRows=<Map<String,dynamic>>[];
      for(var offset=0;offset<5000;offset+=1000){
        final page=await _withNetworkRetry(() => Repo.sb.from('strategy_shadow_trades')
          .select('symbol,strategy,side,status,net_r,close_time,mode,broker')
          .eq('account_id',selected).eq('mode','LIVE-MIRROR').gte('close_time',since)
          .order('close_time',ascending:false).range(offset,offset+999));
        shadowRows.addAll(List<Map<String,dynamic>>.from(page));
        if(page.length<1000)break;
      }
      final rawRows=<Map<String,dynamic>>[];
      for(var offset=0;offset<3000;offset+=1000){
        final page=await _withNetworkRetry(() => Repo.sb.from('strategy_shadow_signals')
          .select('symbol,strategy,side,status,signal_time,entry,sl,tp,score,rr')
          .eq('account_id',selected).gte('signal_time',since)
          .order('signal_time',ascending:false).range(offset,offset+999));
        rawRows.addAll(List<Map<String,dynamic>>.from(page));
        if(page.length<1000)break;
      }
      if(!mounted)return;
      setState(() { accounts=eligible; accountId=selected; states=List<Map<String,dynamic>>.from(r[0] as List);
        proposals=List<Map<String,dynamic>>.from(r[1] as List); jobs=List<Map<String,dynamic>>.from(r[2] as List);
        shadow=shadowRows; rawSignals=rawRows; loading=false; error=null; });
    }catch(e){if(mounted)setState(() { error=_friendlyNetworkError(e); loading=false; });}
  }

  Future<void> send(String action,{Map<String,dynamic> payload=const {},Map<String,dynamic>? params,String? pair,String? stratKey}) async {
    if(accountId==null||sending)return;
    setState(()=>sending=true);
    try{
      await Repo.sb.from('strategy_lab_jobs').insert({'account_id':accountId,'user_id':Repo.uid,
        'action':action,'symbol':pair??symbol,'strategy':stratKey??strategy,'payload':params==null?payload:{'params':params}});
      if(mounted)ScaffoldMessenger.of(context).showSnackBar(SnackBar(content:Text(AppLanguage.text('Commande envoyée au bot Python.','Command sent to Python bot.'))));
      await load();
    }catch(e){if(mounted)ScaffoldMessenger.of(context).showSnackBar(SnackBar(content:Text('Erreur: '+e.toString())));}
    finally{if(mounted)setState(()=>sending=false);}
  }

  Future<void> apply(Map<String,dynamic> params,{String? pair,String? stratKey}) async {
    if(params.isEmpty)return;
    final ok=await showDialog<bool>(context:context,builder:(c)=>AlertDialog(
      title:Text(AppLanguage.text('Appliquer au live ?','Apply to live?')),
      content:Text(AppLanguage.text('Python valide les paramètres et bloque l’application si une position de cette paire/stratégie est ouverte. Les changements concernent les prochains signaux.','Python validates the parameters and blocks application if a position for this pair/strategy is open. Changes affect future signals.')),
      actions:[TextButton(onPressed:()=>Navigator.pop(c,false),child:Text(AppLanguage.text('Annuler','Cancel'))),
        FilledButton(onPressed:()=>Navigator.pop(c,true),child:Text(AppLanguage.text('Confirmer','Confirm')))]));
    if(ok==true)await send('APPLY_PARAMS',params:params,pair:pair,stratKey:stratKey);
  }

  Map<String,dynamic> metrics(List<Map<String,dynamic>> rows){
    final ordered=[...rows]..sort((a,b)=>a['close_time'].toString().compareTo(b['close_time'].toString()));
    var net=0.0,peak=0.0,dd=0.0,win=0,loss=0,be=0,gw=0.0,gl=0.0;
    for(final x in ordered){final r=n(x['net_r']);net+=r;peak=math.max(peak,net).toDouble();dd=math.max(dd,peak-net).toDouble();
      if(r>0){win++;gw+=r;}else if(r<0){loss++;gl+=r.abs();}else{be++;}}
    final count=win+loss+be;
    return {'trades':count,'net':net,'dd':dd,'wr':count==0?0.0:win*100.0/count,
      'pf':gl==0?(gw>0?double.infinity:0.0):gw/gl,'recovery':dd==0?0.0:net/dd};
  }

  List<Map<String,dynamic>> rowsFor(String? pair,String? st,{int? period}){
    final cutoff=period==null?null:DateTime.now().toUtc().subtract(Duration(days:period*31));
    return shadow.where((x){if(pair!=null&&x['symbol']!=pair)return false;if(st!=null&&x['strategy']!=st)return false;
      final d=DateTime.tryParse(x['close_time'].toString())?.toUtc();return cutoff==null||(d!=null&&!d.isBefore(cutoff));}).toList();
  }
  Color stateColor(String s)=>switch(s){'ACTIVE'=>Palette.green,'WATCH'=>Palette.amber,'OFF'=>Palette.red,'PROBATION'=>Palette.gold,_=>Palette.muted};

  Widget select<T>(String label,T value,List<T> values,ValueChanged<T?> change,String Function(T) name)=>
    DropdownButtonFormField<T>(value:value,decoration:InputDecoration(labelText:label,isDense:true),
      items:values.map((v)=>DropdownMenuItem(value:v,child:Text(name(v)))).toList(),onChanged:change);

  Widget jobCard(Map<String,dynamic> j){
    final status=j['status'].toString(), action=j['action'].toString();
    final result=j['result'] is Map?Map<String,dynamic>.from(j['result']):<String,dynamic>{};
    final progress=j['progress'] is num?(j['progress'] as num).toDouble():0.0;
    return Panel(padding:const EdgeInsets.all(11),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      Row(children:[Expanded(child:Text(action.replaceAll('_',' '),style:const TextStyle(fontWeight:FontWeight.w800))),
        Text(status.toUpperCase(),style:TextStyle(color:status=='completed'?Palette.green:status=='failed'?Palette.red:Palette.gold,fontWeight:FontWeight.w800))]),
      Text(j['symbol'].toString()+' · '+strat(j['strategy'].toString()),style:const TextStyle(color:Palette.muted,fontSize:11)),
      if(status=='queued'||status=='running')...[
        const SizedBox(height:6),LinearProgressIndicator(value:status=='queued'?null:progress/100)],
      if(status=='failed')Text(j['error'].toString(),style:const TextStyle(color:Palette.red,fontSize:11)),
      if(result['params_used'] is Map && (result['params_used'] as Map).isNotEmpty)
        Text(AppLanguage.text('Paramètres utilisés : ','Parameters used: ')+(result['params_used'] as Map).entries.map((e)=>e.key+'='+e.value.toString()).join(' · '),
          style:const TextStyle(color:Palette.muted,fontSize:10)),
      if(result['overrides'] is Map && (result['overrides'] as Map).isNotEmpty)
        Text(AppLanguage.text('Overrides paire/stratégie : ','Pair/strategy overrides: ')+(result['overrides'] as Map).entries.map((e)=>e.key+'='+e.value.toString()).join(' · '),
          style:const TextStyle(color:Palette.muted,fontSize:10)),
      if(status=='completed'&&action=='SCORE_WHATIF'&&result['results'] is List)
        for(final x in (result['results'] as List).whereType<Map>().take(10))_scoreLine(Map<String,dynamic>.from(x),j['symbol'].toString(),j['strategy'].toString()),
      if(status=='completed'&&action=='PARAM_WHATIF'&&result['best'] is Map)
        _bestLine(Map<String,dynamic>.from(result['best']),result['reliable']==true,j['symbol'].toString(),j['strategy'].toString()),
      if(status=='completed'&&action.startsWith('HISTORY_'))
        Text(result['completed_pairs'].toString()+' paires · '+result['days'].toString()+' jours',style:const TextStyle(color:Palette.green,fontSize:12)),
    ]));
  }

  Widget _scoreLine(Map<String,dynamic> x,String pair,String stratKey){
    final threshold=n(x['threshold']).round();final key=stratKey=='ema'?'qualityM5':stratKey=='wick'?'wk_iScoreMin':'arMinScore';
    final params=stratKey=='ema'?{'qualityM5':threshold,'qualityM30':threshold}:{key:threshold};
    final r=n(x['net_r']);
    return Row(children:[Expanded(child:Text('Score '+threshold.toString()+' · '+x['trades'].toString()+' trades · WR '+f(x['wr'])+'%')),
      Text((r>=0?'+':'')+r.toStringAsFixed(2)+'R',style:TextStyle(color:rColor(r),fontWeight:FontWeight.w800)),
      IconButton(onPressed:()=>apply(params,pair:pair,stratKey:stratKey),icon:const Icon(Icons.check_circle_outline,color:Palette.gold))]);
  }

  Widget _bestLine(Map<String,dynamic> best,bool reliable,String pair,String stratKey){
    final changed=best['changed'] is Map?Map<String,dynamic>.from(best['changed']):<String,dynamic>{};
    final train=best['train'] is Map?Map<String,dynamic>.from(best['train']):<String,dynamic>{};
    final test=best['test'] is Map?Map<String,dynamic>.from(best['test']):<String,dynamic>{};
    return Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      Text(AppLanguage.text('Meilleur scénario','Best scenario')+' · '+(reliable?'FIABLE':'NON FIABLE'),
        style:TextStyle(color:reliable?Palette.green:Palette.red,fontWeight:FontWeight.w900)),
      Text('Train '+f(train['net_r'])+'R · DD '+f(train['max_dd_r'])+'R · PF '+f(train['pf'])),
      Text('Test '+f(test['net_r'])+'R · DD '+f(test['max_dd_r'])+'R · PF '+f(test['pf'])),
      Text(changed.entries.map((e)=>e.key+'='+e.value.toString()).join(' · '),style:const TextStyle(fontSize:10,color:Palette.muted)),
      Align(alignment:Alignment.centerRight,child:FilledButton(onPressed:reliable&&changed.isNotEmpty?()=>apply(changed,pair:pair,stratKey:stratKey):null,
        child:Text(AppLanguage.text('Appliquer le meilleur (live)','Apply best (live)')))),
    ]);
  }

  Widget stratTab(){
    final stateRows=states.where((x)=>x['symbol']==symbol).toList();
    final pending=proposals.where((x)=>x['status']=='pending').toList();
    return Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      SectionTitle(AppLanguage.text('STRAT · ANALYSE & OPTIMISATION','STRAT · ANALYSIS & OPTIMIZATION')),
      Row(children:[Expanded(child:select('Paire',symbol,pairs,(v){if(v!=null)setState(()=>symbol=v);},(v)=>v)),
        const SizedBox(width:8),Expanded(child:select(AppLanguage.text('Stratégie','Strategy'),strategy,strategies.keys.toList(),(v){if(v!=null)setState(()=>strategy=v);},strat))]),
      const SizedBox(height:10),
      Row(children:[
        Expanded(child:FilledButton(onPressed:sending?null:()=>send('SCORE_WHATIF',payload:{'thresholds':[50,55,60,65,70,75,80,85,90,95]}),
          child:Text(AppLanguage.text('Lancer Score What-If','Run Score What-If')))),
        const SizedBox(width:7),
        Expanded(child:FilledButton(onPressed:sending?null:()=>send('PARAM_WHATIF',payload:{'passes':2,'train_frac':0.70,'min_train':20,'min_test':8,'max_evals':150}),
          child:Text(AppLanguage.text('Optimiser tous les paramètres','Optimize all parameters')))),
      ]),
      const SizedBox(height:6),
      SizedBox(width:double.infinity,child:OutlinedButton.icon(onPressed:sending?null:()=>send('GET_PARAMS'),
        icon:const Icon(Icons.visibility_outlined),label:Text(AppLanguage.text('Voir les paramètres utilisés','View active parameters')))),
      const SizedBox(height:5),
      Text(AppLanguage.text('Calculs exécutés par le bot Python connecté au compte MT5. Aucun paramètre n’est appliqué automatiquement.','Calculations run on the Python bot connected to the MT5 account. No parameter is applied automatically.'),
        style:const TextStyle(color:Palette.muted,fontSize:11)),
      const SizedBox(height:12),SectionTitle(AppLanguage.text('Governor · état de la paire','Governor · pair state')),
      if(stateRows.isEmpty)Text(AppLanguage.text('En attente des données du bot.','Waiting for bot data.')),
      for(final x in stateRows)Panel(padding:const EdgeInsets.all(10),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
        Row(children:[Expanded(child:Text(strat(x['strategy'].toString()),style:const TextStyle(fontWeight:FontWeight.w800))),
          Text(x['state'].toString(),style:TextStyle(color:stateColor(x['state'].toString()),fontWeight:FontWeight.w800))]),
        Text(x['reason'].toString(),style:const TextStyle(color:Palette.muted,fontSize:11)),
        Text('Risque × '+f(x['risk_multiplier'])+' · '+(x['metrics'] is Map?(x['metrics'] as Map)['trades']??0:0).toString()+' trades',style:const TextStyle(fontSize:11)),
      ])),
      const SizedBox(height:10),SectionTitle(AppLanguage.text('Propositions automatiques Python','Automatic Python proposals')),
      if(pending.isEmpty)Text(AppLanguage.text('Aucune proposition en attente.','No pending proposals.')),
      for(final p in pending)Panel(padding:const EdgeInsets.all(10),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
        Text(p['symbol'].toString()+' · '+strat(p['strategy'].toString()),style:const TextStyle(fontWeight:FontWeight.w800)),
        Text('Train '+f((p['train_metrics'] as Map?)?['net_r'])+'R · Test '+f((p['test_metrics'] as Map?)?['net_r'])+'R',style:const TextStyle(color:Palette.muted,fontSize:11)),
        Row(mainAxisAlignment:MainAxisAlignment.end,children:[
          TextButton(onPressed:()=>Repo.sb.from('strategy_optimizer_proposals').update({'status':'rejected','reviewed_at':DateTime.now().toUtc().toIso8601String()}).eq('id',p['id']).then((_)=>load()),child:Text(AppLanguage.text('Refuser','Reject'))),
          FilledButton(onPressed:()=>Repo.sb.from('strategy_optimizer_proposals').update({'status':'accepted','reviewed_at':DateTime.now().toUtc().toIso8601String()}).eq('id',p['id']).then((_)=>load()),child:Text(AppLanguage.text('Valider','Approve'))),
        ]),
      ])),
      const SizedBox(height:10),SectionTitle(AppLanguage.text('Commandes récentes','Recent jobs')),
      for(final j in jobs.where((x)=>['SCORE_WHATIF','PARAM_WHATIF','APPLY_PARAMS','GET_PARAMS'].contains(x['action'])).take(6))jobCard(j),
      const SizedBox(height:10),SectionTitle(AppLanguage.text('Shadow RAW / LIVE','Shadow RAW / LIVE')),
      SegmentedButton<String>(showSelectedIcon:false,segments:[
        const ButtonSegment(value:'RAW',label:Text('SHADOW RAW')),
        const ButtonSegment(value:'LIVE-MIRROR',label:Text('SHADOW LIVE')),
      ],selected:{shadowMode},onSelectionChanged:(v){setState(()=>shadowMode=v.first);load();}),
      if(shadowMode=='RAW')
        for(final x in rawSignals.where((x)=>x['symbol']==symbol&&x['strategy']==strategy).take(20))
          ListTile(dense:true,contentPadding:EdgeInsets.zero,
            title:Text(x['symbol'].toString()+' · '+x['side'].toString()+' · '+x['status'].toString()),
            subtitle:Text(x['signal_time'].toString()+' · score '+f(x['score'])+' · entry '+f(x['entry'])),
            trailing:Text('SL '+f(x['sl']),style:const TextStyle(color:Palette.muted,fontSize:10))),
      if(shadowMode=='LIVE-MIRROR')
        for(final x in rowsFor(symbol,strategy).take(20))ListTile(dense:true,contentPadding:EdgeInsets.zero,
          title:Text(x['symbol'].toString()+' · '+x['side'].toString()+' · '+x['status'].toString()),
          subtitle:Text(x['close_time'].toString()),
          trailing:Text(f(x['net_r'])+'R',style:TextStyle(color:rColor(n(x['net_r'])),fontWeight:FontWeight.w800))),
    ]);
  }

  Widget _pythonMonthlyHeatmap(List<dynamic> monthly){
    final grouped=<String,List<Map<String,dynamic>>>{};
    final monthKeys=<String>{};
    for(final raw in monthly){
      if(raw is! Map)continue;
      final month=raw['month'].toString();
      final key=raw['symbol'].toString()+'|'+raw['strategy'].toString();
      monthKeys.add(month);
      grouped.putIfAbsent(key,()=>[]).add({'close_time':month+'-01T00:00:00Z','net_r':raw['net_r']});
    }
    final keys=monthKeys.toList()..sort();
    return Column(children:[for(final entry in grouped.entries)_heat(entry.key,entry.value,keys)]);
  }

  Widget _pythonHistoryPanel(){
    final completed=jobs.where((j)=>j['action'].toString().startsWith('HISTORY_')&&j['status']=='completed').toList();
    if(completed.isEmpty)return const SizedBox.shrink();
    final result=completed.first['result'] is Map?Map<String,dynamic>.from(completed.first['result']):<String,dynamic>{};
    final overall=result['overall'] is Map?Map<String,dynamic>.from(result['overall']):<String,dynamic>{};
    final monthly=result['monthly'] is List?result['monthly'] as List:[];
    final recent=result['recent_trades'] is List?result['recent_trades'] as List:[];
    final rolling=result['rolling_metrics'] is Map?Map<String,dynamic>.from(result['rolling_metrics']):<String,dynamic>{};
    return Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      SectionTitle(AppLanguage.text('Dernier recalcul Python · données MT5','Latest Python recalculation · MT5 data')),
      Panel(padding:const EdgeInsets.all(11),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
        Text((result['completed_pairs']??0).toString()+' paires · '+(result['days']??0).toString()+' jours',style:const TextStyle(color:Palette.muted,fontSize:11)),
        const SizedBox(height:6),
        Text('Net '+f(overall['net'])+'R · '+(overall['n']??0).toString()+' trades · WR '+f(overall['wr'])+'% · PF '+f(overall['pf'])+' · MaxDD '+f(overall['dd'])+'R',
          style:const TextStyle(fontWeight:FontWeight.w800)),
        if(result['errors'] is List&&(result['errors'] as List).isNotEmpty)
          Text((result['errors'] as List).join(' | '),style:const TextStyle(color:Palette.amber,fontSize:10)),
      ])),
      if(rolling.isNotEmpty)...[
        SectionTitle(AppLanguage.text('Governor Python · glissant 3 / 6 / 12 mois','Python governor · rolling 3 / 6 / 12 months')),
        for(final entry in rolling.entries)Builder(builder:(context){
          final periods=entry.value is Map?Map<String,dynamic>.from(entry.value):<String,dynamic>{};
          final parts=entry.key.split('|');
          return Panel(padding:const EdgeInsets.all(9),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
            Text(parts.first+' · '+strat(parts.length>1?parts[1]:''),style:const TextStyle(fontWeight:FontWeight.w800,fontSize:11)),
            Row(children:[for(final period in ['3','6','12'])Expanded(child:Builder(builder:(context){
              final m=periods[period] is Map?Map<String,dynamic>.from(periods[period]):<String,dynamic>{};
              return Text(period+'M '+(m['n']??0).toString()+' · '+f(m['net'])+'R',
                style:TextStyle(fontSize:10,color:rColor(n(m['net']))));
            }))]),
          ]));
        }),
      ],
      if(monthly.isNotEmpty)...[
        SectionTitle(AppLanguage.text('Heatmap recalculée par Python','Python recalculated heatmap')),
        _pythonMonthlyHeatmap(monthly),
      ],
      if(recent.isNotEmpty)...[
        SectionTitle(AppLanguage.text('Trades issus du recalcul Python','Trades from Python recalculation')),
        for(final row in recent.take(100).whereType<Map>())ListTile(dense:true,contentPadding:EdgeInsets.zero,
          title:Text(row['symbol'].toString()+' · '+strat(row['strategy'].toString())+' · '+row['side'].toString()),
          subtitle:Text((DateTime.tryParse(row['close_time'].toString())?.toLocal().toString().substring(0,16)??'—')+' · '+row['status'].toString()),
          trailing:Text(f(row['net_r'])+'R',style:TextStyle(color:rColor(n(row['net_r'])),fontWeight:FontWeight.w800))),
      ],
    ]);
  }

  Widget historyTab(){
    final periodDays=months==3?90:months==6?183:months==12?365:730;
    final all=rowsFor(null,null,period:months);final m=metrics(all);
    final historyJobs=jobs.where((j)=>j['action'].toString().startsWith('HISTORY_')&&j['status']=='completed').toList();
    final pyResult=historyJobs.isEmpty?null:(historyJobs.first['result'] is Map?Map<String,dynamic>.from(historyJobs.first['result']):null);
    final pyOverall=pyResult!=null&&pyResult['overall'] is Map?Map<String,dynamic>.from(pyResult['overall']):<String,dynamic>{};
    final displayNet=pyResult==null?n(m['net']):n(pyOverall['net']);
    final displayTrades=pyResult==null?m['trades']:pyOverall['n'];
    final displayWr=pyResult==null?n(m['wr']):n(pyOverall['wr']);
    final displayPf=pyResult==null?m['pf']:pyOverall['pf'];
    final displayDd=pyResult==null?n(m['dd']):n(pyOverall['dd']);
    final displayRecovery=pyResult==null?n(m['recovery']):pyOverall['recov'];
    final grouped=<String,List<Map<String,dynamic>>>{};
    for(final x in all){final k=x['symbol'].toString()+'|'+x['strategy'].toString();grouped.putIfAbsent(k,()=>[]).add(x);}
    final monthly=<String,double>{};
    for(final x in all){final d=DateTime.tryParse(x['close_time'].toString())?.toUtc();if(d==null)continue;
      final k=d.year.toString()+'-'+d.month.toString().padLeft(2,'0');monthly[k]=(monthly[k]??0)+n(x['net_r']);}
    final keys=monthly.keys.toList()..sort();
    return Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      SectionTitle(AppLanguage.text('HISTORIQUE · PERFORMANCES','HISTORY · PERFORMANCE')),
      select(AppLanguage.text('Période','Period'),months,[3,6,12,24],(v){if(v!=null){setState(()=>months=v);load();}},(v)=>v.toString()+' '+AppLanguage.text('mois','months')),
      const SizedBox(height:8),
      Row(children:[
        Expanded(child:OutlinedButton(onPressed:sending?null:()=>send('HISTORY_LOAD',payload:{'days':periodDays}),child:Text(AppLanguage.text('Charger l’historique','Load history')))),
        const SizedBox(width:8),
        Expanded(child:FilledButton(onPressed:sending?null:()=>send('HISTORY_RECALCULATE',payload:{'days':months*30}),child:Text(AppLanguage.text('Recalculer','Recalculate')))),
      ]),
      const SizedBox(height:5),
      Text(AppLanguage.text('Python rejoue les données MT5. Les statistiques affichées sont calculées sur les trades fantômes synchronisés du mode choisi.','Python replays MT5 data. Displayed statistics use synchronized shadow trades in the selected mode.'),
        style:const TextStyle(color:Palette.muted,fontSize:11)),
      const SizedBox(height:12),SectionTitle(AppLanguage.text('Statistiques globales','Global statistics')),
      Row(children:[_metric('NET R',displayNet.toStringAsFixed(2)+'R',rColor(displayNet)),const SizedBox(width:5),
        _metric('TRADES',displayTrades.toString()),const SizedBox(width:5),_metric('WIN RATE',displayWr.toStringAsFixed(1)+'%')]),
      const SizedBox(height:5),Row(children:[_metric('PROFIT FACTOR',displayPf==double.infinity?'∞':n(displayPf).toStringAsFixed(2)),
        const SizedBox(width:5),_metric('MAX DD R',displayDd.toStringAsFixed(2)+'R'),const SizedBox(width:5),_metric('RECOVERY',displayRecovery==null?'—':n(displayRecovery).toStringAsFixed(2))]),
      const SizedBox(height:12),_pythonHistoryPanel(),
      const SizedBox(height:12),SectionTitle(AppLanguage.text('Governor · glissant 3 / 6 / 12 mois','Governor · rolling 3 / 6 / 12 months')),
      for(final e in grouped.entries)_rolling(e.key,e.value),
      const SizedBox(height:12),SectionTitle(AppLanguage.text('Heatmap mensuelle · Net R par paire × stratégie','Monthly heatmap · Net R by pair × strategy')),
      OutlinedButton.icon(onPressed:()=>setState(()=>showSeasonal=!showSeasonal),
        icon:const Icon(Icons.calendar_view_month),label:Text(AppLanguage.text('Governor saisonnier (indicatif)','Seasonal governor (indicative)'))),
      if(showSeasonal)...[
        for(final e in grouped.entries)_seasonal(e.key,e.value),
      ],
      if(keys.isEmpty)Text(AppLanguage.text('Aucun trade sur la période.','No trades in this period.')),
      for(final e in grouped.entries)_heat(e.key,e.value,keys),
      const SizedBox(height:12),SectionTitle(AppLanguage.text('Trades fantômes récents','Recent shadow trades')),
      for(final x in all.take(100))ListTile(dense:true,contentPadding:EdgeInsets.zero,
        leading:Icon(n(x['net_r'])>0?Icons.trending_up:n(x['net_r'])<0?Icons.trending_down:Icons.horizontal_rule,color:rColor(n(x['net_r']))),
        title:Text(x['symbol'].toString()+' · '+strat(x['strategy'].toString())+' · '+x['side'].toString()),
        subtitle:Text((DateTime.tryParse(x['close_time'].toString())?.toLocal().toString().substring(0,16)??'—')+' · '+x['status'].toString()),
        trailing:Text(n(x['net_r']).toStringAsFixed(2)+'R',style:TextStyle(color:rColor(n(x['net_r'])),fontWeight:FontWeight.w800))),
      const SizedBox(height:10),SectionTitle(AppLanguage.text('Commandes historique Python','Python history jobs')),
      for(final j in jobs.where((x)=>x['action'].toString().startsWith('HISTORY_')).take(5))jobCard(j),
    ]);
  }

  Widget _metric(String label,String value,[Color? color])=>Expanded(child:Panel(padding:const EdgeInsets.all(9),
    child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text(label,style:const TextStyle(color:Palette.muted,fontSize:9)),
      const SizedBox(height:3),Text(value,style:TextStyle(fontWeight:FontWeight.w900,fontSize:15,color:color??Palette.text))])));
  Widget _rolling(String key,List<Map<String,dynamic>> rows){
    final p=key.split('|');final state=states.where((x)=>x['symbol']==p[0]&&x['strategy']==p[1]).toList();
    return Panel(padding:const EdgeInsets.all(9),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      Row(children:[Expanded(child:Text(p[0]+' · '+strat(p[1]),style:const TextStyle(fontWeight:FontWeight.w800))),
        Text(state.isEmpty?'INDICATIF':state.first['state'].toString(),style:TextStyle(color:state.isEmpty?Palette.muted:stateColor(state.first['state'].toString()),fontWeight:FontWeight.w800))]),
      Row(children:[for(final period in [3,6,12])Expanded(child:Builder(builder:(c){
        final cutoff=DateTime.now().toUtc().subtract(Duration(days:period*31));
        final data=metrics(rows.where((x){final d=DateTime.tryParse(x['close_time'].toString())?.toUtc();return d!=null&&d.isAfter(cutoff);}).toList());
        return Text(period.toString()+'M '+data['trades'].toString()+' · '+n(data['net']).toStringAsFixed(1)+'R',style:TextStyle(fontSize:10,color:rColor(n(data['net']))));
      }))]),
    ]));
  }
  Widget _seasonal(String key,List<Map<String,dynamic>> rows){
    final byMonth=<int,List<Map<String,dynamic>>>{};
    for(final x in rows){final d=DateTime.tryParse(x['close_time'].toString())?.toUtc();if(d!=null)byMonth.putIfAbsent(d.month,()=>[]).add(x);}
    final p=key.split('|');
    const names=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
    return Panel(padding:const EdgeInsets.all(9),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      Text(p[0]+' · '+strat(p[1]),style:const TextStyle(fontWeight:FontWeight.w800,fontSize:11)),
      Wrap(spacing:8,runSpacing:4,children:[for(var m=1;m<=12;m++)Text(names[m-1]+' '+(byMonth.containsKey(m)?n(metrics(byMonth[m]!)['net']).toStringAsFixed(1)+'R':'—'),
        style:TextStyle(fontSize:10,color:byMonth.containsKey(m)?rColor(n(metrics(byMonth[m]!)['net'])):Palette.muted))]),
    ]));
  }

  Widget _heat(String key,List<Map<String,dynamic>> rows,List<String> keys){
    final values=<String,double>{};
    for(final x in rows){final d=DateTime.tryParse(x['close_time'].toString())?.toUtc();if(d==null)continue;
      final k=d.year.toString()+'-'+d.month.toString().padLeft(2,'0');values[k]=(values[k]??0)+n(x['net_r']);}
    final p=key.split('|');
    return Padding(padding:const EdgeInsets.symmetric(vertical:3),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      Text(p[0]+' · '+strat(p[1]),style:const TextStyle(fontSize:10,fontWeight:FontWeight.w700)),
      SingleChildScrollView(scrollDirection:Axis.horizontal,child:Row(children:[for(final k in keys)Container(width:48,height:30,margin:const EdgeInsets.only(right:3),
        decoration:BoxDecoration(color:values.containsKey(k)?(values[k]!>=0?const Color(0x332EC27E):const Color(0x33E5484D)):Palette.surface2,borderRadius:BorderRadius.circular(4)),
        alignment:Alignment.center,child:Text(values.containsKey(k)?values[k]!.toStringAsFixed(1):'—',
          style:TextStyle(fontSize:9,color:values.containsKey(k)?rColor(values[k]!):Palette.muted)))])),
    ]));
  }

  @override Widget build(BuildContext context)=>Scaffold(
    appBar:AppBar(title:Text(AppLanguage.text('Strategy Lab & Historique','Strategy Lab & History')),actions:[IconButton(onPressed:load,icon:const Icon(Icons.refresh))]),
    body:loading&&accounts.isEmpty?const LoadingBox():error!=null&&accounts.isEmpty
      ?ErrorBox(message:error!,onRetry:load)
      :accounts.isEmpty
        ?Center(child:Text(AppLanguage.text('Ajoute un compte MT5 dans IMARA.','Add an MT5 account in IMARA.')))
        :RefreshIndicator(onRefresh:load,child:ListView(padding:const EdgeInsets.fromLTRB(16,12,16,30),children:[
          if(error!=null)Panel(padding:const EdgeInsets.all(12),child:Row(crossAxisAlignment:CrossAxisAlignment.start,children:[
            const Icon(Icons.wifi_off,color:Palette.amber,size:20),const SizedBox(width:9),
            Expanded(child:Text(error!,style:const TextStyle(color:Palette.amber,fontSize:11))),
            IconButton(tooltip:AppLanguage.text('Réessayer','Retry'),onPressed:loading?null:load,icon:const Icon(Icons.refresh)),
          ])),
          select<String>(AppLanguage.text('Compte MT5','MT5 account'),accountId!,accounts.map((x)=>x['id'].toString()).toList(),
            (v){if(v!=null){setState(()=>accountId=v);load();}},(v){final a=accounts.firstWhere((x)=>x['id'].toString()==v);return a['name'].toString()+' · '+(a['broker']??a['mt5_server']).toString();}),
          const SizedBox(height:12),
          SegmentedButton<int>(showSelectedIcon:false,segments:[ButtonSegment(value:0,label:Text('STRAT')),ButtonSegment(value:1,label:Text('HISTORIQUE'))],
            selected:{section},onSelectionChanged:(v)=>setState(()=>section=v.first)),
          const SizedBox(height:12),if(section==0)stratTab()else historyTab(),
        ])),
  );
}
