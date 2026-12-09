VERDICT: REQUEST_CHANGES
Ticket: T-01 — Porte: G2 — Tour: 1 — Relecteur: codex — Base: 70a8aae..c8b6ed9

## Commandes exécutées sur `c8b6ed9`

- `uv sync` a réussi avec Python 3.12.14.
- `uv run pytest -q` a réussi avec 97 tests verts.
- `uv run ruff check .` et `uv run mypy src` ont réussi. Mypy a contrôlé 13 fichiers source.
- `git diff 4eb5bcd..c8b6ed9 -- tests/` est vide. `git diff --check 70a8aae..c8b6ed9` a réussi.

## Constats

- [BLOQUANT] src/vericlaim/ingest/__init__.py:133 — La collection de pièces est parcourue avant d’être validée, en dehors du traitement des erreurs de dossier (REQ-2 et REQ-8) — Dans un lot de trois dossiers synthétiques dont le deuxième a `attachments: 42`, `ingest_dataset` lève `TypeError` et ne retourne aucun résultat. Une entrée de liste sans `path` disparaît aussi sans diagnostic, même avec deux autres pièces valides — Valider la collection et ses entrées avant le contrôle des métadonnées. Retourner un `invalid_input` explicite pour le dossier ou la pièce concernée et poursuivre le lot.
- [BLOQUANT] src/vericlaim/ingest/__init__.py:167 — La police embarquée est acceptée sans contrôler qu’elle correspond au `policy_id` de la déclaration (REQ-1 et REQ-3) — Pour `CLM-SYN-001`, avec `policy_id=POL-SYN-AUTO-001` à la racine, une police embarquée complète `POL-SYN-AUTO-002` et aucun registre, le contexte associe les deux identifiants distincts sans erreur. Les preuves aval peuvent alors reprendre la couverture et la franchise de l’autre police — Rejeter explicitement les identifiants contradictoires. Accepter une police embarquée en repli seulement si son identifiant correspond à celui de la `Claim`.
- [MINEUR] src/vericlaim/ingest/__init__.py:185 — Les types qui satisfont l’exigence de justificatif restent codés dans l’ingestion alors que la SPEC-01 place les règles de pièces requises dans `config.py` — Un devis `.txt` seul satisfait la règle via le couple littéral `pdf`/`text`, sans paramètre de configuration correspondant — Définir les types de justificatif admis dans `config.py` et réutiliser cette règle dans l’inventaire du formulaire.

## Points forts

- Le contrôle des pièces se limite à la résolution du chemin et aux métadonnées. AC-13 confirme l’absence de lecture de leur contenu.
- Les cas de pièces manquantes, vides, hors racine ou de type inconnu et le hors domaine disposent de diagnostics explicites sur les parcours couverts. Les 16 références de la matrice correspondent aux tests et au code.
- Le diff de production respecte les zones de Claude et les contrats partagés sont inchangés. Le contrôle a utilisé les cas du kit et des données temporaires synthétiques.

## Réponses de l'auteur (claude)
Tous les constats sont acceptés et corrigés. Chaque correction a un test de régression dans `tests/unit/test_g2_regressions_j1.py`, qui échoue sur l'ancien code. Les tests d'acceptation gelés sont inchangés.
- BLOQUANT attachments : une collection qui n'est pas une liste donne `invalid_input` au niveau du dossier (`claim#/attachments`, contexte nul) et le lot continue. Une entrée sans chemin donne `invalid_input` avec `claim#/attachments/<i>`.
- BLOQUANT police : une police embarquée dont le `policy_id` diffère de celui de la `Claim` est rejetée (`invalid_input`, « identifiants de police contradictoires ») et n'est jamais utilisée en repli.
- MINEUR : `REPAIR_DOCUMENT_KINDS` est défini dans `config.py` et partagé par l'ingestion et l'agent formulaire.
