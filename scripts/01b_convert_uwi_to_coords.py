"""
convert_uwi_to_coords.py
Converts Alberta/Saskatchewan UWI (Unique Well Identifier) surface locations to lat/lon.

Reads:   data/raw/uwi_wells.txt  (one 16-char UWI per line)
Writes:  data/cleaned/well_locations.csv  (WELL_LOCATION, LATITUDE, LONGITUDE)

UWI 16-character format (AER/CAPP standard):
  [0:3]  Location exception code  — [2] = well sequence within LSD (1=first, 2=second…)
  [3:5]  LSD  (01–16)
  [5:7]  Section  (01–36)
  [7:10] Township  (001–126)
  [10:12]Range  (01–34)
  [12:14]Meridian  (W2–W6, format "W{n}")
  [14]   Spare
  [15]   Event sequence code

Example:  102143608517W600
  → LSD 14, Section 36, Township 085, Range 17, W6

Coordinates are the centre of the named LSD (~100 m accuracy), which is more than
sufficient for weather-station proximity matching at 10–50 km scale.

All wells in uwi_wells.txt are W2 meridian (southeastern Saskatchewan / Williston Basin).
"""

import math
import re
import pandas as pd
from pathlib import Path

INPUT_PATH  = Path("data/raw/uwi_wells.txt")
OUTPUT_PATH = Path("data/cleaned/well_locations.csv")

# Meridian base longitudes (degrees West of Greenwich)
MERIDIANS = {2: 102.0, 3: 106.0, 4: 110.0, 5: 114.0, 6: 118.0}

KM_PER_DEG_LAT = 111.1
TWP_HEIGHT_KM  = 9.6561  # 6 statute miles

# LSD (row, col) within section — row/col 0 = south/west
LSD_RC = {
     1:(0,3),  2:(0,2),  3:(0,1),  4:(0,0),
     5:(1,0),  6:(1,1),  7:(1,2),  8:(1,3),
     9:(2,3), 10:(2,2), 11:(2,1), 12:(2,0),
    13:(3,0), 14:(3,1), 15:(3,2), 16:(3,3),
}


def section_rc(s: int):
    """Row and column of section s within its township (0 = south/west)."""
    row = (s - 1) // 6
    col = (s - 1) % 6 if row % 2 == 0 else 5 - (s - 1) % 6
    return row, col


def dls_to_latlon(lsd: int, section: int, township: int,
                  range_num: int, meridian: int) -> tuple[float, float]:
    """
    Convert DLS coordinates to approximate WGS84 lat/lon.
    Returns the centre of the specified LSD.
    """
    mer_lon = MERIDIANS[meridian]
    twp_deg = TWP_HEIGHT_KM / KM_PER_DEG_LAT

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


def parse_uwi(uwi: str):
    """
    Parse a 16-character compact UWI into DLS components.

    Returns (lsd, section, township, range_num, meridian_int) or None on failure.
    """
    uwi = uwi.strip()
    if len(uwi) != 16:
        return None
    if uwi[12] != 'W':
        return None  # only western-meridian wells supported here

    try:
        lsd      = int(uwi[3:5])
        section  = int(uwi[5:7])
        township = int(uwi[7:10])
        rng      = int(uwi[10:12])
        meridian = int(uwi[13])        # digit after 'W', e.g. 'W2' → 2
    except ValueError:
        return None

    if not (1 <= lsd <= 16 and 1 <= section <= 36 and township >= 1
            and rng >= 1 and meridian in MERIDIANS):
        return None

    return lsd, section, township, rng, meridian


# Main

uwis = [
    line.strip()
    for line in INPUT_PATH.read_text().splitlines()
    if line.strip() and not line.startswith("#")
]

rows    = []
skipped = []

for uwi in uwis:
    parsed = parse_uwi(uwi)
    if not parsed:
        print(f"Could not parse: {uwi!r}")
        skipped.append(uwi)
        continue

    lsd, sec, twp, rng, mer = parsed
    lat, lon = dls_to_latlon(lsd, sec, twp, rng, mer)
    rows.append({"WELL_LOCATION": uwi, "LATITUDE": lat, "LONGITUDE": lon})

df = pd.DataFrame(rows)

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
df.to_csv(OUTPUT_PATH, index=False)

print(df.to_string(index=False))
print(f"\nConverted : {len(df)} wells")
if skipped:
    print(f"Skipped   : {len(skipped)} unparseable entries")
print(f"Saved     : {OUTPUT_PATH.resolve()}")
