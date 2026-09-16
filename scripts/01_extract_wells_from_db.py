"""
01_extract_wells_from_db.py
Query dbo._PbC_WellHierarchy for the authoritative well list (one row per
well, filtered to actual wellbores) and convert each UWI to WGS84 lat/lon.

Reads:   dbo._PbC_WellHierarchy (well_id, uwi in either dashed format
         "100/04-26-068-09W5/00" or compact format "100042606809W500")
Writes:  data/cleaned/well_locations.csv  (WELL_LOCATION=well_id, LATITUDE, LONGITUDE)
"""

import datetime  # must be imported before numpy/pandas to avoid PyCapsule_Import crash on first run (Windows)
import hashlib   # must be imported before pyodbc to avoid SSL init crash on first run (Windows/ODBC Driver 18)
import math
import re
import sys
import urllib
import pandas as pd
from pathlib import Path
from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CONN_STRING

OUTPUT_PATH = Path("data/cleaned/well_locations.csv")

MERIDIANS = {1: 97.4542, 2: 102.0, 3: 106.0, 4: 110.0, 5: 114.0, 6: 118.0}  # longtitude of each principal meridian of every province

KM_PER_DEG_LAT = 111.1
TWP_HEIGHT_KM  = 9.6561  # 6 statute miles

LSD_RC = {
     1:(0,3),  2:(0,2),  3:(0,1),  4:(0,0),
     5:(1,0),  6:(1,1),  7:(1,2),  8:(1,3),
     9:(2,3), 10:(2,2), 11:(2,1), 12:(2,0),
    13:(3,0), 14:(3,1), 15:(3,2), 16:(3,3),
}

UWI_RE_DASHED  = re.compile(r'^[A-Za-z0-9]+/(\d+)-(\d+)-(\d+)-(\d+)W(\d)(?:/\d+)?$')
UWI_RE_COMPACT = re.compile(r'^\d{3}(\d{2})(\d{2})(\d{3})(\d{2})W(\d)(?:\d{2})?$')


def section_rc(s: int):
    row = (s - 1) // 6
    col = (s - 1) % 6 if row % 2 == 0 else 5 - (s - 1) % 6
    return row, col


def dls_to_latlon(lsd: int, section: int, township: int,
                  range_num: int, meridian: int) -> tuple[float, float]:
    mer_lon  = MERIDIANS[meridian]
    twp_deg  = TWP_HEIGHT_KM / KM_PER_DEG_LAT

    sec_row, _ = section_rc(section)
    lsd_row, _ = LSD_RC[lsd]
    lat = (49.0
           + (township - 1) * twp_deg
           + sec_row * (twp_deg / 6)
           + lsd_row * (twp_deg / 24)
           + (twp_deg / 48))

    km_per_deg_lon = KM_PER_DEG_LAT * math.cos(math.radians(lat))
    rng_width_deg  = TWP_HEIGHT_KM / km_per_deg_lon
    sec_width_deg  = rng_width_deg / 6
    lsd_width_deg  = sec_width_deg / 4

    _, sec_col = section_rc(section)
    _, lsd_col = LSD_RC[lsd]

    east_rng = -(mer_lon + (range_num - 1) * rng_width_deg)
    lon = (east_rng
           - sec_col * sec_width_deg
           - lsd_col * lsd_width_deg
           - lsd_width_deg / 2)

    return round(lat, 5), round(lon, 5)


def parse_formatted_uwi(uwi: str):
    """
    Parse '100/04-26-068-09W5/00' or '100042606809W500' →
    (lsd, section, township, range, meridian).
    Returns None if neither format matches or meridian is unsupported.
    """
    stripped = uwi.strip()
    m = UWI_RE_DASHED.match(stripped) or UWI_RE_COMPACT.match(stripped)
    if not m:
        return None
    lsd, sec, twp, rng, mer = (int(x) for x in m.groups())
    if mer not in MERIDIANS:
        return None
    return lsd, sec, twp, rng, mer


# Main

params = urllib.parse.quote_plus(CONN_STRING)
engine = create_engine(f"mssql+pyodbc:///?odbc_connect={params}")

with engine.connect() as conn:
    wells = pd.read_sql(
        text(
            "SELECT well_id AS Code, uwi AS UWI "
            "FROM dbo._PbC_WellHierarchy "
            "WHERE (IsDeleted IS NULL OR IsDeleted = 0) "
            "  AND active = 'Y' "
            "  AND type IN ('Well', 'Injection Well') "
            "  AND uwi IS NOT NULL AND uwi != ''"
        ),
        conn,
    )

print(f"Fetched {len(wells)} wells from dbo._PbC_WellHierarchy")

rows    = []
skipped = []

for _, row in wells.iterrows():
    parsed = parse_formatted_uwi(row["UWI"])
    if not parsed:
        print(f"Could not parse UWI: {row['UWI']!r}  (Code={row['Code']})")
        skipped.append(row["Code"])
        continue
    lsd, sec, twp, rng, mer = parsed
    lat, lon = dls_to_latlon(lsd, sec, twp, rng, mer)
    rows.append({"WELL_LOCATION": row["Code"], "LATITUDE": lat, "LONGITUDE": lon})

df = pd.DataFrame(rows)
OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
df.to_csv(OUTPUT_PATH, index=False)

print(f"Converted : {len(df)} wells")
if skipped:
    print(f"Skipped   : {len(skipped)} unparseable UWIs - {skipped}")
print(f"Saved     : {OUTPUT_PATH.resolve()}")
