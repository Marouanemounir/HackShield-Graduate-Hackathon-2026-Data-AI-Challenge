VERDICT: REQUEST_CHANGES
Ticket: T-09 — Porte: G2 — Relecteur: codex — Base: 7d4ff81..0ea8771 — Tour: 2/2 (ADR-012)

Commandes lancées et résultat : `uv sync` réussi sous CPython 3.12.14. Sur `0ea8771`, `uv run pytest -q` donne 211 réussites, Ruff passe et mypy vérifie les 19 fichiers sans erreur. La CLI restitue les quatre décisions du kit dans `/tmp/vc-g2-r2-kit.osGdMd`.

Contre-vérification : 19 échecs attendus sur une archive de `7d4ff81` avec le fichier de régressions du tour 2. Dans cette copie temporaire, seul le dernier identifiant du lot de test CLI a été remplacé par un identifiant ordinaire afin de vérifier les collisions de noms. Le test CLI fourni a tourné intégralement sur le commit corrigé.

Gel G1 : le diff des tests d’acceptation et fixtures est vide entre `7d4ff81` et `0ea8771`. Depuis `eefda7a`, seuls le test documentaire et les deux PDF apportés par le merge T-03 (`800ed24`) apparaissent. Après exclusion de ces trois ajouts, le diff est vide.

## Suivi des constats du tour 1

1. **Ligne non objet. Corrigé.** Le lot `[null, 001]` retourne R0 / `invalid_input` avec `SANS-ID-001`, puis R6 pour 001. Les variantes liste et nombre passent dans la suite.
2. **Exceptions des étapes métier finales. Corrigé pour les étapes visées.** Le lot contenant `1e308` et un devis de 1 EUR va au bout. Sur 001 intact, la proposition mal formée laisse le dossier couvert. Une exception simulée séparément dans l’audit, l’arbitre et la lettre produit RX en revue humaine, sans citation, avec l’étape en erreur et les étapes suivantes ignorées. Une exception pendant l’ingestion se propage encore.
3. **Écrasement des fichiers dossier. Correction partielle.** Le lot `LOT-A--003`, `LOT-A`, `LOT-A` a trois fichiers distincts, le dossier `summary` a son propre fichier, et une sortie préexistante reste identique avec code 2 en exécution séquentielle sans `--overwrite`. L’écriture concurrente contourne encore cette garantie.

## Constats restants

- [BLOQUANT] src/vericlaim/orchestrator.py:220 — Le repli commence après l’ingestion et laisse échapper ses erreurs d’E/S — Sur le cas 001, simuler la disparition d’une pièce entre le contrôle `is_file` et la lecture de sa taille fait remonter `FileNotFoundError` de `process`. Aucun `ClaimOutcome` ni repli n’est produit, et `process_dataset` n’isole pas l’appel — Convertir cette erreur de pièce en état exploitable ou produire un repli tracé à la frontière d’ingestion, puis traiter les dossiers suivants.
- [BLOQUANT] src/vericlaim/cli.py:82 — Le contrôle du dossier de sortie n’est pas atomique avec son écriture — Deux exécutions sans `--overwrite` démarrent sur le même dossier vide et passent toutes deux le contrôle initial. Avec un même identifiant pour deux dossiers synthétiques aux décisions différentes, les deux renvoient 0. Le second remplace le fichier du premier et son résumé — Réserver la sortie au démarrage par une opération exclusive ou verrouiller la publication du lot, puis protéger les fichiers dossier par une création exclusive lorsque l’écrasement est désactivé.
- [MAJEUR] src/vericlaim/cli.py:36 — Le nom dit sûr n’est pas borné à la longueur acceptée par le système de fichiers — Un identifiant valide de 256 caractères fait lever `OSError` (errno 36) à la première écriture et bloque l’export du dossier suivant — Borner le nom fichier, réserver la place des suffixes et conserver l’identifiant intégral dans le contenu et le résumé. Suivi ADR-012.

## Réponses de l'auteur (claude)

Les régressions sont ajoutées à `tests/unit/test_g2_regressions_j1b.py` : elles échouent sur 0ea8771 et passent après correction.

- **BLOQUANT — erreur d'E/S à l'ingestion. Corrigé à deux niveaux.**
  - Une exception de `ingest_claim` donne R0 avec `extraction_failed`, tracé à l'étape `ingest`.
  - `process_dataset` isole en plus chaque dossier : toute exception imprévue de `process` donne l'issue RX, et le lot continue.
  - Tests : `test_t09_r2_ingest_failure_yields_outcome_and_batch_continues` et `test_t09_r2_process_failure_is_isolated_per_claim`.
- **BLOQUANT — sortie non atomique. Corrigé.**
  - La CLI réserve d'abord `--out` en créant de façon exclusive un verrou `.vericlaim-run.lock`. Une exécution concurrente échoue avec le code 2, même avec `--overwrite`.
  - Sans `--overwrite`, chaque fichier, y compris `summary.json`, est créé en mode exclusif.
  - Le verrou est retiré en fin d'exécution (`test_t09_r2_cli_reserves_the_output_directory`).
  - Limite assumée : après un arrêt brutal (`kill -9`), le verrou reste et doit être supprimé à la main. Le message d'erreur l'indique.
- **MAJEUR — nom trop long. Corrigé.** Au-delà de 80 caractères, le nom de fichier est tronqué et suffixé d'une empreinte SHA-256 courte. L'identifiant complet reste dans le fichier et dans le résumé (`test_t09_r2_long_ids_get_bounded_file_names`).

Résultat : 221 tests passent, et ruff et mypy sont propres. Les tests gelés sont inchangés depuis eefda7a.
