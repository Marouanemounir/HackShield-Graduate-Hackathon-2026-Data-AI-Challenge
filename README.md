# VeriClaim — équipe N7_arch

Prototype de **tri explicable et traçable des sinistres automobiles** (HackShield Graduate Hackathon 2026, sujet VeriClaim). Le système prend un dossier de sinistre (formulaire, photos, devis PDF, contrat) et produit :

- une décision de couverture : `covered`, `not_covered` ou `undetermined` ;
- une route : `automatic`, `human_review` ou `fraud_review` ;
- un niveau de risque de fraude **présenté comme un signal, jamais comme une preuve** ;
- des citations vérifiables (identifiants de preuves et de clauses) ;
- une lettre au client.

Équipe : Marouane Mounir, Hiba Ouafi. Le sujet et les consignes du kit d'origine sont dans [docs/KIT-README.md](docs/KIT-README.md).

## Démarrage rapide

Prérequis : [uv](https://docs.astral.sh/uv/). Python 3.12 est installé par uv. Aucune clé d'API n'est nécessaire : tout fonctionne en mode déterministe, sur CPU.

```bash
uv sync
uv run pytest -q
uv run python -m vericlaim.cli run data/synthetic-dataset --out out/
```

La dernière commande traite les 4 dossiers du kit et écrit un fichier JSON par dossier (décision, EvidenceStore, trace, lettre) et un `summary.json`. Résultats attendus et obtenus : [results/kit-results.md](results/kit-results.md). Exemple de décision : [results/example-decision.json](results/example-decision.json).

### API et interface

L'API FastAPI (T-11) expose le pipeline et la revue humaine ; l'interface Streamlit l'appelle. Lancez-les dans deux terminaux :

```bash
uv run --extra vision uvicorn vericlaim.api:create_app --factory   # API sur http://127.0.0.1:8000 (/docs)
uv run --extra vision streamlit run ui/app.py                       # interface sur http://localhost:8501
```

L'interface a quatre onglets : dépôt d'un dossier (cas du kit préremplis), détail d'un dossier (décision, citations, preuves, trace, lettre), file de revue humaine, tableau de bord avec les métriques du split caché. Les dossiers soumis sont stockés sous `.runs/`, ignoré par Git. Les revues humaines sont ajoutées à part (append-only) et ne modifient jamais la décision automatique. La première soumission charge les modèles de vision (environ 20 s). Contrat des routes : [SPEC-11 §10](specs/SPEC-11-api.md).

Composants optionnels :
- **Vision (agent image T-04)** : `uv sync --extra vision` installe PyTorch en version CPU, YOLO et CLIP. Les poids YOLO entraînés sur VehiDE (19 Mo) sont versionnés dans `training/weights/` (notebook [training/yolo_vehide.ipynb](training/yolo_vehide.ipynb), mAP50 par classe dans [results/T-04-yolo.md](results/T-04-yolo.md)). Sans cette option, l'agent image n'est pas branché et le dossier est décidé sur les autres modalités. Attention : un simple `uv run` resynchronise l'environnement et retire la vision. Utilisez `uv run --extra vision …`.
- **Entraînement fraude** : `uv sync --group training`, avec le jeu Kaggle CC0 stocké hors du dépôt.

## Architecture

```text
dossier ──► ingestion (validation, pièces manquantes, types refusés)
              │
              ▼
        spécialistes en parallèle (délai et nouvelle tentative par agent)
        ├─ formulaire + police   → ev-form-*, ev-policy-*
        ├─ document PDF (devis)  → ev-pdf-*      (défense contre l'injection)
        ├─ image (YOLO / CLIP)   → ev-image-*    (T-04)
        └─ RAG contrat hybride   → ev-contract-* (BM25 + dense optionnel, fusion RRF)
              │
              ▼
        EvidenceStore validé (Pydantic, ids uniques, schéma contracts/)
              │
              ├─► audit de cohérence intermodale (dates, montants, zones, type)
              ├─► scoreur de fraude : signaux explicables + a priori LightGBM (T-07)
              ▼
        instantané JSON re-validé ──► ARBITRE AVEUGLE (règles R0–R6, déterministe)
                                        │  validateur de citations à 3 niveaux
                                        ▼
                                décision + citations ──► lettre
```

| Garantie | Comment elle est tenue | Preuve dans le code |
|---|---|---|
| Le coordinateur est du code déterministe : aucun LLM ne choisit les étapes | `src/vericlaim/orchestrator.py` enchaîne des étapes fixes | `test_ac12_orchestrator_runs_without_any_llm` |
| L'arbitre ne lit que l'EvidenceStore validé | L'arbitre reçoit un instantané JSON re-validé. Un hook d'audit Python bloque toute ouverture de fichier, et les pièces brutes sont renommées pendant le test. | `test_ac11_blind_to_files_and_deterministic`, `test_ac7_arbiter_receives_revalidated_snapshot` |
| Aucune citation inventée | `validate_citations` vérifie trois niveaux : format, existence de la preuve, existence de la clause. Une citation invalide entraîne le rejet de l'explication et un repli sur un gabarit déterministe. | `test_ac9_validate_citations_levels`, `test_ac10_explainer_validation_and_fallback` |
| Un score de fraude n'est jamais une preuve | Gabarits neutres. Une garde lexicale refuse « fraude », « suspect », « preuve de »… La route `fraud_review` envoie le dossier en revue, sans conclusion. | `test_ac17_neutrality_guard_applies_on_every_route` |
| États d'erreur explicites, et le graphe va toujours au bout | `invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`, `needs_human_review`. Toute exception donne une issue de repli (R0 ou RX). | `test_ac9_invalid_claim_still_yields_outcome`, `test_ac8_fraud_scorer_failure_degrades_to_human_review` |

Règles de l'arbitre, dans l'ordre :

| Règle | Condition | Effet |
|---|---|---|
| R0 | Dossier inutilisable | Rejet |
| R1 | Preuves police absentes | Revue humaine |
| R2 | Incident non couvert ou hors période | `not_covered` |
| R3 | Pièce importante manquante | Revue humaine |
| R4 | Contradictions ou score ≥ 0,7 | Revue fraude |
| R5 | Ambiguïté : écarts mineurs, preuve peu fiable | Revue humaine |
| R6 | Aucune des conditions précédentes | `covered`, montant = devis − franchise |

Détails : [specs/](specs/), décisions d'architecture : [coordination/DECISIONS.md](coordination/DECISIONS.md).

**Rôle des LLM** : ils ne servent ni au routage ni à la décision. Le point d'extension `Explainer` peut reformuler l'explication, mais sa sortie est validée par Pydantic, par les citations et par la garde de neutralité, et elle est refusée dès qu'un signal de fraude existe. Fournisseurs prévus via LiteLLM : Groq, et NVIDIA NIM en secours, avec un cache disque. Sans clé, le système reste entièrement déterministe.

## Évaluation

- **Kit (développement)** : 4/4 dossiers conformes à `expected-results.json` ([results/kit-results.md](results/kit-results.md)). Ces cas ont servi au réglage : ce ne sont pas des métriques de test.
- **Split caché (T-10)** : dossiers synthétiques générés avec une graine fixe, disjoints des cas de réglage. Il y a 7 scénarios : couvert, type exclu, hors période, devis manquant, montant gonflé, devis antérieur au sinistre, injection dans le devis. La vérité terrain est fixée par construction, jamais par le pipeline. Métriques : exactitude de la décision et de la route, taux de revue, validité des citations, précision et rappel de la revue fraude, latence p50/p95. Sur 100 dossiers de test (graine 2), avec la vision et la fraude : décision et route exactes dans 100/100 cas (borne inférieure à 95 % : environ 97 %), 0 citation invalide, 0 injection approuvée sur 15, revue humaine 29 %, revue fraude 28 %, latence p50/p95 de 375/574 ms par dossier ([results/eval-test.md](results/eval-test.md), [results/metrics.json](results/metrics.json)). Ces scénarios restent dans la distribution du système : ils vérifient la conformité aux règles, pas la généralisation. Les perturbations (image floue, PDF corrompu) ne sont pas encore couvertes.
- **Tests** : plus de 225 tests automatiques, dont un test par critère d'acceptation de chaque spec. Lancez `uv run pytest -q`, `uv run ruff check .` et `uv run mypy src` (mode strict).

## Méthode de travail

Développement **spec-driven et test-driven**, avec **revue croisée entre deux IA** : Claude Code d'un côté, Codex de l'autre. Hiba écrit l'image et la fraude avec Claude Code (ADR-013), et c'est Codex qui relit ses tickets.

```text
SPEC ─► RED (tests) ─► G1 : revue spec + tests par l'autre IA ─► GREEN ─► REFACTOR ─► G2 : revue du code par l'autre IA ─► fusion humaine
```

Après la G1, les tests sont gelés et ne peuvent plus être affaiblis. Les verdicts de revue sont dans [reviews/](reviews/), le tableau des tickets dans [coordination/BOARD.md](coordination/BOARD.md) et le journal des échanges dans [coordination/HANDOFF.md](coordination/HANDOFF.md). Les règles communes aux agents sont dans [AGENTS.md](AGENTS.md).

## Limites, coût, latence, risques

- **Latence** : environ 1 à 7 ms par dossier sur CPU en mode déterministe, hors chargement des modèles. Le premier chargement de CLIP sur CPU peut prendre plusieurs dizaines de secondes. Il est fait au démarrage (`Pipeline.warmup()`) et l'agent image a un délai propre de 120 s.
- **Coût** : 0 € en mode déterministe. Avec un LLM, seule l'explication est générée, avec un cache disque et des données synthétiques uniquement.
- **Données** : uniquement synthétiques. Le jeu de fraude Kaggle (CC0) et VehiDE (Apache 2.0) sont utilisés hors du dépôt. Aucune donnée personnelle ni aucun secret n'est versionné.
- **Fraude** : le score combine des signaux à règles (poids d'expert, OU bruité) et un a priori LightGBM calibré (Platt). Sur le test Kaggle, l'a priori obtient une PR-AUC de 0,112 pour une prévalence de 6 %, une ROC-AUC de 0,672 et une ECE de 0,01 ([results/T-07-fraud.md](results/T-07-fraud.md)). L'a priori est appris sur une autre population (États-Unis). Il est plafonné et ne peut pas, à lui seul, envoyer un dossier en revue fraude. Les variables sensibles (sexe, âge, situation familiale) sont exclues.
- **Vision** : sans poids YOLO, l'agent se replie sur CLIP. Les métadonnées `<title>` et `<desc>` des SVG ne sont jamais utilisées comme preuve, et les SVG sont rendus avec une taille bornée. Sur les dessins SVG du kit, YOLO, entraîné sur des photos réelles, ne détecte aucun dommage (`severity = none`) et la zone proposée par CLIP est approximative. La cohérence ignore donc cette zone, et les décisions ne changent pas. Coût mesuré sur CPU : environ 1 s pour charger les modèles au démarrage (`warmup`, 3 min au tout premier lancement, le temps de télécharger CLIP), puis environ 0,3 s par image, pour 1,8 Go de mémoire.
- **Non mesuré** : la qualité sur de vraies photos de sinistres, les documents scannés de mauvaise qualité, et la robustesse face à un fraudeur qui connaîtrait les règles.

## Arborescence

| Dossier | Contenu |
|---|---|
| `src/vericlaim/contracts/` | Contrats Pydantic : Claim, Evidence, EvidenceStore, Decision |
| `src/vericlaim/ingest/`, `agents/` | Ingestion et spécialistes |
| `src/vericlaim/consistency/`, `fraud/` | Cohérence intermodale, scoreur de fraude |
| `src/vericlaim/arbiter/`, `letter/` | Arbitre aveugle, validateur de citations, lettre |
| `src/vericlaim/orchestrator.py`, `cli.py` | Orchestration déterministe, interface en ligne de commande |
| `src/vericlaim/api/` | API FastAPI : dépôt, lecture, file et revue humaine (T-11) |
| `ui/` | Interface Streamlit, cliente de l'API (T-11) |
| `eval/` | Banc d'évaluation (split caché, perturbations, métriques) |
| `training/` | Notebooks Kaggle (YOLO VehiDE, LightGBM fraude) |
| `specs/`, `reviews/`, `coordination/` | Specs, verdicts de revue, tableau et décisions |
| `results/` | Résultats publiés |
