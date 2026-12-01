from wording import plural, sentence_list, word


def test_plural():
    assert plural(1, "well") == "1 well"
    assert plural(2, "well") == "2 wells"
    assert plural(0, "well") == "0 wells"
    assert plural(1, "was", "were") == "1 was"
    assert plural(1200, "report") == "1,200 reports"
    assert word(1, "was", "were") == "was"
    assert word(5, "was", "were") == "were"


def test_sentence_list_hides_empty():
    assert sentence_list("Not included", []) == ""
    assert sentence_list("Not included", ["", None]) == ""
    assert sentence_list("Not included", ["a", "b"]) == "Not included: a, b."


def test_period_note_only_when_relevant():
    from wording import period_comparison_note as note
    assert note(False, 25, 2, 3) is None           # default range: no note
    assert note(True, 25, 40, 40) is None          # comparison shown
    assert "10 years" in note(True, 5, 40, 40)     # range too short
    text = note(True, 25, 4, 30)
    assert "found 4 and 30" in text


def test_and_list():
    from wording import and_list
    assert and_list([]) == ""
    assert and_list(["Trinity"]) == "Trinity"
    assert and_list(["a", "b", "c"]) == "a, b and c"
