"""Extraction provenance.

WHY THIS EXISTS
---------------
The 12 real receipts extracted by the donor pipeline
(``raven-mcp/output/extracted/*.json``) record **no** ``ocr_engine``,
``ocr_confidence`` or ``model_id``. For the only real document run that
exists, nobody can say which engine produced it. Provenance that starts at
step two is not provenance.

Every extraction must carry this record. It is cheap, and it is the difference
between "the model said so" and "this engine, at this version, on this date,
reported this much confidence in its own output".

WORDING
-------
``ocr_confidence`` is the engine's confidence in itself. It is not accuracy and
must never be labelled as such. ``confidence_basis`` says where it came from so
a consumer cannot mistake an engine score for a measured rate.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Literal

ConfidenceBasis = Literal["engine", "consensus", "rule", "human"]


@dataclass(frozen=True)
class ExtractionProvenance:
    """Who extracted this, with what, and how sure the engine was of itself."""

    ocr_engine: str  # "paddleocr" | "tesseract" | "nemotron-ocr-v2" | ...
    ocr_confidence: float  # 0..1, the engine's own score
    model_id: str  # exact model/version identifier
    engine_version: str = ""  # library or container version, when known
    confidence_basis: ConfidenceBasis = "engine"
    page_count: int = 0
    box_count: int = 0
    escalated_from: str | None = None  # set when a lower tier was retried
    extracted_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def __post_init__(self) -> None:
        if not 0.0 <= self.ocr_confidence <= 1.0:
            raise ValueError(
                f"ocr_confidence must be 0..1 (got {self.ocr_confidence!r}); "
                "Tesseract's 0..100 scale must be normalised first"
            )
        if not self.ocr_engine:
            raise ValueError("ocr_engine is required — an unattributed extraction is not shippable")
        if not self.model_id:
            raise ValueError("model_id is required")

    def to_dict(self) -> dict:
        return asdict(self)


def attach(document: dict, provenance: ExtractionProvenance) -> dict:
    """Return a copy of ``document`` carrying its provenance.

    Does not mutate the input. Refuses to overwrite an existing record, because
    silently replacing provenance is how a mock result ends up labelled as a
    real one.
    """
    if "provenance" in document:
        raise ValueError(
            f"document already carries provenance "
            f"({document['provenance'].get('ocr_engine', '?')}) — refusing to overwrite"
        )
    out = dict(document)
    out["provenance"] = provenance.to_dict()
    return out
