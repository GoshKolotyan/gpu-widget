"""The one contract between data collection and rendering."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Sample:
    """A single reading of one metric at one instant.

    `value` of None marks a gap: the collector failed this tick. Renderers
    break the line rather than plotting zero, and show `text` as-is.
    """

    key: str
    value: float | None
    maximum: float
    unit: str
    text: str


class Collector(Protocol):
    """A data source. Must not import `gi` — collectors stay display-free."""

    def read(self) -> list[Sample]:
        """Return current readings. May raise; app.py converts that to gaps."""
        ...

    def describe(self) -> str:
        """Static human label, e.g. 'NVIDIA GeForce RTX 3060'."""
        ...


GAP_TEXT = "—"
