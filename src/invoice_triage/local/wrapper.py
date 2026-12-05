"""One invoice in, one result out, on a local backend: readers, guard, Apertus, pinned edits, rules.

Every stage is injected, so the wrapper is tested with fakes and wired to real models later:
    readers: name -> function(pages) -> text            (RapidOCR, a vision OCR reader, a parser)
    guard:   function(texts) -> score in 0..1           (prompt-injection classifier; a FLAG, never a decision)
    extract: function(prep, backend) -> extraction dict  (Apertus; the wrapper never answers the questions)
    decide:  function(extraction) -> (disposition, rules)  (main's rulebook)
With a staged backend (the Mac) each reader is released before the next one runs.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from invoice_triage.local.config import Backend
from invoice_triage.local.store import CorrectionStore

GUARD_HOLD = 0.8  # at or above this score the invoice is held for a human


@dataclass
class Stages:
    readers: dict[str, Callable[[list], str]]
    extract: Callable[[dict, Backend], dict]
    decide: Callable[[dict], tuple[str, list[str]]]
    guard: Callable[[list[str]], float] | None = None
    release: Callable[[str], None] = lambda name: (
        None
    )  # unload a reader's weights (staged backends)
    log: list[str] = field(default_factory=list)


def run(
    invoice_id: str,
    pages: list,
    stages: Stages,
    backend: Backend,
    store: CorrectionStore | None = None,
) -> dict:
    readings: dict[str, str] = {}
    for name, read in stages.readers.items():
        readings[name] = read(pages)
        if backend.staged:
            stages.release(name)
    flags: list[dict] = []
    guard_score = stages.guard(list(readings.values())) if stages.guard else None
    extraction = stages.extract({"id": invoice_id, "pages": pages, "extra": readings}, backend)
    locked: list[str] = []
    if store is not None:
        extraction, locked = store.apply_locks(invoice_id, extraction)
    disposition, rules = stages.decide(extraction)
    if guard_score is not None and guard_score >= GUARD_HOLD:
        disposition = "not_pay"  # a flag that holds the invoice for review; it can never turn a refusal into a pay
        flags.append(
            {"code": "prompt_injection_suspected", "severity": "review", "score": guard_score}
        )
    return {
        "id": invoice_id,
        "extraction": extraction,
        "disposition": disposition,
        "rules": rules,
        "flags": flags,
        "locked_fields": locked,
        "backend": backend.name,
        "votes": backend.votes,
        "readers": list(readings),
    }
