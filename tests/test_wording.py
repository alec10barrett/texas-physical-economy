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
