import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "site"))
from rank_rules import display, pick, rank_key


def it(q, sec):
    return {"quote": q, "section": sec, "page": 1}


def test_requirement_beats_definition_and_fragment():
    items = [
        it('(yy) "Registered Well" means any excavation recorded with the District.', "RULE 2.1 - DEFINITIONS"),
        it("(2) upon inspection, no well was found to have been drilled.", "RULE 5.2 RETURN OF DEPOSITS"),
        it("(a) All existing and future wells shall be registered with the District.", "RULE 7.1 - WELL REGISTRATION"),
    ]
    assert pick("registration_required", items, 1)[0] is items[2]


def test_cap_and_order():
    items = [it(f"(a) Well {i} shall be registered.", "REGISTRATION") for i in range(6)]
    assert len(pick("registration_required", items)) == 3
    assert pick("registration_required", items) == items[:3]       # ties keep document order


def test_curated_records_show_everything():
    good = it("(a) A fee of $10 shall be paid.", "FEES")
    r = {"quotes_only": False, "fields": {"fees": [it("x", "s")] * 5 + [good] * 0}}
    assert len(display(r)["fees"]) == 5
    r = {"quotes_only": True, "fields": {"fees": [good] * 5 + [it("x", "s")]}}
    assert len(display(r)["fees"]) == 3
    r["fields"]["fees"] = [it("x", "s")]
    assert display(r)["fees"] == []                 # filler is hidden


def test_a_passage_shows_under_one_field_only():
    q = it("(a) Wells shall be spaced 50 feet from a property line.", "SPACING")
    r = {"quotes_only": True,
         "fields": {"spacing_property_line_ft": [q], "spacing_other_wells_ft": [q],
                    "tract_size_rules": [q]}}
    shown = display(r)
    assert sum(len(v) for v in shown.values()) == 1
