import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.index.store import InMemoryStore
from app.services import build_services

MOCK_MAIN = Path(__file__).resolve().parents[3] / "confluence" / "mock-server" / "main.py"


@pytest.fixture(scope="session")
def mock_module():
    spec = importlib.util.spec_from_file_location("mock_confluence", MOCK_MAIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def mock_http(mock_module):
    with TestClient(mock_module.app) as client:
        client.post("/sim/reset")
        yield client


@pytest.fixture
def services(mock_http):
    settings = Settings(confluence_base_url="http://testserver")
    return build_services(settings, http=mock_http, store=InMemoryStore())


@pytest.fixture
def crawled(services):
    services.stats = services.pipeline.crawl()
    return services
