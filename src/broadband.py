"""Fixed broadband availability near a tract, from the FCC National
Broadband Map (Broadband Data Collection) location-level files.

The FCC publishes availability per broadband-serviceable location with its
2020 census block (location coordinates are licensed and not public), so
the app summarizes by block, with a census-tract fallback for blocks that
have no mapped homes. Pure functions; src/ingestion/fetch_fcc_broadband.py
feeds them.

Speed tiers follow the FCC: "served" = 100/20 Mbps; "underserved" =
25/3 Mbps (FCC 2024 Section 706 Report, FCC 24-27).
"""

TECH = {  # FCC BDC technology codes
    "10": "dsl", "40": "cable", "50": "fiber", "60": "satellite",
    "61": "satellite", "70": "fixed_wireless", "71": "fixed_wireless",
    "72": "fixed_wireless", "0": "other",
}
WIRED = {"dsl", "cable", "fiber"}
SERVED = (100, 20)
UNDERSERVED = (25, 3)


def _empty():
    return {"locations": set(), "served": set(), "underserved": set(),
            "providers": set(), "best_wired": (0, 0), "best_fw": (0, 0),
            "fiber": set()}


def _better(a, b):
    return max(a, b)


def summarize(rows):
    """rows: dicts with location_id, technology, block_geoid, brand_name,
    max_advertised_download_speed, max_advertised_upload_speed,
    business_residential_code. Returns (blocks, tracts) dicts keyed by
    GEOID with plain-number summaries. Satellite is ignored (available
    almost everywhere)."""
    acc = {}
    for row in rows:
        if row.get("business_residential_code") == "B":
            continue  # business-only service
        tech = TECH.get(str(row.get("technology")), "other")
        if tech in ("satellite", "other"):
            continue
        block = str(row["block_geoid"])
        down = float(row.get("max_advertised_download_speed") or 0)
        up = float(row.get("max_advertised_upload_speed") or 0)
        loc = row["location_id"]
        for key in (block, block[:11]):            # block, tract
            a = acc.setdefault(key, _empty())
            a["locations"].add(loc)
            if row.get("brand_name"):
                a["providers"].add(row["brand_name"])
            if down >= SERVED[0] and up >= SERVED[1]:
                a["served"].add(loc)
            if down >= UNDERSERVED[0] and up >= UNDERSERVED[1]:
                a["underserved"].add(loc)
            if tech in WIRED:
                a["best_wired"] = _better(a["best_wired"], (down, up))
            else:
                a["best_fw"] = _better(a["best_fw"], (down, up))
            if tech == "fiber":
                a["fiber"].add(loc)
    blocks, tracts = {}, {}
    for key, a in acc.items():
        n = len(a["locations"])
        out = {"locations": n,
               "served_share": len(a["served"]) / n,
               "underserved_share": len(a["underserved"]) / n,
               "fiber_share": len(a["fiber"]) / n,
               "providers": len(a["providers"]),
               "provider_names": sorted(a["providers"]),
               "best_wired_down": a["best_wired"][0],
               "best_wired_up": a["best_wired"][1],
               "best_fw_down": a["best_fw"][0],
               "best_fw_up": a["best_fw"][1]}
        (blocks if len(key) == 15 else tracts)[key] = out
    return blocks, tracts


def describe(block_summary, tract_summary, as_of):
    """(status, text) for the Power and internet card."""
    s, where = ((block_summary, "this census block") if block_summary
                else (tract_summary, "this census tract (no homes are "
                      "mapped in the block itself)") if tract_summary
                else (None, None))
    if not s:
        return ("unknown", "The FCC summary has no wired or fixed-wireless "
                           "provider for this block or tract. This may mean "
                           "there are no mapped broadband locations here; "
                           "check the exact address before assuming no "
                           f"service (FCC map, as of {as_of}).")
    parts = []
    if s["best_wired_down"]:
        parts.append(f"wired up to {s['best_wired_down']:,.0f}/"
                     f"{s['best_wired_up']:,.0f} Mbps"
                     + (" (fiber)" if s["fiber_share"] else ""))
    if s["best_fw_down"]:
        parts.append(f"fixed wireless up to {s['best_fw_down']:,.0f}/"
                     f"{s['best_fw_up']:,.0f} Mbps")
    served = s["served_share"]
    status = "good" if served >= 0.5 else "check"
    names = s.get("provider_names") or []
    provider_list = ", ".join(names[:3])
    if len(names) > 3:
        provider_list += f" and {len(names) - 3} more"
    provider_detail = f"; providers: {provider_list}" if provider_list else ""
    return (status,
            f"Internet in {where}: {' and '.join(parts) or 'limited'}; "
            f"{served:.0%} of mapped homes can get 100/20 Mbps "
            f"({s['providers']} providers{provider_detail}; FCC map, "
            f"as of {as_of}). "
            "Check the exact address at broadbandmap.fcc.gov.")
