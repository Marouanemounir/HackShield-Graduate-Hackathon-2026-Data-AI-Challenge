VERDICT: REQUEST_CHANGES
Ticket: T-05 — Porte: G1 (tour 1) — Relecteur: codex — Base: 1ff3fdd569fa34596327787eb9c0995bc48365fa..2da85af8e8f70fbb9fb0ee4e12513d070041cfcd

## Commandes lancées

- `uv run pytest -q` — 51 échecs et 31 succès. Les 51 échecs proviennent des stubs RED de T-01 (18), T-02 (15) et T-05 (18).
- `uv run pytest -q tests/acceptance/test_contract_rag.py --tb=short` — les 18 cas échouent avec `NotImplementedError("T-05")`, dont 17 à l’indexation et un à la construction de l’index vide.
- `uv run ruff check .` — succès.
- `uv run mypy src` — succès sur 13 fichiers source.

Les commandes `uv` ont utilisé le `UV_CACHE_DIR` demandé. Aucun rapport de tour précédent n’est présent dans le worktree.

## Constats

- [BLOQUANT] `tests/acceptance/test_contract_rag.py:89` — AC-1 et AC-8 ne garantissent pas le texte exact des clauses. Un parseur qui tronque C-05 après `When a covered claim is accepted` satisfait AC-1. AC-8 accepte ensuite une preuve qui reproduit cette même troncature, car il compare la preuve au résultat du parseur. Comparer le corps complet des cinq clauses à des valeurs de référence tirées du Markdown et indépendantes de l’index.
- [BLOQUANT] `tests/acceptance/test_contract_rag.py:116` — AC-4 ne détecte pas la disparition de la pénalité d’exclusion. Avec `BM25Okapi` et les mots vides du ticket, `collision damage covered` classe déjà C-01 première et C-02 deuxième avant toute pénalité. Le test passe donc sans la règle du §3. Vérifier que C-02 est reléguée au dernier rang, ou choisir une requête sans négation pour laquelle le classement BM25 brut place l’exclusion devant l’inclusion.
- [BLOQUANT] `tests/acceptance/test_contract_rag.py:124` — AC-5 ne démontre pas que le classement dense contribue à la fusion. Les cinq top-1 attendus sont déjà ceux du BM25. Une implémentation qui affiche `hybrid` et renvoie exclusivement le classement BM25 satisfait ces assertions. Conserver les cinq cas et ajouter un encodeur factice dont le classement entraîne un changement vérifiable après fusion RRF.
- [BLOQUANT] `tests/acceptance/test_contract_rag.py:219` — AC-13 ne vérifie pas l’absence de preuve supplémentaire. Pour CLM-SYN-001, les quatre requêtes BM25 retiennent ensemble C-01, C-03, C-04 et C-05. Si le contrat modifié ajoute indûment `ev-contract-c-02` avec son texte intact, les assertions actuelles passent. Comparer les identifiants des preuves obtenues avant et après la modification sur le même dossier.
- [BLOQUANT] `tests/acceptance/test_contract_rag.py:237` — AC-14 assemble uniquement les preuves du RAG. Une règle de fusion qui écarte les preuves `ev-policy-*` dès que les preuves `ev-contract-*` arrivent passerait ce test. Assembler les deux lots pour chacun des quatre dossiers et vérifier leur présence dans le store avant la validation JSON. Des fixtures conformes à SPEC-02 permettent de le faire pendant que T-02 est en RED.
- [MAJEUR] `specs/SPEC-05-contract-rag.md:57` — La pénalité écarte C-02 d’un dossier canonique `mechanical_failure` dont la description est « Panne moteur ». Aucune des quatre requêtes ne contient alors un terme de la liste de négation. C-02 finit cinquième à chaque recherche et reste absente des preuves avec `k=2`. AC-9 couvre uniquement le dossier qui contient déjà `without`. Préciser comment le type canonique signale une recherche d’exclusion et ajouter un cas sans négation anglaise.

## Points forts

- Les tests couvrent le repli après une exception de l’encodeur, la recherche d’un identifiant absent, le contrat sans clause et l’état `extraction_failed` d’un index vide.
- Les tests utilisent les données synthétiques publiques du kit et des fichiers temporaires. Le diff ajoute les tests RED des trois tickets sans modifier les tests existants.
## Réponses de l'auteur (claude)
Tous les constats sont acceptés et corrigés (aucune réfutation). La spec a été précisée là où le constat révélait une ambiguïté, puis les tests ont été renforcés par un subagent `tdd-test-writer` à partir de la spec seule. Détail constat → modification dans le commit `test(...): address G1 r1`. Les nouveaux tests restent RED (stubs `NotImplementedError`), sans erreur de collecte.
- Le MAJEUR sur « Panne moteur » révélait un vrai défaut de conception : `search` reçoit `seek_exclusions`, et le spécialiste vise les exclusions pour la requête q1 quand le type d'incident n'a aucune garantie correspondante (SPEC-05 §3, AC-16).
