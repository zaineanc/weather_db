"""
03 - distance and nearest-valid-station logic.

Only 03's functions are loaded; the script itself (which rewrites the
well-to-station map) is never run. Datamart requests are faked.
"""

import pandas as pd
import pytest
import requests

from _support import SCRIPT, haversine_km, load_definitions

ns = load_definitions(SCRIPT["03"], "haversine", "nearest_valid", "is_on_datamart",
                      "_validation_cache", "PROVINCE_MAP", "DATAMART_URL")
haversine = ns["haversine"]


class FakeResponse:
    def __init__(self, status_code=200, content=b"x" * 500):
        self.status_code, self.content = status_code, content


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    ns["_validation_cache"].clear()
    real = ns["is_on_datamart"]
    yield
    ns["is_on_datamart"] = real


def _stations(*rows):
    return pd.DataFrame(rows, columns=["STATION_ID", "PROVINCE", "LATITUDE", "LONGITUDE"])


def test_haversine_basics():
    assert haversine(50, -105, 50, -105) == 0
    assert haversine(49, -103, 50, -103) == pytest.approx(111.19, abs=0.01)
    assert haversine(49.2, -102.9, 49.7, -103.8) == pytest.approx(haversine(49.7, -103.8, 49.2, -102.9))
    assert haversine(49.2, -102.9, 49.7, -103.8) == pytest.approx(haversine_km(49.2, -102.9, 49.7, -103.8))


def test_nearest_valid_skips_stations_not_on_datamart():
    ns["is_on_datamart"] = lambda station_id, province: station_id != "NEAR"
    stations = _stations(("FAR", "SASKATCHEWAN", 50.0, -103.0),
                         ("NEAR", "SASKATCHEWAN", 49.01, -103.0),
                         ("MID", "SASKATCHEWAN", 49.5, -103.0))
    dist, stn = ns["nearest_valid"](49.0, -103.0, stations)
    assert stn["STATION_ID"] == "MID"
    assert dist == pytest.approx(haversine(49.0, -103.0, 49.5, -103.0))


def test_nearest_valid_with_no_valid_station():
    ns["is_on_datamart"] = lambda station_id, province: False
    dist, stn = ns["nearest_valid"](49.0, -103.0, _stations(("A", "ALBERTA", 50.0, -110.0)))
    assert stn is None and dist == float("inf")


def test_is_on_datamart_checks_the_right_url_once(monkeypatch):
    urls = []
    monkeypatch.setattr(requests, "get", lambda url, timeout: urls.append(url) or FakeResponse())
    assert ns["is_on_datamart"]("4012403", "SASKATCHEWAN")
    assert ns["is_on_datamart"]("4012403", "SASKATCHEWAN")      # cached
    assert urls == [ns["DATAMART_URL"].format(prov="SK", climate_id="4012403")]


@pytest.mark.parametrize("response", [FakeResponse(404), FakeResponse(200, b"tiny")])
def test_is_on_datamart_rejects_missing_or_empty_files(monkeypatch, response):
    monkeypatch.setattr(requests, "get", lambda url, timeout: response)
    assert not ns["is_on_datamart"]("4012403", "SASKATCHEWAN")


@pytest.mark.xfail(strict=True, reason="known risk: a timeout is cached as NOT FOUND, so a network "
                                       "blip can remap wells. Remove this marker once 03 retries.")
def test_network_error_is_not_treated_as_missing(monkeypatch):
    def timeout(url, timeout):
        raise requests.Timeout("simulated")
    monkeypatch.setattr(requests, "get", timeout)
    with pytest.raises(requests.RequestException):
        ns["is_on_datamart"]("4012403", "SASKATCHEWAN")
