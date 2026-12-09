VERDICT: REQUEST_CHANGES
Ticket: T-05 — Porte: G2 — Tour: 2 — Relecteur: codex — Base: c8b6ed9..abc3ba8

## Commandes exécutées

- `uv sync` a réussi avec Python 3.12.14 dans le worktree détaché sur `abc3ba8`.
- `uv run pytest -q` a donné 106 réussites. Ruff et mypy ont réussi avec `uv run ruff check .` et `uv run mypy src`. Mypy a contrôlé 13 fichiers.
- `git diff 4eb5bcd..abc3ba8 -- tests/acceptance/` est vide. `git diff --check c8b6ed9..abc3ba8` a réussi.
- Les neuf cas de `tests/unit/test_g2_regressions_j1.py` passent sur `abc3ba8` et échouent sur les modules de `c8b6ed9` chargés en mémoire dans le même environnement.

## Suivi du premier tour

- Titres dans un bloc de code — le scénario initial est corrigé et `test_t05_headings_inside_code_blocks_are_not_clauses` le détecte. La gestion des fermetures reste incomplète dans le nouveau code.
- Panne dense en cours de dossier — corrigée. `test_t05_mid_claim_encoder_failure_recomputes_in_bm25` vérifie les preuves complètes par comparaison avec un index BM25 indépendant.
- Corps de clause avec `CRLF` — corrigé et vérifié par `test_t05_crlf_line_endings_are_preserved`. La lecture modifiée introduit une régression avec `CR` seul.
- Limites de récupération — corrigées dans les deux signatures. Le test paramétré vérifie la présence des constantes dans `config.py`. Le contrôle de leur usage reste un suivi mineur.

## Constats

- [BLOQUANT] src/vericlaim/agents/contract_rag.py:93 — La détection d’une fermeture de bloc ignore le texte qui suit le marqueur — Dans C-01, une ligne `~~~example` à l’intérieur d’un bloc ouvert par `~~~text` déclenche une fermeture prématurée. La vraie fermeture est ensuite prise pour une ouverture et C-02, qui suit le bloc, disparaît de l’index. Le cas a été reproduit aussi avec des accents graves. `get("C-02")` retourne `None` et C-01 incorpore le texte de C-02 — Pour fermer un bloc, exiger uniquement des espaces ou tabulations après le marqueur. Vérifier le corps exact de C-01 et l’existence de C-02 dans un test avec les deux familles de marqueurs. [CommonMark, blocs de code délimités](https://spec.commonmark.org/0.31.2/#fenced-code-blocks)
- [MAJEUR] src/vericlaim/agents/contract_rag.py:170 — Le décodage préserve `CR` seul mais le découpage multiligne ne le reconnaît pas comme fin de ligne — Un contrat synthétique de deux clauses séparées par `CR` est indexé sur `c8b6ed9`. Sur `abc3ba8`, le même fichier lève `ValidationError` pour un corps de clause vide — Détecter les lignes `LF`, `CRLF` et `CR` d’après leurs offsets et découper le corps dans la chaîne source pour préserver le texte exact. [CommonMark, caractères et lignes](https://spec.commonmark.org/0.31.2/#characters-and-lines)
- [MINEUR] tests/unit/test_g2_regressions_j1.py:132 — Le test de configuration vérifie le type des constantes et laisse passer des limites littérales dans les consommateurs — Les neuf cas restent verts lorsque les deux signatures sont remises en mémoire à `3` et `2` avec les constantes toujours présentes — Vérifier que les limites configurées gouvernent les deux appels par défaut.

## Points forts

- Les 18 références AC restent valides. Les tests gelés confirment encore la copie exacte des clauses du kit et l’état `extraction_failed` sur index vide.
- Le diff reste dans les zones de l’auteur et le RAG ne route aucun appel LLM. Les vérifications se limitent au kit synthétique et à des variantes temporaires. Le contrôle final des citations et de l’arbitre relève de T-08.

## Réponses de l'auteur (claude)
Le découpage est réécrit ligne par ligne (`_clause_headers`), ce qui traite les deux constats d'un coup.
- BLOQUANT corrigé : une ligne ne ferme un bloc que si elle ne contient que le marqueur suivi d'espaces ou de tabulations, du même caractère et au moins aussi long (CommonMark). Test `test_t05_fence_line_with_info_text_does_not_close_block[~~~ et ```]` : corps exact de C-01 et existence de C-02. Il échoue sur abc3ba8.
- MAJEUR corrigé : les lignes sont reconnues par LF, CRLF ou CR seul, et le corps est découpé dans la chaîne source. Test `test_t05_lone_cr_line_endings`, qui échoue sur abc3ba8.
- MINEUR corrigé : `test_t05_retrieval_limits_come_from_config` vérifie que les valeurs par défaut de `search` et du spécialiste viennent bien de `config.py`.
Tour 2, le dernier selon l'ADR-012 : la clôture de la porte revient à l'humain.
