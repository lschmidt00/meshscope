from __future__ import annotations

import hashlib
import io
import logging
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from fmo import cli
from fmo.api.app import API_PREFIX, create_app
from fmo.application.use_cases.networks import NetworkQueries
from fmo.application.use_cases.recommendations import GenerateRecommendations
from fmo.application.use_cases.reports import GenerateReport, ReportQueries, download_name
from fmo.core.config import Settings
from fmo.core.errors import NotFoundError, ValidationError
from fmo.domain.recommendations.engine import RecommendationEngine
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.report_repository import SqlReportRepository
from fmo.infrastructure.reporting.files import LocalReportFileStore
from fmo.infrastructure.reporting.pdf import ReportLabPdfRenderer
from tests.conftest import TEST_TOKEN
from tests.fakes import FakeInspector, FakeTopologyReader, InMemoryReportFiles, fake_adapters
from tests.integration.test_health import OWN, READING, World


class ReportWorld(World):
    def __init__(self, database: Database) -> None:
        super().__init__(database)
        self.files = InMemoryReportFiles()
        renderer = ReportLabPdfRenderer(compress=False)
        self.generate = GenerateReport(
            uow_factory=self.uow_factory,
            clock=self.clock,
            compute_health=self.compute,
            renderer=renderer,
            files=self.files,
            app_version="1.2.3",
        )
        self.reports = ReportQueries(
            uow_factory=self.uow_factory, files=self.files, media_type=renderer.media_type
        )
        self.recommend = GenerateRecommendations(
            compute_health=self.compute,
            uow_factory=self.uow_factory,
            clock=self.clock,
            engine=RecommendationEngine(),
        )


@pytest.fixture
def world(database: Database) -> ReportWorld:
    return ReportWorld(database)


def test_report_requires_topology_and_valid_period(world: ReportWorld) -> None:
    with pytest.raises(NotFoundError, match="keine Topologie"):
        world.generate.execute(world.network_id)
    with pytest.raises(NotFoundError):
        world.generate.execute(999)
    for days in (0, 366):
        with pytest.raises(ValidationError, match="Zeitraum"):
            world.generate.execute(world.network_id, period_days=days)
    assert world.files.files == {}


def test_report_computes_missing_health_score_from_snapshot(world: ReportWorld) -> None:
    world.refresh.execute(world.network_id)
    assert world.queries.list_scores(world.network_id).total == 0

    stored = world.generate.execute(world.network_id, period_days=7)

    assert world.queries.list_scores(world.network_id).total == 1
    assert stored.health_score_id == world.queries.latest(world.network_id).id
    assert stored.period_end - stored.period_start == timedelta(days=7)
    assert stored.title == "Netzwerkbericht Zuhause"
    assert not stored.anonymized
    content = world.files.files[stored.file_name]
    assert content.startswith(b"%PDF-")
    assert stored.size_bytes == len(content)
    assert stored.file_sha256 == hashlib.sha256(content).hexdigest()
    assert stored.file_name.startswith(f"bericht-{world.network_id}-20261031-120000-")
    assert stored.file_name.endswith(".pdf")
    # Ohne Messwerte stammt der Verlauf aus den gespeicherten Scores (hier nur einer).
    assert b"zu wenige Messungen" in content


def test_report_uses_measurements_and_recommendations(world: ReportWorld) -> None:
    for _ in range(3):
        world.recommend.execute(world.network_id, refresh_topology=True)
        world.clock.advance(3600)
    open_count = len(world.recommend.execute(world.network_id).recommendations)

    stored = world.generate.execute(world.network_id, period_days=30, anonymize=True)

    content = world.files.files[stored.file_name]
    assert stored.anonymized
    assert stored.title == "Netzwerkbericht Mesh-Netzwerk"
    assert b"Verlauf des Health-Scores" in content
    assert b"3 Messwerte" in content
    assert b"Zuhause" not in content
    assert str(OWN.mac).encode() not in content
    assert b"Offene Empfehlungen" in content
    assert open_count > 0


def test_report_queries_download_and_delete(
    world: ReportWorld, caplog: pytest.LogCaptureFixture
) -> None:
    world.refresh.execute(world.network_id)
    first = world.generate.execute(world.network_id)
    world.clock.advance(60)
    second = world.generate.execute(world.network_id, anonymize=True)

    assert [r.id for r in world.reports.list(world.network_id)] == [second.id, first.id]
    assert world.reports.get(world.network_id, first.id) == first
    with pytest.raises(NotFoundError):
        world.reports.get(world.network_id, 999)
    with pytest.raises(NotFoundError):
        world.reports.list(999)

    file = world.reports.file(world.network_id, second.id)
    assert file.media_type == "application/pdf"
    assert file.download_name == "Mesh-Bericht_2026-10-31_1201_anonym.pdf"
    assert file.content == world.files.files[second.file_name]
    assert download_name(first) == "Mesh-Bericht_2026-10-31_1200.pdf"

    world.files.files[first.file_name] = b"manipuliert"
    with caplog.at_level(logging.WARNING):
        assert world.reports.file(world.network_id, first.id).content == b"manipuliert"
    assert "Berichtsdatei wurde verändert" in caplog.text

    world.reports.delete(world.network_id, first.id)
    assert first.file_name not in world.files.files
    assert [r.id for r in world.reports.list(world.network_id)] == [second.id]
    with pytest.raises(NotFoundError):
        world.reports.delete(world.network_id, first.id)

    del world.files.files[second.file_name]
    with pytest.raises(NotFoundError, match="existiert nicht mehr"):
        world.reports.file(world.network_id, second.id)


def test_file_removed_when_saving_metadata_fails(
    world: ReportWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.refresh.execute(world.network_id)

    def broken(self: SqlReportRepository, report: object) -> object:
        raise RuntimeError("Datenbank gesperrt")

    monkeypatch.setattr(SqlReportRepository, "add", broken)
    with pytest.raises(RuntimeError, match="gesperrt"):
        world.generate.execute(world.network_id)
    assert world.files.files == {}


def test_deleting_network_removes_report_files(world: ReportWorld) -> None:
    world.refresh.execute(world.network_id)
    stored = world.generate.execute(world.network_id)
    networks = NetworkQueries(
        uow_factory=world.uow_factory, credentials=world.store, report_files=world.files
    )
    networks.delete_network(world.network_id)
    assert stored.file_name not in world.files.files


# --------------------------------------------------------------------------- API
@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    adapters = fake_adapters(
        inspector=FakeInspector(devices=[OWN]),
        topology=FakeTopologyReader(reading=READING),
        report_files=LocalReportFileStore(settings.reports_dir),
    )
    app = create_app(settings, api_token=SecretStr(TEST_TOKEN), adapters=adapters)
    with TestClient(app, headers={"Authorization": f"Bearer {TEST_TOKEN}"}) as client:
        yield client


def test_reports_api_flow(api: TestClient, settings: Settings) -> None:
    network_id = api.post(
        f"{API_PREFIX}/networks",
        json={"ip_address": "192.168.178.1", "username": "fmo", "password": "richtig"},
    ).json()["network"]["id"]
    base = f"{API_PREFIX}/networks/{network_id}/reports"

    assert api.get(base).json() == []
    assert api.post(base, json={}).status_code == 404  # noch keine Topologie
    assert api.post(base, json={"period_days": 0}).status_code == 422
    assert api.post(base, json={"unbekannt": 1}).status_code == 422
    assert api.post(f"{API_PREFIX}/networks/{network_id}/topology/refresh").status_code == 201

    created = api.post(base, json={"period_days": 7, "anonymize": True})
    assert created.status_code == 201
    body = created.json()
    assert created.headers["location"] == f"{base}/{body['id']}"
    assert body["anonymized"] is True
    assert body["download_name"].endswith("_anonym.pdf")
    assert body["size_bytes"] > 1000
    assert api.get(f"{base}/{body['id']}").json() == body
    assert [r["id"] for r in api.get(base).json()] == [body["id"]]

    files = list(Path(settings.reports_dir).iterdir())
    assert len(files) == 1

    download = api.get(f"{base}/{body['id']}/file")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/pdf"
    assert download.headers["content-disposition"] == (
        f"attachment; filename*=UTF-8''{body['download_name']}"
    )
    assert download.headers["cache-control"] == "no-store"
    assert download.content.startswith(b"%PDF-")
    assert hashlib.sha256(download.content).hexdigest() == body["file_sha256"]

    assert api.get(f"{base}/999").status_code == 404
    assert api.get(f"{base}/999/file").status_code == 404
    assert api.delete(f"{base}/{body['id']}").status_code == 204
    assert api.delete(f"{base}/{body['id']}").status_code == 404
    assert list(Path(settings.reports_dir).iterdir()) == []


def test_reports_api_requires_token(settings: Settings) -> None:
    app = create_app(settings, api_token=SecretStr(TEST_TOKEN), adapters=fake_adapters())
    with TestClient(app) as client:
        assert client.get(f"{API_PREFIX}/networks/1/reports").status_code == 401
        assert client.get(f"{API_PREFIX}/networks/1/reports/1/file").status_code == 401


# --------------------------------------------------------------------------- CLI
def test_cli_writes_report(tmp_path: Path) -> None:
    target = tmp_path / "bericht.pdf"
    out = io.StringIO()
    code = cli.main(
        ["--ip", "192.168.178.1", "--report", str(target), "--anonymize"],
        adapters=fake_adapters(topology=FakeTopologyReader(reading=READING)),
        settings=Settings(credential_store="memory", data_dir=tmp_path),
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    assert code == cli.EXIT_OK
    content = target.read_bytes()
    assert content.startswith(b"%PDF-")
    assert b"Momentaufnahme" in content
    assert b"Mesh-Netzwerk" in content
    assert str(OWN.mac).encode() not in content
    text = out.getvalue()
    assert "Bericht gespeichert" in text
    assert "anonymisiert" in text
    assert "Health-Score 85.0 (Note B)" in text


def test_cli_report_requires_ip(tmp_path: Path) -> None:
    code = cli.main(
        ["--report", str(tmp_path / "x.pdf")],
        adapters=fake_adapters(),
        settings=Settings(credential_store="memory", data_dir=tmp_path),
    )
    assert code == cli.EXIT_USAGE
