# Résultats sur les 4 dossiers du kit

Commande (reproductible, aucune clé d'API nécessaire) :

```bash
uv run python -m vericlaim.cli run data/synthetic-dataset --out results/kit-run --overwrite
```

Sorties complètes par dossier (décision, EvidenceStore validé, trace, lettre) : `results/kit-run/CLM-SYN-00x.json`. Résumé : `results/kit-run/summary.json`. Exemple au format de `RESULTS_EXPECTATIONS.md` : `results/example-decision.json`.

| Dossier | Décision | Route | Risque fraude | Règle | Clauses citées | Attendu (`expected-results.json`) |
|---|---|---|---|---|---|---|
| CLM-SYN-001 | `covered`, 1550 EUR (devis 1850 − franchise 300) | `automatic` | `low` | R6 | C-01, C-05 | conforme |
| CLM-SYN-002 | `undetermined` | `human_review` | `unknown` | R3 (devis manquant) | C-03 | conforme |
| CLM-SYN-003 | `undetermined` | `fraud_review` | `high` | R4 (montant ≠ devis, devis antérieur au sinistre) | C-01, C-04 | conforme |
| CLM-SYN-004 | `not_covered` | `automatic` | `low` | R2 (panne mécanique exclue) | C-02 | conforme |

**4/4 conformes** sur la décision, la route, le risque et les clauses requises. 100 % des citations pointent vers une preuve ou une clause existante de l'EvidenceStore : c'est garanti par le validateur à trois niveaux, sinon la décision est rejetée.

Configuration mesurée : formulaire et police (T-02), document PDF (T-03), RAG contrat (T-05), cohérence (T-06), arbitre déterministe (T-08), orchestrateur (T-09). Avec `--extra vision`, l'agent image (T-04, YOLO VehiDE et CLIP) est branché : les 4 cas restent conformes. Il produit `ev-image-*` sur 001, 002 et 003 (aucun dommage détecté sur les dessins SVG) et `invalid_input` sur 004, qui n'a pas de photo. Le scoreur de fraude T-07 (signaux à règles et a priori LightGBM calibré) est branché par défaut. Les scores obtenus sont 0,08 (001), 0,35 (002), 0,75 (003, au-dessus du seuil de revue de 0,7) et 0,20 (004, plafond « exposition nulle » car le sinistre n'est pas couvert).

Latence sur CPU, mode déterministe : environ 1 à 7 ms par dossier hors chargement des modèles. Coût LLM : 0, aucun appel en mode déterministe.

Les quatre dossiers du kit ont servi au développement : ce **ne sont pas** des métriques de test. Les métriques sur le split caché viennent du banc T-10 (`results/metrics.json`).
