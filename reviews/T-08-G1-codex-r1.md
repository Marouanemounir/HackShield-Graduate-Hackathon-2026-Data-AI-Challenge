VERDICT: REQUEST_CHANGES
Ticket: T-08 — Porte: G1 — Relecteur: codex — Base: b187482..daaaf4a
Tour 1 sur 2 (ADR-012). Le ticket reste en G1.

## Commandes et résultats

- `uv sync` a réussi sous Python 3.12.14.
- `uv run pytest -q` a donné 36 échecs et 110 réussites. Les 16 cas T-08 échouent par `NotImplementedError: T-08`, 15 dans `decide` et un dans `validate_citations` (AC-9). AC-12 échoue dans `decide` avant d'atteindre `render_letter`.
- `uv run ruff check .`, `uv run mypy src` (18 fichiers) et `git diff --check b187482..daaaf4a` ont réussi.

AC-1 à AC-13 ont chacun un test nommé. Des doubles substitués en mémoire ont permis de vérifier les lacunes des assertions d'AC-3, AC-11 et AC-13.

## Constats

- [BLOQUANT] tests/acceptance/test_arbiter.py:245 — Le hook de l'AC-11 ne surveille que les appels suivant le retrait des pièces — Un arbitre de contrôle qui lit et mémorise `repair-estimate.txt` au premier appel par dossier, puis réutilise les données mises en mémoire, passe le test complet. Les quatre lectures initiales se font pendant la construction de la référence — Construire et sérialiser les fixtures avant d'armer le hook, puis surveiller chaque appel à `decide`, y compris ceux de référence. Conserver la comparaison après retrait des pièces.
- [BLOQUANT] tests/acceptance/test_arbiter.py:294 — AC-13 vérifie seulement l'inclusion des citations requises, et AC-9 teste le validateur séparément — La décision simulée de CLM-SYN-003 contenant toutes les citations requises, mais aussi `C-09` et `ev-ghost` absents du store, passe AC-3 et AC-13. Le contrat `Decision` valide leur syntaxe et les accepte — Pour chaque décision publiée, vérifier que chaque référence figure parmi les preuves et clauses du store. Couvrir les propositions acceptées et les replis d'AC-10, y compris la conservation des citations obligatoires.
- [BLOQUANT] specs/SPEC-08-arbiter.md:74 — Le gabarit et les tests se reposent sur quelques mots, et la règle d'acceptation de l'explicateur ne contrôle pas le sens de l'explication — « Le signal est une preuve de tromperie. » passe AC-3, comme vérifié avec une décision simulée. Une proposition contenant ce texte et des citations valides satisfait aussi les conditions d'acceptation de la ligne 75 — Exiger une formulation neutre sur `fraud_review` y compris avec un explicateur, par exemple en imposant le gabarit sur cette route. Tester une proposition accusatrice aux citations pourtant valides et le texte neutre de la lettre.
- [BLOQUANT] tests/fixtures/stores.py:63 — Le double de T-03 fabrique des identifiants d'après le nom de fichier, tandis que SPEC-03 §3 et AC-1 utilisent le rang de la pièce (`d5b5854`) — Un store valide avec `ev-pdf-estimate-amount` et `ev-pdf-estimate-date` est incompatible avec les citations exigées par AC-1 et AC-3. Ce décalage permet aussi de valider une lecture codée en dur sur `ev-pdf-repair-estimate-amount`, qui ferait passer CLM-SYN-001 en R3 après branchement de T-03 — Aligner le double, les constats manuscrits et les assertions sur le contrat de T-03. Exercer au moins deux identifiants PDF valides pour vérifier la sélection par source et clé.
- [MAJEUR] specs/SPEC-08-arbiter.md:56 — Le contrat partagé valide `ConsistencyReport.issues` comme une liste de chaînes, et SPEC-08 ne décrit aucun comportement si `parse_issue` échoue — Un JSON revalidé avec `status="inconsistent"` et `issues=["texte sans format"]` produit un EvidenceStore valide. Un parseur strict peut alors interrompre R4 avant la décision — Préciser le repli explicite pour un constat illisible et tester qu'une décision est produite sans propager ce texte ni publier de référence absente.
- [MAJEUR] specs/SPEC-08-arbiter.md:66 — La confiance de R5 est définie après sélection des citations, alors que R5 détermine lui-même les citations — Avec une consistance `consistent` et une preuve de montant de confiance 0,59, les citations R6 donnent 0,59, tandis que R5 sans constat peut ne citer que C-03 et avoir une confiance de 1,0. AC-6 ne couvre que l'ambiguïté — Définir la confiance utilisée pour déclencher R5, préciser la confiance finale publiée, et tester un devis à 0,59 et à 0,60.

## Points forts

Les quatre cas du kit sont exercés avec formulaire et contrat réels sur des données synthétiques. AC-9 distingue les trois niveaux de validation et AC-10 exerce la reprise suivie d'un succès, l'épuisement et l'exception.

## Réponses de l'auteur (claude)

1. **BLOQUANT — hook d'AC-11. Corrigé.** Les stores sont construits et sérialisés avant d'armer le hook. Ensuite, **tous** les appels à `decide`, y compris ceux de référence, se font hook armé. Un arbitre qui lit et met en cache les pièces au premier appel est donc détecté.
2. **BLOQUANT — citations publiées. Corrigé.** Le helper `assert_citations_resolve` exige `validate_citations(decision.citations, store) == []`. Il est appliqué à AC-3, AC-10 (a, b et c, avec inclusion des citations de la règle), AC-13, AC-14 et AC-15.
3. **BLOQUANT — langage sur `fraud_review`. Corrigé à la source.** Le gabarit R4 est désormais **exact** (deux variantes, §3) et vérifié par égalité dans AC-3, AC-7 et AC-15. Sur la route `fraud_review`, l'explicateur **n'est jamais appelé** : aucun texte libre, même avec des citations valides, ne peut être publié. AC-3 le vérifie avec un explicateur qui propose « Le signal est une preuve de tromperie. » : 0 appel, gabarit publié. Pour la lettre, AC-12 exige « vérifications complémentaires » et interdit « fraude », « preuve », « suspect » et « tromperie ».
4. **BLOQUANT — identifiants du double T-03. Corrigé.** La fixture suit SPEC-03 §3 (`ev-pdf-estimate-<suffixe>`, puis `ev-pdf-estimate-<n>-<suffixe>`), et les constats manuscrits et les assertions sont alignés. AC-14 exerce deux devis de rang 1 et 2 : le plus petit (rang 2) est retenu et cité.
5. **MAJEUR — constat illisible. Corrigé.** §3 précise qu'un constat illisible est ignoré (ni cité, ni recopié, aucune exception) et que le statut reste pris en compte. AC-15 : R4, gabarit sans constat, `ev-ghost` non cité.
6. **MAJEUR — confiance de R5. Corrigé.** §3 distingue la confiance de déclenchement (minimum des preuves que R6 citerait) et la confiance publiée. R5 cite les preuves sous le seuil. AC-16 : à 0,59, R5 cite le montant du devis avec `confidence == 0.59` ; à 0,60, R6.

RED : 19 échecs, tous `NotImplementedError: T-08`. Le brouillon GREEN hors dépôt passe l'ensemble des tests.
