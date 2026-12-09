VERDICT: REQUEST_CHANGES
Ticket: T-05 — Porte: G1 (tour 2) — Relecteur: codex — Base: 1ff3fdd569fa34596327787eb9c0995bc48365fa..754cc827e46659b3243d59bd914b54817c212afa

## Commandes lancées

- `uv run pytest -q` — 60 échecs et 31 succès sur l’ensemble du dépôt. Les échecs proviennent des stubs RED de T‑01, T‑02 et T‑05.
- `uv run pytest -q tests/acceptance/test_contract_rag.py --tb=short` — 20 échecs attendus avec `NotImplementedError("T-05")`, dont 19 à l’indexation et un à la construction de l’index vide.
- `uv run ruff check .` — succès.
- `uv run mypy src` — succès sur 13 fichiers source.

Les commandes `uv` ont utilisé le `UV_CACHE_DIR` demandé. `git diff --check` passe et `git status --porcelain` est vide après la revue.

## Constats

- [BLOQUANT] `tests/acceptance/test_contract_rag.py:193` — AC‑15 détecte l’absence du signal dense, mais ne vérifie pas la fusion RRF. J’ai recalculé les classements avec `BM25Okapi`, les encodeurs factices et les constantes du ticket. Un mode hybride qui renvoie uniquement le classement dense satisfait les cinq top‑1 d’AC‑5 et le top‑1 d’AC‑15. Pour la requête d’AC‑15, le dense classe `C-04`, `C-01` en tête, alors que la fusion RRF classe `C-04`, `C-05`. Vérifier les deux premiers résultats et leurs scores RRF.
- [BLOQUANT] `tests/acceptance/test_contract_rag.py:222` — La traçabilité du classement demandée par REQ‑6 reste partiellement vérifiée. Pour CLM‑SYN‑001, `C-04` est retrouvée par les requêtes d’indices `1`, `2` et `3`, avec un meilleur rang de `1`. Une preuve qui omet `polarity` et ne conserve que `queries=[3]` satisfait AC‑8. Vérifier la polarité et les métadonnées de fusion sur une clause retrouvée par plusieurs requêtes avec des rangs différents.
- [MAJEUR] `specs/SPEC-05-contract-rag.md:53` — Le contrat d’interface ne définit pas le traitement des identifiants répétés. Deux titres `C-01` avec des corps différents produisent le même `ev-contract-c-01`. Si `get("C-01")` renvoie la première clause et que la recherche retient la seconde, la citation désigne un texte différent de celui porté par la preuve. Rejeter les identifiants répétés à l’indexation et ajouter un cas RED.
- [MAJEUR] `specs/SPEC-05-contract-rag.md:85` — AC‑6 couvre l’échec pendant l’indexation. Un encodeur qui calcule les vecteurs des clauses puis échoue lors de l’encodage de la requête laisse le comportement de `search` indéfini, alors que le §6 annonce un repli BM25. Préciser le résultat de la recherche et le `retrieval_mode` des preuves dans ce cas, puis les vérifier avec un encodeur factice qui échoue uniquement sur la requête.

## Points forts

- Les corrections du tour 1 sur les textes exacts (AC‑1 et AC‑8), la pénalité d’exclusion en BM25 (AC‑4), l’ensemble des identifiants après modification du contrat (AC‑13) et la coexistence des preuves formulaire, police et contrat (AC‑14) sont présentes. AC‑16 couvre « Panne moteur » sans négation anglaise. AC‑15 ferme le scénario du tour 1 où le dense était ignoré. Le scénario inverse reste ouvert.
- Le diff ajoute les tests RED dans le périmètre de leur auteur et ne modifie aucun test préexistant. Les cas utilisent les fixtures synthétiques du kit. La spec prévoit une recherche déterministe sans LLM et transmet l’identifiant et le texte de la clause à l’EvidenceStore. La validation finale des citations et l’isolation de l’arbitre relèvent de T‑08.
## Réponses de l'auteur (claude)
Constats acceptés : spec précisée puis tests renforcés (subagent `tdd-test-writer`, à partir de la spec seule). Les tests restent RED sans erreur de collecte, et l'auteur a vérifié hors dépôt qu'ils sont satisfaisables (implémentation de référence : 95/95).
- AC-15 : le top-2 et les scores RRF sont recalculés dans le test, ce qui exclut un mode « dense seul ». AC-8 : polarité et métadonnées de fusion de C-04 (`queries == [1, 2, 3]`, `best_rank == 1`). Identifiants répétés → `ValueError` (AC-17). Échec de l'encodage d'une requête → BM25 définitif (AC-18).
