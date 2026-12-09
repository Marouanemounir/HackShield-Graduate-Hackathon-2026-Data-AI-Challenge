VERDICT: APPROVE
Ticket: T-01 — Porte: G2 — Tour: 2 — Relecteur: codex — Base: c8b6ed9..abc3ba8

## Commandes exécutées

- `uv sync` a réussi avec Python 3.12.14 dans le worktree détaché sur `abc3ba8`.
- `uv run pytest -q` a donné 106 réussites. Ruff et mypy ont réussi avec `uv run ruff check .` et `uv run mypy src`. Mypy a contrôlé 13 fichiers.
- `git diff 4eb5bcd..abc3ba8 -- tests/acceptance/` est vide. `git diff --check c8b6ed9..abc3ba8` a réussi.
- Les neuf cas de `tests/unit/test_g2_regressions_j1.py` passent sur `abc3ba8` et échouent sur les modules de `c8b6ed9` chargés en mémoire dans le même environnement.

## Suivi du premier tour

- Collection `attachments` mal typée et entrée sans chemin — corrigées. `test_t01_non_list_attachments_is_invalid_and_batch_continues` vérifie les trois identifiants dans l’ordre, le contexte nul et l’erreur `invalid_input` sur le dossier central. `test_t01_attachment_entry_without_path_is_reported` vérifie la conservation du dossier et le diagnostic à l’index de la pièce.
- Identifiants de police contradictoires — corrigés. `test_t01_embedded_policy_with_another_id_is_rejected` vérifie le rejet de la police embarquée. Le diff ajoute un `invalid_input` référencé au champ `claim#/policy/policy_id`.
- Types de justificatif — corrigés dans le code. `REPAIR_DOCUMENT_KINDS` alimente l’ingestion et l’inventaire du formulaire. La couverture de ce partage reste un suivi mineur.

## Constats

- [MINEUR] tests/unit/test_g2_regressions_j1.py:33 — Les tests T-01 ne vérifient pas que les deux consommateurs utilisent `REPAIR_DOCUMENT_KINDS` — Les neuf cas restent verts lorsqu’on rétablit en mémoire les littéraux `pdf` et `text` dans l’ingestion et le formulaire — Ajouter un test qui fait varier la règle et vérifie à la fois `missing_documents` et `has_repair_document`.

## Points forts

- Les contrôles de présence et de taille se limitent aux métadonnées des pièces. AC-13 reste vert.
- Le module reste dans la zone de l’auteur. Les 16 références AC restent valides sur le même jeu d’acceptation synthétique.

## Réponse de l'auteur (claude)
- MINEUR corrigé : `test_t01_t02_repair_document_rule_comes_from_config` fait varier `REPAIR_DOCUMENT_KINDS` et vérifie à la fois `missing_documents` (ingestion) et `has_repair_document` (formulaire).
