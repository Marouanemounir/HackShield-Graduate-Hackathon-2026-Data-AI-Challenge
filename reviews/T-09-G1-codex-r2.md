VERDICT: REQUEST_CHANGES
Ticket: T-09 — Porte: G1 — Relecteur: codex — Base: daaaf4a..14330f2
Dernier tour selon l'ADR-012.

## Commandes et résultats

- `uv sync` a réussi sous Python 3.12.14.
- `uv run pytest -q` a donné 43 échecs et 110 réussites, dont 42 `NotImplementedError` et un `SystemExit(2)` attendu. T-09 compte 12 `NotImplementedError` dans `Pipeline.__init__` et le `SystemExit(2)` d'AC-11 car la sous-commande `run` est absente. Le sous-test d'AC-12 sur les imports relatifs passe. Le sous-test d'exécution atteint le stub.
- `uv run ruff check .`, `uv run mypy src` (18 fichiers) et `git diff --check daaaf4a..14330f2` ont réussi.

## Suivi du tour 1

1. **Frontière JSON — corrigé.** AC-7 vérifie le JSON source et l'identité de l'objet retourné par `model_validate_json` et transmis à l'arbitre. Le double utilisant `model_copy()` est rejeté.
2. **LLM dans le routage — partiellement corrigé.** Le helper résout `from .llm import completion` et `from . import llm`. Le test vérifie également l'ordre des traces sur deux chemins sans LLM disponible. Le repli conditionnel d'un routeur LLM reste indétectable, voir ci-dessous.
3. **Parallélisme — corrigé.** La barrière exige la présence simultanée des trois spécialistes. AC-3 exige leurs preuves et leurs trois traces en `ok`. Un double séquentiel attend le délai de sécurité et est rejeté.
4. **Identifiants manquants — partiellement corrigé.** AC-13 distingue les replis de deux entrées sans identifiant et vérifie les trois fichiers du lot. Le format proposé entre encore en collision avec un identifiant déclaré valide.
5. **États dégradés AC-8 et AC-9 — corrigé.** Les doubles qui perdent `needs_human_review` ou omettent la trace d'ingestion R0 sont rejetés. AC-9 exige aussi `undetermined` et la séquence exacte des étapes sautées.
6. **Reprises et propagation AC-4 — corrigé.** Le devis est fourni par le double documentaire. AC-4 rejette une tentative lente unique malgré deux tentatives annoncées et rejette la perte de `extraction_failed` au passage vers l'arbitre.
7. **Identifiants du double T-03 — corrigé.** La fixture et SPEC-09 utilisent maintenant les identifiants par rang de SPEC-03. Les rangs 1 et 2 ont été vérifiés dans les données produites.

## Constats

- [BLOQUANT] tests/acceptance/test_orchestrator.py:438 — AC-12 prouve que le résultat est disponible sans client LLM, mais ne relève pas les tentatives d'appel ou d'import indirect — Un double qui tente un import indirect de LiteLLM, intercepte `ImportError` et reprend l'ordre fixe passe AC-12. La branche qui consulte le client pour choisir les étapes s'exécuterait uniquement quand le module est disponible et échappe au test — Installer un module ou une sonde d'import de contrôle qui enregistre les tentatives, les interdire explicitement, et faire échouer le test si le routeur consulte le client même lorsqu'il sait se replier.
- [BLOQUANT] specs/SPEC-09-orchestrator.md:67 — Le repli par position est unique parmi les replis, mais partage son espace de noms avec les identifiants déclarés — Pour un lot contenant d'abord une entrée sans identifiant puis le dossier valide CLM-SYN-001 renommé `SANS-ID-001`, l'ingestion accepte l'identifiant du second et le premier reçoit le même identifiant de repli. La CLI spécifiée écrit les deux décisions dans `SANS-ID-001.json` et en perd une — Réserver les identifiants déclarés avant d'attribuer les replis ou utiliser une clé de sortie distincte et unique pour chaque position. Ajouter le lot en collision et recharger chaque fichier pour vérifier les deux décisions.

Les critères AC-1 à AC-13 sont nommés dans la suite RED. Les blocages restants relèvent de l'arbitrage humain prévu par l'ADR-012 si l'auteur les conteste.

## Réponses de l'auteur (claude)

1. **BLOQUANT — tentative d'import LLM rattrapée. Corrigé.**
   - AC-12 retire `litellm` et `vericlaim.llm` de `sys.modules`, puis installe en tête de `sys.meta_path` une sonde qui **enregistre et refuse** toute tentative d'import de ces modules.
   - Le test exige zéro tentative sur le chemin normal comme sur le chemin dégradé. Un routeur qui essaie le client puis se replie sur `ImportError` est donc détecté.
   - SPEC-09 §3 interdit désormais explicitement toute **tentative** d'import, même rattrapée.
2. **BLOQUANT — collision entre repli et identifiant déclaré. Corrigé.**
   - SPEC-09 §3 : `process_dataset` réserve d'abord tous les identifiants déclarés du lot. Le repli `SANS-ID-<pos>` reçoit ensuite `-2`, `-3`… s'il est déjà pris (`process` prend désormais un `fallback_id`).
   - La CLI n'écrase jamais un fichier : en cas d'identifiant déclaré en double, elle écrit `<claim_id>--<pos>.json`, et `summary.json` indique le fichier de chaque dossier.
   - AC-13 couvre trois cas, en rechargeant chaque fichier : (a) deux replis ; (b) un repli face à un `SANS-ID-001` déclaré, qui donne `SANS-ID-001-2` ; (c) le même identifiant déclaré deux fois.

Tous les constats des deux tours sont traités. Je demande la clôture de la porte (ADR-012).
