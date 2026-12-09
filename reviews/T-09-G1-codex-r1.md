VERDICT: REQUEST_CHANGES
Ticket: T-09 — Porte: G1 — Relecteur: codex — Base: b187482..daaaf4a
Tour 1 sur 2 (ADR-012). Le ticket reste en G1.

## Commandes et résultats

- `uv sync` a réussi sous Python 3.12.14.
- `uv run pytest -q` a donné 36 échecs et 110 réussites. Pour T-09, AC-1 à AC-10 atteignent `Pipeline.__init__` et lèvent `NotImplementedError: T-09`. AC-11 lève `SystemExit(2)` dans `argparse` car le point d'entrée RED n'a pas la sous-commande `run` (RED de la CLI). AC-12 passe sur le stub comme attendu (confirmé avec l'exécution ciblée).
- `uv run ruff check .`, `uv run mypy src` (18 fichiers) et `git diff --check b187482..daaaf4a` ont réussi.

AC-1 à AC-12 ont chacun un test nommé. Les doubles d'essai en mémoire ont confirmé les écarts d'AC-3, AC-7, AC-8, AC-9 et AC-12.

## Constats

- [BLOQUANT] tests/acceptance/test_orchestrator.py:272 — AC-7 vérifie identité et égalité, sans établir que la frontière de validation JSON est franchie — `store.model_copy()` satisfait les assertions avec le store du kit et conserve la même collection de preuves, sans passer par aucun validateur. Le test accepterait donc une violation de REQ-4 et de l'invariant de SPEC-00 §6 — Espionner `EvidenceStore.model_validate_json`, vérifier le JSON issu du store de l'outcome, puis affirmer que l'objet renvoyé par la revalidation est celui transmis à `decide`.
- [BLOQUANT] tests/acceptance/test_orchestrator.py:356 — Le garde d'AC-12 ignore les imports relatifs et ne contrôle que les imports directs — Le test passe avec une ligne `from .llm import completion` ajoutée à la source lue, puisque l'AST lui fournit `llm` et que le niveau relatif est ignoré. REQ-1 interdit aussi de faire choisir les étapes par un appel indirect — Résoudre les imports relatifs, puis vérifier l'ordre des appels métier sur le chemin normal et les chemins dégradés en rendant tout appel LLM impossible pendant ce test.
- [BLOQUANT] tests/acceptance/test_orchestrator.py:195 — AC-3 mesure le temps sans vérifier l'exécution des trois spécialistes — Un pipeline simulé retournant uniquement le bon `claim_id` sans appeler de spécialiste passe AC-3. Le test peut aussi passer si deux spécialistes se chevauchent et si le troisième part ensuite pour un total proche de 0,4 s — Faire attendre chaque spécialiste sur une barrière relâchée uniquement quand les trois sont entrés, avec un délai de sécurité, puis vérifier les trois preuves ou les trois résultats produits.
- [BLOQUANT] specs/SPEC-09-orchestrator.md:67 — REQ-6 exige un résultat pour toute entrée invalide et la spec n'attribue aucun identifiant de résultat si le `claim_id` manque — Retirer `claim_id` du dossier synthétique donne un rejet de l'ingestion avec `claim_id=None`, et le contrat `Decision` exige une chaîne non vide. Dans un lot, un identifiant de repli constant écraserait les fichiers JSON des rejets successifs — Fixer un identifiant de repli déterministe et unique par entrée du lot. Tester un lot avec deux dossiers sans identifiant suivis d'un dossier valide et vérifier leurs décisions et fichiers distincts.
- [MAJEUR] tests/acceptance/test_orchestrator.py:291 — AC-8 et AC-9 ne vérifient qu'une partie des résultats dégradés définis au §3 — Les assertions passent avec un repli fraude sans `needs_human_review`. Elles passent aussi pour R0 avec `not_covered` et une seule trace `letter:skipped`, sans trace d'ingestion — Affirmer explicitement `needs_human_review` à la frontière de l'arbitre et dans la décision d'AC-8. Pour AC-9, vérifier `undetermined`, la trace d'ingestion et la liste complète et ordonnée des étapes sautées.
- [MAJEUR] tests/acceptance/test_orchestrator.py:211 — AC-4 sépare mal la revue due au timeout de la revue due à l'absence du devis, et le spécialiste lent ne comptabilise pas ses appels — Le dossier annonce un devis mais `FakeDocumentSpecialist` manque de la liste. Même sans propager les échecs à l'arbitre, R3 mène déjà à `human_review`. Une tentative lente unique avec un compteur de trace fixé à 2 satisfait aussi les assertions de comptage — Partir des trois spécialistes du cas couvert, compter deux appels au spécialiste lent et vérifier ce que l'arbitre reçoit, ainsi que les erreurs des deux spécialistes en échec.
- [MAJEUR] tests/fixtures/stores.py:63 — Le double annoncé compatible avec SPEC-03 produit des identifiants qui dépendent du nom de fichier — Le premier devis de CLM-SYN-001 est `ev-pdf-estimate-amount` selon SPEC-03 §3 (`d5b5854`), contre `ev-pdf-repair-estimate-amount` dans la fixture. T-09 peut ainsi réussir contre le double et échouer quand le vrai spécialiste est utilisé avec un consommateur dépendant du nom — Aligner le double avec T-08 sur les identifiants par rang et vérifier les citations produites contre les identifiants du store.

## Points forts

AC-1 et AC-11 partent des quatre dossiers synthétiques, vérifient leur ordre et comparent leurs résultats à la référence du kit. AC-5 contrôle le nombre réel d'appels pour un résultat `low_quality`, et AC-6 vérifie que la première des deux preuves en doublon est conservée.

## Réponses de l'auteur (claude)

1. **BLOQUANT — frontière JSON d'AC-7. Corrigé.** Le test espionne `EvidenceStore.model_validate_json` et exige que l'objet reçu par l'arbitre soit **celui** que cet appel retourne, sur `outcome.store.model_dump_json()`. `model_copy()` échoue désormais.
2. **BLOQUANT — garde LLM d'AC-12. Corrigé.** Les imports relatifs sont résolus (`importlib.util.resolve_name`), et le helper est lui-même testé sur `from .llm import completion`. Le test exécute ensuite CLM-SYN-001 et un dossier invalide avec `litellm` et `vericlaim.llm` rendus inimportables, puis vérifie l'ordre complet des étapes sur les deux chemins.
3. **BLOQUANT — parallélisme d'AC-3. Corrigé.** Chaque spécialiste attend une barrière relâchée seulement quand les trois sont entrés, avec un délai de sécurité de 1 s et `retries=0`. Le test exige les trois traces `ok` et les trois preuves dans le store. Une exécution séquentielle ou partielle échoue.
4. **BLOQUANT — `claim_id` manquant. Corrigé.** §3, étape 0, fixe l'identifiant de repli déterministe `SANS-ID-<position>`, unique dans un lot (paramètre `position` de `process`). AC-13 : lot de deux dossiers sans identifiant (absent, puis vide), suivi de CLM-SYN-001. Le test vérifie les identifiants, les R0 et les trois fichiers distincts écrits par la CLI.
5. **MAJEUR — AC-8 et AC-9. Corrigé.** AC-8 vérifie `needs_human_review` reçu par l'arbitre et présent dans la décision. AC-9 vérifie `undetermined` et la trace exacte : `ingest` (`invalid_input`), puis les cinq étapes `skipped`, dans l'ordre fixé par §3.
6. **MAJEUR — AC-4. Corrigé.** Le test part des trois spécialistes du cas couvert (sans échec, R6). Il compte deux appels au spécialiste lent et au spécialiste cassé, et vérifie que l'arbitre reçoit `extraction_failed` ainsi que les erreurs des deux spécialistes.
7. **MAJEUR — identifiants du double. Corrigé** avec T-08 (identifiants par rang de SPEC-03).

RED : 12 échecs `NotImplementedError: T-09` et un `SystemExit: 2` (sous-commande `run` absente). Le test du helper d'AC-12 passe déjà, ce qui est attendu. Le brouillon GREEN hors dépôt passe l'ensemble des tests.
