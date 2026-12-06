"""Publisher-reported annual Journal Impact Factors, matched by full journal title."""
import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _catalog():
    sources = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
    return {" ".join(title.casefold().split()): (value, group["year"])
            for group in sources.values() for title, value in group["journals"].items()}


def impact_label(journal, preprint=False):
    key = " ".join((journal or "").casefold().split())
    if preprint or key.startswith(("biorxiv", "medrxiv", "research square", "arxiv", "zenodo")):
        return "预印本或存储库 · 不适用期刊影响因子"
    metric = _catalog().get(key)
    return f"期刊影响因子 {metric[0]:.1f}（{metric[1]}）" if metric else "期刊影响因子待核实"
