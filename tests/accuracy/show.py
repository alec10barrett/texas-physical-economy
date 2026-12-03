"""Print one or more audited tracts as a reviewer reads them.

  python tests/accuracy/show.py id1 id2 ...   (reads tests/accuracy/_raw)
"""

import json
import sys
from pathlib import Path

RAW = Path(__file__).resolve().parent / "_raw"


def show(rec, details=True):
    p = rec.get("parcel") or {}
    R = rec.get("R") or {}
    ind = rec.get("independent") or {}
    c = ind.get("census") or {}
    print("=" * 100)
    print(f"{rec['id']} [{rec['region']}/{rec['category']}] "
          f"{rec['lat']},{rec['lon']}  {rec['why']}")
    print(f"parcel: {p.get('match')} {p.get('acres')} ac, county "
          f"{p.get('county')}, imp ${p.get('improvement_value')}, land "
          f"${p.get('land_value')} | Census: {c.get('county')} / "
          f"{c.get('place')} | failed={rec.get('failed_lookups')} "
          f"crashed={rec.get('crashed')}")
    t = R.get("terrain") or {}
    f = R.get("flood") or {}
    print(f"terrain relief {t.get('relief_ft')} med slope "
          f"{t.get('median_slope_pct')} steep {t.get('steep_share')} | "
          f"flood sfha {f.get('sfha_share')} zones {f.get('zones')} | "
          f"GCD {R.get('district_name')} | edwards "
          f"{R.get('edwards_shares')} | utilities "
          f"{(R.get('utility') or {}).get('inside')}")
    print(f"USGS elev {(ind.get('elevation') or {}).get('elevation_ft')} "
          f"grid {ind.get('elevation_grid_ft')} | county line "
          f"{ind.get('county_line')}")
    v = rec.get("verdict") or {}
    print("VERDICT:", v.get("rating"), v.get("counts"))
    print("  risks:", v.get("risks"))
    print("  upside:", v.get("opportunities"))
    for tile in rec.get("tiles") or []:
        print("  TILE:", tile)
    for card in rec.get("cards") or []:
        print(f"- [{card['status']}] {card['question']} :: "
              f"{card['headline']}")
        if details:
            for d in card.get("details") or []:
                print("      *", d[:420])
    cost = rec.get("cost") or {}
    print("COST typical/p10/p90:", round(cost.get("typical") or 0, -2),
          round(cost.get("p10") or 0, -2), round(cost.get("p90") or 0, -2),
          cost.get("confidence"), "existing:",
          cost.get("existing_buildings"))
    if details:
        for i in cost.get("items") or []:
            print(f"   {i['key']}: {i['low']:.0f}-{i['high']:.0f} "
                  f"({i['confidence']}) {i['based_on'][:200]}")
    else:
        print("   items: " + "; ".join(
            f"{i['key']} {i['low']:.0f}-{i['high']:.0f}"
            for i in cost.get("items") or []))
    print("CHECKLIST:", [x[0] for x in rec.get("checklist") or []][:6])
    for ch in rec.get("checks_run") or []:
        if ch["outcome"] in ("fail", "warn"):
            print("  AUTO", ch["outcome"].upper(), ch["check"],
                  ch["detail"])


if __name__ == "__main__":
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    for tid in (a for a in sys.argv[1:] if not a.startswith("--")):
        rec = json.loads((RAW / f"{tid}.json").read_text())
        if "--checks" in flags:
            sys.path.insert(0, str(Path(__file__).parent))
            import checks
            rec["checks_run"] = checks.run_checks(rec, {})
        show(rec, "--brief" not in flags)
