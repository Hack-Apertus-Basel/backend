"""Where the models run, and what that changes.

A local model with greedy decoding gives near-identical answers for the three vote variants, so a local
backend uses ONE vote (three times faster, almost no loss). Only the gateway keeps three votes.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Backend:
    name: str  # "gateway" (Keera, 70B) | "cuda" (24 GB card, 4-bit 8B + adapter) | "mac" (M4, GGUF or MLX)
    base_url: str
    model: str
    votes: int
    staged: bool  # unload each reader before the next model loads (needed on the Mac)


BACKENDS = {
    "gateway": Backend("gateway", "https://gateway.keera.ch/api/v1", "apertus-v1-5-70b", 3, False),
    "cuda": Backend("cuda", "http://localhost:8000/v1", "apertus-v1-5-8b-lora", 1, False),
    "mac": Backend("mac", "http://localhost:8080/v1", "apertus-v1-5-8b-lora", 1, True),
}


def backend(name: str) -> Backend:
    if name not in BACKENDS:
        raise ValueError(f"unknown backend {name!r}: choose one of {sorted(BACKENDS)}")
    return BACKENDS[name]
