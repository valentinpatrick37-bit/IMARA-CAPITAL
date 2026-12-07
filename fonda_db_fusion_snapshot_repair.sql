-- FONDA database-side final snapshot repair.
-- Rebuilds final macro pillars and scores when a new automatic snapshot is inserted/updated.
-- H4 technical scores are never fabricated; existing real technical scores are preserved.

CREATE OR REPLACE FUNCTION public.fonda_rebuild_final_snapshot()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'pg_temp'
AS $function$
declare
  manual_row public.fonda_reports%rowtype;
  manual_pillars jsonb := '{}'::jsonb;
  manual_touched jsonb := '[]'::jsonb;
  pillars jsonb := '{}'::jsonb;
  scores jsonb := '{}'::jsonb;
  biases jsonb := '{}'::jsonb;
  coverage jsonb := '{}'::jsonb;
  v_asset text;
  pillar text;
  weight integer;
  total_weight integer;
  covered_weight integer;
  numerator numeric;
  auto_value numeric;
  manual_value numeric;
  chosen_value numeric;
  raw_scores jsonb := '{}'::jsonb;
  usd_score numeric;
  eur_score numeric;
  gold_score numeric;
  gbp_score numeric;
  jpy_score numeric;
  eurusd_score numeric;
  gbpusd_score numeric;
  usdjpy_score numeric;
  threshold numeric := greatest(10, least(60, coalesce(NEW.gate_threshold, 30)));
  valid_usd boolean;
  valid_eur boolean;
  valid_gold boolean;
  valid_gbp boolean;
  valid_jpy boolean;
  valid_weight_coverage integer := 0;
  quality text := 'NONE';
  macro_rows jsonb;
  row_item record;
  symbol_name text;
  macro_100 numeric;
  pair_coverage numeric;
  pair_quality text;
  pair_bias text;
  now_utc timestamptz := coalesce(NEW.generated_at, now());
begin
  select * into manual_row
  from public.fonda_reports
  where user_id = NEW.user_id and manual_confirmed = true
  order by report_date desc, slot_idx desc, created_at desc
  limit 1;

  if found then
    manual_pillars := coalesce(manual_row.pillars, '{}'::jsonb);
    manual_touched := coalesce(manual_row.manual_touched, '[]'::jsonb);
  end if;

  foreach v_asset in array array['usd','eur','gold','gbp','jpy'] loop
    total_weight := 0;
    covered_weight := 0;
    numerator := 0;
    case v_asset
      when 'usd' then total_weight := 100;
      when 'eur' then total_weight := 100;
      when 'gold' then total_weight := 100;
      when 'gbp' then total_weight := 100;
      when 'jpy' then total_weight := 100;
    end case;
    for pillar, weight in
      select x.pillar, x.weight
      from (values
        ('usd','fed',30),('usd','inflation',20),('usd','labor',20),('usd','yields',20),('usd','risk',10),
        ('eur','ecb',30),('eur','hicp',20),('eur','growth',20),('eur','spread',20),('eur','risk',10),
        ('gold','real',35),('gold','usd',25),('gold','haven',20),('gold','flows',10),('gold','cb',10),
        ('gbp','policy',25),('gbp','inflation',20),('gbp','labor',15),('gbp','growth',15),('gbp','spread',15),('gbp','risk',10),
        ('jpy','policy',25),('jpy','inflation',20),('jpy','labor',15),('jpy','growth',15),('jpy','spread',15),('jpy','risk',10)
      ) as x(asset,pillar,weight)
      where x.asset = v_asset
    loop
      auto_value := null;
      manual_value := null;
      chosen_value := null;

      if (v_asset = 'usd' and pillar in ('inflation','labor','yields'))
         or (v_asset = 'eur' and pillar in ('hicp','growth','spread'))
         or (v_asset = 'gold' and pillar in ('real','usd'))
         or (v_asset = 'gbp' and pillar in ('inflation','labor','growth'))
         or (v_asset = 'jpy' and pillar in ('inflation','labor','growth')) then
        if jsonb_typeof(NEW.auto_pillars -> v_asset -> pillar) = 'number' then
          auto_value := (NEW.auto_pillars -> v_asset ->> pillar)::numeric;
        end if;
      end if;

      if manual_row.id is not null
         and manual_touched ? (v_asset || '.' || pillar)
         and ((v_asset = 'usd' and pillar in ('fed','risk'))
           or (v_asset = 'eur' and pillar in ('ecb','risk'))
           or (v_asset = 'gold' and pillar in ('haven','flows','cb'))
           or (v_asset = 'gbp' and pillar in ('policy','spread','risk'))
           or (v_asset = 'jpy' and pillar in ('policy','spread','risk'))) then
        if jsonb_typeof(manual_pillars -> v_asset -> pillar) = 'number' then
          manual_value := (manual_pillars -> v_asset ->> pillar)::numeric;
        end if;
      end if;

      chosen_value := coalesce(auto_value, manual_value);
      if chosen_value is not null then
        chosen_value := greatest(-2, least(2, round(chosen_value)));
        covered_weight := covered_weight + weight;
        numerator := numerator + weight * chosen_value / 2.0;
        pillars := jsonb_set(pillars, array[v_asset,pillar], to_jsonb(chosen_value), true);
      end if;
    end loop;

    coverage := jsonb_set(coverage, array[v_asset], to_jsonb(round(100.0 * covered_weight / total_weight, 1)), true);
    if covered_weight >= 50 then
      raw_scores := jsonb_set(raw_scores, array[v_asset], to_jsonb(round(numerator * 100.0 / covered_weight, 2)), true);
    else
      raw_scores := jsonb_set(raw_scores, array[v_asset], 'null'::jsonb, true);
    end if;
  end loop;

  usd_score := nullif(raw_scores->>'usd','')::numeric;
  eur_score := nullif(raw_scores->>'eur','')::numeric;
  gold_score := nullif(raw_scores->>'gold','')::numeric;
  gbp_score := nullif(raw_scores->>'gbp','')::numeric;
  jpy_score := nullif(raw_scores->>'jpy','')::numeric;

  eurusd_score := case when usd_score is not null and eur_score is not null then round((eur_score-usd_score)/2.0,2) end;
  gbpusd_score := case when usd_score is not null and gbp_score is not null then round((gbp_score-usd_score)/2.0,2) end;
  usdjpy_score := case when usd_score is not null and jpy_score is not null then round((usd_score-jpy_score)/2.0,2) end;

  coverage := coverage || jsonb_build_object(
    'xauusd', coverage->'gold',
    'eurusd', least(coalesce((coverage->>'eur')::numeric,0),coalesce((coverage->>'usd')::numeric,0)),
    'gbpusd', least(coalesce((coverage->>'gbp')::numeric,0),coalesce((coverage->>'usd')::numeric,0)),
    'usdjpy', least(coalesce((coverage->>'usd')::numeric,0),coalesce((coverage->>'jpy')::numeric,0))
  );

  scores := jsonb_build_object(
    'usd',usd_score,'eur',eur_score,'gold',gold_score,'gbp',gbp_score,'jpy',jpy_score,
    'xauusd',gold_score,'eurusd',eurusd_score,'gbpusd',gbpusd_score,'usdjpy',usdjpy_score
  );

  foreach symbol_name in array array['usd','eur','gold','gbp','jpy','xauusd','eurusd','gbpusd','usdjpy'] loop
    macro_100 := nullif(scores->>symbol_name,'')::numeric;
    pair_bias := case when macro_100 is null then 'UNAVAILABLE'
                      when macro_100 >= threshold then 'BULL'
                      when macro_100 <= -threshold then 'BEAR'
                      else 'NEUTRAL' end;
    biases := jsonb_set(biases,array[symbol_name],to_jsonb(pair_bias),true);
  end loop;

  valid_usd := coalesce((coverage->>'usd')::numeric,0) >= 50;
  valid_eur := coalesce((coverage->>'eur')::numeric,0) >= 50;
  valid_gold := coalesce((coverage->>'gold')::numeric,0) >= 50;
  valid_gbp := coalesce((coverage->>'gbp')::numeric,0) >= 50;
  valid_jpy := coalesce((coverage->>'jpy')::numeric,0) >= 50;
  valid_weight_coverage := (case when valid_usd then 1 else 0 end)
                         + (case when valid_eur then 1 else 0 end)
                         + (case when valid_gold then 1 else 0 end);
  if coalesce((coverage->>'usd')::numeric,0) >= 99.9
     and coalesce((coverage->>'eur')::numeric,0) >= 99.9
     and coalesce((coverage->>'gold')::numeric,0) >= 99.9 then
    quality := 'FULL';
  elsif valid_weight_coverage > 0 then
    quality := 'PARTIAL';
  elsif exists (select 1 from jsonb_each_text(coverage) e where e.key in ('usd','eur','gold') and e.value::numeric > 0) then
    quality := 'MINIMAL';
  end if;

  NEW.final_pillars := pillars;
  NEW.final_scores := scores;
  NEW.final_biases := biases;
  NEW.final_coverage_pct := coverage;
  NEW.final_quality := quality;
  NEW.source_health := coalesce(NEW.source_health,'{}'::jsonb) ||
    jsonb_build_object('db_fusion',jsonb_build_object(
      'status','computed','method','auto pillars + explicitly touched confirmed manual pillars',
      'manual_confirmed',manual_row.id is not null,
      'manual_report_date',manual_row.report_date,
      'macro_only_until_h4_technical_available',true,
      'computed_at',now_utc
    ));

  -- Keep the app's shared FONDA scores populated with the macro component only.
  -- Existing engine writes can later enrich the same rows with a real H4 technical score.
  for row_item in
    select * from (values
      ('XAUUSD',gold_score,coalesce((coverage->>'xauusd')::numeric,0)),
      ('EURUSD',eurusd_score,coalesce((coverage->>'eurusd')::numeric,0)),
      ('GBPUSD',gbpusd_score,coalesce((coverage->>'gbpusd')::numeric,0)),
      ('USDJPY',usdjpy_score,coalesce((coverage->>'usdjpy')::numeric,0))
    ) as v(symbol,score,coverage_pct)
  loop
    pair_coverage := row_item.coverage_pct;
    macro_100 := row_item.score;
    pair_quality := case when pair_coverage >= 99.9 then 'FULL'
                         when pair_coverage >= 50 then 'PARTIAL'
                         else 'NONE' end;
    pair_bias := case when macro_100 is null then 'UNAVAILABLE'
                      when macro_100/100.0 >= threshold/100.0 then 'BULL'
                      when macro_100/100.0 <= -threshold/100.0 then 'BEAR'
                      else 'NEUTRAL' end;

    insert into public.fonda_scores(
      user_id,account_id,source_bot,symbol,macro_score,technical_score,final_score,
      bias,macro_quality,fusion_quality,macro_coverage_pct,components,engine_version,created_at
    ) values (
      NEW.user_id,null,'FONDA-IMARA-UNIFIED',row_item.symbol,
      case when macro_100 is not null and pair_coverage >= 50 then round(macro_100/100.0,4) end,
      null,
      case when macro_100 is not null and pair_coverage >= 50 then round(macro_100/100.0,4) end,
      pair_bias,pair_quality,case when macro_100 is not null and pair_coverage >= 50 then 'PARTIAL' else 'NONE' end,round(pair_coverage,1),
      jsonb_build_object(
        'fusion',jsonb_build_object('macro_weight',0.60,'technical_weight',0.40,
          'policy','macro-only fallback; H4 technical score not available in this snapshot'),
        'macro',jsonb_build_object('score',case when macro_100 is not null then round(macro_100/100.0,4) end,
          'coverage_pct',round(pair_coverage,1),'quality',pair_quality,'engine',coalesce(NEW.engine_version,'unknown')),
        'technical',jsonb_build_object('score',null,'status','not_published'), 'gate_threshold',threshold
      ),
      'FONDA-IMARA-DB-FUSION-1.0',now_utc
    )
    on conflict (user_id,source_bot,symbol) do update set
      account_id=excluded.account_id,
      macro_score=excluded.macro_score,
      technical_score=case when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' then public.fonda_scores.technical_score else excluded.technical_score end,
      final_score=case
      when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' and public.fonda_scores.technical_score is not null and excluded.macro_score is not null
        then round(0.60*excluded.macro_score + 0.40*public.fonda_scores.technical_score,4)
      when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' and public.fonda_scores.technical_score is not null
        then public.fonda_scores.technical_score
      else excluded.final_score end,
      bias=case
      when (case
        when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' and public.fonda_scores.technical_score is not null and excluded.macro_score is not null then 0.60*excluded.macro_score + 0.40*public.fonda_scores.technical_score
        when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' and public.fonda_scores.technical_score is not null then public.fonda_scores.technical_score
        else excluded.final_score end) is null then 'UNAVAILABLE'
      when (case
        when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' and public.fonda_scores.technical_score is not null and excluded.macro_score is not null then 0.60*excluded.macro_score + 0.40*public.fonda_scores.technical_score
        when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' and public.fonda_scores.technical_score is not null then public.fonda_scores.technical_score
        else excluded.final_score end) >= (coalesce((excluded.components->>'gate_threshold')::numeric,30.0)/100.0) then 'BULL'
      when (case
        when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' and public.fonda_scores.technical_score is not null and excluded.macro_score is not null then 0.60*excluded.macro_score + 0.40*public.fonda_scores.technical_score
        when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' and public.fonda_scores.technical_score is not null then public.fonda_scores.technical_score
        else excluded.final_score end) <= -(coalesce((excluded.components->>'gate_threshold')::numeric,30.0)/100.0) then 'BEAR'
      else 'NEUTRAL' end,
      macro_quality=excluded.macro_quality,
      fusion_quality=case
      when excluded.macro_score is not null and public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' and public.fonda_scores.technical_score is not null then 'FULL'
      when excluded.macro_score is not null or (public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' and public.fonda_scores.technical_score is not null) then 'PARTIAL'
      else 'NONE' end,
      macro_coverage_pct=excluded.macro_coverage_pct,
      components=case
      when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%'
        then excluded.components || jsonb_build_object('technical',coalesce(public.fonda_scores.components->'technical',jsonb_build_object('score',public.fonda_scores.technical_score)))
      else excluded.components end,
      engine_version=case when public.fonda_scores.engine_version not like 'FONDA-IMARA-DB-FUSION-%' then public.fonda_scores.engine_version else excluded.engine_version end,
      created_at=excluded.created_at;
  end loop;

  return NEW;
end;
$function$


drop trigger if exists trg_fonda_rebuild_final_snapshot on public.fonda_auto;
create trigger trg_fonda_rebuild_final_snapshot
before insert or update of auto_pillars, user_id, gate_threshold, gate_enabled
on public.fonda_auto
for each row execute function public.fonda_rebuild_final_snapshot();
