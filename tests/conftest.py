"""
pytest configuration: opt-in flags for network and database checks, plus two
guards that run around every other test.

    pytest              offline: code, logic and local data
    pytest --network    + ECCC Datamart checks
    pytest --db         + READ-ONLY checks against the production database
"""

import socket
import sys

import pytest


def pytest_addoption(parser):
    parser.addoption("--network", action="store_true",
                     help="also run ECCC data-source checks (dd.weather.gc.ca)")
    parser.addoption("--db", action="store_true",
                     help="also run READ-ONLY SELECT checks against production PowerbyChirality")


def pytest_collection_modifyitems(config, items):
    for item in items:
        if "network" in item.keywords and not config.getoption("--network"):
            item.add_marker(pytest.mark.skip(reason="ECCC check - run with --network"))
        if "db" in item.keywords and not config.getoption("--db"):
            item.add_marker(pytest.mark.skip(reason="production DB read - run with --db"))


@pytest.fixture(autouse=True)
def _offline_unless_marked(request, monkeypatch):
    """Unmarked tests can't open sockets, so an offline run really is offline."""
    if request.node.get_closest_marker("network") or request.node.get_closest_marker("db"):
        return

    def refuse(*args, **kwargs):
        raise RuntimeError("network access from an offline test - mark it @pytest.mark.network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(autouse=True)
def _config_never_imported(request):
    """Only db tests may load config.py (it holds the database password)."""
    yield
    if not request.node.get_closest_marker("db"):
        assert "config" not in sys.modules, "a non-db test imported config.py"
