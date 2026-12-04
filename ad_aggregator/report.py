"""Rank campaigns by exact CTR / CPA and write the result CSV files."""

import csv
import heapq
from collections.abc import Iterable, Mapping
from fractions import Fraction
from pathlib import Path

from ad_aggregator.models import CampaignTotals

TOP_LIMIT = 10
CTR_FILENAME = "top10_ctr.csv"
CPA_FILENAME = "top10_cpa.csv"
CTR_DECIMALS = 4
MONEY_DECIMALS = 2
OUTPUT_COLUMNS = (
    "campaign_id",
    "total_impressions",
    "total_clicks",
    "total_spend",
    "total_conversions",
    "CTR",
    "CPA",
)

RankedCampaign = tuple[str, CampaignTotals]
ScoredCampaign = tuple[Fraction, str, CampaignTotals]


def top_by_ctr(
    campaigns: Mapping[str, CampaignTotals], limit: int = TOP_LIMIT
) -> list[RankedCampaign]:
    """Highest exact CTR first, ties by campaign_id; campaigns without impressions excluded."""
    scored = (
        (-ctr, name, totals)
        for name, totals in campaigns.items()
        if (ctr := totals.ctr) is not None
    )
    return _smallest(scored, limit)


def top_by_cpa(
    campaigns: Mapping[str, CampaignTotals], limit: int = TOP_LIMIT
) -> list[RankedCampaign]:
    """Lowest exact CPA first, ties by campaign_id; campaigns without conversions excluded."""
    scored = (
        (cpa, name, totals) for name, totals in campaigns.items() if (cpa := totals.cpa) is not None
    )
    return _smallest(scored, limit)


def format_fixed(value: Fraction, decimals: int) -> str:
    """Render a non-negative fraction with round-half-up, without going through float."""
    scale = 10**decimals
    scaled, remainder = divmod(value.numerator * scale, value.denominator)
    if 2 * remainder >= value.denominator:
        scaled += 1
    whole, fraction = divmod(scaled, scale)
    return f"{whole}.{fraction:0{decimals}d}"


def to_row(campaign_id: str, totals: CampaignTotals) -> list[str]:
    return [
        campaign_id,
        str(totals.impressions),
        str(totals.clicks),
        format_fixed(totals.spend, MONEY_DECIMALS),
        str(totals.conversions),
        _format_optional(totals.ctr, CTR_DECIMALS),
        _format_optional(totals.cpa, MONEY_DECIMALS),
    ]


def write_reports(output_dir: Path, campaigns: Mapping[str, CampaignTotals]) -> list[Path]:
    """Write both ranking files into output_dir (created if missing) and return their paths."""
    output_dir.mkdir(parents=True, exist_ok=True)
    reports = {CTR_FILENAME: top_by_ctr(campaigns), CPA_FILENAME: top_by_cpa(campaigns)}
    paths = []
    for filename, ranked in reports.items():
        path = output_dir / filename
        write_csv(path, ranked)
        paths.append(path)
    return paths


def write_csv(path: Path, ranked: list[RankedCampaign]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(OUTPUT_COLUMNS)
        writer.writerows(to_row(name, totals) for name, totals in ranked)


def _format_optional(value: Fraction | None, decimals: int) -> str:
    return "" if value is None else format_fixed(value, decimals)


def _smallest(scored: Iterable[ScoredCampaign], limit: int) -> list[RankedCampaign]:
    best = heapq.nsmallest(limit, scored, key=lambda entry: (entry[0], entry[1]))
    return [(name, totals) for _, name, totals in best]
