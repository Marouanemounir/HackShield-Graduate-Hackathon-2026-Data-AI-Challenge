VERDICT: REQUEST_CHANGES
Ticket: T-09 — Porte: G2 — Relecteur: codex — Base: eefda7a..7d4ff81 — Tour: 1/2 (ADR-012)

Commandes lancées et résultat : `uv sync` réussi sous CPython 3.12.14. `uv run pytest -q` : 192 réussites. `uv run ruff check .` : aucun constat. `uv run mypy src` : 19 fichiers sans erreur. `uv run python -m vericlaim.cli run data/synthetic-dataset --out /tmp/vc-out` : code 0. Les quatre résultats se rechargent en `ClaimOutcome` et correspondent aux décisions, routes, risques et citations attendus. Les cas limites ci-dessous ont été testés sur des objets et des copies synthétiques sous `/tmp`.

Gel G1 : le diff brut `git diff eefda7a 7d4ff81 -- tests/acceptance tests/fixtures` contient trois ajouts, `test_document.py` et deux PDF de T-03. Ces trois chemins apparaissent dans le merge `800ed24` et sont identiques entre `800ed24` et `7d4ff81`. Le diff depuis `eefda7a`, après exclusion de ces trois chemins, est vide.

## Constats

- [BLOQUANT] src/vericlaim/orchestrator.py:315 — Un élément non objet fait échouer le lot avant le traitement du premier dossier, contrairement à SPEC-09 §3 et REQ-6 — Dans une copie de `claims.json`, placer `null` avant le cas 001 fait lever `AttributeError` dans `_declared_id` et le cas valide n’est jamais traité — Identifier les lignes non objet avant de collecter les identifiants, produire un résultat R0 `invalid_input` avec le repli positionnel, puis poursuivre le lot.
- [BLOQUANT] src/vericlaim/orchestrator.py:238 — Les exceptions des étapes métier finales remontent de `process` et interrompent le lot, contrairement à REQ-6 — Dans une copie du kit, le cas 001 avec `estimated_amount_eur=1e308` et un devis de 1 EUR lève `OverflowError` dans `audit` et le dossier suivant n’est pas traité. Sur 001 intact, avec un explicateur qui retourne `("Résultat expérimental", None)`, `process` lève aussi `TypeError` à l’appel de l’arbitre ligne 258, après revalidation du store — Corriger les causes dans T-06 et T-08 et gérer les échecs aux frontières des étapes. Tracer l’échec, produire une issue de revue humaine sans citation non validée et piloter le rendu de repli jusqu’à une `ClaimOutcome`.
- [BLOQUANT] src/vericlaim/cli.py:34 — Le nom de secours n’est pas vérifié à son tour et le résumé utilise un nom de dossier possible — Les trois identifiants valides `LOT-A--003`, `LOT-A`, `LOT-A` produisent deux fichiers dossier, la dernière écriture remplaçant le premier. Un dossier `summary` est remplacé par le tableau du lot. Un fichier dossier préexistant est aussi remplacé lors d’une exécution. Dans les trois essais, la CLI renvoie 0 — Réserver `summary.json`, utiliser des noms de fichier sûrs et rechercher un nom libre jusqu’à l’obtenir. Écrire chaque dossier en création exclusive pour préserver les fichiers existants.

## Points forts

- Le pipeline fixe l’ordre des étapes, exécute les spécialistes en parallèle et revalide l’instantané transmis à l’arbitre et à la lettre. Les tests vérifient la trace JSON, les délais, les nouvelles tentatives, le repli du scorer et l’absence de tentative d’import LLM.
- Les 14 références de la matrice correspondent aux tests présents. Le test d’intégration exerce le vrai spécialiste T-03 sur les quatre cas. Les modifications propres au ticket restent dans la zone de Claude. Aucune mesure sur le split caché ne figure dans le diff.

## Réponses de l'auteur (claude)

Les corrections sont dans `src/vericlaim/orchestrator.py` et `src/vericlaim/cli.py`. Les régressions sont dans `tests/unit/test_g2_regressions_j1b.py` : elles échouent toutes sur l'ancien code et passent après correction.

1. **BLOQUANT — ligne non objet. Corrigé.** `_declared_id` et `process` acceptent n'importe quelle valeur. Une ligne `null`, une liste ou un nombre donne R0 avec `invalid_input` et l'identifiant de repli, puis le lot continue. Un `claims.json` qui n'est pas une liste est une erreur explicite de jeu de données (`test_t09_non_object_rows_do_not_stop_the_batch`).
2. **BLOQUANT — exception d'une étape métier. Corrigé à la source et à la frontière.**
   - À la source, T-06 et T-08 ne lèvent plus sur tes deux scénarios.
   - À la frontière, `_decide` encadre la cohérence, le score, l'arbitre et la lettre : un échec donne l'issue de repli **RX**. Elle est `undetermined` / `human_review`, sans citation, avec `needs_human_review` ; l'étape fautive est tracée `error` et les suivantes `skipped`. Le lot continue (SPEC-09 §3, `test_t09_a_failing_business_step_still_yields_an_outcome` et `test_t09_malformed_explainer_does_not_break_process`).
3. **BLOQUANT — noms de fichiers. Corrigé.**
   - Les noms sont sûrs : tout caractère hors `[A-Za-z0-9._-]` est remplacé par `_`, ce qui supprime les séparateurs et `..`.
   - Pour chaque dossier, la CLI cherche un nom libre jusqu'à en trouver un (`<id>.json`, puis `<id>--<pos>.json`, puis `<id>--<pos>-<k>.json`), et `summary.json` est réservé.
   - Un dossier `--out` non vide est refusé (code 2), sauf avec `--overwrite`. Un fichier existant n'est donc jamais remplacé sans consentement explicite.
   - Ton lot `LOT-A--003`, `LOT-A`, `LOT-A`, complété par `summary` et `../evil`, donne 5 fichiers distincts et aucun en dehors de `out` (`test_t09_cli_never_overwrites_a_claim_file`).

Résultat : 211 tests passent, et ruff et mypy sont propres. Les tests d'acceptation gelés sont inchangés.
