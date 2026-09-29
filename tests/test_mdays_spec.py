from platform_app.schemas import CaseInput
from scripts.test_mdays import scenarios


def test_mdays_templates_validate_and_guard_each_deletion():
    prefix = 'QL测试-fixture'
    cases = scenarios(prefix, '2026-09-29')
    assert len(cases) == 6
    for _, title, _, steps in cases:
        CaseInput(requirement_id=1, title=title, steps=steps)
        for index, step in enumerate(steps):
            if step.get('selector', {}).get('text') == '删除':
                guard = steps[index-1]
                assert guard['action'] == 'assert_text'
                assert guard['value'].startswith(prefix)
                assert guard['selector']['class_name'] == 'android.widget.EditText'
        assert not any(s.get('selector',{}).get('text') in {'立即下载','分享'} for s in steps)


def test_each_mdays_crud_case_has_own_setup_and_cleanup():
    cases = scenarios('QL测试-fixture', '2026-12-01')
    assert cases[2][3][2]['selector']['text'] == '2026年12月'
    for _, _, _, steps in cases[3:]:
        assert steps[1]['action'] == 'assert_absent'
        assert any(s['action'] == 'input' for s in steps)
        assert steps[-1]['action'] == 'assert_absent'
        assert steps[-2]['selector']['text'] == 'mDays · 首页'
        assert steps[-3]['action'] == 'restart'
