"""Offline checks for the router-scope account (no reference table needed)."""
import scope as s


def test_committed_results_reproduce():
    for name, text in s.outputs(s.analyze()).items():
        assert (s.HERE / name).read_text(encoding="utf-8") == text, name


def test_key_facts():
    res = s.analyze()
    one, two = res["question_sets"]["set1"], res["question_sets"]["set2"]
    assert (one["metric_questions"], one["metric_scenes"], one["metric_scenes_in_development"]) == (184, 42, 41)
    assert one["metric_questions_from_development_scenes"] == 182 and two["metric_scenes_in_development"] == 0
    assert res["question_sets"]["scenes_shared_between_sets"] == 0
    gpt = res["gains"]["GPT-4o"]["1"]
    assert abs(gpt["all_questions_gain"] - gpt["metric_gain"] * 184 / 483) < 1e-12
    rules = res["dev_list_gains"]
    assert [m for m in s.MODELS if not rules[m]["meets_rule"]] == ["q3"]
    assert set(res["without_list"]) == {"q3"}
