from collections.abc import Callable, Iterable, Mapping
from fractions import Fraction
from pathlib import Path

import pytest

from ad_aggregator.models import CampaignTotals
from ad_aggregator.report import (
    RankedCampaign,
    format_fixed,
    to_row,
    top_by_cpa,
    top_by_ctr,
    write_reports,
)

Ranker = Callable[[Mapping[str, CampaignTotals]], list[RankedCampaign]]

README_CTR_TABLE = [
    "CMP042,125000,6250,12500.50,625,0.0500,20.00",
    "CMP015,340000,15300,30600.25,1530,0.0450,20.00",
    "CMP008,890000,35600,71200.75,3560,0.0400,20.00",
    # The README prints 20.00 here, but 31150.00 / 1557 = 20.0064, which rounds to 20.01.
    "CMP023,445000,15575,31150.00,1557,0.0350,20.01",
    "CMP031,670000,20100,40200.50,2010,0.0300,20.00",
]
README_CPA_TABLE = [
    "CMP007,450000,13500,13500.00,1350,0.0300,10.00",
    "CMP019,780000,23400,23400.00,2340,0.0300,10.00",
    "CMP033,290000,8700,10440.00,870,0.0300,12.00",
    "CMP012,560000,16800,21840.00,1680,0.0300,13.00",
    "CMP025,320000,9600,13440.00,960,0.0300,14.00",
]


def _campaigns_from(table: Iterable[str]) -> dict[str, CampaignTotals]:
    campaigns = {}
    for line in table:
        name, impressions, clicks, spend, conversions, *_ = line.split(",")
        spend_cents = int(spend.replace(".", ""))
        campaigns[name] = CampaignTotals(
            int(impressions), int(clicks), spend_cents, int(conversions)
        )
    return campaigns


@pytest.mark.parametrize(
    ("value", "decimals", "expected"),
    [
        (Fraction(1, 3), 4, "0.3333"),
        (Fraction(2, 3), 4, "0.6667"),
        (Fraction(1, 8), 2, "0.13"),
        (Fraction(5, 1000), 2, "0.01"),
        (Fraction(1250050, 100), 2, "12500.50"),
        (Fraction(0), 2, "0.00"),
        (Fraction(19999, 2000), 3, "10.000"),
    ],
)
def test_format_fixed_rounds_half_up(value: Fraction, decimals: int, expected: str) -> None:
    assert format_fixed(value, decimals) == expected


@pytest.mark.parametrize(
    ("rank", "table"),
    [(top_by_ctr, README_CTR_TABLE), (top_by_cpa, README_CPA_TABLE)],
    ids=["ctr", "cpa"],
)
def test_readme_example_tables_are_reproduced(rank: Ranker, table: list[str]) -> None:
    campaigns = _campaigns_from(reversed(table))

    assert [",".join(to_row(name, totals)) for name, totals in rank(campaigns)] == table


def test_to_row_leaves_undefined_ratios_empty() -> None:
    assert to_row("CMP000", CampaignTotals())[-2:] == ["", ""]


def test_top_by_ctr_orders_desc_with_campaign_id_tiebreak() -> None:
    campaigns = {
        "C": CampaignTotals(100, 5, 0, 0),
        "B": CampaignTotals(100, 10, 0, 0),
        "A": CampaignTotals(200, 10, 0, 0),
        "Z": CampaignTotals(0, 0, 0, 0),
    }
    assert [name for name, _ in top_by_ctr(campaigns)] == ["B", "A", "C"]


def test_top_by_ctr_uses_exact_ratios_where_floats_tie() -> None:
    campaigns = {
        "A": CampaignTotals(3, 1, 0, 0),
        "B": CampaignTotals(3 * 10**17, 10**17 + 1, 0, 0),
    }
    assert 1 / 3 == (10**17 + 1) / (3 * 10**17)
    assert [name for name, _ in top_by_ctr(campaigns)] == ["B", "A"]


def test_top_by_cpa_orders_asc_and_excludes_zero_conversions() -> None:
    campaigns = {
        "D": CampaignTotals(10, 1, 5000, 0),
        "C": CampaignTotals(10, 1, 3000, 2),
        "B": CampaignTotals(10, 1, 1500, 1),
        "A": CampaignTotals(10, 1, 4000, 4),
    }
    assert [name for name, _ in top_by_cpa(campaigns)] == ["A", "B", "C"]


def test_top_lists_are_limited() -> None:
    campaigns = {f"CMP{i:03d}": CampaignTotals(100, i, 100 * i, i) for i in range(1, 16)}

    assert [name for name, _ in top_by_ctr(campaigns, limit=3)] == ["CMP015", "CMP014", "CMP013"]
    assert len(top_by_cpa(campaigns)) == 10


def test_write_reports_creates_both_files(tmp_path: Path) -> None:
    campaigns = {
        "CMP001": CampaignTotals(26000, 640, 9370, 12),
        "CMP002": CampaignTotals(8000, 120, 2800, 0),
    }
    output = tmp_path / "nested" / "results"

    paths = write_reports(output, campaigns)

    assert [path.name for path in paths] == ["top10_ctr.csv", "top10_cpa.csv"]
    header = "campaign_id,total_impressions,total_clicks,total_spend,total_conversions,CTR,CPA\n"
    assert (output / "top10_ctr.csv").read_text() == (
        header + "CMP001,26000,640,93.70,12,0.0246,7.81\n" + "CMP002,8000,120,28.00,0,0.0150,\n"
    )
    assert (output / "top10_cpa.csv").read_text() == (
        header + "CMP001,26000,640,93.70,12,0.0246,7.81\n"
    )
