"""
04 - download/skip/retry logic, with ECCC faked and files written to a
temporary folder. 04 has a main() guard, so importing it runs nothing.
"""

import datetime
import importlib.util
import os

import pytest
import requests

from _support import SCRIPT


class FakeResponse:
    def __init__(self, status_code=200, content=b"x" * 500):
        self.status_code, self.content = status_code, content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


@pytest.fixture
def dl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("download_04", SCRIPT["04"])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "OUTPUT_DIR", tmp_path / "observations")
    monkeypatch.setattr(module, "DELAY_SECONDS", 0)
    return module


def _fake_get(monkeypatch, *responses):
    calls = []
    def get(url, timeout):
        calls.append(url)
        r = responses[min(len(calls), len(responses)) - 1]
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(requests, "get", get)
    return calls


def _set_mtime(path, when: datetime.datetime):
    os.utime(path, (when.timestamp(), when.timestamp()))


def test_is_complete_rules(dl, tmp_path):
    year = dl.CURRENT_YEAR - 1
    f = tmp_path / "f.csv"
    assert not dl._is_complete(f, year), "missing file"
    f.write_text("x")
    _set_mtime(f, datetime.datetime(dl.CURRENT_YEAR, 1, 15))
    assert not dl._is_complete(f, year), "saved before Feb 1 - December may still change"
    _set_mtime(f, datetime.datetime(dl.CURRENT_YEAR, 2, 1, 12))
    assert dl._is_complete(f, year)
    assert not dl._is_complete(f, dl.CURRENT_YEAR), "current year is never final"


def test_complete_file_is_skipped_without_a_request(dl, monkeypatch):
    calls = _fake_get(monkeypatch, AssertionError("should not download"))
    out = dl._output_path("4012403", "SK", 2021)
    out.write_bytes(b"old")
    _set_mtime(out, datetime.datetime(2022, 3, 1))
    assert dl.download_year("4012403", "SK", 2021)
    assert calls == [] and out.read_bytes() == b"old"


def test_success_writes_the_file(dl, monkeypatch):
    calls = _fake_get(monkeypatch, FakeResponse(200, b"a" * 300))
    assert dl.download_year("4012403", "SK", dl.CURRENT_YEAR)
    assert dl._output_path("4012403", "SK", dl.CURRENT_YEAR).read_bytes() == b"a" * 300
    assert calls == [dl.BASE_URL.format(prov="SK", climate_id="4012403", year=dl.CURRENT_YEAR)]


@pytest.mark.parametrize("response", [FakeResponse(404), FakeResponse(200, b"short")])
def test_missing_or_empty_files_fail_without_writing(dl, monkeypatch, response):
    calls = _fake_get(monkeypatch, response)
    assert not dl.download_year("4012403", "SK", dl.CURRENT_YEAR)
    assert not dl._output_path("4012403", "SK", dl.CURRENT_YEAR).exists()
    assert len(calls) == 1, "404 / empty should not be retried"


@pytest.mark.parametrize("failure", [FakeResponse(503), requests.ConnectionError("down")])
def test_transient_errors_are_retried(dl, monkeypatch, failure):
    calls = _fake_get(monkeypatch, failure)
    assert not dl.download_year("4012403", "SK", dl.CURRENT_YEAR)
    assert len(calls) == dl.MAX_RETRIES


def test_recovers_after_a_transient_error(dl, monkeypatch):
    calls = _fake_get(monkeypatch, FakeResponse(503), FakeResponse(200, b"b" * 300))
    assert dl.download_year("4012403", "SK", dl.CURRENT_YEAR)
    assert len(calls) == 2
