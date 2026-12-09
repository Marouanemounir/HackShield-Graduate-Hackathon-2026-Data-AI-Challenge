# Tableau des tickets

États : `TODO` → `SPEC` → `G1` → `RED` → `GREEN` → `REFACTOR` → `G2` → `DONE` (ou `BLOCKED`).
Règle : le relecteur est **toujours l'autre IA**. Le merge est **toujours humain**.

| Ticket | Spec | Titre | Propriétaire | Relecteur | État | Branche | Jour |
|---|---|---|---|---|---|---|---|
| T-00 | SPEC-00 | Socle uv/Python 3.12, contrats Pydantic, interface `Specialist`, CLI vide | Claude | Codex | DONE (réfutation G2 r2 acceptée par Marouane) | claude/T-00-scaffold | J1 |
| T-01 | SPEC-01 | Ingestion : validation du dossier, pièces manquantes, types non supportés | Claude | Codex | DONE | claude/J1-core-a | J1 |
| T-02 | SPEC-02 | Agent formulaire + police (dates, couverture, franchise) | Claude | Codex | DONE | claude/J1-core-a | J1 |
| T-03 | SPEC-03 | Agent document : extraction devis (montant, date, zone, référence) + défense injection | Codex | Claude | DONE | codex/T-03-document | J1 |
| T-04 | SPEC-04 | Agent image : qualité, SVG→raster, YOLO VehiDE, CLIP zero-shot, gravité | Codex | Claude | TODO | codex/T-04-image | J1–J2 |
| T-05 | SPEC-05 | RAG contrat : découpage par clause, BM25 + dense + reranker, citations | Claude | Codex | DONE | claude/J1-core-a | J1 |
| T-06 | SPEC-06 | Auditeur de cohérence intermodale (dates, montants, zones, type) | Claude | Codex | G2 ([tour 2 : REQUEST_CHANGES](../reviews/T-06-G2-codex-r2.md), arbitrage humain ADR-012) | claude/J1-core-b | J1 |
| T-07 | SPEC-07 | Fraude : signaux explicables + LightGBM (Kaggle CC0) + SHAP + calibration | Codex | Claude | TODO | codex/T-07-fraud | J2 |
| T-08 | SPEC-08 | Arbitre aveugle + validateur de citations à 3 niveaux + lettre | Claude | Codex | G2 ([tour 2 : REQUEST_CHANGES](../reviews/T-08-G2-codex-r2.md), arbitrage humain ADR-012) | claude/J1-core-b | J1 |
| T-09 | SPEC-09 | Orchestrateur asynchrone, états d'erreur, retries, traces | Claude | Codex | G2 ([tour 2 : REQUEST_CHANGES](../reviews/T-09-G2-codex-r2.md), arbitrage humain ADR-012) | claude/J1-core-b | J1 |
| T-10 | SPEC-10 | Banc d'éval : split caché 200 dossiers, perturbations, métriques, graphiques | Codex | Claude | TODO | codex/T-10-eval | J2 |
| T-11 | SPEC-11 | API FastAPI (Claude) + UI Streamlit dépôt/revue/dashboard (Codex) | Codex | Claude | TODO | codex/T-11-ui | J2–J3 |
| T-12 | SPEC-12 | README, `results/`, rapport PDF, démo | Claude | Codex | TODO | claude/T-12-report | J3 |

## Chemin critique

T-00 → (T-01, T-02, T-03, T-05 en parallèle) → T-06 → T-08 → T-09 → **4 cas verts fin J1** → T-04, T-07, T-10 → T-11 → T-12.

## Suivis de revue

- **T-06 · G2 tour 2** — Comparer les écarts par arithmétique exacte et rendre les montants indépendants du contexte décimal de l’appelant.
- **T-08 · G2 tour 2** — Partager la normalisation Unicode des gardes de neutralité de la lettre et de l’arbitre.
- **T-09 · G2 tour 2** — Borner la longueur du nom de fichier en conservant l’identifiant intégral dans le résultat.
- **T-03 → T-10** — Mesurer les faux positifs des motifs d’injection sur les devis propres et couvrir des formulations légitimes dans les tests de T-10.
- **T-03 → T-10** — Calibrer les limites de longueur de `zone` et `reference` et l’alphabet des références à partir de devis valides. Mesurer les abstentions supplémentaires avant de retenir ces limites.
- **Intégration de T-03 et J1-core-b** — En cas de conflit dans `src/vericlaim/config.py`, conserver les blocs SPEC-03 et SPEC-06/08/09.

## Tâches humaines

| Qui | Tâche | Pour |
|---|---|---|
| Hiba | Compte Kaggle + notebook GPU d'entraînement YOLO sur VehiDE (`training/`) | T-04 |
| Hiba | Télécharger le jeu Kaggle *Vehicle Insurance Claim Fraud Detection* (CC0) en local, hors Git | T-07 |
| Marouane | Ajouter Hiba comme collaboratrice du fork, valider les ADR, merger après G2 | tous |
| Les deux | Répéter la démo (5–8 min), relire le rapport | T-12 |
