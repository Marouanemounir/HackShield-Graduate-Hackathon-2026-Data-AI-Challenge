"""VeriClaim command-line entry point (`python -m vericlaim.cli`)."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from vericlaim import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vericlaim", description="VeriClaim claim triage")
    parser.add_argument("--version", action="version", version=f"vericlaim {__version__}")
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser("run", help="traiter un jeu de dossiers")
    run.add_argument("dataset", type=Path, help="dossier contenant claims.json et policies.json")
    run.add_argument("--out", type=Path, default=Path("results"), help="dossier de sortie")
    run.add_argument(
        "--overwrite",
        action="store_true",
        help="autoriser l'écriture dans un dossier de sortie non vide",
    )
    return parser


SUMMARY = "summary.json"


def _safe_stem(claim_id: str) -> str:
    """File-system safe stem: no separator, no traversal, never empty."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", claim_id).strip("._")
    return stem or "dossier"


def _claim_file(claim_id: str, position: int, written: set[str]) -> str:
    """First free name among ``<id>.json``, ``<id>--<pos>.json``, ``<id>--<pos>-<k>.json``.

    ``summary.json`` is reserved and a name already written during this run is never reused,
    so no claim file is ever overwritten (SPEC-09 §3).
    """
    stem = _safe_stem(claim_id)
    candidates = [f"{stem}.json", f"{stem}--{position:03d}.json"]
    k = 2
    while True:
        for name in candidates:
            if name != SUMMARY and name not in written:
                written.add(name)
                return name
        candidates = [f"{stem}--{position:03d}-{k}.json"]
        k += 1


def _run(dataset: Path, out: Path, overwrite: bool = False) -> int:
    from vericlaim import orchestrator

    if out.exists() and (not out.is_dir() or (any(out.iterdir()) and not overwrite)):
        print(
            f"erreur : {out} existe et n'est pas un dossier vide ; "
            "utilisez --overwrite pour écrire dedans.",
            file=sys.stderr,
        )
        return 2
    if (out / SUMMARY).exists() and not (out / SUMMARY).is_file():
        print(f"erreur : {out / SUMMARY} n'est pas un fichier.", file=sys.stderr)
        return 2
    pipeline = orchestrator.Pipeline(orchestrator.contract_index_for(dataset))
    outcomes = asyncio.run(pipeline.process_dataset(dataset))
    out.mkdir(parents=True, exist_ok=True)
    summary = []
    written: set[str] = set()
    for position, outcome in enumerate(outcomes, start=1):
        name = _claim_file(outcome.claim_id, position, written)
        target = out / name
        if target.exists() and not target.is_file():
            print(f"erreur : {target} n'est pas un fichier.", file=sys.stderr)
            return 2
        target.write_text(outcome.model_dump_json(indent=2), encoding="utf-8")
        summary.append(
            {
                "claim_id": outcome.claim_id,
                "file": name,
                "decision": outcome.decision.decision.value,
                "route": outcome.decision.route.value,
                "fraud_risk": outcome.fraud_risk,
                "citations": list(outcome.decision.citations),
            }
        )
    (out / SUMMARY).write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{'dossier':<14}{'décision':<14}{'route':<14}{'risque':<9}citations")
    for row in summary:
        print(
            f"{row['claim_id']:<14}{row['decision']:<14}{row['route']:<14}"
            f"{row['fraud_risk']:<9}{', '.join(row['citations'])}"
        )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        return _run(args.dataset, args.out, args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
