from datetime import date
import json

import pandas as pd
import pytest

from ai_drought_agent.app.evaluation.reference_answers import (
    ROOT, ReferenceCalculator, assessment_date, clean, dry_spell, figure_for, main, normalize, save_json,
    rolling_start, standardized_rainfall, window_stats,
)


def raw_rows(entries):
    return pd.DataFrame([{'station_code':station,'variable_code':variable,'local_date':day,
        'observed_at':str(day),'value':value,'unit':unit,'quality_flag':quality,'completeness_pct':50 if quality=='partial' else 100}
        for station,variable,day,value,unit,quality in entries])


@pytest.fixture
def calculator():
    raw=raw_rows([
        ('Aasu Uh','precipitation',date(2026,11,26),0,'mm','valid'),
        ('Aasu Uh','precipitation',date(2026,11,27),10,'mm','partial'),
        ('Aasu Uh','precipitation',date(2026,11,28),20,'mm','valid'),
        ('Afono Uh','precipitation',date(2026,11,26),20,'mm','valid'),
        ('Afono Uh','precipitation',date(2026,11,28),40,'mm','valid'),
        ('Poloa Uh','precipitation',date(2026,11,28),0,'mm','valid'),
    ])
    stations=[{'code':code,'status':'active','category':'weather','name':code,'latitude':-14.3,'longitude':-170.7}
              for code in ['Aasu Uh','Afono Uh','Poloa Uh']]
    return ReferenceCalculator(raw,stations,date(2026,11,29))


def test_plan_covers_all_75_questions_and_uses_matching_text():
    plan=json.loads((ROOT/'configs/reference-cases-v1.json').read_text(encoding='utf-8'))
    bank=pd.read_csv(ROOT/'system-test-questions-200.csv').set_index('question_id')
    assert sorted(c['question_id'] for c in plan['cases'])==list(range(26,101))
    for case in plan['cases']:
        assert case['question']==bank.loc[case['question_id'],'question']
        assert case['expected_behavior']
    assert sum(c['status']=='compute' for c in plan['cases'])==69


def test_daily_normalization_units_duplicates_and_conflicts():
    entries=[('A','precipitation',date(2026,1,1),1,'in','valid')]*2
    entries += [('A','precipitation',date(2026,1,2),1,'mm','valid'),
                ('A','precipitation',date(2026,1,2),2,'mm','valid'),
                ('A','precipitation',date(2026,1,3),-1,'mm','valid'),
                ('A','air_temp',date(2026,1,1),68,'F','valid')]
    frame,diagnostics=normalize(raw_rows(entries))
    assert len(frame)==2
    assert frame.loc[frame.variable_code=='precipitation','value'].item()==pytest.approx(25.4)
    assert frame.loc[frame.variable_code=='air_temp','value'].item()==pytest.approx(20)
    assert diagnostics=={'conflicting_daily_keys_omitted':1,'negative_rain_rows_omitted':1}


def test_missing_days_are_not_zero_and_partial_days_remain_labeled(calculator):
    stats=window_stats(calculator.series('Afono Uh'),date(2026,11,26),date(2026,11,28))
    assert stats['observed_days']==2 and stats['missing_days']==1
    assert stats['available_daily_mean']==30 and stats['coverage_pct']==pytest.approx(200/3)
    assert calculator.area().loc['2026-11-26']==10
    assert calculator.area().loc['2026-11-27']==10
    assert pd.isna(calculator.area(qualifying=True).get(pd.Timestamp('2026-11-27')))
    assert calculator.area().loc['2026-11-28']==20


def test_dry_spells_break_at_missing_days_and_threshold():
    series=pd.Series([0,.5,0,1.],index=pd.to_datetime(['2026-01-01','2026-01-02','2026-01-04','2026-01-05']))
    result=dry_spell(series,date(2026,1,1),date(2026,1,5))
    assert result['longest_confirmed_days']==2 and result['missing_days']==1


def test_assessment_and_calendar_month_windows():
    assert assessment_date(date(2026,11,29))==date(2026,11,24)
    assert assessment_date(date(2026,11,24))==date(2026,11,17)  # midnight local precedes 12 UTC cutoff
    assert rolling_start(date(2026,11,23),3)==date(2026,8,24)
    assert rolling_start(date(2024,3,30),1)==date(2024,2,29)


def test_constant_or_missing_spi_does_not_invent_a_fit():
    days=pd.to_datetime(['1991-11-01','1992-11-01','2026-11-01'])
    values=pd.Series([10.,10.,10.],index=days)
    result=standardized_rainfall(values,date(2026,11,23),3)
    assert result['spi'] is None and result['status']=='fit_unavailable'
    assert result['percentile']==100
    assert result['historical_windows']==2
    assert result['coverage_pct']<2


def test_available_spi_is_monotone_and_percentile_uses_matched_samples():
    scores=[]
    for observed in [5.,20.,40.]:
        series=pd.Series([10.,30.,observed],index=pd.to_datetime(['1991-11-01','1992-11-01','2026-11-01']))
        result=standardized_rainfall(series,date(2026,11,23),3)
        assert result['status']=='provisional' and result['historical_windows']==2
        scores.append(result)
    assert scores[0]['spi']<scores[1]['spi']<scores[2]['spi']
    assert [r['percentile'] for r in scores]==[0.,50.,100.]


def test_followup_charts_preserve_data_and_remove_only_requested_station(calculator):
    original=calculator.visual_data(77)
    hidden=calculator.visual_data(94)
    assert clean(hidden['rows'])==clean([r for r in original['rows'] if r['station_code']!='Afono Uh'])
    monochrome=calculator.visual_data(99)
    assert clean(monochrome['rows'])==clean(original['rows'])
    figure=figure_for(monochrome)
    assert all(t.line.color=='black' for t in figure.data)
    assert len({t.line.dash for t in figure.data})==3
    table=calculator.visual_data(96)
    assert clean(table['rows'])==clean(calculator.visual_data(76)['rows'])
    assert figure_for(table).data[0].type=='table'


def test_calendar_histogram_and_monthly_gaps_are_explicit(calculator):
    calendar=figure_for(calculator.visual_data(90))
    assert calendar.data[0].type=='heatmap' and len(calendar.data[0].z)==7
    histogram=calculator.visual_data(84)
    assert sum(r['count'] for r in histogram['rows'])==3
    assert histogram['rows'][0]['bin_left_mm']==0
    series=pd.Series([1.,3.],index=pd.to_datetime(['2026-01-01','2026-03-01']))
    monthly=calculator.monthly(series,date(2026,1,1),date(2026,3,31))
    assert monthly[1]['month']=='2026-02' and monthly[1]['available_sum'] is None


def test_all_computable_cases_dispatch_without_llm_or_database(calculator):
    plan=json.loads((ROOT/'configs/reference-cases-v1.json').read_text(encoding='utf-8'))
    for case in plan['cases']:
        identifier=case['question_id']
        if case['status']!='compute':continue
        facts=calculator.analytics(identifier) if identifier<51 else calculator.drought_answer(identifier) if identifier<76 else calculator.visual_data(identifier)
        assert isinstance(facts,dict),identifier
        if identifier>=76:
            assert isinstance(figure_for(facts).to_plotly_json(),dict),identifier


def test_cli_replays_snapshot_exports_answers_and_checks_hashes(tmp_path,calculator,monkeypatch,capsys):
    import hashlib
    from ai_drought_agent.app.evaluation import reference_answers
    snapshot=tmp_path/'snapshot';snapshot.mkdir()
    raw=raw_rows([('Aasu Uh','precipitation',date(2026,11,28),10.,'mm','valid')])
    raw.to_csv(snapshot/'observations.csv.gz',index=False,compression='gzip')
    save_json(snapshot/'stations.json',calculator.stations)
    metadata={'as_of':'2026-11-29','source_cadences_seconds':[86400],
              'file_hashes':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in snapshot.iterdir()}}
    save_json(snapshot/'snapshot.json',metadata)
    monkeypatch.setattr(reference_answers,'read_snapshot',lambda *_:pytest.fail('Replay must not read the database'))
    output=tmp_path/'results'
    assert main(['--as-of','2026-11-29','--snapshot',str(snapshot),'--output',str(output),'--ids','26','40','76','94'])==0
    manifest=json.loads((output/'manifest.json').read_text())
    assert manifest['question_count']==4 and manifest['llm_calls']==0
    assert manifest['statuses']=={'computed':3,'requires_subdaily_data':1}
    assert len(pd.read_csv(output/'agent-prompts.csv'))==4
    assert (output/'q26.txt').is_file() and (output/'artifacts/q76.plotly.json').is_file()
    assert (output/'artifacts/q76.html').is_file() and (output/'artifacts/plotly.min.js').is_file()
    assert '4/4 100.0%' in capsys.readouterr().out
    (snapshot/'stations.json').write_text('[]')
    with pytest.raises(ValueError,match='checksum mismatch'):
        main(['--as-of','2026-11-29','--snapshot',str(snapshot),'--output',str(tmp_path/'tampered'),'--ids','26'])
