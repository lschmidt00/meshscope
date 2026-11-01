from __future__ import annotations

import re
from datetime import UTC, timedelta
from pathlib import Path

import pytest

from fmo.core.errors import NotFoundError, ValidationError
from fmo.domain.models import RecommendationStatus
from fmo.domain.reporting import TrendPoint, build_report
from fmo.infrastructure.reporting.files import LocalReportFileStore
from fmo.infrastructure.reporting.pdf import (
    STATUS_CRITICAL,
    STATUS_GOOD,
    STATUS_SERIOUS,
    STATUS_WARNING,
    ReportLabPdfRenderer,
    _segments,
    number,
    para_text,
    pdf_text,
    score_status,
    signed,
)
from tests.integration.test_health import MASTER_MAC
from tests.unit.test_reporting_builder import NOW, TOPOLOGY, _input

RENDERER = ReportLabPdfRenderer(tz=UTC, compress=False)


def _trend(days: int = 30, gap_days: tuple[int, int] | None = (12, 14)) -> list[TrendPoint]:
    start = NOW - timedelta(days=days)
    points = []
    t = start + timedelta(days=1)
    while t <= NOW:
        if gap_days is None or not (
            start + timedelta(days=gap_days[0]) < t < start + timedelta(days=gap_days[1])
        ):
            points.append(TrendPoint(t, 80 + (t.hour % 7)))
        t += timedelta(hours=2)
    return points


def page_count(pdf: bytes) -> int:
    return len(re.findall(rb"/Type /Page\b", pdf))


def test_pdf_text_replaces_characters_outside_winansi() -> None:
    assert pdf_text("−62 dBm ≥ −67 → ok ≈ 3 Δ") == "-62 dBm >= -67 -> ok ca. 3 Delta "
    assert pdf_text("Größe „gut“ – • …") == "Größe „gut“ – • …"
    assert pdf_text("日本") == "??"
    assert para_text("<b> & ≤") == "&lt;b&gt; &amp; &lt;="


def test_number_formatting_and_status() -> None:
    assert number(85.04) == "85,0"
    assert number(0.4, 2) == "0,40"
    assert signed(1.25) == "+1,2"
    assert signed(-3.0) == "-3,0"
    assert signed(0.0) == "0,0"
    assert score_status(None)[1] == "keine Daten"
    assert score_status(75) == (STATUS_GOOD, "gut")
    assert score_status(60) == (STATUS_WARNING, "mäßig")
    assert score_status(40) == (STATUS_SERIOUS, "schwach")
    assert score_status(39.9) == (STATUS_CRITICAL, "kritisch")


def test_segments_split_at_measurement_gaps() -> None:
    assert _segments([]) == []
    single = [TrendPoint(NOW, 1.0)]
    assert _segments(single) == [single]
    points = _trend(gap_days=(12, 14))
    segments = _segments(points)
    assert len(segments) == 2
    assert sum(len(s) for s in segments) == len(points)
    assert len(_segments(_trend(gap_days=None))) == 1


def test_full_report_renders_all_sections() -> None:
    report = build_report(_input(trend=_trend(), snapshot_count=300, structure_changes=2))
    pdf = RENDERER.render(report)

    assert pdf.startswith(b"%PDF-")
    assert pdf.rstrip().endswith(b"%%EOF")
    pages = page_count(pdf)
    assert pages >= 3
    for heading in [
        b"Netzwerkbericht",
        b"Teilbewertungen",
        b"Verlauf des Health-Scores",
        b"Empfehlungen",
        b"Standortberatung",
        b"Mesh-Ger",
        b"Befunde der Bewertung",
        b"Methodik",
        b"Familie Beispiel",
        b"Zeitraum 02.10.2026",
        b"Note B",
        f"Seite {pages} von {pages}".encode(),
        str(MASTER_MAC).encode(),
    ]:
        assert heading in pdf, heading
    assert b"Ver\\344nderung" in pdf  # Umlaute als WinAnsi-Oktalcode
    assert b"/Title (Netzwerkbericht Familie Beispiel)" in pdf


def test_anonymized_report_contains_no_identifying_data() -> None:
    report = build_report(_input(trend=_trend()), anonymize=True)
    pdf = RENDERER.render(report)
    assert b"Anonymisierte Fassung" in pdf
    assert b"Mesh-Netzwerk" in pdf
    assert b"Familie Beispiel" not in pdf
    for node in TOPOLOGY.nodes:
        if node.mac is not None:
            assert str(node.mac).encode() not in pdf
        if node.ip_address is not None:
            assert f"({node.ip_address})".encode() not in pdf


def test_minimal_report_without_history_and_recommendations() -> None:
    report = build_report(
        _input(
            recommendations=[],
            placement=[],
            trend=[TrendPoint(NOW, 85.0)],
            period_start=NOW,
            period_end=NOW,
        )
    )
    pdf = RENDERER.render(report)
    assert b"Momentaufnahme vom 01.11.2026 12:00" in pdf
    assert b"zu wenige Messungen" in pdf
    assert b"Keine offenen Empfehlungen" in pdf
    assert b"Standortberatung" not in pdf


def test_closed_recommendations_note_and_compressed_output() -> None:
    items = list(_input().recommendations)
    rec, _ = items[0]
    report = build_report(_input(recommendations=[*items[1:], (rec, RecommendationStatus.DONE)]))
    pdf = RENDERER.render(report)
    assert b"Nicht mehr offen: 1 erledigt." in pdf

    compressed = ReportLabPdfRenderer(tz=UTC).render(report)
    assert len(compressed) < len(pdf)
    assert b"Nicht mehr offen" not in compressed
    assert b"/FlateDecode" in compressed


def test_renderer_metadata() -> None:
    assert RENDERER.media_type == "application/pdf"
    assert RENDERER.file_extension == "pdf"


# --------------------------------------------------------------------------- Dateiablage
def test_file_store_roundtrip(tmp_path: Path) -> None:
    store = LocalReportFileStore(tmp_path / "reports")
    store.write("bericht-1.pdf", b"%PDF-1")
    assert store.read("bericht-1.pdf") == b"%PDF-1"
    store.write("bericht-1.pdf", b"%PDF-2")  # atomar ersetzt
    assert store.read("bericht-1.pdf") == b"%PDF-2"
    assert [p.name for p in (tmp_path / "reports").iterdir()] == ["bericht-1.pdf"]
    store.delete("bericht-1.pdf")
    store.delete("bericht-1.pdf")  # idempotent
    with pytest.raises(NotFoundError):
        store.read("bericht-1.pdf")


@pytest.mark.parametrize(
    "name", ["../geheim.pdf", "a/b.pdf", "..", ".versteckt", "x\\y.pdf", "", "a..pdf"]
)
def test_file_store_rejects_paths(tmp_path: Path, name: str) -> None:
    store = LocalReportFileStore(tmp_path)
    with pytest.raises(ValidationError):
        store.read(name)
    with pytest.raises(ValidationError):
        store.delete(name)


def test_file_store_cleans_up_temp_file_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalReportFileStore(tmp_path)

    def fail(self: Path, target: Path) -> Path:
        raise OSError("Datenträger voll")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError, match="Datenträger voll"):
        store.write("bericht.pdf", b"x")
    assert list(tmp_path.iterdir()) == []
