"""VeriClaim command-line entry point (`python -m vericlaim.cli`)."""

from __future__ import annotations

import argparse
import asyncio
import json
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
    return parser


def _run(dataset: Path, out: Path) -> int:
    from vericlaim import orchestrator

    pipeline = orchestrator.Pipeline(orchestrator.contract_index_for(dataset))
    outcomes = asyncio.run(pipeline.process_dataset(dataset))
    out.mkdir(parents=True, exist_ok=True)
    summary = []
    written: set[str] = set()
    for position, outcome in enumerate(outcomes, start=1):
        # One file per claim, never overwritten (duplicate declared ids, SPEC-09 §3).
        name = f"{outcome.claim_id}.json"
        if name in written:
            name = f"{outcome.claim_id}--{position:03d}.json"
        written.add(name)
        (out / name).write_text(outcome.model_dump_json(indent=2), encoding="utf-8")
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
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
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
        return _run(args.dataset, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
