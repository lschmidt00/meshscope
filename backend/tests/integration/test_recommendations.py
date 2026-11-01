from __future__ import annotations

import io
import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from fmo import cli
from fmo.api.app import API_PREFIX, create_app
from fmo.application.ports.topology import TopologyReading
from fmo.application.use_cases.recommendations import (
    GenerateRecommendations,
    PlacementQueries,
    RecommendationQueries,
)
from fmo.core.config import Settings
from fmo.core.errors import NotFoundError, ValidationError
from fmo.domain.models import (
    HealthCategory,
    Priority,
    Recommendation,
    RecommendationStatus,
)
from fmo.domain.recommendations.engine import RecommendationEngine
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.repositories import SqlUnitOfWork
from tests.conftest import TEST_TOKEN
from tests.fakes import FakeInspector, FakeTopologyReader, fake_adapters
from tests.integration.test_health import OBSERVATION, OWN, READING, World

NOW = datetime(2026, 11, 1, 12, tzinfo=UTC)


def rec(rule: str, subject: str | None = "s", **kwargs: object) -> Recommendation:
    defaults: dict[str, object] = {
        "priority": Priority.MEDIUM,
        "category": HealthCategory.SIGNAL,
        "title": f"Titel {rule}",
        "description": "Beschreibung",
        "actions": ("Schritt 1",),
        "subject_key": subject,
        "subject_label": "Gerät",
        "expected_gain_points": 1.5,
        "evidence": {"wert": 1},
    }
    defaults.update(kwargs)
    return Recommendation(rule_id=rule, **defaults)  # type: ignore[arg-type]


class TestRepositorySync:
    @pytest.fixture
    def network_id(self, world: World) -> int:
        return world.network_id

    @pytest.fixture
    def world(self, database: Database) -> World:
        return World(database)

    def test_status_lifecycle(self, database: Database, network_id: int) -> None:
        def sync(*recs: Recommendation):  # type: ignore[no-untyped-def]
            with SqlUnitOfWork(database) as uow:
                return {
                    s.recommendation.fingerprint: s
                    for s in uow.recommendations.sync(network_id, None, recs, NOW)
                }

        first = sync(rec("A"), rec("B"), rec("C"), rec("D"))
        assert {s.status for s in first.values()} == {RecommendationStatus.OPEN}

        with SqlUnitOfWork(database) as uow:
            uow.recommendations.set_status(
                network_id, first["B:s"].id, RecommendationStatus.DISMISSED, NOW
            )
            uow.recommendations.set_status(
                network_id, first["C:s"].id, RecommendationStatus.DONE, NOW
            )

        second = sync(rec("A", title="neu"), rec("B"), rec("C"), rec("E", subject=None))
        assert second["A:s"].recommendation.title == "neu"
        assert second["A:s"].id == first["A:s"].id
        assert second["B:s"].status is RecommendationStatus.DISMISSED  # bleibt verworfen
        assert second["C:s"].status is RecommendationStatus.OPEN  # tritt erneut auf → wieder offen
        assert second["D:s"].status is RecommendationStatus.RESOLVED
        assert second["D:s"].resolved_at == NOW
        assert second["E:-"].status is RecommendationStatus.OPEN

        third = sync(rec("D"))
        assert (
            third["D:s"].status is RecommendationStatus.OPEN
        )  # automatisch geschlossen → neu offen
        assert third["D:s"].resolved_at is None
        assert third["B:s"].status is RecommendationStatus.DISMISSED  # verworfen bleibt unverändert

        with SqlUnitOfWork(database) as uow:
            open_only = uow.recommendations.list(network_id, [RecommendationStatus.OPEN])
            assert [s.recommendation.rule_id for s in open_only] == ["D"]
            assert uow.recommendations.get(network_id, 9999) is None
            assert (
                uow.recommendations.set_status(network_id, 9999, RecommendationStatus.DONE, NOW)
                is None
            )

    def test_list_sorted_by_priority_and_gain(self, database: Database, network_id: int) -> None:
        with SqlUnitOfWork(database) as uow:
            stored = uow.recommendations.sync(
                network_id,
                None,
                [
                    rec("low", priority=Priority.LOW, expected_gain_points=9.0),
                    rec("mid-small", expected_gain_points=1.0),
                    rec("mid-big", expected_gain_points=3.0),
                    rec("crit", priority=Priority.CRITICAL, expected_gain_points=None),
                ],
                NOW,
            )
        assert [s.recommendation.rule_id for s in stored] == ["crit", "mid-big", "mid-small", "low"]

    def test_unit_of_work_outside_context(self, database: Database) -> None:
        with pytest.raises(RuntimeError):
            _ = SqlUnitOfWork(database).recommendations


class TestUseCases:
    @pytest.fixture
    def world(self, database: Database) -> World:
        return World(database)

    def test_generate_and_queries(self, world: World) -> None:
        generate = GenerateRecommendations(
            compute_health=world.compute,
            uow_factory=world.uow_factory,
            clock=world.clock,
            engine=RecommendationEngine(),
        )
        queries = RecommendationQueries(uow_factory=world.uow_factory, clock=world.clock)
        run = generate.execute(world.network_id, refresh_topology=True)
        assert run.health.score.total == 85.0
        assert len(run.recommendations) == 8
        first = run.recommendations[0]
        assert first.recommendation.rule_id == "R10_band_steering"

        dismissed = queries.set_status(world.network_id, first.id, RecommendationStatus.DISMISSED)
        assert dismissed.status is RecommendationStatus.DISMISSED
        assert dismissed.resolved_at == world.clock.now()
        assert len(queries.list(world.network_id, [RecommendationStatus.OPEN])) == 7

        # Nach dem Umstellen des Repeaters 2400 (5 GHz nicht mehr „zu weit“) erneut bewerten
        world.reader.reading = TopologyReading(
            observation=replace(
                OBSERVATION,
                links=tuple(
                    replace(link, placement_hint=None, signal_2_dbm=-62)
                    if link.uid == "nl-264"
                    else link
                    for link in OBSERVATION.links
                ),
            ),
            device=OWN,
            mesh_available=True,
        )
        world.clock.advance(3600)
        rerun = generate.execute(world.network_id, refresh_topology=True)
        by_key = {
            (s.recommendation.rule_id, s.recommendation.subject_label): s
            for s in rerun.recommendations
        }
        moved = by_key[("R01_repeater_move_closer", "FRITZ!Repeater 2400")]
        assert moved.status is RecommendationStatus.RESOLVED
        assert by_key[("R10_band_steering", None)].status is RecommendationStatus.DISMISSED

        with pytest.raises(ValidationError):
            queries.set_status(world.network_id, first.id, RecommendationStatus.RESOLVED)
        with pytest.raises(NotFoundError):
            queries.set_status(world.network_id, 9999, RecommendationStatus.DONE)
        with pytest.raises(NotFoundError):
            queries.list(9999)

    def test_placement_queries(self, world: World) -> None:
        placement = PlacementQueries(uow_factory=world.uow_factory)
        with pytest.raises(NotFoundError, match="keine Topologie"):
            placement.advise(world.network_id)
        world.refresh.execute(world.network_id)
        advice = {a.node_label: a.verdict.value for a in placement.advise(world.network_id)}
        assert advice == {
            "FRITZ!Repeater 2400": "move_closer",
            "FRITZ!Box 7490": "keep",
            "FRITZ!WLAN Repeater 1750E": "move_closer",
        }


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    adapters = fake_adapters(
        inspector=FakeInspector(devices=[OWN]), topology=FakeTopologyReader(reading=READING)
    )
    app = create_app(settings, api_token=SecretStr(TEST_TOKEN), adapters=adapters)
    with TestClient(app, headers={"Authorization": f"Bearer {TEST_TOKEN}"}) as client:
        yield client


def test_recommendation_api_flow(api: TestClient) -> None:
    network_id = api.post(
        f"{API_PREFIX}/networks",
        json={"ip_address": "192.168.178.1", "username": "fmo", "password": "richtig"},
    ).json()["network"]["id"]
    base = f"{API_PREFIX}/networks/{network_id}"

    assert api.get(f"{base}/placement").status_code == 404
    assert api.get(f"{base}/recommendations").json() == []

    run = api.post(f"{base}/recommendations/refresh", params={"refresh_topology": "true"})
    assert run.status_code == 200
    body = run.json()
    assert body["health"]["total"] == 85.0
    items = body["recommendations"]
    assert len(items) == 8
    top = items[0]
    assert top["rule_id"] == "R10_band_steering"
    assert top["status"] == "open"
    assert top["priority"] == "medium"
    assert top["expected_gain_points"] > 0
    assert top["actions"]

    patched = api.patch(f"{base}/recommendations/{top['id']}", json={"status": "done"})
    assert patched.status_code == 200
    assert patched.json()["status"] == "done"
    assert len(api.get(f"{base}/recommendations").json()) == 7
    done = api.get(
        f"{base}/recommendations", params=[("status", "done"), ("status", "dismissed")]
    ).json()
    assert [r["id"] for r in done] == [top["id"]]

    rerun = api.post(f"{base}/recommendations/refresh", params={"include_closed": "true"}).json()
    assert {r["status"] for r in rerun["recommendations"]} == {
        "open"
    }  # erledigt, aber erneut aufgetreten

    assert (
        api.patch(f"{base}/recommendations/{top['id']}", json={"status": "resolved"}).status_code
        == 422
    )
    assert (
        api.patch(f"{base}/recommendations/{top['id']}", json={"status": "kaputt"}).status_code
        == 422
    )
    assert api.patch(f"{base}/recommendations/9999", json={"status": "done"}).status_code == 404

    placement = api.get(f"{base}/placement").json()
    assert (placement[0]["node_label"], placement[0]["verdict"]) == (
        "FRITZ!Repeater 2400",
        "move_closer",
    )
    assert placement[0]["distance_factor"] == 0.4
    assert {b["band"] for b in placement[0]["bands"]} == {"2.4GHz", "5GHz"}


def test_cli_recommendations() -> None:
    adapters = fake_adapters(topology=FakeTopologyReader(reading=READING))
    out = io.StringIO()
    code = cli.main(
        ["--ip", "192.168.178.1", "--recommendations"],
        adapters=adapters,
        settings=Settings(credential_store="memory"),
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    text = out.getvalue()
    assert code == cli.EXIT_OK
    assert "Standortberatung:" in text
    assert "FRITZ!Repeater 2400: näher heran" in text
    assert "Empfehlungen (8), wichtigste zuerst:" in text
    assert "1. [MITTEL] 5-GHz-fähige Geräte ins 5-GHz-Band bringen" in text

    out = io.StringIO()
    cli.main(
        ["--ip", "192.168.178.1", "--recommendations", "--json"],
        adapters=adapters,
        settings=Settings(credential_store="memory"),
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    payload = json.loads(out.getvalue())
    assert len(payload["recommendations"]) == 8
    assert payload["placement"][0]["verdict"] == "move_closer"
    assert cli.main(["--recommendations"], adapters=adapters) == cli.EXIT_USAGE


def test_format_without_recommendations() -> None:
    from fmo.domain.models import Grade, HealthScore, ScoringWeights

    score = HealthScore(
        total=97.0, grade=Grade.A, components=(), weights=ScoringWeights(), coverage=1.0
    )
    assert "Keine Empfehlungen" in cli.format_recommendations(score, [], [])
