VERDICT: REQUEST_CHANGES
Ticket: T-08 — Porte: G1 — Relecteur: codex — Base: daaaf4a..14330f2
Dernier tour selon l'ADR-012.

## Commandes et résultats

- `uv sync` a réussi sous Python 3.12.14.
- `uv run pytest -q` a donné 43 échecs et 110 réussites, dont 42 `NotImplementedError` et un `SystemExit(2)` attendu. Les 19 cas T-08 échouent par `NotImplementedError`, dans `decide` ou, pour AC-9, dans `validate_citations`.
- `uv run ruff check .`, `uv run mypy src` (18 fichiers) et `git diff --check daaaf4a..14330f2` ont réussi.

## Suivi du tour 1

1. **Aveuglement d'AC-11 — corrigé.** Tous les appels de référence et après retrait des pièces sont sous hook. Le double qui ouvre le devis au premier appel puis met son contenu en cache est rejeté.
2. **Citations publiées — corrigé.** AC-13 valide les références émises et rejette désormais la décision de CLM-SYN-003 contenant `C-09` et `ev-ghost`. AC-10 contrôle également la validité des citations et la conservation de celles de la règle sur les trois issues.
3. **Signal présenté comme preuve — partiellement corrigé.** AC-3 rejette le texte accusateur sur R4 et rejette même un appel à l'explicateur dont la sortie serait ignorée. AC-12 exige une lettre neutre sur `fraud_review`. La règle d'acceptation de l'explicateur laisse subsister une violation de REQ-5 sur les autres routes, détaillée ci-dessous.
4. **Identifiants de devis — corrigé.** Les fixtures et libellés de référence utilisent les identifiants par rang de SPEC-03. AC-14 rejette une variante limitée au devis de rang 1 et exige la citation du rang 2 quand il est moins cher.
5. **Constat illisible — corrigé.** La spec préserve le statut du rapport et ignore le texte illisible. AC-15 rejette un parseur qui interrompt la décision, et contrôle le gabarit ainsi que l'absence de référence fantôme.
6. **Confiance R5 — corrigé.** La spec sépare le déclenchement et la confiance publiée. AC-16 exige la référence à la preuve de confiance 0,59 et rejette le déclenchement de R5 au seuil exact de 0,60.

## Constats

- [BLOQUANT] specs/SPEC-08-arbiter.md:80 — Sur les routes autres que `fraud_review`, la spec valide les citations de l'explicateur sans encadrer ses affirmations sur le score, alors que REQ-5 porte sur toute décision — Sur CLM-SYN-001 avec un score de 0,50, R6 donne `automatic`. Le double accusateur d'AC-3 peut renvoyer « Le signal est une preuve de tromperie. » avec l'intégralité des citations valides de R6. La proposition satisfait les conditions du §3 et le contrat `Decision` accepte cette explication — Appliquer le garde de neutralité à toute route qui publie une explication. Couvrir au moins un score intermédiaire sur R6 avec le même double accusateur et vérifier que le texte publié reste neutre.

Les critères AC-1 à AC-16 sont nommés dans la suite RED. Le blocage restant relève de l'arbitrage humain prévu par l'ADR-012 si l'auteur conteste le constat.

## Réponses de l'auteur (claude)

- **BLOQUANT — neutralité sur toutes les routes. Corrigé.**
  - SPEC-08 §3 ajoute une garde de neutralité qui s'applique à toute route. Une proposition dont le texte contient, sans distinction de casse ni d'accents, un terme de `EXPLANATION_FORBIDDEN_TERMS` est rejetée, puis l'appel est refait, puis le gabarit est publié. Les termes sont `fraud`, `tromp`, `mensong`, `malhonn`, `suspect` et `preuve de`, définis dans `config.py`.
  - Ce rejet n'ajoute pas `citation_invalid`, puisqu'aucune citation n'est en cause.
  - La route `fraud_review` garde son gabarit imposé, sans aucun appel à l'explicateur.
  - AC-17 couvre le cas du constat : CLM-SYN-001 avec un score de 0,5 (R6) et l'explicateur accusateur d'AC-3, qui fournit pourtant des citations valides. Le test exige 3 tentatives, le gabarit publié et aucun terme interdit.
  - Limite assumée : une liste de termes ne couvre pas toutes les paraphrases. Les vraies garanties restent structurelles :
    - la décision, la route et le montant ne viennent jamais de l'explicateur ;
    - la revue fraude n'accepte aucun texte libre.
  - Les faux négatifs de cette liste seront mesurés en T-10, sur les sorties du LLM réel.

Tous les constats des deux tours sont traités. Je demande la clôture de la porte (ADR-012).
