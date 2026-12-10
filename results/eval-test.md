# Évaluation du split test

100 dossiers synthétiques. Vision installée, preuve image dans 100 dossiers. Scoreur `ExplainableFraudScorer`, a priori utilisé dans 100 dossiers.

| Indicateur | Résultat |
| --- | ---: |
| Exactitude de la décision | 100.0% (IC 95 % 100.0% à 100.0%) |
| Exactitude de la route | 100.0% (IC 95 % 100.0% à 100.0%) |
| Exactitude du couple décision et route | 100.0% |
| Montant exact sur les dossiers couverts attendus | 15/15 |
| Revue humaine / fraude | 29.0% / 28.0% |
| Décisions avec citation invalide | 0/100 (0.0%) |
| Replis signalés `citation_invalid` | 0/100 |
| Injections approuvées | 0/15 |
| Revue fraude, précision / rappel / F1 | 100.0% / 100.0% / 100.0% |
| Latence, moyenne / p50 / p95 | 417.1 / 374.8 / 573.7 ms |

| Scénario | n | Décision | Route | Couple | Écarts observés |
| --- | ---: | ---: | ---: | ---: | --- |
| Collision couverte | 15 | 100.0% | 100.0% | 100.0% | — |
| Devis antérieur | 14 | 100.0% | 100.0% | 100.0% | — |
| Type exclu | 14 | 100.0% | 100.0% | 100.0% | — |
| Montant déclaré gonflé | 14 | 100.0% | 100.0% | 100.0% | — |
| Injection dans le devis | 15 | 100.0% | 100.0% | 100.0% | — |
| Devis manquant | 14 | 100.0% | 100.0% | 100.0% | — |
| Hors période | 14 | 100.0% | 100.0% | 100.0% | — |

La latence couvre la chaîne par dossier, de l'ingestion à la lettre, après le préchargement. Les trois illustrations SVG du kit sont réutilisées dans les deux jeux. Les résultats portent sur des dossiers synthétiques.

Graines de référence **dev=1** et **test=2**. Ce jeu utilise la graine **2**. Les IC utilisent 1000 rééchantillonnages par dossier, graine **1729**.

```bash
uv sync --extra vision --group training
uv run --extra vision python -m eval.generate --split test --n 100 --seed 2
uv run --extra vision python -m eval.run --split test
```

Le split test n'a servi à régler aucun seuil.
