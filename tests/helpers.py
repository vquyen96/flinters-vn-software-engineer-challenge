from collections.abc import Callable
from pathlib import Path

HEADER = "campaign_id,date,impressions,clicks,spend,conversions"

CsvWriter = Callable[..., Path]
