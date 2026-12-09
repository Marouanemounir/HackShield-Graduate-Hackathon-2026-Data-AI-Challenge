---
name: vc-tdd
description: Run the VeriClaim RED-GREEN-REFACTOR cycle for one ticket, with acceptance tests derived from its spec and frozen after cross-review G1. Use when a ticket moves from SPEC to RED, or when implementing a ticket whose tests are already frozen.
---

# vc-tdd — Test-Driven Development pour VeriClaim

Complète le skill générique `test-driven-development` avec les règles du projet.

## RED
1. Pour chaque `AC-n` de la spec, écrire `test_ac<n>_<slug>` dans `tests/acceptance/test_<composant>.py`. Tests unitaires supplémentaires dans `tests/unit/`.
2. Données de test : uniquement `data/synthetic-dataset`, `data/sample-claim` ou des fixtures générées dans `tests/fixtures/`. Jamais les données du split caché `eval/hidden/`.
3. Lancer `uv run pytest tests/acceptance/test_<composant>.py -q`. Chaque test doit échouer **pour la bonne raison** (assertion ou `NotImplementedError`), pas pour une erreur d'import ou de collecte.
4. Commit `test(T-xx): RED <résumé>` avec le trailer `Agent: <claude|codex>`. Passer le ticket à `G1` et demander la revue (`vc-xreview`, porte G1).

## Gel
Après un verdict G1 `APPROVE`, les fichiers de test du ticket sont **gelés** : pas de modification, suppression, `skip`, `xfail` ou assertion affaiblie. Un test faux passe par une entrée `HANDOFF` « test contesté ».

## GREEN
5. Écrire le code **minimal** qui fait passer les tests, dans la zone du propriétaire uniquement (`AGENTS.md` §4).
6. Lancer toute la suite : `uv run pytest -q`. Aucune régression tolérée.
7. Commit `feat(T-xx): GREEN <résumé>`.

## REFACTOR
8. Nettoyer (noms, duplication, seuils déplacés dans `config.py`), puis `uv run ruff check . && uv run mypy src && uv run pytest -q`.
9. Remplir la matrice de traçabilité de la spec (AC → test → fichier).
10. Commit `refactor(T-xx): ...`, ticket à `G2`, demander la revue croisée.

## Preuve
Coller dans la description de la revue la sortie RED (échecs) et la sortie GREEN (succès). Ne jamais déclarer un ticket terminé sans avoir lancé les commandes dans la session courante.
