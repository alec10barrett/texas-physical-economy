import csv
import io
import zipfile
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = ROOT / "data/processed/map"
LAND_AREA_URL = (
    "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/"
    "2020_Gazetteer/2020_Gaz_counties_national.zip"
)
BPS_COUNTY_URL = "https://www2.census.gov/econ/bps/County"
FIRST_PERMITS_YEAR = 2000
LAST_PERMITS_YEAR = 2025


def fetch_county_land_area():
    response = requests.get(LAND_AREA_URL, timeout=60)
    response.raise_for_status()

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        filename = "2020_Gaz_counties_national.txt"
        with archive.open(filename) as source:
            reader = csv.DictReader(
                io.TextIOWrapper(source, encoding="utf-8"),
                delimiter="\t",
            )
            return [
                {
                    "county": row["NAME"].strip()
                    .removesuffix(" County")
                    .upper(),
                    "land_area_sq_mi": row["ALAND_SQMI"].strip(),
                    "geography_vintage": 2020,
                }
                for row in reader
                if row["USPS"].strip() == "TX"
            ]


def fetch_county_permits():
    records = []

    for year in range(FIRST_PERMITS_YEAR, LAST_PERMITS_YEAR + 1):
        # Annual files ("a") cover every permit-issuing county. The
        # December year-to-date files ("12y") cover only the monthly
        # sample before 2022 (~58 Texas counties).
        filename = f"co{year}a.txt"
        response = requests.get(
            f"{BPS_COUNTY_URL}/{filename}",
            params={"download": "1"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=60,
        )
        response.raise_for_status()
        if not response.text.startswith("Survey,FIPS,"):
            raise ValueError(
                f"Unexpected Census response for {filename}: "
                f"{response.text[:120]!r}"
            )

        rows = csv.reader(io.StringIO(response.text))
        next(rows, None)
        next(rows, None)
        next(rows, None)

        year_record_count = 0
        for row in rows:
            if len(row) < 17 or row[1].strip() != "48":
                continue
            if row[2].strip() == "000":
                continue
            if row[0].strip() != str(year):
                raise ValueError(
                    f"Unexpected reporting period in {filename}: {row[0]!r}"
                )

            housing_units = sum(
                int(row[index].strip() or 0)
                for index in (7, 10, 13, 16)
            )
            records.append({
                "county": row[5].strip()
                .removesuffix(" County")
                .upper(),
                "year": year,
                "permitted_housing_units": housing_units,
            })
            year_record_count += 1

        if year_record_count == 0:
            raise ValueError(
                f"Census permits file contains no Texas counties: {filename}"
            )

    keys = [(row["county"], row["year"]) for row in records]
    if len(keys) != len(set(keys)):
        raise ValueError("Census permits data contains duplicate county-years.")

    return records


def write_csv(path, records, fieldnames):
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    land_area = fetch_county_land_area()
    permits = fetch_county_permits()

    if len(land_area) != 254:
        raise ValueError(
            f"Expected 254 Texas counties in Gazetteer data; found "
            f"{len(land_area)}."
        )
    if not permits:
        raise ValueError("Census permits data did not contain Texas counties.")

    write_csv(
        OUTPUT_DIR / "texas_county_land_area.csv",
        land_area,
        ["county", "land_area_sq_mi", "geography_vintage"],
    )
    write_csv(
        OUTPUT_DIR / "texas_county_building_permits.csv",
        permits,
        ["county", "year", "permitted_housing_units"],
    )

    print(
        f"Wrote land area for {len(land_area):,} counties and "
        f"{len(permits):,} county-year permits records "
        f"({FIRST_PERMITS_YEAR}–{LAST_PERMITS_YEAR})."
    )


if __name__ == "__main__":
    main()
