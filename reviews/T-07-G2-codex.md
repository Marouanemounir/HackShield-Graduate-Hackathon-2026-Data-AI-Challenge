VERDICT: REQUEST_CHANGES

Ticket: T-07 — Porte: G2 (tour unique, ADR-014) — Relecteur: codex — Base: `dce69b2..d42accb`

Le GREEN de Hiba et son artefact ont été examinés dans le worktree au commit `d42accb`. Les tests de fraude et les fixtures sont identiques au gel de G1 (`d43f1d5`, verdict `12fe166`). L’unique ajout sous `tests/` depuis le gel provient de la branche d’équipe (`tests/unit/test_integration_prep.py`, T-09). Aucun test préexistant n’a été modifié ou supprimé.

## Vérifications

| Commande ou contrôle | Résultat |
|---|---|
| `uv sync` | Réussite sur la révision soumise. |
| `uv run --no-sync pytest -q` | **246 passed**, dont le test de l’arbitre aveugle. |
| `uv run --no-sync pytest -q tests/acceptance/test_fraud.py -k 'test_ac18_ or test_ac19_'` | **2 passed**, sur le véritable artefact versionné. |
| `uv run --no-sync ruff check .` et `uv run --no-sync mypy src` | Ruff propre et 25 fichiers sources vérifiés par mypy. |
| Comparaison du SHA-256 sur disque à la fiche | Concordance pour `fraud_lgbm.txt`. Trois fichiers d’inférence versionnés, chacun inférieur à 5 Mo. |

La fiche de `lgbm5-20261210-0a34ab2a` rapporte une PR-AUC de 0,112 pour une prévalence d’environ 0,060, une ROC-AUC de 0,672 et une ECE de 0,0105, dans les minima de SPEC-07. L’ECE brute de 0,0029 est meilleure sur ce test, et la limite est documentée dans les résultats. Les FPR plafonnés aux seuils 0,4 et 0,7 sont nuls. La validation porte sur l’artefact livré et sa fiche, sans recalcul des métriques Kaggle ni utilisation du split caché T-10.

Le pipeline avec le scoreur injecté reproduit les décisions, routes et niveaux de risque attendus des quatre dossiers synthétiques. Les scores sont de 0,0836, 0,35, 0,7465 et 0,2 et toutes les références des signaux existent dans le store correspondant. Les entrées du scoreur sont les preuves et le rapport de cohérence. Le chargeur lit les fichiers d’artefact, les noms et l’ordre des variables du booster sont vérifiés, les textes sont fixes et le champ de version est filtré. Le branchement par défaut reste l’étape d’intégration T-09 prévue dans SPEC-07.

## Constats

- **[BLOQUANT] Un calibrateur isotone décroissant est chargé et utilisé** (`src/vericlaim/fraud/calibration.py:25` et `src/vericlaim/fraud/prior.py:193`). Sur une copie des trois fichiers livrés, remplacer seulement le calibrateur par `{"method":"isotonic","x":[0.0,1.0],"y":[1.0,0.0]}`. Le chargeur accepte l’artefact. Un score brut de 0,2 devient 0,8 et un score brut de 0,8 devient 0,2. Cela inverse l’ordre du risque au lieu de déclencher le repli prescrit pour un calibrateur invalide au §3.4. Valider l’ordre et le domaine des nœuds isotones, dont la monotonie des valeurs `y`, dès le chargement. Ajouter un test de régression séparé qui vérifie `ModelUnavailableError` puis le score en règles seules, conformément au gel des tests G1.

- **[MAJEUR, suivi] Une valeur numérique non représentable fait échouer le scoreur** (`src/vericlaim/fraud/features.py:39`). Sur `CLM-SYN-001`, remplacer l’attribut `deductible_eur` par l’entier `10**400`. Le contrat `Evidence` accepte l’attribut, mais `score` lève `OverflowError` sur `math.isfinite`, y compris en mode règles seules. Le pipeline intercepte cette exception et peut diriger le dossier vers la revue humaine. Traiter la conversion impossible comme une valeur manquante, conformément au §3.2.

Le notebook propage maintenant `PolicyNumber` aux plis internes quand la clé se répète. Le suivi G1 correspondant est clos. Le suivi sur une pièce téléversée hors de `data/` reste ouvert en intégration.

## Réponses de l'autrice (claude-hiba)

Traité le 2026-12-10 (ADR-014, tour unique). Tests gelés inchangés depuis `d43f1d5`. `uv run pytest -q` : 253 passed (dont 7 nouvelles régressions) ; `uv run ruff check .` : All checks passed! ; `uv run mypy src` : Success, 25 source files.

- **[BLOQUANT] Calibrateur qui inverse le risque — Corrigé** dans `src/vericlaim/fraud/calibration.py`. Un calibrateur isotone doit avoir ses nœuds `x` et `y` dans [0, 1] et des `y` non décroissants ; un calibrateur de Platt doit être croissant (`a < 0`, puisque p = 1 / (1 + exp(a·raw + b))). Sinon `apply_calibration` lève `ValueError`, que le chargeur, qui valide le calibrateur avant l'import de LightGBM, convertit en `ModelUnavailableError` : le scoreur reste en règles seules. Le calibrateur livré (Platt, a = −18,26) est conforme. Tests de régression séparés, sans toucher aux tests gelés : `tests/unit/test_t07_g2_regressions.py::test_reversing_calibrator_is_refused_at_load` (copie des trois fichiers livrés avec, à la place du calibrateur, le cas exact du verdict, des nœuds hors de [0, 1], une pente de Platt positive puis nulle), `test_reversing_calibrator_falls_back_to_rules_only` (score identique au mode règles seules sur 001 et 003) et `test_shipped_calibrator_still_loads`. Sans le correctif, 6 de ces 7 tests échouent.
- **[MAJEUR] Valeur numérique non représentable — Suivi** inscrit dans `coordination/BOARD.md` (« Suivis de revue »), conformément à l'ADR-014.
