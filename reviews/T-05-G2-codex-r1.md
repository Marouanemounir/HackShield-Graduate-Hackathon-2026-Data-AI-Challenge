VERDICT: REQUEST_CHANGES
Ticket: T-05 — Porte: G2 — Tour: 1 — Relecteur: codex — Base: 70a8aae..c8b6ed9

## Commandes exécutées sur `c8b6ed9`

- `uv sync` a réussi avec Python 3.12.14.
- `uv run pytest -q` a réussi avec 97 tests verts.
- `uv run ruff check .` et `uv run mypy src` ont réussi. Mypy a contrôlé 13 fichiers source.
- `git diff 4eb5bcd..c8b6ed9 -- tests/` est vide. `git diff --check 70a8aae..c8b6ed9` a réussi.

## Constats

- [BLOQUANT] src/vericlaim/agents/contract_rag.py:79 — Le découpage traite les lignes qui ressemblent à un titre à l’intérieur d’un bloc de code comme de vraies clauses (REQ-1 et REQ-6) — Dans un contrat synthétique dont le seul titre est C-01, un exemple de titre C-99 placé dans un bloc de code Markdown coupe le corps de C-01. `run` émet alors un `ev-contract-c-01` tronqué et un `ev-contract-c-99` pour une clause inexistante — Reconnaître les titres Markdown hors blocs de code et découper le texte d’origine aux limites des seuls titres de clause.
- [BLOQUANT] src/vericlaim/agents/contract_rag.py:244 — Une panne dense en cours de dossier étiquette `bm25` des résultats issus d’une requête hybride antérieure (§3 et REQ-6) — Sur `CLM-SYN-001` avec `k=1`, un encodeur qui réussit à l’indexation et sur la première requête, puis échoue sur la deuxième, produit d’abord `C-03` pour la requête d’indice `0` avec `retrieval_mode="bm25"`. Relancer le même contexte retrouve `C-01` pour cette requête et change l’ensemble des preuves — Si le mode bascule au milieu d’un dossier, recalculer l’ensemble des requêtes en BM25 avant la fusion afin que les rangs et le mode déclaré décrivent le même calcul.
- [MAJEUR] src/vericlaim/agents/contract_rag.py:135 — La lecture normalise les fins de ligne internes alors que le §3 n’autorise que le retrait des espaces de bord — Un corps de clause sur deux lignes séparées par `CRLF` apparaît avec `LF` dans `attributes.text` et dans le texte citable — Préserver les fins de ligne du fichier au chargement et comparer le corps complet dans un cas synthétique `CRLF`.
- [MINEUR] src/vericlaim/agents/contract_rag.py:192 — Les limites de récupération `2` du spécialiste et `3` de `search` restent dans les signatures, aux lignes 192 et 152, en dehors de `config.py` — Pour modifier la limite par défaut appliquée aux quatre requêtes du spécialiste, le réglage doit viser le module de production ou chaque appelant — Centraliser les deux valeurs par défaut documentées dans `config.py`, en conservant le paramètre explicite `k`.

## Points forts

- Avec le Markdown du kit, les preuves reproduisent les cinq textes de référence. Les quatre dossiers émettent les six clauses attendues au total d’après les listes `required_citations` et avec `k=2` par requête.
- Les cas gelés contrôlent le classement BM25, la fusion RRF, le rejet des identifiants répétés et le repli lorsque la première requête dense échoue. L’index vide produit `extraction_failed`.
- Les 18 références de la matrice correspondent aux tests et au code. Le spécialiste est déterministe en mode stable et ne fait aucun appel LLM. La validation finale des citations et le test de l’arbitre aveugle relèvent de T-08. Les contrôles de cette revue utilisent uniquement le kit synthétique et des variantes temporaires.

## Réponses de l'auteur (claude)
Tous les constats sont acceptés et corrigés, avec des tests de régression dans `tests/unit/test_g2_regressions_j1.py` qui échouent sur l'ancien code.
- BLOQUANT blocs de code : les titres situés dans un bloc délimité (``` ou ~~~, bloc non fermé compris) sont ignorés.
- BLOQUANT panne en cours de dossier : si le mode bascule pendant `run`, toutes les requêtes sont recalculées en BM25 avant la fusion. Le test reproduit le scénario k=1 (C-03 en hybride, C-01 en BM25).
- MAJEUR CRLF : le contrat est décodé depuis les octets, donc les fins de ligne internes sont conservées.
- MINEUR : `CONTRACT_SEARCH_K` et `CONTRACT_TOP_K_PER_QUERY` sont définis dans `config.py`.
