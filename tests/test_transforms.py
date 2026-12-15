from shapely.geometry import LineString, MultiLineString

from rhizome.transform import transforms as t


def test_feet_to_meters():
    assert t.feet_to_meters("40") == 12.192
    assert t.feet_to_meters("40'") == 12.192
    assert t.feet_to_meters("0") is None          # placeholder
    assert t.feet_to_meters(">95") is None        # ambiguous, not 95
    assert t.feet_to_meters("") is None


def test_kva():
    assert t.kva("25") == 25
    assert t.kva("37.5") == 38
    assert t.kva("3x25") == 75
    assert t.kva("") is None


def test_age_from_year():
    assert t.age_from_year("1996", ref_year=2026) == 30.0
    assert t.age_from_year("0") is None
    assert t.age_from_year("2121") is None


def test_str_null_codes():
    assert t.to_str("UNK", null_values=["UNK"]) is None
    assert t.to_str(" H1 ") == "H1"


def test_placement():
    codes = {"1-": "Overhead", "3-": "Underground"}
    assert t.placement("1-3", prefix_map=codes) == "Overhead"
    assert t.placement("3-UNK", prefix_map=codes) == "Underground"
    assert t.placement("Primary Underground") == "Underground"
    assert t.placement(None) is None


def test_circuit_id():
    assert t.circuit_id("6", "2") == "06-2"
    assert t.circuit_id("43", "3") == "43-3"
    assert t.circuit_id(None, "3") is None


def test_multilinestring():
    assert isinstance(t.to_multilinestring(LineString([(0, 0), (1, 1)])), MultiLineString)
