"""Synthetic checks for the amended exclusions, warning and immutable stop archive."""
import pytest

import router_v2_confirm_v1_amended_analysis as report
import router_v2_confirm_v1_inputs as inputs


def subjects():
    result = []
    for group in (1, 2):
        for j, task in enumerate(inputs.TASKS):
            for n in range(8):
                result.append(dict(group=group, task=task, qid=100*group+10*j+n))
    return result


def fail(model, idx, group=2):
    return dict(group=group, qid=idx, arm='R', model=model, status='transport_failure')


def test_warning_counts_union_of_formal_questions_and_threshold_is_strict():
    failures = [fail('q3',i) for i in range(200, 206)] + [fail('q36',202), fail('q36',210), fail('q36',100,1)]
    summary = report.formal_exclusions(subjects(), failures)
    assert summary['eligible'] == 8
    assert summary['count'] == 6 and not summary['opening_warning']
    assert summary['by_model'] == {'q3': list(range(200,206)), 'q36': [202]}
    summary = report.formal_exclusions(subjects(), failures + [fail('q36',206)])
    assert summary['unique_ids'] == list(range(200,207)) and summary['opening_warning']


def test_analysis_exclusion_follows_condition_and_four_task_common_sample():
    rows = subjects()
    result = {'primary':{}, 'secondary':{}}
    for group in (1,2):
        base = group*100
        def contrast(ids, missing, model, method, comparator):
            paired = sorted(set(ids)-set(missing))
            return dict(n=len(paired), eligible=len(ids), model=model, method=method,
                        comparator=comparator, paired_ids=paired)
        rel = list(range(base,base+8))
        size = list(range(base+10,base+18))
        all_ids = [r['qid'] for r in rows if r['group']==group]
        result['primary'][group] = {
            'H1':contrast(rel,[base],'q3','A_min','R'), 'H2':contrast(size,[],'q3','C3','R')}
        result['secondary'][group] = {
            'a':contrast(rel,[base+1],'q36','A_min','R'),
            'c':contrast(size,[base+10],'q3','C3','L'),
            'd_vs_v1':contrast(all_ids,[base,base+10],'q3','V2','V1')}
    missing = report.exclusions_by_comparison(result,rows)[2]
    assert missing['H1']['excluded_ids']==[200] and missing['a']['excluded_ids']==[201]
    assert missing['H2']['excluded_ids']==[] and missing['c']['excluded_ids']==[210]
    assert missing['d_vs_v1']['excluded_ids']==[200,210]


def test_superseded_document_preserves_archive_and_refuses_unexpected_current_file(tmp_path,monkeypatch):
    monkeypatch.setattr(report,'OUT',tmp_path)
    monkeypatch.setattr(report,'AM',tmp_path/'amendment')
    backup=report.AM/'original_stop'/'README.md'
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b'stop\n')
    doc=tmp_path/'README.md'
    doc.write_bytes(backup.read_bytes())
    report.replace_stop_document('README.md', b'complete\n')
    report.replace_stop_document('README.md', b'complete\n')
    assert doc.read_bytes()==b'complete\n' and backup.read_bytes()==b'stop\n'
    doc.write_bytes(b'unrelated edit\n')
    with pytest.raises((ValueError,RuntimeError),match='Unexpected existing document'):
        report.replace_stop_document('README.md', b'complete\n')


@pytest.mark.parametrize('n', [6, 7])
def test_first_paragraph_warning_and_supplemental_billing(n,monkeypatch):
    stub='# Report\n\n## Tables\n\n**本轮费用。** old\n\n新调用终态 old\n\n## 审计文件\n'
    monkeypatch.setattr(report.analysis,'markdown',lambda _:stub)
    stats=dict(formal_exclusions={'eligible':58, 'count':n, 'opening_warning':n>6,
                                  'by_model':{'q3':list(range(n)),'q36':[2]}},
               cost=dict(attempts=158,retries=31,input_tokens=45,output_tokens=5,known_cny=1,
                         unknown_cny=.2,exposure_cny=1.2), supplemental={'status':'transport_failure'},
               formal_terminal_states={'ok':108,'transport_failure':8},exclusion_count=8,pilot={'estimate_cny':1.4})
    written = report.report(stats)
    assert ('超过预定的 6 题' in written.split('## Tables')[0]) == (n>6)
    assert '0/9' in written and '1/10' in written and '108/116' in written
    assert '31 次格内自动重试' in written and '1 次单独补发' in written
