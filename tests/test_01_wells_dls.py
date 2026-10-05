"""
01 - UWI parsing and DLS -> lat/lon conversion.

Only the conversion functions are loaded; 01's database query never runs.
"""

import pytest

from _support import SCRIPT, load_definitions

dls = load_definitions(
    SCRIPT["01"],
    "MERIDIANS", "KM_PER_DEG_LAT", "TWP_HEIGHT_KM", "LSD_RC", "UWI_RE_DASHED", "UWI_RE_COMPACT",
    "section_rc", "dls_to_latlon", "parse_formatted_uwi",
)
parse  = dls["parse_formatted_uwi"]
to_ll  = dls["dls_to_latlon"]          # (lsd, section, township, range, meridian)
TWP_DEG = dls["TWP_HEIGHT_KM"] / dls["KM_PER_DEG_LAT"]


@pytest.mark.parametrize("uwi", ["100/04-26-068-09W5/00", "100042606809W500",
                                 "  100/04-26-068-09W5/00  ", "100/04-26-068-09W5"])
def test_parses_dashed_and_compact_uwis(uwi):
    assert parse(uwi) == (4, 26, 68, 9, 5)


@pytest.mark.parametrize("uwi", ["", "garbage", "100/04-26-068-09W7/00", "100/04-26-068-09E5/00",
                                 "200/d-096-H/094-A-15/00"])
def test_rejects_unsupported_uwis(uwi):
    assert parse(uwi) is None


@pytest.mark.parametrize("args", [(1, 1, 1, 1, 1), (16, 36, 126, 34, 3), (8, 12, 30, 15, 2),
                                  (1, 1, 1, 1, 4), (13, 31, 100, 26, 5), (4, 6, 60, 10, 6)])
def test_results_land_in_western_canada(args):
    lat, lon = to_ll(*args)
    assert 49.0 <= lat <= 60.1
    assert -125.0 <= lon <= -97.4


def test_each_township_is_one_township_height_north():
    lat1, _ = to_ll(1, 1, 10, 5, 4)
    lat2, _ = to_ll(1, 1, 11, 5, 4)
    assert lat2 - lat1 == pytest.approx(TWP_DEG, abs=1e-4)


def test_range_numbers_increase_westward():
    _, lon_r1 = to_ll(1, 1, 10, 1, 4)
    _, lon_r2 = to_ll(1, 1, 10, 2, 4)
    assert lon_r2 < lon_r1


def test_range_1_starts_at_its_meridian():
    for mer, mer_lon in dls["MERIDIANS"].items():
        _, lon = to_ll(1, 1, 1, 1, mer)
        assert -(mer_lon + 0.1) < lon < -mer_lon


def test_section_layout():
    """Section 1 is the SE corner, 6 the SW, 7 sits above 6, 36 is the NE corner."""
    lat1, lon1   = to_ll(1, 1, 10, 5, 4)
    _, lon6      = to_ll(1, 6, 10, 5, 4)
    lat7, lon7   = to_ll(1, 7, 10, 5, 4)
    lat36, lon36 = to_ll(1, 36, 10, 5, 4)
    assert lon6 < lon1
    assert lat7 > lat1 and lon7 == pytest.approx(lon6, abs=2e-3)
    assert lat36 > lat1 and lon36 == pytest.approx(lon1, abs=2e-3)


@pytest.mark.xfail(strict=True, reason="known bug: LSD_RC mirrors LSD columns east-west "
                                       "(up to ~1.2 km). Remove this marker once fixed.")
def test_lsd_layout():
    """LSD 1 is the SE corner of a section, 4 the SW, 13 the NW, 16 the NE."""
    _, lon1  = to_ll(1, 1, 10, 5, 4)
    _, lon4  = to_ll(4, 1, 10, 5, 4)
    _, lon13 = to_ll(13, 1, 10, 5, 4)
    _, lon16 = to_ll(16, 1, 10, 5, 4)
    assert lon4 < lon1
    assert lon13 < lon16
