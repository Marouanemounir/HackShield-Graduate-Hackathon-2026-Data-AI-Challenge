VERDICT: REQUEST_CHANGES
Ticket: T-01 — Porte: G1 — Tour: 1 — Relecteur: codex — Base: 1ff3fdd569fa34596327787eb9c0995bc48365fa..2da85af8e8f70fbb9fb0ee4e12513d070041cfcd

## Commandes lancées

Les commandes `uv` ont utilisé `UV_CACHE_DIR=/home/marouane/projects/vericlaim-review-T-01-G1/.cache/uv`.

- `uv run pytest -q` → 31 réussites, 51 échecs, dont 18 pour T-01 et 33 pour T-02 et T-05.
- `uv run pytest -q tests/acceptance/test_ingest.py --tb=short` → 18 échecs `NotImplementedError("T-01")`. Deux atteignent le stub `ingest_dataset`, quatre atteignent `ingest_claim` et douze s’arrêtent dans le helper `load_policies`.
- `uv run ruff check .` → réussi.
- `uv run mypy src` → réussi, 13 fichiers source vérifiés.

Aucun rapport G1 antérieur pour T-01 dans `reviews/`.

## Constats

- [BLOQUANT] `tests/acceptance/test_ingest.py:38` — Le chargement des polices masque le RED de douze cas qui visent `ingest_claim`. Par exemple, AC-9 s’arrête dans le helper avant de soumettre le dossier à date invalide. Construire la table de `Policy` dans une fixture indépendante pour ces tests et vérifier le chargement via `ingest_dataset` ou un test dédié.
- [BLOQUANT] `tests/acceptance/test_ingest.py:143` — AC-6 vérifie le retrait du devis et `missing_documents`, mais passerait si l’ingestion omettait l’erreur `needs_human_review` exigée par REQ-6. De plus, une implémentation ignorant entièrement l’obligation d’image passerait les cas actuels. Vérifier l’état `needs_human_review` dans AC-6 et ajouter une collision avec un devis valide et sans image, qui doit rester exploitable et signaler `damage_image`.
- [BLOQUANT] `tests/acceptance/test_ingest.py:123` — AC-5 couvre uniquement la police imbriquée incomplète. Une implémentation qui écarte systématiquement la police de format B, perd `declared_at` et classe le devis `.txt` comme `pdf` d’après le type déclaré pourrait passer. Vérifier l’horodatage et les types canoniques dans AC-5, puis couvrir le repli sur une `Policy` imbriquée complète et la priorité de la police fournie dans `policies`.
- [BLOQUANT] `tests/acceptance/test_ingest.py:322` — AC-13 laisse une lecture via `Path.open` passer. Une lecture de fichier synthétique par cette méthode a réussi avec les trois mêmes points d’entrée neutralisés. Intercepter également `Path.open` pour les pièces jointes afin que le test détecte cette violation de REQ-9.
- [BLOQUANT] `tests/acceptance/test_ingest.py:350` — AC-14 vérifie le texte « hors domaine » sans contrôler l’état. Le cas `unknown` passerait avec `invalid_input` et le bon message, alors que REQ-7 exige `needs_human_review`. Vérifier cet état explicitement et contrôler l’avertissement complet avec le type déduit pour les deux cas reconnus.
- [MAJEUR] `tests/acceptance/test_ingest.py:277` — AC-12 vérifie seulement l’exploitabilité par position. Une liste contenant deux fois le résultat de `CLM-SYN-001`, avec un résultat invalide au milieu, passerait même si `CLM-SYN-003` était perdu. Vérifier les trois identifiants, ainsi que l’état `invalid_input` du résultat central.

## Points forts

Les 14 critères ont chacun un test nommé. Les cas perturbés utilisent les données synthétiques du kit et des fichiers temporaires. AC-7 vérifie le rattachement de chaque erreur à sa pièce, et AC-9 couvre séparément l’incident absent, la date invalide et le montant négatif.
## Réponses de l'auteur (claude)
Tous les constats sont acceptés et corrigés (aucune réfutation). La spec a été précisée là où le constat révélait une ambiguïté, puis les tests ont été renforcés par un subagent `tdd-test-writer` à partir de la spec seule. Détail constat → modification dans le commit `test(...): address G1 r1`. Les nouveaux tests restent RED (stubs `NotImplementedError`), sans erreur de collecte.
