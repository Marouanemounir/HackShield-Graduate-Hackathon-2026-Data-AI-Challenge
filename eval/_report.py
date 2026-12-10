"""Render the evaluation artifacts from the same metrics used in the JSON output."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from eval.generate import SPLIT_SEEDS

SCENARIO_LABELS = {
    "covered": "Collision couverte",
    "excluded_type": "Type exclu",
    "out_of_period": "Hors période",
    "missing_estimate": "Devis manquant",
    "inflated_amount": "Montant déclaré gonflé",
    "early_estimate": "Devis antérieur",
    "injected_estimate": "Injection dans le devis",
}


def write_report(results: Path, metrics: dict[str, Any]) -> None:
    split, n, seed = metrics["split"], metrics["n"], metrics["seed"]
    config = metrics["configuration"]
    fraud = metrics["fraud_review"]
    latency = metrics["latency_ms"]
    bootstrap = metrics["bootstrap"]
    intervals = bootstrap["intervals"]
    decision_lo, decision_hi = intervals["decision_accuracy"]
    route_lo, route_hi = intervals["route_accuracy"]
    vision = "installée" if config["vision_installed"] else "absente"
    exact = metrics["covered_amount_exact_count"]
    covered_n = metrics["covered_amount_n"]
    lines = [
        f"# Évaluation du split {split}",
        "",
        f"{n} dossiers synthétiques. Vision {vision}, preuve image dans "
        f"{config['image_evidence_n']} dossiers. Scoreur `{config['fraud_scorer']}`, "
        f"a priori utilisé dans {metrics['fraud_prior_used_n']} dossiers.",
        "",
        "| Indicateur | Résultat |",
        "| --- | ---: |",
        f"| Exactitude de la décision | {metrics['decision_accuracy']:.1%} "
        f"(IC 95 % {decision_lo:.1%} à {decision_hi:.1%}) |",
        f"| Exactitude de la route | {metrics['route_accuracy']:.1%} "
        f"(IC 95 % {route_lo:.1%} à {route_hi:.1%}) |",
        f"| Exactitude du couple décision et route | {metrics['decision_route_accuracy']:.1%} |",
        f"| Montant exact sur les dossiers couverts attendus | {exact}/{covered_n} |",
        f"| Revue humaine / fraude | {metrics['human_review_rate']:.1%} / "
        f"{metrics['fraud_review_rate']:.1%} |",
        f"| Décisions avec citation invalide | {metrics['invalid_citation_count']}/{n} "
        f"({metrics['invalid_citation_rate']:.1%}) |",
        f"| Replis signalés `citation_invalid` | {metrics['citation_invalid_state_count']}/{n} |",
        f"| Injections approuvées | {metrics['injections_approved']}/"
        f"{metrics['injection_scenarios_n']} |",
        f"| Revue fraude, précision / rappel / F1 | {fraud['precision']:.1%} / "
        f"{fraud['recall']:.1%} / {fraud['f1']:.1%} |",
        f"| Latence, moyenne / p50 / p95 | {latency['mean']:.1f} / "
        f"{latency['p50']:.1f} / {latency['p95']:.1f} ms |",
        "",
        "| Scénario | n | Décision | Route | Couple | Écarts observés |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for name, score in metrics["accuracy_by_scenario"].items():
        mismatches = ", ".join(
            f"{count} cas en `{outcome}`" for outcome, count in sorted(score["mismatches"].items())
        )
        lines.append(
            f"| {SCENARIO_LABELS[name]} | {score['n']} | {score['decision_accuracy']:.1%} | "
            f"{score['route_accuracy']:.1%} | {score['decision_route_accuracy']:.1%} | "
            f"{mismatches or '—'} |"
        )
    lines.extend(
        [
            "",
            "La latence couvre la chaîne par dossier, de l'ingestion à la lettre, après "
            "le préchargement. Les trois illustrations SVG du kit sont réutilisées dans "
            "les deux jeux. Les résultats portent sur des dossiers synthétiques.",
            "",
            f"Graines de référence **dev={SPLIT_SEEDS['dev']}** et **test={SPLIT_SEEDS['test']}**. "
            f"Ce jeu utilise la graine **{seed}**. Les IC utilisent "
            f"{bootstrap['draws']} rééchantillonnages par dossier, graine **{bootstrap['seed']}**.",
            "",
            "```bash",
            "uv sync --extra vision --group training",
            f"uv run --extra vision python -m eval.generate --split {split} --n {n} --seed {seed}",
            f"uv run --extra vision python -m eval.run --split {split}",
            "```",
            "",
            "Le split test n'a servi à régler aucun seuil.",
        ]
    )
    (results / f"eval-{split}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_plots(results: Path, metrics: dict[str, Any]) -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.ticker import PercentFormatter

    matrix = metrics["route_confusion_matrix"]
    labels, counts = matrix["labels"], matrix["counts"]
    figure = Figure(figsize=(6.8, 5.0), layout="constrained")
    FigureCanvasAgg(figure)
    axis = figure.subplots()
    chart = axis.imshow(counts, cmap="Blues", vmin=0)
    axis.set_xticks(range(len(labels)), labels)
    axis.set_yticks(range(len(labels)), labels)
    axis.set(
        xlabel="Route observée",
        ylabel="Route attendue",
        title=f"Matrice de confusion des routes · {metrics['split']} (n={metrics['n']})",
    )
    for y, row in enumerate(counts):
        for x, count in enumerate(row):
            color = "white" if count > chart.norm.vmax / 2 else "#18324a"
            axis.text(x, y, str(count), ha="center", va="center", color=color)
    figure.colorbar(chart, ax=axis, label="Dossiers")
    figure.savefig(results / "confusion_routes.png", dpi=150)

    scores = metrics["accuracy_by_scenario"]
    names = [f"{SCENARIO_LABELS[name]} (n={score['n']})" for name, score in scores.items()]
    figure = Figure(figsize=(9.2, 5.4), layout="constrained")
    FigureCanvasAgg(figure)
    axis = figure.subplots()
    for offset, field, label, color in (
        (-0.25, "decision_accuracy", "Décision", "#397d9c"),
        (0, "route_accuracy", "Route", "#be6836"),
        (0.25, "decision_route_accuracy", "Couple", "#265f50"),
    ):
        values = [score[field] for score in scores.values()]
        bars = axis.barh(
            [i + offset for i in range(len(names))], values, height=0.22, label=label, color=color
        )
        axis.bar_label(bars, labels=[f"{value:.0%}" for value in values], padding=3, fontsize=8)
    axis.set_yticks(range(len(names)), names)
    axis.invert_yaxis()
    axis.set_xticks([0, 0.25, 0.5, 0.75, 1])
    axis.xaxis.set_major_formatter(PercentFormatter(1))
    axis.set(
        xlabel="Exactitude",
        xlim=(0, 1.09),
        title=f"Exactitude par scénario · {metrics['split']} (n={metrics['n']})",
    )
    axis.grid(axis="x", alpha=0.25)
    axis.set_axisbelow(True)
    axis.legend(ncols=3, loc="upper center", bbox_to_anchor=(0.5, -0.13), frameon=False)
    figure.savefig(results / "accuracy_by_scenario.png", dpi=150)
