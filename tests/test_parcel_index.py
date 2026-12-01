"""Parcel-ID index: county zip -> index -> lookup, search parsing."""

import io
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest
import shapefile

from matching import parcel_index as pi

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/ingestion"))
import build_parcel_index  # noqa: E402

WGS84 = ('GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",'
         '6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],'
         'UNIT["Degree",0.0174532925199433]]')


def county_zip(tmp_path, prj=WGS84):
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf,
                         shapeType=shapefile.POLYGON)
    for name in ("PROP_ID", "GEO_ID", "OWNER_NAME", "SITUS_ADDR"):
        w.field(name, "C", 40)
    w.field("LEGAL_AREA", "N", 12, 3)
    w.poly([[[-95.661, 31.820], [-95.659, 31.820], [-95.659, 31.822],
             [-95.661, 31.822], [-95.661, 31.820]]])
    w.record("849736.000", "G-1", "JANE DOE", "1 MAIN ST", 117.16)
    w.poly([[[-95.70, 31.80], [-95.69, 31.80], [-95.69, 31.81],
             [-95.70, 31.80]]])
    w.record("Null", "", "X", "Y", 1.0)          # no ID: skipped
    w.close()
    path = tmp_path / "stratmap26-landparcels_48001_lp.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("parcels/anderson.shp", shp.getvalue())
        z.writestr("parcels/anderson.shx", shx.getvalue())
        z.writestr("parcels/anderson.dbf", dbf.getvalue())
        z.writestr("parcels/anderson.prj", prj)
    return path


def test_zip_to_index_to_lookup(tmp_path, monkeypatch):
    monkeypatch.setattr(pi, "INDEX_DIR", tmp_path / "index")
    pi._load.cache_clear()
    rows = list(build_parcel_index.rows_from_zip(county_zip(tmp_path)))
    assert len(rows) == 1
    row = rows[0]
    # privacy: only IDs, a point and acres are kept
    assert set(row) == set(pi.FIELDS)
    assert row["parcel_id"] == "849736" and row["acres"] == 117.16
    pi.write_index("Anderson", rows)
    lat, lon, acres = pi.find_parcel("Anderson County", "849736.000")
    assert 31.820 < lat < 31.822 and -95.661 < lon < -95.659
    assert pi.find_parcel("anderson", "g-1")[:2] == (lat, lon)
    assert pi.find_parcel("Anderson", "999") is None
    with pytest.raises(LookupError):
        pi.find_parcel("Harris", "1")
    assert pi.available_counties() == ["anderson"]


def test_unsupported_projection_is_refused(tmp_path):
    path = county_zip(tmp_path, prj='PROJCS["NAD_1983_Texas_Centric"]')
    with pytest.raises(ValueError, match="unsupported projection"):
        list(build_parcel_index.rows_from_zip(path))


def test_web_mercator_round_trip():
    import math
    r = 6378137.0
    lon, lat = -95.66, 31.821
    x = math.radians(lon) * r
    y = r * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
    back = pi.to_lon_lat(x, y, "web_mercator")
    assert back == pytest.approx((lon, lat), abs=1e-9)


@pytest.mark.parametrize("text,expected", [
    ("parcel 849736.000 Anderson", ("Anderson", "849736.000")),
    ("Parcel # R531317, Williamson County", ("Williamson", "R531317")),
    ("Anderson County parcel 849736", ("Anderson", "849736")),
    ("108 Jim Bowie Dr, Georgetown", None),
    ("Hays County", None),
])
def test_parse_parcel_query(text, expected):
    assert pi.parse_parcel_query(text) == expected


def test_normalize_id():
    assert pi.normalize_id(" r531317 ") == "R531317"
    assert pi.normalize_id("849736.000") == "849736"
    assert pi.normalize_id("Null") is None


def test_batch_locates_by_parcel_id(tmp_path, monkeypatch):
    import batch_page
    monkeypatch.setattr(pi, "INDEX_DIR", tmp_path / "index")
    pi._load.cache_clear()
    pi.write_index("Anderson", [{"parcel_id": "849736", "geo_id": None,
                                 "lat": 31.821, "lon": -95.66,
                                 "acres": 117.16}])
    df = pd.DataFrame({"parcel_id": ["849736.000"], "county": ["Anderson"]})
    cols = batch_page._columns(df)
    lat, lon, label = batch_page.locate(df.iloc[0], cols)
    assert (lat, lon) == (31.821, -95.66)
    assert label == "Parcel 849736, Anderson County"
    pi._load.cache_clear()
