"""FCC broadband summary (synthetic rows) and the card text."""

import csv
import gzip
import json
import sys
from pathlib import Path

from broadband import describe, summarize

ROOT = Path(__file__).resolve().parents[1]
B1 = "480539602002047"   # a 2020 census block (Burnet County)
B2 = "480539602002050"   # same tract, different block


def row(loc, tech, down, up, block=B1, brand="Co-op Fiber", br="X"):
    return {"location_id": loc, "technology": tech, "block_geoid": block,
            "brand_name": brand, "max_advertised_download_speed": down,
            "max_advertised_upload_speed": up,
            "business_residential_code": br}


def test_summarize_blocks_and_tracts():
    blocks, tracts = summarize([
        row("1", "50", 1000, 1000),                       # fiber, served
        row("2", "71", 50, 10, brand="WISP"),             # FW, underserved
        row("2", "60", 100, 20, brand="Satellite"),       # ignored
        row("3", "10", 10, 1, block=B2, brand="Telco"),   # DSL, neither
        row("4", "50", 1000, 1000, br="B"),               # business-only
    ])
    b = blocks[B1]
    assert b["locations"] == 2 and b["served_share"] == 0.5
    assert b["underserved_share"] == 1.0 and b["fiber_share"] == 0.5
    assert (b["best_wired_down"], b["best_fw_down"]) == (1000, 50)
    assert b["providers"] == 2
    assert b["provider_names"] == ["Co-op Fiber", "WISP"]
    t = tracts[B1[:11]]
    assert t["locations"] == 3 and t["providers"] == 3


def test_describe():
    blocks, tracts = summarize([row("1", "50", 1000, 1000),
                                row("2", "71", 50, 10, brand="WISP")])
    status, text = describe(blocks[B1], None, "2026-06-30")
    assert status == "good" and "fiber" in text and "50%" in text
    assert "providers: Co-op Fiber, WISP" in text
    status, text = describe(None, tracts[B1[:11]], "2026-06-30")
    assert "census tract" in text
    status, text = describe(None, None, "2026-06-30")
    assert status == "unknown" and "no mapped broadband locations" in text


def test_import_from_dir(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "src/ingestion"))
    import fetch_fcc_broadband as f
    src = tmp_path / "in"
    src.mkdir()
    with (src / "tx_fiber.csv").open("w", newline="") as handle:
        w = csv.DictWriter(handle, fieldnames=list(row("1", "50", 1, 1)))
        w.writeheader()
        w.writerow(row("1", "50", 1000, 1000))
    monkeypatch.setattr(f, "OUT", tmp_path / "out")
    f.main(["--from-dir", str(src), "--as-of", "2026-06-30"])
    manifest = json.loads((tmp_path / "out/manifest.json").read_text())
    assert manifest["as_of_date"] == "2026-06-30" and manifest["blocks"] == 1
    with gzip.open(tmp_path / "out/blocks.csv.gz", "rt") as handle:
        summary = next(csv.DictReader(handle))
        assert summary["geoid"] == B1
        assert json.loads(summary["provider_names"]) == ["Co-op Fiber"]


def test_card_uses_built_summary(tmp_path, monkeypatch):
    import buyer_checks
    sys.path.insert(0, str(ROOT / "src/ingestion"))
    import fetch_fcc_broadband as f
    blocks, tracts = summarize([row("1", "50", 1000, 1000)])
    monkeypatch.setattr(f, "OUT", tmp_path)
    f.write_outputs(blocks, tracts, "2026-06-30", ["x.csv"])
    monkeypatch.setattr(buyer_checks, "BROADBAND_DIR", tmp_path)
    buyer_checks.broadband_tables.clear()
    status, text = buyer_checks.internet_line(B1)
    assert "1000/1000 Mbps" in text.replace(",", "") and "2026-06-30" in text
    buyer_checks.broadband_tables.clear()
