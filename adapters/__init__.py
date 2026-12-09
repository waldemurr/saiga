"""Layer-2 candidate adapters (Task 6, ADR-009).

Registry used by scripts/compare.py. Module-level imports stay stdlib-only;
each adapter imports its heavy stack (torch/transformers/gliner/presidio)
inside its methods so an eval child process only ever loads its own stack
(peak-RSS isolation).
"""

from .base import ALLOW, BLOCK, BaseAdapter, decide, to_decision
from .a_jev import JevAdapter
from .b_emb import EmbAdapter
from .c_ner import NerAdapter
from .d_gliner import GlinerAdapter
from .e_presidio import PresidioAdapter
from .f_distill import DistillAdapter

ADAPTERS = {
    "a_jev": JevAdapter,
    "b_emb": EmbAdapter,
    "c_ner": NerAdapter,
    "d_gliner": GlinerAdapter,
    "e_presidio": PresidioAdapter,
    "f_distill": DistillAdapter,
}


def build_adapter(cfg: dict, artifact_dir) -> BaseAdapter:
    kind = (cfg.get("layer2") or {}).get("adapter")
    if kind not in ADAPTERS:
        raise SystemExit("unknown layer2.adapter %r (known: %s)" % (kind, ", ".join(ADAPTERS)))
    return ADAPTERS[kind](cfg, artifact_dir)
