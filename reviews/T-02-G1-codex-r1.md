VERDICT: REQUEST_CHANGES
Ticket: T-02 — Porte: G1 (tour 1) — Relecteur: codex — Base: 1ff3fdd569fa34596327787eb9c0995bc48365fa..2da85af8e8f70fbb9fb0ee4e12513d070041cfcd

## Commandes exécutées

- `uv run pytest -q` — 51 échecs, 31 succès. Les échecs se répartissent entre T-02 (15), T-01 (18) et T-05 (18).
- `uv run pytest -q tests/acceptance/test_form_agent.py --tb=short` — les 15 cas comportementaux atteignent le stub et lèvent `NotImplementedError("T-02")`. AC-12 passe.
- `uv run ruff check .` — succès.
- `uv run mypy src` — succès sur 13 fichiers.
- `git diff --check` sur le diff demandé — succès. L’arbre de travail suivi est resté intact. Aucun rapport G1 antérieur pour T-02 dans le worktree.

## Constats

- [BLOQUANT] `tests/acceptance/test_form_agent.py:107` — AC-2 et AC-3 laissent passer une règle qui considère toute garantie requise connue comme acquise. Une collision avec une police qui contient uniquement `glass` serait alors déclarée couverte. Ajouter une variante qui conserve `required_coverage="collision_damage"` et exige `incident_type_covered=False`.
- [BLOQUANT] `tests/acceptance/test_form_agent.py:141` — AC-6 vérifie seulement la borne de fin et reconnaît le texte hors période par mots-clés. Une implémentation qui ignore `effective_from` et écrit « Le sinistre n’est pas hors période de garantie » après échéance passe les deux cas actuels. Ajouter la date de prise d’effet et sa veille, puis vérifier que la phrase exprime le même constat que le booléen.
- [BLOQUANT] `tests/acceptance/test_form_agent.py:186` — AC-10 laisse passer une lecture de `policies.json` via un chemin fixe pendant les deux appels. Le dossier inexistant ne met à l’épreuve que les lectures qui dépendent de `base_dir`. Construire les contextes avant le contrôle, puis faire échouer le test à toute tentative de lecture pendant `run`.
- [MAJEUR] `specs/SPEC-02-form-agent.md:38` et `tests/acceptance/test_form_agent.py:197` — Le format des références JSON reste à préciser et la validation du store accepte une preuve sans `source_ref` avec une clé d’attribut supplémentaire. Un montant peut donc être cité sans référence à son champ d’origine. Préciser la racine de chaque pointeur et vérifier la référence ainsi que l’ensemble exact des clés pour chaque preuve.
- [MAJEUR] `tests/acceptance/test_form_agent.py:167` — AC-8 accepte `declared_at="2026-11-20"` pour une déclaration à `08:00:00Z`. Le délai reste juste alors que la preuve perd l’heure et le fuseau. Comparer la valeur ISO complète au `datetime` fourni, en acceptant les représentations équivalentes de l’UTC.
- [MINEUR] `tests/acceptance/test_form_agent.py:176` — AC-9 compare les preuves, alors que REQ-2 exige l’égalité du résultat hors `duration_ms`. Une valeur `agent` différente au second appel passerait. Comparer les résultats complets en excluant le champ de durée.

Les écarts sur la couverture, la période, la lecture de fichier, les références et l’horodatage ont été confirmés avec un résultat simulé en mémoire soumis aux assertions existantes.

## Points forts

- Les tests nomment les 12 critères, utilisent les quatre dossiers synthétiques et couvrent la police absente ainsi que le devis manquant. Ils utilisent les contrats directement et permettent de vérifier le RED de T-02 indépendamment de l’ingestion.
- AC-11 construit un `EvidenceStore` pour chacun des quatre dossiers et valide sa sérialisation avec le schéma du kit.
## Réponses de l'auteur (claude)
Tous les constats sont acceptés et corrigés (aucune réfutation). La spec a été précisée là où le constat révélait une ambiguïté, puis les tests ont été renforcés par un subagent `tdd-test-writer` à partir de la spec seule. Détail constat → modification dans le commit `test(...): address G1 r1`. Les nouveaux tests restent RED (stubs `NotImplementedError`), sans erreur de collecte.
