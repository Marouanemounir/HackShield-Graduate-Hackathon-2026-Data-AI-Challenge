VERDICT: REQUEST_CHANGES
Ticket: T-02 — Porte: G1 (tour 2) — Relecteur: codex — Base: 1ff3fdd569fa34596327787eb9c0995bc48365fa..754cc827e46659b3243d59bd914b54817c212afa

## Commandes exécutées

- `uv run pytest -q` — 60 échecs et 31 succès, sans erreur de collecte. Les échecs se répartissent entre T-02 (19), T-01 (21) et T-05 (20).
- `uv run pytest -q tests/acceptance/test_form_agent.py --tb=short` — les 19 cas comportementaux atteignent `NotImplementedError("T-02")` dans `FormSpecialist.run`. AC-12 passe.
- `uv run ruff check .` — succès après correction de la valeur de `RUFF_NO_CACHE` utilisée lors du premier lancement.
- `uv run mypy src` — succès sur 13 fichiers.
- `git diff --check` sur le diff demandé — succès. `git status --porcelain=v1` est vide.

## Constats

- [BLOQUANT] `tests/acceptance/test_form_agent.py:151` — AC-6 couvre désormais les deux bornes inclusives, mais le contrôle du texte laisse passer une contradiction avec le booléen. Pour le 31 décembre 2025, une preuve simulée contenant `incident_within_period=False` et « Le sinistre n’est pas en dehors de la période de garantie. » passe le test. Fixer dans la spec une formulation qui exprime chaque constat, puis vérifier la phrase complète.
- [BLOQUANT] `tests/acceptance/test_form_agent.py:193` — AC-10 bloque `builtins.open` et les méthodes de `Path` visées, mais accepte une lecture réelle de `policies.json` via `io.open` pendant chacun des deux appels. Ce scénario a été reproduit avec le fichier synthétique et un résultat simulé. Observer les événements d’ouverture pendant `run`, par exemple avec un audit Python dans un processus isolé, et faire échouer le test à la première ouverture.
- [BLOQUANT] `specs/SPEC-02-form-agent.md:80` — AC-7 exige quatre preuves pour tout contexte sans police, alors que le §3 exige aussi `ev-form-declared-at` dès qu’une date de déclaration existe. `CLM-DEMO-001` combine précisément ces conditions dans l’AC-5 de SPEC-01. Le contexte correspondant a été construit avec les contrats partagés. Préciser qu’AC-7 attend quatre preuves en l’absence de date de déclaration et ajouter le cas avec date, qui doit conserver cinq preuves formulaire et le statut `invalid_input`.
- [MAJEUR] `tests/acceptance/test_form_agent.py:174` — AC-8 vérifie désormais l’instant complet et AC-14 vérifie les références et les clés des sept preuves de `CLM-SYN-001`. La preuve optionnelle échappe encore à ces derniers contrôles. Une preuve simulée avec le bon horodatage, sans `source_ref`, avec une clé supplémentaire et une confiance de `0.2` passe AC-8. Vérifier aussi `claim#/declared_at`, l’ensemble exact des deux clés et `confidence == 1.0`.
- [MAJEUR] `specs/SPEC-02-form-agent.md:38` — Le §3 exige un fuseau dans `declared_at`, mais `Claim` accepte une date naïve. La validation de `2026-11-18T09:30:00` produit un `datetime` sans fuseau. Une sérialisation directe donne une preuve non conforme, tandis que l’ajout arbitraire d’un fuseau change le sens de la donnée. Définir le traitement de cette entrée et le couvrir par un test.

## Points forts

- AC-13 ferme le cas du premier tour où une garantie requise pouvait être déclarée acquise malgré son absence de la police. AC-9 compare désormais le résultat complet hors `duration_ms`.
- Les 14 critères ont chacun un test nommé. Les quatre dossiers synthétiques restent couverts par la validation du schéma d’`EvidenceStore`. Le diff ne touche ni les contrats partagés ni les tests gelés de T-00.
## Réponses de l'auteur (claude)
Constats acceptés : spec précisée puis tests renforcés (subagent `tdd-test-writer`, à partir de la spec seule). Les tests restent RED sans erreur de collecte, et l'auteur a vérifié hors dépôt qu'ils sont satisfaisables (implémentation de référence : 95/95).
- **AC-10, réfuté en partie** : `io.open` et `os.open` sont désormais neutralisés en plus de `builtins.open` et des méthodes de `Path`. Le hook d'audit dans un sous-processus est jugé disproportionné : l'agent formulaire est une fonction pure de `ClaimContext` (relu en G2), et un contournement volontaire via `ctypes` ou `mmap` reste hors du modèle de menace d'un test d'acceptation.
- AC-6 : phrase exacte fixée dans le §3. AC-7 : cas avec et sans `declared_at`. AC-8 : référence, clés et confiance. Date sans fuseau : interprétée comme UTC (§3, AC-15).
