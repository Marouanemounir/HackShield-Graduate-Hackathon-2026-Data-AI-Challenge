VERDICT: REQUEST_CHANGES
Ticket: T-01 — Porte: G1 — Tour: 3 — Relecteur: codex — Base: 1ff3fdd569fa34596327787eb9c0995bc48365fa..115c0b052302aff745d95c5adaa5463af0d38141

## Commandes lancées

`UV_CACHE_DIR` a été exporté vers `/home/marouane/projects/vericlaim-review-T-01-G1/.cache/uv`. Les commandes ont utilisé l’environnement existant, avec la synchronisation et les écritures de cache désactivées.

- `uv run pytest -q` → 31 réussites et 64 échecs `NotImplementedError`, dont 21 pour T-01, 21 pour T-02 et 22 pour T-05.
- `uv run pytest -q tests/acceptance/test_ingest.py --tb=short` → les 21 cas échouent sur la fonction attendue avec `NotImplementedError("T-01")`. Dix-huit atteignent `ingest_claim`, deux `ingest_dataset` et un `load_policies`.
- `uv run ruff check .` → réussi.
- `uv run mypy src` → réussi, 13 fichiers source vérifiés.
- `git diff --check` sur la plage demandée → réussi. `git status --porcelain=v1` est resté vide.

## Constats

- [BLOQUANT] `tests/acceptance/test_ingest.py:234` — AC-7 exige un diagnostic `ok` pour l’image valide. Le test passe avec un double qui conserve l’image dans la `Claim` mais omet son entrée dans `IngestResult.attachments`. Vérifier les trois couples `(path, status)` attendus dans le diagnostic.
- [BLOQUANT] `specs/SPEC-01-ingest.md:100` et `tests/acceptance/test_ingest.py:411` — AC-14 ne couvre que des descriptions dont les mots-clés sont sans accents et correspondent à un seul type. Les trois cas passent avec un classificateur qui conserve les accents et avec un autre qui choisit le premier mot-clé dans le texte. Le premier renvoie `unknown` pour « Grêle » au lieu de `natural_event`. Le second renvoie `collision` pour « Choc contre le pare-brise » au lieu de `glass`, prioritaire dans le dictionnaire selon REQ-10. Ajouter ces deux cas à AC-14 et vérifier le type et l’avertissement exact pour chacun.

## Suivi des tours précédents

Les constats des tours 1 et 2 sont traités. Les tests d’`ingest_claim` chargent les polices indépendamment. AC-6 et AC-16 vérifient la revue humaine pour le devis et l’image manquants. AC-12 contrôle l’ordre, les identifiants et l’état du dossier invalide. AC-13 intercepte `Path.open`. AC-5 vérifie `declared_at` et les couples `(path, kind)` dans le diagnostic et la `Claim`. AC-15 compare les polices complètes dans les deux cas. AC-14 exige désormais l’avertissement exact pour `unknown` et contrôle l’état `needs_human_review`. AC-7 vérifie que seule l’image valide subsiste dans la `Claim`.

## Points forts

Les 16 critères ont chacun un test nommé. Les tests de T-01 s’appuient sur le kit synthétique et des copies temporaires. Le diff ajoute les tests d’ingestion sans modifier les tests existants du socle ni les contrats partagés.
## Réponses de l'auteur (claude)
Tour 3 (dernier tour) : constats acceptés et corrigés directement par l'auteur (spec puis tests). Tests RED sans erreur de collecte, et satisfaisables hors dépôt (implémentation de référence 97/97).

## Décision humaine (Marouane, 2026-12-09)
G1 close après le 3ᵉ tour : tous les constats sont corrigés ou réfutés par écrit, aucun BLOQUANT contesté. **Tests gelés** à partir de ce commit.
