from kms.eval_v2.nugget_spec import match_vital, same


def test_typed_values_normalize():
    assert same({"kind": "value", "value": "0.0145", "unit": "%"}, {"kind": "text", "value": "0.0145%"})
    assert same({"kind": "time", "value": "20:10"}, {"kind": "time", "value": "20시10분이후"})
    assert same({"kind": "value", "value": "1,000"}, {"kind": "value", "value": "1000"})


def test_negation_by_polarity_and_text_overlap():
    assert same({"kind": "step", "value": "체결", "polarity": "neg"}, {"kind": "text", "value": "체결X", "polarity": "neg"})
    assert not same({"kind": "step", "value": "체결", "polarity": "pos"}, {"kind": "step", "value": "체결", "polarity": "neg"})
    assert same({"kind": "entity", "value": "관심종목 탭"}, {"kind": "entity", "value": "관심종목탭"})


def test_vital_bijection_ignores_extras_but_needs_all_vital():
    ref = [{"kind": "step", "value": "주문접수"}, {"kind": "step", "value": "시세감시"}, {"kind": "text", "value": "배경", "vital": False}]
    ok, _ = match_vital(ref, [{"kind": "step", "value": "주문 접수"}, {"kind": "step", "value": "시세감시"}, {"kind": "step", "value": "기타"}])
    assert ok
    ok, _ = match_vital(ref, [{"kind": "step", "value": "주문접수"}])
    assert not ok


def test_unit_and_comparator_conflicts():
    assert not same({"kind": "value", "value": "0.015", "unit": "%"}, {"kind": "value", "value": "0.015", "unit": "원"})
    assert same({"kind": "value", "value": "30", "unit": "초"}, {"kind": "value", "value": "30"})
    assert not same({"kind": "value", "value": "20", "comparator": "ge"}, {"kind": "value", "value": "20", "comparator": "le"})
