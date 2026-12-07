from datetime import date

import pandas as pd
import pytest

from ai_drought_agent.app.evaluation.reference_alignment import local_day, recalculate, recover_parameters
from ai_drought_agent.app.evaluation.reference_answers import ReferenceCalculator


@pytest.fixture
def calculator():
    raw=pd.DataFrame([{'station_code':code,'variable_code':'precipitation','unit':'mm','local_date':day,
        'observed_at':f'{day}T12:00:00Z','value':value,'quality_flag':'valid','completeness_pct':100}
        for code,day,value in [('A','2026-11-16',2.),('A','2026-11-17',3.),('B','2026-11-16',6.)]])
    stations=[{'code':code,'status':'active','category':'weather'} for code in ['A','B']]
    result=ReferenceCalculator(raw,stations,date(2026,11,27));result.raw_snapshot=raw
    return result


def test_exclusive_datetime_bounds_preserve_local_semantics():
    assert local_day('2026-11-01T00:00:00-11:00',exclusive=True)==date(2026,10,31)
    assert local_day('2026-12-01',exclusive=True)==date(2026,11,30)
    with pytest.raises(ValueError,match='timezone'):local_day('2026-11-01T00:00:00')


def test_chart_metadata_not_observed_date_bounds_controls_alignment():
    response={'structured_answers':{'visualization_answer':{'station_code':'A','start_date':'2026-10-28',
        'end_date':'2026-11-26','variables':['Precipitation (mm)']}}}
    evidence=[{'tool':'get_data_availability','output':{'rows':[{'station_code':'A','first_date':'1958-01-01','last_date':'2026-11-20'}]}}]
    specs=recover_parameters({'answer':'Chart.','question':'Plot rainfall.'},response,evidence,['A'])
    assert len(specs)==1 and specs[0]['start']==date(2026,10,28) and specs[0]['end']==date(2026,11,26)
    assert specs[0]['parameter_source']=='saved_visualization_metadata'


def test_table_end_exclusive_and_station_specific_ranges():
    response={'structured_answers':{'analysis_answer':{'detail_table':{
        'columns':['Station','Period Start','Period End'],
        'rows':[['A','2026-11-01','2026-12-01'],['B','2026-10-01','2026-11-01']]}}}}
    row={'answer':'2026-11-01 to 2026-12-01 (exclusive). 2026-10-01 to 2026-11-01 (exclusive).','question':'Compare rainfall.'}
    specs=recover_parameters(row,response,[],['A','B'])
    assert [(s['station_codes'],s['end']) for s in specs]==[(['A'],date(2026,11,30)),(['B'],date(2026,10,31))]


def test_reference_recomputes_numbers_instead_of_copying_saved_result(calculator):
    evidence=[{'tool':'compare_station_rainfall','output':{'start_date':'2026-11-16','end_date':'2026-11-22',
              'rows':[{'station_code':'A','rainfall_mm':999999}]}}]
    spec=recover_parameters({'answer':'Comparison.','question':'Rainfall?'},{},evidence,['A','B'])[0]
    result=recalculate(spec,calculator)
    assert result['rows'][0]['available_sum']==5.
    assert result['rows'][0]['expected_days']==7


def test_area_scope_is_an_average_not_separate_station_totals(calculator):
    evidence=[{'tool':'calculate_area_drought','output':{'station_codes':['A','B'],'historical_comparison':{
        'start_date':'2026-11-16','end_date':'2026-11-17','percentile':999}}}]
    spec=recover_parameters({'answer':'Area.','question':'Drought?'},{},evidence,['A','B'])[0]
    result=recalculate(spec,calculator)
    assert result['rows'][0]['station_code']=='island'
    assert result['rows'][0]['available_sum']==7.  # (2+6)/2 + 3


def test_timestamp_query_uses_observed_at_bounds_not_first_last_rows(calculator):
    evidence=[{'tool':'get_observation_samples','output':{'start':'2026-11-16T00:00:00Z','end':'2026-11-17T00:00:00Z',
        'samples':[{'station_code':'A','rows':[{'variable_code':'precipitation'}]}]}}]
    spec=recover_parameters({'answer':'Samples.','question':'Rainfall?'},{},evidence,['A','B'])[0]
    result=recalculate(spec,calculator)
    assert result['rows'][0]['available_sum']==2.
    assert spec['kind']=='timestamp_query'


def test_unknown_parameters_are_not_fabricated():
    assert recover_parameters({'question':'Plot temperature against humidity.','answer':'Unknown station.'},
        {'structured_answers':{'visualization_answer':{'reason':'UNKNOWN'}}},[],['A'])==[]


def test_missing_station_does_not_block_other_stations_or_change_area_pool(calculator):
    spec={'kind':'period','station_codes':['A','Excluded'],'variable':'precipitation',
          'start':date(2026,11,16),'end':date(2026,11,22),'target_scope':'station'}
    result=recalculate(spec,calculator)
    assert result['status']=='computed_partial' and result['rows'][0]['available_sum']==5
    assert result['missing_station_codes']==['Excluded']
    spec['target_scope']='area'
    assert recalculate(spec,calculator)['status']=='area_station_pool_unavailable'
