"""Recalculate references at recoverable saved-answer station/date parameters.

Only parameter metadata is recovered from old outputs. Their numeric answers are
never used as reference values. Unrecoverable scopes remain explicitly unavailable.
"""
import argparse
import csv
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import shutil
from zoneinfo import ZoneInfo

import pandas as pd

from ai_drought_agent.app.evaluation.answer_metrics import local_response_path, read_evidence
from ai_drought_agent.app.evaluation.reference_answers import (
    ReferenceCalculator, clean, dry_spell, figure_for, normalize, progress, rolling_start,
    save_json, standardized_rainfall, window_stats,
)


def normalized(text):
    return re.sub('[\u2010-\u2015\u2212]','-',str(text)).replace('*','')


def unwrap(value):
    if isinstance(value,str):
        try:
            parsed=json.loads(value)
        except ValueError:
            return value
        return unwrap(parsed) if not isinstance(parsed,str) or parsed!=value else parsed
    if isinstance(value,list):
        return [unwrap(item.get('text')) if isinstance(item,dict) and item.get('type')=='text' else unwrap(item) for item in value]
    if isinstance(value,dict):
        return {key:unwrap(item) for key,item in value.items()}
    return value


def local_day(value, exclusive=False):
    text=str(value)
    if 'T' in text or ' ' in text:
        point=datetime.fromisoformat(text.replace('Z','+00:00'))
        if point.tzinfo is None:raise ValueError('Cannot infer timezone for a saved datetime bound.')
        if exclusive:point-=timedelta(microseconds=1)
        return point.astimezone(ZoneInfo('Pacific/Pago_Pago')).date()
    day=date.fromisoformat(text[:10])
    return day-timedelta(days=1) if exclusive else day


def recover_parameters(row,response,evidence,known_codes):
    specs=[]
    def add(spec):
        if spec['start']>spec['end']:return
        signature=(spec['kind'],tuple(spec['station_codes']),spec.get('variable'),spec['start'],spec['end'],
                   spec.get('months'),spec.get('target_scope'),spec.get('threshold_mm'))
        if signature not in {s['_signature'] for s in specs}:
            specs.append({**spec,'_signature':signature})
    for item in evidence:
        tool=item['tool']
        if tool in {'list_stations','list_variables','station_resolver','get_data_availability','get_latest_observation','get_extrema'}:continue
        decoded=unwrap(item['output'])
        def visit(value,inherited):
            if isinstance(value,list):
                for child in value:visit(child,inherited)
                return
            if not isinstance(value,dict):return
            scope=dict(inherited)
            if value.get('station_codes'):scope.update(codes=value['station_codes'],target_scope='area' if tool=='calculate_area_drought' else 'station')
            if value.get('station_code'):scope.update(codes=[value['station_code']],target_scope='station')
            if value.get('variable_code'):scope['variable']=value['variable_code']
            if value.get('minimum_historical_windows') is not None:scope['source_minimum_windows']=value['minimum_historical_windows']
            if value.get('baseline_start_year') is not None:scope['baseline_start_year']=value['baseline_start_year']
            if value.get('baseline_end_year') is not None:scope['baseline_end_year']=value['baseline_end_year']
            if value.get('aggregation'):scope['aggregation']=value['aggregation']
            if value.get('rows') and isinstance(value['rows'],list):
                scope.setdefault('codes',list(dict.fromkeys(r['station_code'] for r in value['rows'] if isinstance(r,dict) and r.get('station_code'))))
                variables={r.get('variable_code') for r in value['rows'] if isinstance(r,dict)}-{None}
                if len(variables)==1:scope.setdefault('variable',next(iter(variables)))
            if value.get('samples'):
                scope['codes']=[s['station_code'] for s in value['samples'] if s.get('station_code')]
                variables={r.get('variable_code') for s in value['samples'] for r in s.get('rows',[])}-{None}
                if len(variables)==1:scope['variable']=next(iter(variables))
            start=value.get('start_date',value.get('start'));end=value.get('end_date',value.get('end'))
            if start is not None and end is not None:
                kind='spi' if 'timescale_months' in value else 'dry_spell' if 'threshold_mm' in value else 'historical' if 'percentile' in value else 'period'
                codes=scope.get('codes',[])
                variable='precipitation' if kind in {'spi','dry_spell','historical'} or tool=='compare_station_rainfall' else scope.get('variable')
                try:
                    lower=local_day(start);upper=local_day(end,exclusive=tool in {'get_observation_samples','get_observation_sample'})
                    add({'kind':'timestamp_query' if tool in {'get_observation_samples','get_observation_sample'} else kind,
                         'station_codes':codes,'variable':variable,'start':lower,'end':upper,
                         'timestamp_start':str(start) if tool in {'get_observation_samples','get_observation_sample'} else None,
                         'timestamp_end_exclusive':str(end) if tool in {'get_observation_samples','get_observation_sample'} else None,
                         'target_scope':scope.get('target_scope','station'),
                         'months':value.get('timescale_months'),'threshold_mm':value.get('threshold_mm',1.),
                         'source_aggregation':scope.get('aggregation'),'source_comparison_basis':value.get('comparison_basis'),
                         'parameter_source':'captured_tool_result','tool':tool,
                         'source_minimum_windows':scope.get('source_minimum_windows'),
                         'baseline_start_year':scope.get('baseline_start_year',1991),'baseline_end_year':scope.get('baseline_end_year',2020)})
                except (ValueError,TypeError):pass
            for child in value.values():visit(child,scope)
        visit(decoded,{})
    visual=response.get('structured_answers',{}).get('visualization_answer',{})
    if visual.get('start_date') and visual.get('end_date') and visual.get('station_code'):
        for label in visual.get('variables',[]):
            variable=variable_from_text(label)
            if variable:
                add({'kind':'chart_series','station_codes':[visual['station_code']],'variable':variable,
                     'start':local_day(visual['start_date']),'end':local_day(visual['end_date']),
                     'parameter_source':'saved_visualization_metadata','tool':'visualization_answer'})
    # Preserve explicitly labelled table ranges, including different dates per station.
    analysis=response.get('structured_answers',{}).get('analysis_answer',{})
    answer=normalized(row['answer'])
    for table in [analysis.get('detail_table',{}),analysis.get('summary_table',{})]:
        columns=table.get('columns',[]);keys=[re.sub('[^a-z0-9]','',str(c).lower()) for c in columns]
        station_index=next((i for i,key in enumerate(keys) if key in {'station','stationcode'}),None)
        start_index=next((i for i,key in enumerate(keys) if key in {'periodstart','startdateanalysis','datarangestart'}),None)
        end_index=next((i for i,key in enumerate(keys) if key in {'periodend','enddateanalysis','datarangeend'}),None)
        if start_index is None or end_index is None:continue
        for values in table.get('rows',[]):
            code=(resolve_code(values[station_index],known_codes) or str(values[station_index])) if station_index is not None else None
            try:
                end_text=str(values[end_index]);exclusive=bool(re.search(re.escape(end_text)+r'.{0,45}exclusive',answer,re.I|re.S))
                add({'kind':'period','station_codes':[code] if code else [],'variable':variable_from_text(row['question']),
                     'start':local_day(values[start_index]),'end':local_day(values[end_index],exclusive),
                     'parameter_source':'answer_table_reported_range','tool':'answer_table'})
            except (TypeError,ValueError,IndexError):continue
    if not specs:
        ranges=list(re.finditer(r'((?:19|20)\d{2}-\d{2}-\d{2})\s*(?:to|through|until|-)\s*((?:19|20)\d{2}-\d{2}-\d{2})',answer,re.I))
        unique={(m.group(1),m.group(2)) for m in ranges}
        if len(unique)==1:
            match=ranges[0]
            selected=[]
            for table in [analysis.get('summary_table',{}),analysis.get('detail_table',{})]:
                columns=table.get('columns',[])
                index=next((i for i,c in enumerate(columns) if re.sub('[^a-z]','',str(c).lower()) in {'station','stationcode'}),None)
                if index is not None:
                    selected += [resolve_code(v[index],known_codes) for v in table.get('rows',[]) if len(v)>index]
            selected=sorted({code for code in selected if code})
            exclusive='exclusive' in answer[match.end():match.end()+45].lower()
            add({'kind':'period','station_codes':selected,'variable':variable_from_text(row['question']),
                 'start':local_day(match.group(1)),'end':local_day(match.group(2),exclusive),
                 'parameter_source':'answer_reported_range','tool':'answer_text'})
    return [{k:v for k,v in spec.items() if k!='_signature'} for spec in specs]


def variable_from_text(text):
    value=str(text).lower()
    for terms,code in [(('rain','precipitation'),'precipitation'),(('soil moisture','soil'),'soil_moisture'),
                       (('humidity',),'relative_humidity'),(('temperature','air temp'),'air_temp'),
                       (('solar','sunny'),'solar_radiation'),(('river','stream'),'stream_stage')]:
        if any(term in value for term in terms):return code
    return None


def resolve_code(value,known_codes):
    value=str(value).strip().casefold()
    return next((code for code in known_codes if value in {code.casefold(),re.sub(r'\s+(uh|wrcc)$','',code.casefold())}),None)


def recalculate(spec,calculator):
    codes=tuple(spec['station_codes']);variable=spec.get('variable')
    missing=sorted(set(codes)-set(calculator.all_codes))
    if not codes or not variable or not set(codes)-set(missing):
        return {'status':'parameters_or_station_data_unavailable','missing_station_codes':missing}
    if spec.get('target_scope')=='area' and missing:
        return {'status':'area_station_pool_unavailable','missing_station_codes':missing,
                'reason':'An area aggregate cannot be reproduced by silently dropping a requested station.'}
    if spec['kind'] in {'spi','historical'} and (spec.get('baseline_start_year',1991),spec.get('baseline_end_year',2020))!=(1991,2020):
        return {'status':'unsupported_historical_baseline','reason':'Do not silently replace the saved baseline years.'}
    start,end=spec['start'],spec['end'];kind=spec['kind'];rows=[]
    codes=tuple(code for code in codes if code not in missing)
    if kind=='timestamp_query':
        raw=calculator.raw_snapshot
        instants=pd.to_datetime(raw.observed_at,utc=True,format='mixed')
        lower,upper=pd.Timestamp(spec['timestamp_start']),pd.Timestamp(spec['timestamp_end_exclusive'])
        selected=raw[raw.station_code.isin(codes) & raw.variable_code.eq(variable) & instants.ge(lower) & instants.lt(upper)]
        frame,_=normalize(selected)
        return {'status':'computed_partial' if missing else 'computed','missing_station_codes':missing,
                'date_semantics':'original observed_at start-inclusive/end-exclusive query; no invented local-day coverage denominator',
                'rows':[{'station_code':code,'recorded_daily_keys':len(group),'available_sum':group.value.sum(min_count=1),
                         'available_mean':group.value.mean(),'minimum':group.value.min(),'maximum':group.value.max(),
                         'first_recorded_local_date':group.day.min().date() if len(group) else None,
                         'last_recorded_local_date':group.day.max().date() if len(group) else None}
                        for code in codes for group in [frame[frame.station_code.eq(code)]]],
                'partial_historical_day_state_verified':False}
    selected_codes=('island',) if spec.get('target_scope')=='area' else codes
    for code in selected_codes:
        series=calculator.area(codes) if code=='island' else calculator.series(code,variable)
        if kind=='dry_spell':
            qualified=calculator.area(codes,True) if code=='island' else calculator.series(code,qualifying=True)
            value=dry_spell(qualified,start,end,spec['threshold_mm'])
        elif kind=='spi':
            if rolling_start(end,int(spec['months']))!=start:
                return {'status':'unsupported_spi_window','reason':'Recovered SPI dates are not a matching rolling/calendar window.'}
            value=standardized_rainfall(series,end,int(spec['months']))
            value.pop('baseline_windows',None)  # Frozen input snapshot preserves reproducibility without bloating grading context.
        elif kind=='historical':
            value=window_stats(series,start,end)
            months=(end.year-start.year)*12+end.month-start.month+1
            calendar_window=rolling_start(end,months)==start
            samples=[]
            for year in range(1991,2021):
                try:historical_end=end.replace(year=year)
                except ValueError:continue
                historical_start=rolling_start(historical_end,months) if calendar_window else historical_end-(end-start)
                stats=window_stats(series,historical_start,historical_end)
                if stats['available_daily_mean'] is not None:samples.append(stats['available_daily_mean'])
            score=value['available_daily_mean']
            normal=sum(samples)/len(samples) if samples else None
            value.update(historical_windows=len(samples),historical_mean_daily_mm=normal,
                percentile=100*sum(sample<=score for sample in samples)/len(samples) if samples and score is not None else None,
                percent_of_normal=100*score/normal if score is not None and normal else None,
                comparison_basis='mean_available_daily_rainfall',provisional=True,
                historical_policy_verified=spec.get('source_comparison_basis')=='mean_available_daily_rainfall')
        elif kind=='chart_series':
            value={'points':[{'date':day.date(),'value':number} for day,number in series.reindex(pd.date_range(start,end)).items()],
                   'coverage':window_stats(series,start,end),'unit':calculator.unit(code,variable)}
        else:
            value=window_stats(series,start,end)
            if variable=='precipitation':
                recorded=series.loc[str(start):str(end)]
                peak=recorded.max() if len(recorded) else None
                value.update(rainy_days_ge_1mm=int((recorded>=1).sum()),dry_days_lt_1mm=int((recorded<1).sum()),
                    maximum_dates=[day.date() for day in recorded.index[recorded.eq(peak)]] if peak is not None else [],
                    largest_day_share_pct=100*peak/value['available_sum'] if value['available_sum'] else None)
        rows.append({'station_code':code,**value})
    result={'status':'computed_partial' if missing else 'computed','missing_station_codes':missing,
            'rows':rows,'data_through_exclusive':calculator.as_of,
            'query_extends_after_saved_run':end>=calculator.as_of}
    if kind=='spi':
        result['policy_note']='Reference retains the current provisional available-day mean policy; historical complete-window SPI is not silently substituted.'
        result['historical_policy_matches']=spec.get('source_minimum_windows') in {None,2}
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--answers',type=Path,required=True)
    parser.add_argument('--references',type=Path,required=True,help='Existing 75-reference directory with its frozen snapshot')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(argv)
    source=args.references/'snapshot'
    metadata=json.loads((source/'snapshot.json').read_text())
    for name,expected in metadata['file_hashes'].items():
        if hashlib.sha256((source/name).read_bytes()).hexdigest()!=expected:raise ValueError(f'Snapshot checksum mismatch: {name}')
    raw=pd.read_csv(source/'observations.csv.gz',converters={'value':float,'completeness_pct':lambda v:float(v) if v else float('nan')})
    stations=json.loads((source/'stations.json').read_text());known=[s['code'] for s in stations]
    with args.answers.open(encoding='utf-8-sig',newline='') as stream:answers={int(r['question_id']):r for r in csv.DictReader(stream)}
    args.output.mkdir(parents=True,exist_ok=False)
    shutil.copytree(source,args.output/'snapshot')
    artifacts=args.output/'artifacts';artifacts.mkdir()
    results=[];calculators={};progress('Date match',0,75)
    for position,identifier in enumerate(range(26,101),1):
        reference=json.loads((args.references/f'q{identifier}.json').read_text(encoding='utf-8'))
        row=answers[identifier];path=local_response_path(row,args.answers.parent)
        if reference['question']!=row['question']:raise ValueError(f'Saved question differs from reference at Q{identifier}.')
        response=json.loads(path.read_text(encoding='utf-8'))
        run_day=datetime.fromisoformat(row['finished_at']).astimezone(ZoneInfo('Pacific/Pago_Pago')).date()
        if run_day not in calculators:
            calculators[run_day]=ReferenceCalculator(raw,stations,run_day,metadata)
            calculators[run_day].raw_snapshot=raw[pd.to_datetime(raw.local_date)<pd.Timestamp(run_day)]
        calculator=calculators[run_day]
        evidence=read_evidence(path.with_name('evidence.jsonl'))
        specs=recover_parameters(row,response,evidence,known)
        computations=[{'parameters':spec,'reference':recalculate(spec,calculator)} for spec in specs]
        meaningful=[c for c in computations if c['reference']['status'].startswith('computed')]
        independent=reference['reference_status']!='computed' or identifier==67
        status=('parameter_aligned_partial' if any(c['reference']['status']!='computed' for c in computations) else 'parameter_aligned') if meaningful else 'date_independent' if independent else 'parameters_unavailable'
        output={'question_id':identifier,'category':row['category'],'question':row['question'],
                'alignment_status':status,'original_finished_at':row['finished_at'],'effective_data_cutoff_exclusive':run_day,
                'snapshot_captured_at':metadata['captured_at'],'historical_snapshot_verified':False,
                'reference_calculations':computations,'date_independent_reference':reference['reference_answer'] if independent else None,
                'saved_visualization':response.get('structured_answers',{}).get('visualization_answer'),
                'limitations':['Parameters are recovered from captured tool metadata or explicitly reported ranges, never from first/last observed dates.',
                               'Original historical database state is unavailable; later backfills can still change values.',
                               'Reported query reproduction does not excuse wrong station selection or a wrong requested period.'],
                'source_response_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        output['artifacts']=[]
        for computation in meaningful:
            spec=computation['parameters']
            if spec['kind']!='chart_series':continue
            for station in computation['reference']['rows']:
                data={'kind':'line','rows':station['points'],'x':'date','y':'value','series':None,
                      'axis_labels':{'x':'Recorded local date','y':f'{spec["variable"]} ({station["unit"]})'}}
                chart=figure_for(data)
                chart.update_layout(title=f'Q{identifier}: recovered {station["station_code"]} scope, {spec["start"]} to {spec["end"]}')
                name=re.sub('[^A-Za-z0-9_-]','-',f'q{identifier}-{station["station_code"]}-{spec["variable"]}')
                chart.write_json(artifacts/f'{name}.plotly.json')
                chart.write_html(artifacts/f'{name}.html',include_plotlyjs='directory',auto_open=False)
                pd.DataFrame(clean(station['points'])).to_csv(artifacts/f'{name}.csv',index=False)
                output['artifacts'] += [f'artifacts/{name}{suffix}' for suffix in ['.plotly.json','.html','.csv']]
        output.update(human_reviewed=False,reference_status=status,
                      reference_answer=reference['reference_answer'] if independent and not meaningful else {'calculations':computations})
        if identifier==27 and meaningful:
            matching=next((c['parameters'] for c in meaningful if c['parameters']['kind']=='period'),None)
            if matching:
                full_rows=[{'station_code':code,**window_stats(calculator.series(code),matching['start'],matching['end'])} for code in calculator.active]
                output['reference_answer'].update(rows=full_rows,reported_query_station_codes=matching['station_codes'],
                    expected_full_network_station_codes=calculator.active)
        if identifier==94 and (output['saved_visualization'] or {}).get('station_code')=='Afono Uh':
            output['request_violation']='Returned Afono chart despite request to hide Afono. Recalculated chart data is not an endorsement of that selection.'
        save_json(args.output/f'q{identifier}.json',output)
        (args.output/f'q{identifier}.txt').write_text(row['question']+'\n\n'+json.dumps(clean(output),indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
        results.append(output);progress('Date match',position,75,f'Q{identifier}: {status}')
    records=[]
    for result in results:
        for calculation in result['reference_calculations']:
            for code in calculation['parameters']['station_codes'] or [None]:
                spec=calculation['parameters']
                records.append({'question_id':result['question_id'],'station_code':code,'variable':spec['variable'],
                    'start_inclusive':spec['start'],'end_inclusive':spec['end'],'kind':spec['kind'],
                    'timestamp_start':spec.get('timestamp_start'),'timestamp_end_exclusive':spec.get('timestamp_end_exclusive'),
                    'parameter_source':spec['parameter_source'],
                    'calculation_status':'station_unavailable' if code in calculation['reference'].get('missing_station_codes',[]) else calculation['reference']['status']})
    pd.DataFrame(clean(records)).to_csv(args.output/'station-date-ranges.csv',index=False)
    pd.DataFrame([{'question_id':r['question_id'],'question':r['question'],'alignment_status':r['alignment_status'],
                  'data_cutoff_exclusive':r['effective_data_cutoff_exclusive'],'historical_snapshot_verified':False,
                  'reference_answer':json.dumps(clean(r['reference_answer']),ensure_ascii=False),'reference_json':f'q{r["question_id"]}.json'}
                 for r in results]).to_csv(args.output/'reference-answers.csv',index=False)
    from collections import Counter
    counts=dict(Counter(r['alignment_status'] for r in results))
    save_json(args.output/'manifest.json',{'version':'saved-answer-date-alignment-v1','statuses':counts,'question_count':75,
        'station_range_rows':len(records),'llm_calls':0,'database_queries':0,
        'source_answers_sha256':hashlib.sha256(args.answers.read_bytes()).hexdigest(),
        'source_snapshot_sha256':hashlib.sha256((source/'observations.csv.gz').read_bytes()).hexdigest(),
        'historical_snapshot_verified':False})
    unusual_offsets=[]
    for result in results:
        for computation in result['reference_calculations']:
            spec=computation['parameters']
            if spec.get('timestamp_start'):
                offset=int(datetime.fromisoformat(spec['timestamp_start'].replace('Z','+00:00')).utcoffset().total_seconds()/60)
                if offset not in {-660,0}:unusual_offsets.append({'question_id':result['question_id'],'offset_minutes':offset,'timestamp':spec['timestamp_start']})
    save_json(args.output/'timezone-audit.json',unusual_offsets)
    lines=['# Saved-answer date-aligned references','',f'Processed 75 questions. Status counts: {counts}.',
           '',f'Saved {len(records)} station/range rows in station-date-ranges.csv. No LLM calls or live database queries.',
           '','Date-only bounds are inclusive; timestamp queries preserve their original start-inclusive/end-exclusive offsets.',
           '','An original query extending past its run date is flagged; only completed local days before that run date are used.',
           '','Missing/excluded stations are explicit. Area means are not computed by silently removing requested stations.',
           '','SPI retains the current provisional available-day policy; differences from the older complete-window policy are flagged.',
           '','The November 29 captured input snapshot cannot prove the exact historical database state on November 27.',
           '',f'Unusual timestamp offsets requiring review: {unusual_offsets}.',
           '','## Per-question status','', '| Q | Status | Recovered ranges |', '| --- | --- | ---: |']
    lines += [f'| {r["question_id"]} | {r["alignment_status"]} | {len(r["reference_calculations"])} |' for r in results]
    (args.output/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps(counts),flush=True)
    return 0
