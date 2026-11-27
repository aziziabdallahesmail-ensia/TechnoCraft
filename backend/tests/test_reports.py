"""Dashboard report: figure collection and PDF rendering, without a database."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from technocraft_backend import reports
from technocraft_backend.preprocessing import LOCAL_TIME
from technocraft_backend.schemas import (
    ActivityFilters,
    Anomaly,
    AnomalyList,
    Context,
    Coverage,
    Freshness,
    GroupMetrics,
    Metrics,
    Summary,
    TrendPoint,
    Trends,
)

START, END = date(2026, 9, 1), date(2026, 9, 14)


def metrics(count, declined=0, amount=100):
    return {
        "transaction_count": count,
        "total_amount": Decimal(count * amount),
        "average_amount": Decimal(amount) if count else None,
        "active_merchants": min(count, 3),
        "accepted_count": count - declined,
        "declined_count": declined,
        "declined_rate": declined / count if count else None,
    }


class FakeAnalytics:
    """Stands in for ``Analytics`` and records which figures the report asked for."""

    def __init__(self, empty=False):
        self.empty = empty
        self.calls = []

    def context(self, filters):
        self.calls.append("context")
        resolved = filters.model_copy(
            update={"start_date": filters.start_date or START, "end_date": filters.end_date or END}
        )
        return Context(
            version="v1",
            filters=resolved,
            coverage=Coverage(start_date=date(2026, 1, 1), end_date=END),
            freshness=Freshness(
                latest_transaction_at=datetime(2026, 9, 14, 23, tzinfo=UTC),
                last_processed_at=None,
                last_published_at=None,
                worker_heartbeat_at=None,
                state="current",
                data_available=True,
            ),
        )

    def summary(self, context):
        current = Metrics(**metrics(0 if self.empty else 140, 0 if self.empty else 14))
        return Summary(
            context=context,
            current=current,
            previous=Metrics(**metrics(120, 6)),
            previous_period=Coverage(start_date=date(2026, 8, 18), end_date=date(2026, 8, 31)),
            change_percent={"transaction_count": 16.7, "declined_rate": 66.7},
        )

    def trends(self, context, granularity):
        self.calls.append(f"trends:{granularity}")
        days = (context.filters.end_date - context.filters.start_date).days + 1
        return Trends(
            context=context,
            granularity=granularity,
            items=[
                TrendPoint(
                    timestamp=datetime.combine(
                        context.filters.start_date + timedelta(days=i), datetime.min.time()
                    ).replace(tzinfo=LOCAL_TIME),
                    **metrics(0 if self.empty or i == 3 else 10 + i, i % 3),
                )
                for i in range(days)
            ],
        )

    def group_rows(self, context, group_by):
        self.calls.append(f"group:{group_by}")
        if self.empty:
            return []
        keys = {
            "transaction_status": ["Accepted", "Declined", "__MISSING__"],
            "payment_channel": ["TPE", "Web", "Mobile", "__MISSING__"],
            "merchant_category": [f"Category {i}" for i in range(30)],
            "merchant_id": [f"M{i:04d}" for i in range(14)],
        }[group_by]
        return [GroupMetrics(key=key, **metrics(40 - i, i % 5)) for i, key in enumerate(keys)]


def anomaly(i, level):
    return Anomaly(
        id=f"ep-{i}",
        merchant_id=f"M{i:04d}",
        period=Coverage(start_date=date(2026, 9, 2), end_date=date(2026, 9, 2 + i % 3)),
        anomaly_type="SPIKE_DECLINED" if i % 2 else "DROP_VOLUME",
        score=0.9 - i / 50,
        criticality=level,
        days=1 + i % 3,
    )


def fake_anomalies(calls, available=True):
    def listing(filters, kind, level, limit):
        calls.append((filters.start_date, filters.end_date, kind, level, limit))
        if not available:
            return AnomalyList(limit=limit, offset=0)
        items = [anomaly(i, ("critical", "high", "medium", "low")[i % 4]) for i in range(limit)]
        total = 2 if (kind or level) else 21
        return AnomalyList(
            availability="available", total=total, items=items[:total], limit=limit, offset=0
        )

    return listing


def pages(pdf: bytes) -> int:
    return pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page ")


def text_of(pdf: bytes) -> str:
    return pdf.decode("latin-1")


@pytest.fixture(autouse=True)
def readable_pdf(monkeypatch, request):
    """Uncompressed, unencoded content streams and a standard font, so tests can look for
    rendered text (embedded TrueType text is stored as glyph codes)."""
    from reportlab import rl_config

    monkeypatch.setattr(rl_config, "pageCompression", 0)
    monkeypatch.setattr(rl_config, "useA85", 0)
    if "console_font" not in request.keywords:
        standard = {
            "regular": "Helvetica",
            "medium": "Helvetica",
            "semibold": "Helvetica-Bold",
            "bold": "Helvetica-Bold",
        }
        monkeypatch.setattr(reports, "fonts", lambda: standard)
    reports.styles.cache_clear()
    yield
    reports.styles.cache_clear()


def test_collect_scopes_every_figure_to_the_resolved_period():
    db, calls = FakeAnalytics(), []
    data = reports.collect(
        db,
        fake_anomalies(calls),
        ActivityFilters(payment_channel="TPE"),
        ["anomalies", "summary"],
        datetime(2026, 9, 15, tzinfo=UTC),
    )
    # Sections keep the report's fixed order, whatever order was requested.
    assert data.sections == ["summary", "anomalies"]
    # The anomaly listing uses the period the dashboard resolved, not an open range.
    assert {(c[0], c[1]) for c in calls} == {(START, END)}
    assert data.anomaly_levels == {"critical": 2, "high": 2, "medium": 2, "low": 2}
    assert set(data.anomaly_types) == set(reports.ANOMALY_TYPE_LABEL)
    # Highlights need daily points and channels; unrequested figures are not computed.
    assert "group:payment_channel" in db.calls
    assert "group:merchant_category" not in db.calls
    assert data.context.filters.payment_channel == "TPE"


def test_full_report_renders_every_section():
    db, calls = FakeAnalytics(), []
    data = reports.collect(
        db,
        fake_anomalies(calls),
        ActivityFilters(merchant_category="Category 1", source_split="train"),
        list(reports.SECTIONS),
        datetime(2026, 9, 15, 10, tzinfo=UTC),
    )
    pdf = reports.render_pdf(data)
    assert pdf.startswith(b"%PDF")
    assert pages(pdf) >= 3
    text = text_of(pdf)
    assert "filters do not apply to this section" not in text
    for heading in (
        "Network overview",
        "Indicators",
        "Highlights",
        "Activity over time",
        "Transaction outcomes",
        "Payment channels",
        "Merchant categories",
        "Merchant watchlist",
        "Highest-scoring episodes",
        "Historical \\(train\\)",
        "Category 1",
    ):
        assert heading in text, heading
    # Long breakdowns are capped in the table and the remainder is reported.
    assert "5 smaller category groups not listed" in text
    assert reports.filename(data) == "satim-network-report_2026-09-01_2026-09-14.pdf"


def test_anomaly_section_says_channel_filters_do_not_apply():
    data = reports.collect(
        FakeAnalytics(),
        fake_anomalies([]),
        ActivityFilters(payment_channel="TPE"),
        ["anomalies"],
        datetime(2026, 9, 15, tzinfo=UTC),
    )
    assert "filters do not apply to this section" in text_of(reports.render_pdf(data))


def test_report_without_activity_or_detection_results_still_renders():
    data = reports.collect(
        FakeAnalytics(empty=True),
        fake_anomalies([], available=False),
        ActivityFilters(start_date=date(2026, 9, 1), end_date=date(2026, 9, 1)),
        list(reports.SECTIONS),
        datetime(2026, 9, 15, tzinfo=UTC),
    )
    text = text_of(reports.render_pdf(data))
    assert "No transactions in this period." in text
    assert "has not published results yet" in text


@pytest.mark.console_font
def test_report_uses_the_console_font():
    data = reports.collect(
        FakeAnalytics(),
        fake_anomalies([]),
        ActivityFilters(),
        list(reports.SECTIONS),
        datetime(2026, 9, 15, tzinfo=UTC),
    )
    pdf = reports.render_pdf(data)
    assert reports.fonts()["bold"] == "Montserrat-Bold"
    assert b"Montserrat-Bold" in pdf and b"Montserrat-Regular" in pdf
    assert b"/FontFile2" in pdf  # embedded, so it renders the same everywhere


def test_filters_accept_several_values():
    query = reports.ReportQuery(
        merchant_id=["M0001", "M0002"],
        payment_channel=["TPE"],
        source_split=["train", "live"],
        sections=["summary"],
    )
    filters = query.filters()
    assert isinstance(filters, reports.ReportFilters)
    assert filters.merchant_id == ["M0001", "M0002"]
    assert "sections" not in filters.model_dump()
    with pytest.raises(ValidationError):
        reports.ReportQuery(source_split=["train", "archive"])
    with pytest.raises(ValidationError):
        reports.ReportQuery(merchant_id=[""])


def test_multi_value_filters_are_listed_in_the_report_scope():
    data = reports.collect(
        FakeAnalytics(),
        fake_anomalies([]),
        reports.ReportFilters(
            payment_channel=["TPE", "Web"],
            merchant_id=["M1", "M2", "M3", "M4"],
            source_split=["train"],
        ),
        ["summary"],
        datetime(2026, 9, 15, tzinfo=UTC),
    )
    text = text_of(reports.render_pdf(data))
    assert "TPE, Web" in text
    assert "4 merchants" in text
    assert "Historical \\(train\\)" in text
    assert "All categories" in text


def test_report_query_validates_sections():
    assert reports.ReportQuery().sections == list(reports.SECTIONS)
    with pytest.raises(ValidationError):
        reports.ReportQuery(sections=["summary", "cards"])
    with pytest.raises(ValidationError):
        reports.ReportQuery(sections=[])


def test_highlights_ignore_rows_without_a_recorded_channel():
    data = reports.collect(
        FakeAnalytics(),
        fake_anomalies([]),
        ActivityFilters(),
        ["summary"],
        datetime(2026, 9, 15, tzinfo=UTC),
    )
    # "__MISSING__" has the highest rejection rate in the fake rows but is not a channel.
    assert data.channels[-1].key == "__MISSING__"
    channel_line = next(h for h in reports.highlights(data) if "Payment channel" in h)
    assert "Not recorded" not in channel_line and "Mobile" in channel_line


@pytest.mark.parametrize(
    ("top", "whole", "step"),
    [(9, True, 5), (10, True, 5), (3, True, 1), (0.06, False, 0.02), (185e6, False, 50e6)],
)
def test_axis_steps_are_round(top, whole, step):
    assert reports.nice_step(top, whole=whole) == pytest.approx(step)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(Decimal("104890000"), "104.89M"), (Decimal("250000"), "250.00K"), (Decimal("12.5"), "12.50")],
)
def test_big_amounts_match_the_console_format(value, expected):
    assert reports.fmt_big(value) == expected
