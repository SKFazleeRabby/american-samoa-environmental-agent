import pytest

from ai_drought_agent.app.evaluation.reference_smoke import (
    CheckedCriterion, conditional_numeric_agreement, criterion_score, main, reference_scope, smoke_findings, summary,
)


def test_numeric_accuracy_never_inferred_from_unmatched_scenarios():
    for identifier in [26,27,52,76,82,94,100]:
        assert reference_scope(identifier,{})['comparable'] is False
    assert reference_scope(44,{})['type']=='clarification_behavior'
    assert reference_scope(67,{})['type']=='policy'


def test_reference_criteria_validate_complete_unique_indices():
    checks=[CheckedCriterion(criterion_index=i,satisfied=value,reason='test') for i,value in enumerate([True,False,True])]
    assert criterion_score(checks,3)==pytest.approx(2/3)
    with pytest.raises(ValueError):criterion_score(checks[:2],3)
    with pytest.raises(ValueError):criterion_score([checks[0]]*3,3)


def test_conditional_agreement_reports_subset_and_does_not_become_accuracy():
    row={'answer':'Between 2026-11-16 and 2026-11-22.'}
    reference={'reference_answer':{'rows':[
        {'station_code':'A','start':'2026-11-16','end':'2026-11-22','available_sum':24.892,'observed_days':7,'missing_days':0},
        {'station_code':'B','start':'2026-11-16','end':'2026-11-22','available_sum':20,'observed_days':7,'missing_days':0}]}}
    response={'structured_answers':{'analysis_answer':{'summary_table':{
        'columns':['Station Code','Rainfall (mm)','Observed Days','Missing Days'],'rows':[['A',24.89,7,0]]}}}}
    result=conditional_numeric_agreement(27,row,response,reference)
    assert result['score']==1 and result['reported_station_count']==1 and result['reference_station_count']==2
    assert conditional_numeric_agreement(26,row,response,reference) is None
    assert conditional_numeric_agreement(27,{'answer':'Different dates.'},response,reference) is None


def test_missing_numeric_accuracy_is_not_averaged_as_zero():
    data=[{'question_id':26,'evaluation_status':'scored','reference_scope':{'comparable':False},
           'answer_relevancy':.5,'numeric_reference_accuracy':None,'reference_correctness':None}]
    report=summary(data)
    assert report['metrics']['numeric_reference_accuracy']=={'mean':None,'n':0}


def test_more_than_ten_questions_requires_approval_before_any_io():
    with pytest.raises(SystemExit):
        main(['--answers','missing.csv','--references','missing','--output','missing',
              '--ids',*[str(i) for i in range(26,37)]])


def test_exclusion_violation_is_flagged_without_changing_judge_score():
    results=[{'question_id':94,'appropriateness':1.,
              'visualization_metadata':{'artifact_count':1,'station_code':'Afono Uh'}}]
    finding=smoke_findings(results)[0]
    assert finding['type']=='explicit_exclusion_violated' and finding['judge_false_positive']
    assert results[0]['appropriateness']==1.
