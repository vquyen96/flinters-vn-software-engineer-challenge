"""Data structures shared by the reader, the engine and the report."""

from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction

MAX_MALFORMED_SAMPLES = 5
MAX_SAMPLE_BYTES = 200
CENTS_PER_DOLLAR = 100


class MalformedReason(StrEnum):
    """Why a data row could not be read unambiguously and was skipped."""

    LINE_TOO_LONG = "line too long"
    INVALID_QUOTING = "invalid quoting"
    WRONG_COLUMN_COUNT = "wrong column count"
    INVALID_CAMPAIGN_ID = "empty or non-UTF-8 campaign_id"
    INVALID_INTEGER = "impressions, clicks or conversions not a non-negative integer"
    INVALID_SPEND = "spend not a non-negative amount with at most two decimals"


@dataclass(slots=True)
class CampaignTotals:
    """Running totals of one campaign; spend is kept in integer cents to stay exact."""

    impressions: int = 0
    clicks: int = 0
    spend_cents: int = 0
    conversions: int = 0

    def add(self, impressions: int, clicks: int, spend_cents: int, conversions: int) -> None:
        self.impressions += impressions
        self.clicks += clicks
        self.spend_cents += spend_cents
        self.conversions += conversions

    def merge(self, other: "CampaignTotals") -> None:
        self.add(other.impressions, other.clicks, other.spend_cents, other.conversions)

    @property
    def spend(self) -> Fraction:
        return Fraction(self.spend_cents, CENTS_PER_DOLLAR)

    @property
    def ctr(self) -> Fraction | None:
        """Exact click-through rate, or None when there were no impressions."""
        if self.impressions == 0:
            return None
        return Fraction(self.clicks, self.impressions)

    @property
    def cpa(self) -> Fraction | None:
        """Exact cost per acquisition in dollars, or None when there were no conversions."""
        if self.conversions == 0:
            return None
        return Fraction(self.spend_cents, self.conversions * CENTS_PER_DOLLAR)


@dataclass(frozen=True, slots=True)
class MalformedSample:
    """A rejected row kept for logging; line_number is 1-based."""

    line_number: int
    reason: MalformedReason
    text: str


@dataclass(slots=True)
class RangeResult:
    """What one worker found in its byte range.

    Totals are keyed by the raw campaign_id bytes (surrounding whitespace included);
    the engine normalises keys when merging. Sample line numbers are range-local.
    """

    totals: dict[bytes, CampaignTotals] = field(default_factory=dict)
    lines_read: int = 0
    valid_rows: int = 0
    blank_lines: int = 0
    malformed: Counter[MalformedReason] = field(default_factory=Counter)
    samples: list[MalformedSample] = field(default_factory=list)

    def record_malformed(self, reason: MalformedReason, line: bytes) -> None:
        self.malformed[reason] += 1
        if len(self.samples) < MAX_MALFORMED_SAMPLES:
            text = line[:MAX_SAMPLE_BYTES].decode("utf-8", errors="replace")
            self.samples.append(MalformedSample(self.lines_read, reason, text))


@dataclass(slots=True)
class AggregationResult:
    """Merged outcome of a whole file; sample line numbers are file-global."""

    campaigns: dict[str, CampaignTotals] = field(default_factory=dict)
    lines_read: int = 0
    valid_rows: int = 0
    blank_lines: int = 0
    malformed: Counter[MalformedReason] = field(default_factory=Counter)
    samples: list[MalformedSample] = field(default_factory=list)
