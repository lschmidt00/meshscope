"""PDF-Renderer für Netzwerkberichte auf Basis von ReportLab (Planung A-5).

ReportLab ist reines Python und braucht unter Windows keine Systembibliotheken (anders als
WeasyPrint mit GTK). Diagramme werden mit ``reportlab.graphics`` als Vektorgrafik gezeichnet.

Gestaltung wie in der App (docs/07-frontend.md): validierte Datenpalette, Statusfarben stets
zusammen mit Text, Beschriftungen in Textfarbe, ruhige Gitterlinien.

Schrift: die PDF-Standardschrift Helvetica (keine Einbettung nötig, WinAnsi-Zeichensatz).
Zeichen außerhalb davon (z. B. „−“, „≥“, „→“) werden vor der Ausgabe ersetzt.
"""

from __future__ import annotations

import io
import itertools
import math
from collections.abc import Callable, Sequence
from datetime import datetime, tzinfo
from typing import Any, Final
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    KeepTogether,
    ListFlowable,
    ListItem,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from fmo.domain.models import PlacementVerdict, Priority, Severity
from fmo.domain.reporting import ComponentLine, ReportData, TrendPoint, TrendSection

# --------------------------------------------------------------------------- Gestaltung
INK: Final = colors.HexColor("#1d2433")
SECONDARY: Final = colors.HexColor("#4d5766")
MUTED: Final = colors.HexColor("#7b8494")
BORDER: Final = colors.HexColor("#d9dde3")
GRID: Final = colors.HexColor("#e7eaee")
SURFACE: Final = colors.HexColor("#f5f7fa")
SERIES_1: Final = colors.HexColor("#2a78d6")

STATUS_GOOD: Final = colors.HexColor("#0ca30c")
STATUS_WARNING: Final = colors.HexColor("#fab219")
STATUS_SERIOUS: Final = colors.HexColor("#ec835a")
STATUS_CRITICAL: Final = colors.HexColor("#d03b3b")

FONT: Final = "Helvetica"
FONT_BOLD: Final = "Helvetica-Bold"

PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN: Final = 18 * mm
CONTENT_WIDTH: Final = PAGE_WIDTH - 2 * MARGIN

_REPLACEMENTS: Final = {
    "\u2212": "-",  # Minuszeichen
    "\u2265": ">=",
    "\u2264": "<=",
    "\u2192": "->",
    "\u2190": "<-",
    "\u2248": "ca.",
    "\u0394": "Delta ",
    "\u2713": "",
    "\u2009": " ",  # schmales Leerzeichen
    "\u202f": " ",  # schmales geschütztes Leerzeichen
    "\u00a0": " ",  # geschütztes Leerzeichen
}


def pdf_text(value: str) -> str:
    """Bereitet Text für die Standardschrift auf (WinAnsi) – ohne XML-Escaping."""
    for old, new in _REPLACEMENTS.items():
        value = value.replace(old, new)
    return value.encode("cp1252", errors="replace").decode("cp1252")


def para_text(value: str) -> str:
    """Text für ``Paragraph`` (enthält Mini-HTML): aufbereitet und XML-escaped."""
    return escape(pdf_text(value))


def number(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def signed(value: float, digits: int = 1) -> str:
    return ("+" if value > 0 else "") + number(value, digits)


def score_status(score: float | None) -> tuple[colors.Color, str]:
    """Statusfarbe und -text eines 0–100-Werts (identisch zur App)."""
    if score is None:
        return MUTED, "keine Daten"
    if score >= 75:  # noqa: PLR2004
        return STATUS_GOOD, "gut"
    if score >= 60:  # noqa: PLR2004
        return STATUS_WARNING, "mäßig"
    if score >= 40:  # noqa: PLR2004
        return STATUS_SERIOUS, "schwach"
    return STATUS_CRITICAL, "kritisch"


PRIORITY_COLORS: Final = {
    Priority.CRITICAL: STATUS_CRITICAL,
    Priority.HIGH: STATUS_SERIOUS,
    Priority.MEDIUM: STATUS_WARNING,
    Priority.LOW: SERIES_1,
    Priority.INFO: MUTED,
}
SEVERITY_COLORS: Final = {
    Severity.CRITICAL: STATUS_CRITICAL,
    Severity.WARNING: STATUS_WARNING,
    Severity.INFO: MUTED,
}
VERDICT_COLORS: Final = {
    PlacementVerdict.KEEP: STATUS_GOOD,
    PlacementVerdict.WIRED: STATUS_GOOD,
    PlacementVerdict.MOVE_AWAY: STATUS_WARNING,
    PlacementVerdict.MOVE_CLOSER: STATUS_SERIOUS,
    PlacementVerdict.USE_WIRED: STATUS_CRITICAL,
}


def _styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName=FONT, fontSize=9.5, leading=13, textColor=INK)
    return {
        "base": base,
        "small": ParagraphStyle(
            "small", parent=base, fontSize=8, leading=10.5, textColor=SECONDARY
        ),
        "method": ParagraphStyle(
            "method", parent=base, fontSize=8, leading=10.5, textColor=SECONDARY, spaceAfter=4
        ),
        "muted": ParagraphStyle("muted", parent=base, fontSize=8, leading=10.5, textColor=MUTED),
        "title": ParagraphStyle(
            "title", parent=base, fontName=FONT_BOLD, fontSize=20, leading=24, spaceAfter=2
        ),
        "subtitle": ParagraphStyle(
            "subtitle", parent=base, fontSize=11, leading=15, textColor=SECONDARY
        ),
        "h2": ParagraphStyle(
            "h2",
            parent=base,
            fontName=FONT_BOLD,
            fontSize=13,
            leading=17,
            spaceBefore=12,
            spaceAfter=6,
        ),
        "h3": ParagraphStyle(
            "h3", parent=base, fontName=FONT_BOLD, fontSize=10, leading=13, spaceAfter=2
        ),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8.5, leading=11),
        "cell_bold": ParagraphStyle(
            "cell_bold", parent=base, fontName=FONT_BOLD, fontSize=8.5, leading=11
        ),
        "cell_head": ParagraphStyle(
            "cell_head",
            parent=base,
            fontName=FONT_BOLD,
            fontSize=8,
            leading=10,
            textColor=SECONDARY,
        ),
        "right": ParagraphStyle("right", parent=base, fontSize=8.5, leading=11, alignment=TA_RIGHT),
    }


# --------------------------------------------------------------------------- Diagramme
def _status_mark(x: float, y: float, color: colors.Color, size: float = 7) -> Rect:
    return Rect(x, y, size, size, fillColor=color, strokeColor=None)


def category_bars(components: Sequence[ComponentLine], width: float) -> Drawing:
    """Horizontale Balken je Teilbewertung (0–100) mit Wert, Statustext und Gewicht."""
    row_h = 19
    label_w = 112
    value_w = 132
    track_w = width - label_w - value_w
    height = row_h * len(components) + 14
    drawing = Drawing(width, height)
    # Skala oben: 0, 50, 100
    for tick in (0, 25, 50, 75, 100):
        x = label_w + track_w * tick / 100
        drawing.add(Line(x, 10, x, height - 12, strokeColor=GRID, strokeWidth=0.6))
        drawing.add(
            String(
                x,
                height - 9,
                str(tick),
                fontName=FONT,
                fontSize=7,
                fillColor=MUTED,
                textAnchor="middle",
            )
        )
    for index, component in enumerate(components):
        y = height - 14 - row_h * (index + 1) + 5
        drawing.add(
            String(0, y + 3, pdf_text(component.label), fontName=FONT, fontSize=8.5, fillColor=INK)
        )
        drawing.add(Rect(label_w, y, track_w, 10, fillColor=SURFACE, strokeColor=None))
        color, status = score_status(component.score)
        if component.score is not None:
            drawing.add(
                Rect(
                    label_w,
                    y,
                    track_w * max(component.score, 0) / 100,
                    10,
                    fillColor=color,
                    strokeColor=None,
                )
            )
            value = f"{number(component.score, 0)}"
        else:
            value = "–"
        x = label_w + track_w + 8
        drawing.add(String(x, y + 2, value, fontName=FONT_BOLD, fontSize=8.5, fillColor=INK))
        drawing.add(_status_mark(x + 20, y + 1.5, color))
        drawing.add(
            String(x + 31, y + 2, pdf_text(status), fontName=FONT, fontSize=8, fillColor=INK)
        )
        drawing.add(
            String(
                width,
                y + 2,
                f"Gewicht {number(component.weight * 100, 0)} %",
                fontName=FONT,
                fontSize=7.5,
                fillColor=MUTED,
                textAnchor="end",
            )
        )
    return drawing


def _segments(points: Sequence[TrendPoint]) -> list[list[TrendPoint]]:
    """Teilt die Reihe an Messlücken, damit fehlende Zeiträume nicht überbrückt werden."""
    if len(points) < 2:  # noqa: PLR2004
        return [list(points)] if points else []
    gaps = sorted((b.ts - a.ts).total_seconds() for a, b in itertools.pairwise(points))
    median = gaps[len(gaps) // 2]
    limit = max(3 * median, 3 * 3600.0)
    segments: list[list[TrendPoint]] = [[points[0]]]
    for previous, current in itertools.pairwise(points):
        if (current.ts - previous.ts).total_seconds() > limit:
            segments.append([])
        segments[-1].append(current)
    return segments


def trend_chart(
    trend: TrendSection,
    start: datetime,
    end: datetime,
    width: float,
    *,
    tz: tzinfo | None,
    height: float = 150,
) -> Drawing:
    """Liniendiagramm des Health-Scores über den Berichtszeitraum."""
    drawing = Drawing(width, height)
    left, right, bottom, top = 28, 6, 18, 8
    plot_w = width - left - right
    plot_h = height - bottom - top
    values = [p.value for p in trend.points]
    low = max(0.0, math.floor((min(values) - 5) / 10) * 10) if values else 0.0
    low = min(low, 60.0)
    span_s = max((end - start).total_seconds(), 1.0)

    def sx(ts: datetime) -> float:
        return left + plot_w * min(max((ts - start).total_seconds() / span_s, 0.0), 1.0)

    def sy(value: float) -> float:
        return bottom + plot_h * (value - low) / (100 - low)

    step = 10 if 100 - low <= 50 else 20  # noqa: PLR2004
    tick = low
    while tick <= 100:  # noqa: PLR2004
        y = sy(tick)
        drawing.add(Line(left, y, left + plot_w, y, strokeColor=GRID, strokeWidth=0.6))
        drawing.add(
            String(
                left - 4,
                y - 2.5,
                f"{tick:.0f}",
                fontName=FONT,
                fontSize=7,
                fillColor=MUTED,
                textAnchor="end",
            )
        )
        tick += step
    # Notengrenzen als Referenz (B ab 75, A ab 90)
    for threshold, label in ((90, "A"), (75, "B")):
        if threshold > low:
            y = sy(threshold)
            drawing.add(
                Line(
                    left,
                    y,
                    left + plot_w,
                    y,
                    strokeColor=MUTED,
                    strokeWidth=0.5,
                    strokeDashArray=[2, 2],
                )
            )
            drawing.add(
                String(
                    left + plot_w - 2,
                    y + 2,
                    f"Note {label}",
                    fontName=FONT,
                    fontSize=6.5,
                    fillColor=MUTED,
                    textAnchor="end",
                )
            )
    drawing.add(Line(left, bottom, left + plot_w, bottom, strokeColor=MUTED, strokeWidth=0.8))
    ticks = 6
    for index in range(ticks):
        ts = start + (end - start) * index / (ticks - 1)
        x = sx(ts)
        drawing.add(Line(x, bottom, x, bottom - 3, strokeColor=MUTED, strokeWidth=0.6))
        anchor = "start" if index == 0 else "end" if index == ticks - 1 else "middle"
        drawing.add(
            String(
                x,
                bottom - 11,
                ts.astimezone(tz).strftime("%d.%m."),
                fontName=FONT,
                fontSize=7,
                fillColor=MUTED,
                textAnchor=anchor,
            )
        )
    for segment in _segments(trend.points):
        if len(segment) == 1:
            p = segment[0]
            drawing.add(Circle(sx(p.ts), sy(p.value), 1.8, fillColor=SERIES_1, strokeColor=None))
            continue
        coords: list[float] = []
        for p in segment:
            coords.extend((sx(p.ts), sy(p.value)))
        drawing.add(
            PolyLine(
                coords, strokeColor=SERIES_1, strokeWidth=1.6, strokeLineJoin=1, strokeLineCap=1
            )
        )
    if trend.points:
        last = trend.points[-1]
        drawing.add(
            Circle(
                sx(last.ts),
                sy(last.value),
                2.4,
                fillColor=SERIES_1,
                strokeColor=colors.white,
                strokeWidth=0.8,
            )
        )
    return drawing


def score_tile(total: float, grade: str, rating: str, size: float = 120) -> Drawing:
    """Kachel mit Gesamtwert, Note und Statustext."""
    drawing = Drawing(size, size * 0.82)
    h = size * 0.82
    drawing.add(
        Rect(0, 0, size, h, rx=6, ry=6, fillColor=SURFACE, strokeColor=BORDER, strokeWidth=0.6)
    )
    drawing.add(
        String(
            size / 2,
            h - 16,
            "Health-Score",
            fontName=FONT,
            fontSize=8,
            fillColor=SECONDARY,
            textAnchor="middle",
        )
    )
    text = number(total, 0)
    drawing.add(
        String(
            size / 2 - 6,
            h / 2 - 8,
            text,
            fontName=FONT_BOLD,
            fontSize=34,
            fillColor=INK,
            textAnchor="middle",
        )
    )
    tw = stringWidth(text, FONT_BOLD, 34)
    drawing.add(
        String(
            size / 2 - 6 + tw / 2 + 2, h / 2 - 8, "/100", fontName=FONT, fontSize=9, fillColor=MUTED
        )
    )
    color, _ = score_status(total)
    label = pdf_text(f"Note {grade} – {rating}")
    lw = stringWidth(label, FONT_BOLD, 9) + 11
    x = (size - lw) / 2
    drawing.add(_status_mark(x, 12, color))
    drawing.add(String(x + 11, 12.5, label, fontName=FONT_BOLD, fontSize=9, fillColor=INK))
    return drawing


class _Swatch(Flowable):
    """Kleines Farbquadrat für Tabellenzellen (Status stets zusätzlich als Text)."""

    def __init__(self, color: colors.Color, size: float = 7) -> None:
        super().__init__()
        self.color = color
        self.size = size
        self.width = size
        self.height = size

    def draw(self) -> None:
        self.canv.setFillColor(self.color)
        self.canv.rect(0, 1, self.size, self.size, stroke=0, fill=1)


# --------------------------------------------------------------------------- Dokument
def _numbered_canvas(footer_left: str) -> type[Canvas]:
    class NumberedCanvas(Canvas):
        """Schreibt „Seite x von y“ erst, wenn die Seitenzahl feststeht."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._pages: list[dict[str, Any]] = []

        def showPage(self) -> None:  # noqa: N802 - ReportLab-API
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                self._footer(total)
                super().showPage()
            super().save()

        def _footer(self, total: int) -> None:
            self.saveState()
            self.setStrokeColor(BORDER)
            self.setLineWidth(0.5)
            self.line(MARGIN, 12 * mm, PAGE_WIDTH - MARGIN, 12 * mm)
            self.setFont(FONT, 7.5)
            self.setFillColor(MUTED)
            self.drawString(MARGIN, 8 * mm, footer_left)
            self.drawRightString(
                PAGE_WIDTH - MARGIN, 8 * mm, f"Seite {self._pageNumber} von {total}"
            )
            self.restoreState()

    return NumberedCanvas


class ReportLabPdfRenderer:
    """Implementiert ``ReportRendererPort``."""

    media_type = "application/pdf"
    file_extension = "pdf"

    def __init__(self, *, tz: tzinfo | None = None, compress: bool = True) -> None:
        """``tz``: Zeitzone für Datumsangaben (Standard: die des Systems).
        ``compress=False`` erzeugt unkomprimierte Seiten (für Tests lesbar)."""
        self._tz = tz
        self._compress = compress

    def _dt(self, value: datetime, fmt: str = "%d.%m.%Y %H:%M") -> str:
        return value.astimezone(self._tz).strftime(fmt)

    def render(self, report: ReportData) -> bytes:
        buffer = io.BytesIO()
        meta = report.meta
        footer = pdf_text(
            f"FRITZ! Mesh Optimizer {meta.app_version} · {meta.network_name} · "
            f"erstellt {self._dt(meta.generated_at)}"
        )
        doc = BaseDocTemplate(
            buffer,
            pagesize=A4,
            leftMargin=MARGIN,
            rightMargin=MARGIN,
            topMargin=MARGIN,
            bottomMargin=18 * mm,
            title=pdf_text(f"Netzwerkbericht {meta.network_name}"),
            author="FRITZ! Mesh Optimizer",
            subject="Analyse des FRITZ!-Mesh-Netzwerks",
            creator=f"FRITZ! Mesh Optimizer {meta.app_version}",
            pageCompression=1 if self._compress else 0,
        )
        frame = Frame(
            MARGIN,
            18 * mm,
            CONTENT_WIDTH,
            PAGE_HEIGHT - MARGIN - 18 * mm,
            id="body",
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
        )
        doc.addPageTemplates([PageTemplate(id="page", frames=[frame])])
        doc.build(self._story(report), canvasmaker=_numbered_canvas(footer))
        return buffer.getvalue()

    # ------------------------------------------------------------------ Abschnitte
    def _story(self, report: ReportData) -> list[Flowable]:
        s = _styles()
        story: list[Flowable] = []
        sections: Sequence[Callable[[ReportData, dict[str, ParagraphStyle]], list[Flowable]]] = (
            self._header,
            self._summary,
            self._trend,
            self._recommendations,
            self._placement,
            self._devices,
            self._findings,
            self._method,
        )
        for section in sections:
            story.extend(section(report, s))
        return story

    def _header(self, report: ReportData, s: dict[str, ParagraphStyle]) -> list[Flowable]:
        meta = report.meta
        if meta.period_start >= meta.period_end:
            period = f"Momentaufnahme vom {self._dt(meta.generated_at)}"
        else:
            days = meta.period_days
            period = (
                f"Zeitraum {self._dt(meta.period_start, '%d.%m.%Y')} – "
                f"{self._dt(meta.period_end, '%d.%m.%Y')} ({days} {'Tag' if days == 1 else 'Tage'})"
                f" · erstellt am {self._dt(meta.generated_at)}"
            )
        flow: list[Flowable] = [
            Paragraph("Netzwerkbericht", s["title"]),
            Paragraph(para_text(meta.network_name), s["subtitle"]),
            Spacer(1, 2),
            Paragraph(para_text(period), s["small"]),
        ]
        if meta.anonymized:
            flow.append(
                Paragraph(
                    "Anonymisierte Fassung: MAC-Adressen entfernt, IP-Adressen gekürzt, "
                    "Gerätenamen ersetzt.",
                    s["small"],
                )
            )
        flow.append(Spacer(1, 10))
        return flow

    def _summary(self, report: ReportData, s: dict[str, ParagraphStyle]) -> list[Flowable]:
        health = report.health
        trend = report.trend
        facts = [
            ("Mesh-Geräte", str(len(report.devices))),
            ("Endgeräte online", f"{report.clients.online} von {report.clients.total}"),
            ("Offene Empfehlungen", str(len(report.recommendations))),
            (
                "Strukturwechsel im Zeitraum",
                f"{trend.structure_changes} bei {trend.snapshot_count} Messungen"
                if trend.snapshot_count
                else "keine Messungen",
            ),
            ("Datenabdeckung", f"{number(health.coverage * 100, 0)} %"),
            ("Bewertet am", self._dt(health.computed_at)),
        ]
        fact_table = Table(
            [
                [Paragraph(para_text(k), s["small"]), Paragraph(para_text(v), s["cell_bold"])]
                for k, v in facts
            ],
            colWidths=[62 * mm, CONTENT_WIDTH - 62 * mm - 50 * mm],
            style=TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LINEBELOW", (0, 0), (-1, -2), 0.4, GRID),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ]
            ),
        )
        tile = score_tile(health.total, health.grade.value, health.rating, size=46 * mm)
        top = Table(
            [[tile, fact_table]],
            colWidths=[50 * mm, CONTENT_WIDTH - 50 * mm],
            style=TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ]
            ),
        )
        flow: list[Flowable] = [top, Paragraph("Teilbewertungen", s["h2"])]
        flow.append(category_bars(health.components, CONTENT_WIDTH))
        details = [
            Paragraph(f"<b>{para_text(c.label)}:</b> {para_text(c.explanation)}", s["small"])
            for c in health.components
        ]
        flow.extend([Spacer(1, 4), *details])
        return flow

    def _trend(self, report: ReportData, s: dict[str, ParagraphStyle]) -> list[Flowable]:
        trend = report.trend
        meta = report.meta
        flow: list[Flowable] = [
            CondPageBreak(70 * mm),
            Paragraph("Verlauf des Health-Scores", s["h2"]),
        ]
        if len(trend.points) < 2:  # noqa: PLR2004
            flow.append(
                Paragraph(
                    "Für einen Verlauf liegen im Zeitraum noch zu wenige Messungen vor. "
                    "Die App misst automatisch alle 15 Minuten, solange sie läuft.",
                    s["base"],
                )
            )
            return flow
        flow.append(
            trend_chart(trend, meta.period_start, meta.period_end, CONTENT_WIDTH, tz=self._tz)
        )
        stats = [
            f"Durchschnitt {number(trend.mean or 0)}",
            f"Minimum {number(trend.minimum or 0)}",
            f"Maximum {number(trend.maximum or 0)}",
        ]
        if trend.change is not None:
            stats.append(f"Veränderung {signed(trend.change)} Punkte")
        stats.append(f"{len(trend.points)} Messwerte")
        flow.append(Spacer(1, 2))
        flow.append(Paragraph(para_text(" · ".join(stats)), s["small"]))
        flow.append(
            Paragraph(
                "Ältere Werte sind zu Stundenmitteln verdichtet. Lücken in der Linie bedeuten, "
                "dass die App in dieser Zeit nicht gemessen hat.",
                s["muted"],
            )
        )
        return flow

    def _recommendations(self, report: ReportData, s: dict[str, ParagraphStyle]) -> list[Flowable]:
        flow: list[Flowable] = [CondPageBreak(70 * mm), Paragraph("Empfehlungen", s["h2"])]
        if not report.recommendations:
            flow.append(
                Paragraph("Keine offenen Empfehlungen – das Mesh ist gut eingerichtet.", s["base"])
            )
        for index, rec in enumerate(report.recommendations, start=1):
            meta_parts = [rec.priority_label, rec.category_label]
            if rec.expected_gain_points:
                meta_parts.append(f"ca. {signed(rec.expected_gain_points)} Punkte")
            head = Table(
                [
                    [
                        _Swatch(PRIORITY_COLORS[rec.priority]),
                        Paragraph(f"{index}. {para_text(rec.title)}", s["h3"]),
                    ]
                ],
                colWidths=[10, CONTENT_WIDTH - 10],
                style=TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (0, 0), 2),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ]
                ),
            )
            block: list[Flowable] = [
                head,
                Paragraph(para_text(" · ".join(meta_parts)), s["small"]),
                Spacer(1, 2),
                Paragraph(para_text(rec.description), s["base"]),
            ]
            if rec.actions:
                block.append(
                    ListFlowable(
                        [
                            ListItem(Paragraph(para_text(a), s["base"]), leftIndent=12)
                            for a in rec.actions
                        ],
                        bulletType="bullet",
                        start="•",
                        leftIndent=12,
                        bulletFontSize=8,
                    )
                )
            block.append(Spacer(1, 8))
            flow.append(KeepTogether(block))
        if report.closed_counts:
            closed = ", ".join(f"{count} {label}" for label, count in report.closed_counts)
            flow.append(Paragraph(para_text(f"Nicht mehr offen: {closed}."), s["muted"]))
        return flow

    def _table(
        self,
        header: Sequence[str],
        rows: Sequence[Sequence[Flowable | str]],
        widths: Sequence[float],
        s: dict[str, ParagraphStyle],
    ) -> Table:
        data: list[list[Flowable | str]] = [
            [Paragraph(para_text(h), s["cell_head"]) for h in header],
            *[list(r) for r in rows],
        ]
        return Table(
            data,
            colWidths=list(widths),
            repeatRows=1,
            style=TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.8, MUTED),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.4, GRID),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            ),
        )

    def _status_cell(
        self, color: colors.Color, text: str, s: dict[str, ParagraphStyle], width: float
    ) -> Table:
        return Table(
            [[_Swatch(color), Paragraph(para_text(text), s["cell"])]],
            colWidths=[10, width - 16],
            style=TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            ),
        )

    def _placement(self, report: ReportData, s: dict[str, ParagraphStyle]) -> list[Flowable]:
        if not report.placement:
            return []
        widths = [30 * mm, 26 * mm, 36 * mm, 13 * mm]
        widths.append(CONTENT_WIDTH - sum(widths))
        rows = [
            [
                Paragraph(para_text(p.device_label), s["cell_bold"]),
                Paragraph(para_text(p.parent_label), s["cell"]),
                self._status_cell(VERDICT_COLORS[p.verdict], p.verdict_label, s, widths[2]),
                Paragraph(
                    f"{number(p.distance_factor, 2)}" if p.distance_factor is not None else "–",
                    s["right"],
                ),
                Paragraph(para_text(p.explanation), s["cell"]),
            ]
            for p in report.placement
        ]
        return [
            CondPageBreak(50 * mm),
            Paragraph("Standortberatung", s["h2"]),
            self._table(
                ["Gerät", "Verbunden mit", "Empfehlung", "Faktor", "Begründung"], rows, widths, s
            ),
            Spacer(1, 3),
            Paragraph(
                "Faktor: geschätzte neue Entfernung zum übergeordneten Gerät relativ zur heutigen "
                "(0,5 = halb so weit). Wände und Decken beeinflussen das Ergebnis deutlich.",
                s["muted"],
            ),
        ]

    def _devices(self, report: ReportData, s: dict[str, ParagraphStyle]) -> list[Flowable]:
        widths = [36 * mm, 23 * mm, 28 * mm, 27 * mm, 13 * mm]
        widths.insert(4, CONTENT_WIDTH - sum(widths))
        rows = []
        for device in report.devices:
            name = para_text(device.label)
            if device.mac != "–":
                name += f"<br/><font size=7 color='#7b8494'>{para_text(device.mac)}</font>"
            model = para_text(device.model)
            if device.firmware != "–":
                firmware = para_text(f"FRITZ!OS {device.firmware}")
                model += f"<br/><font size=7 color='#7b8494'>{firmware}</font>"
            connection = (
                "<br/>".join(para_text(c) for c in device.connection) if device.connection else "–"
            )
            if device.parent_label != "–":
                connection = (
                    f"<font color='#4d5766'>an {para_text(device.parent_label)}</font><br/>"
                    + connection
                )
            rows.append(
                [
                    Paragraph(name, s["cell_bold"]),
                    Paragraph(para_text(device.role), s["cell"]),
                    Paragraph(model, s["cell"]),
                    Paragraph(para_text(device.ip_address), s["cell"]),
                    Paragraph(connection, s["cell"]),
                    Paragraph(str(device.client_count), s["right"]),
                ]
            )
        flow: list[Flowable] = [
            CondPageBreak(50 * mm),
            Paragraph("Mesh-Geräte", s["h2"]),
            self._table(
                ["Gerät", "Rolle", "Modell", "IP-Adresse", "Anbindung", "Geräte"], rows, widths, s
            ),
        ]
        clients = report.clients
        if clients.total:
            parts = ", ".join(f"{label}: {count}" for label, count in clients.by_connection)
            text = f"Endgeräte: {clients.online} von {clients.total} verbunden"
            flow.append(Spacer(1, 3))
            flow.append(
                Paragraph(para_text(f"{text} ({parts})." if parts else f"{text}."), s["small"])
            )
        flow.append(
            Paragraph(
                "Anbindung: Band bzw. Medium · aktuelle Empfangsrate · Signalstärke am Gerät. "
                "Repeater nutzen oft mehrere Bänder gleichzeitig; die erste Zeile ist die "
                "Hauptverbindung.",
                s["muted"],
            )
        )
        return flow

    def _findings(self, report: ReportData, s: dict[str, ParagraphStyle]) -> list[Flowable]:
        if not report.findings:
            return []
        widths = [26 * mm, 30 * mm]
        widths.append(CONTENT_WIDTH - sum(widths))
        rows = [
            [
                self._status_cell(SEVERITY_COLORS[f.severity], f.severity_label, s, widths[0]),
                Paragraph(para_text(f.category_label), s["cell"]),
                Paragraph(para_text(f.message), s["cell"]),
            ]
            for f in report.findings
        ]
        return [
            CondPageBreak(40 * mm),
            Paragraph("Befunde der Bewertung", s["h2"]),
            self._table(["Schwere", "Kategorie", "Befund"], rows, widths, s),
        ]

    def _method(self, report: ReportData, s: dict[str, ParagraphStyle]) -> list[Flowable]:
        weights = ", ".join(
            f"{c.label} {number(c.weight * 100, 0)} %" for c in report.health.components
        )
        meta = report.meta
        texts = [
            "Der Health-Score (0–100) fasst sechs Teilbewertungen gewichtet zusammen: "
            f"{weights}. Fehlen für eine Kategorie Daten, wird sie aus der Gewichtung "
            "genommen; die Datenabdeckung zeigt, wie vollständig die Grundlage war.",
            "Noten: A ab 90 (sehr gut), B ab 75 (gut), C ab 60 (befriedigend), "
            "D ab 40 (verbesserungswürdig), darunter F (kritisch).",
            "Grundlage sind die Mesh-Daten der FRITZ!Box (TR-064, nur lesend): Verbindungen, "
            "Datenraten, Signalstärken, Kanäle und Auslastung. Die Werte sind Momentaufnahmen; "
            "der Verlauf entsteht aus den automatischen Messungen der App. Geschätzte "
            "Verbesserungen beruhen auf einer Simulation der Bewertung und sind Richtwerte.",
            f"Bewertungsverfahren {meta.algorithm_version} (Gewichtung {meta.weights_name}). "
            "Der Bericht wurde vollständig lokal erstellt; es wurden keine Daten übertragen.",
        ]
        flow: list[Flowable] = [CondPageBreak(40 * mm), Paragraph("Methodik", s["h2"])]
        flow.extend(Paragraph(para_text(t), s["method"]) for t in texts)
        return flow
