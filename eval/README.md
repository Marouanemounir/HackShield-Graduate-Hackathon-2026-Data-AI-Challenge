# Banc d’évaluation VeriClaim

```bash
uv sync --extra vision --group training
uv run --extra vision python -m eval.generate --split dev --n 100 --seed 1
uv run --extra vision python -m eval.generate --split test --n 100 --seed 2
uv run --extra vision python -m eval.run --split test
```

Les fichiers JSON et le contrat suivent le kit dans `eval/generated/<split>/`.
Les références `../sample-claim/…` suivent son arborescence. Les SVG partagés sont
des copies du kit et chaque devis possède un sous-répertoire propre à son dossier.
Le manifeste consigne la graine de génération. Les scénarios sont mélangés par
blocs de sept et les identifiants sont disjoints entre les deux jeux.

Le pipeline de production traite les dossiers. Les métriques sont calculées
après exécution en joignant la vérité terrain et les issues par identifiant.
La matrice des routes présente les routes attendues en lignes et les routes
observées en colonnes. Les intervalles de confiance sont calculés sur des dossiers
rééchantillonnés avec remise. Le graphe et le rapport utilisent les mêmes
mesures que `results/metrics.json`.
