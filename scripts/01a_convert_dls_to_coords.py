"""
convert_dls_to_coords.py
Converts Alberta DLS (Dominion Land Survey) well surface locations to lat/lon.

Reads:   data/raw/well_locations.txt  (one address per line)
Writes:  data/cleaned/well_locations.csv  (WELL_LOCATION, LATITUDE, LONGITUDE)

Address format: "{LSD} {QUARTER} {SECTION}-{TOWNSHIP}-{RANGE}-W{MERIDIAN}"
  e.g. "2 SE 05-049-12-W5"
"""

import math
import re
import pandas as pd
from pathlib import Path

INPUT_PATH  = Path("data/raw/well_locations.txt")
OUTPUT_PATH = Path("data/cleaned/well_locations.csv")

# Meridian base longitudes (degrees West)
MERIDIANS = {4: 110.0, 5: 114.0, 6: 118.0}

KM_PER_DEG_LAT = 111.1
TWP_HEIGHT_KM  = 9.6561   # 6 miles

# LSD (row, col) lookup — row/col 0 = south/west 
LSD_RC = {
     1:(0,3),  2:(0,2),  3:(0,1),  4:(0,0),
     5:(1,0),  6:(1,1),  7:(1,2),  8:(1,3),
     9:(2,3), 10:(2,2), 11:(2,1), 12:(2,0),
    13:(3,0), 14:(3,1), 15:(3,2), 16:(3,3),
}

# Helpers 

def section_rc(s):
    """Row and column of section s within its township (0 = south/west)."""
    row = (s - 1) // 6
    col = (s - 1) % 6 if row % 2 == 0 else 5 - (s - 1) % 6
    return row, col


def dls_to_latlon(lsd: int, section: int, township: int,
                  range_num: int, meridian: int):
    """
    Convert DLS coordinates to approximate WGS84 lat/lon.
    Returns centre of the specified LSD (~100 m accuracy, more than sufficient
    for weather station proximity matching at 10-50 km scale).
    """
    mer_lon = MERIDIANS[meridian]
    twp_deg = TWP_HEIGHT_KM / KM_PER_DEG_LAT

    # Latitude
    sec_row, _ = section_rc(section)
    lsd_row, _ = LSD_RC[lsd]
    lat = (49.0
           + (township - 1) * twp_deg
           + sec_row * (twp_deg / 6)
           + lsd_row * (twp_deg / 24)
           + (twp_deg / 48))

    # Longitude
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


def parse_dls(address: str):
    """Parse '2 SE 05-049-12-W5' → (lsd, quarter, section, township, range, meridian)."""
    m = re.match(r'(\d+)\s+([A-Z]+)\s+(\d+)-(\d+)-(\d+)-W(\d)', address.strip())
    if not m:
        return None
    lsd, quarter, sec, twp, rng, mer = m.groups()
    return int(lsd), quarter, int(sec), int(twp), int(rng), int(mer)


# Main 

addresses = [
    line.strip()
    for line in INPUT_PATH.read_text().splitlines()
    if line.strip() and not line.startswith("#")
]

rows = []
for addr in addresses:
    parsed = parse_dls(addr)
    if not parsed:
        print(f"Could not parse: {addr}")
        continue
    lsd, quarter, sec, twp, rng, mer = parsed
    lat, lon = dls_to_latlon(lsd, sec, twp, rng, mer)
    rows.append({"WELL_LOCATION": addr, "LATITUDE": lat, "LONGITUDE": lon})

df = pd.DataFrame(rows)

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
df.to_csv(OUTPUT_PATH, index=False)

print(df.to_string(index=False))
print(f"\nSaved {len(df)} locations to {OUTPUT_PATH.resolve()}")
