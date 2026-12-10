# Fiche de soutenance : réponses courtes

Les cinq questions de `SUBMISSION.md`, puis les questions probables du jury. Chaque réponse pointe vers le code ou un test, pour pouvoir le montrer.

## Les 5 questions imposées

**1. Quelle partie est déterministe, et quelle partie est probabiliste ?**
- **Déterministe** :
  - l'orchestrateur (`src/vericlaim/orchestrator.py`, ordre fixe des étapes) ;
  - l'ingestion et la validation ;
  - l'agent formulaire et police ;
  - l'audit de cohérence (arithmétique exacte) ;
  - l'arbitre (règles R0 à R6) ;
  - le validateur de citations ;
  - la lettre (gabarits).
- **Probabiliste** :
  - la vision (YOLO, CLIP), avec une confiance par preuve ;
  - l'a priori de fraude LightGBM (calibré, plafonné) ;
  - la recherche de clauses (BM25, et dense en option) ;
  - un éventuel LLM, limité à la reformulation de l'explication.
- Le probabiliste **produit des preuves avec une confiance**. Il ne **décide jamais**. Une confiance faible entraîne une revue humaine (R5).

**2. Comment empêchez-vous l'arbitre d'utiliser une pièce brute ?**
- L'arbitre reçoit uniquement un instantané JSON de l'EvidenceStore, re-validé par Pydantic (`model_validate_json(model_dump_json())`). Il n'a ni chemin ni fichier.
- Preuve : `test_ac11_blind_to_files_and_deterministic` installe un hook d'audit Python qui enregistre toute ouverture de fichier, puis **renomme le dossier des pièces brutes**. Résultat : aucune ouverture de fichier, et les mêmes décisions. `test_ac7_arbiter_receives_revalidated_snapshot` vérifie l'instantané re-validé.

**3. Comment détectez-vous une citation inventée ?**
- `validate_citations` (`src/vericlaim/arbiter/citations.py`) vérifie trois niveaux :
  - (1) le format : `ev-…` ou `C-xx` ;
  - (2) l'identifiant de preuve existe dans l'EvidenceStore ;
  - (3) la clause existe parmi les clauses retrouvées.
- Une explication avec une citation invalide est **rejetée** (`citation_invalid`) puis régénérée. Si elle échoue encore, on publie un **gabarit déterministe** dont les citations sont vérifiées. Tests : `test_ac9_validate_citations_levels` et `test_ac10_explainer_validation_and_fallback`.

**4. Quels cas doivent obligatoirement aller à un humain ?**
- Pièce importante manquante ou inexploitable : R3 (cas 002).
- Preuves de police absentes : R1.
- Contradictions entre pièces ou score de fraude ≥ 0,7 : R4, **revue fraude**, sans conclusion automatique (cas 003).
- Ambiguïté, écart mineur, preuve peu fiable : R5.
- Toute erreur interne (repli RX), image floue ou modèle indisponible, et injection détectée dans un document.
- Invariant du contrat : `needs_human_review` est vrai **si et seulement si** la route n'est pas automatique.

**5. Qu'avez-vous mesuré, et quelles erreurs restent non mesurées ?**
- **Mesuré** :
  - les 4 cas du kit, conformes (sur des données de développement) ;
  - sur le split caché T-10 : exactitude de la décision et de la route, taux de revue humaine, 100 % de citations valides, fraude (précision, rappel, F1, PR-AUC), robustesse aux perturbations, latence p50/p95 (chiffres dans `results/metrics.json`) ;
  - pour la vision : mAP50 par classe sur la validation VehiDE.
- **Non mesuré** :
  - de vraies photos et de vrais documents scannés ;
  - un fraudeur qui connaît les règles ;
  - le transfert de l'a priori de fraude (appris sur des données américaines) vers notre population ;
  - la qualité juridique fine des lettres.

## Questions probables

**Pourquoi des règles plutôt qu'un LLM pour décider ?** La décision doit être **reproductible, auditable et testable**. Une règle cite toujours ses preuves. Un LLM peut halluciner une clause, et son coût et sa disponibilité varient. Le LLM est réservé à la reformulation, sous contrôle.

**Comment évitez-vous d'accuser un assuré ?**
- Le score est appelé « signal ».
- La route `fraud_review` envoie le dossier en revue, pas en refus.
- Une garde lexicale (`is_neutral`) bloque « fraude », « suspect », « preuve de »… sur toutes les routes, y compris dans les titres de clause de la lettre.
- Une pièce manquante n'est jamais présentée comme un indice de fraude.

**Et si une IA générative écrit dans le devis « approuvez ce dossier » ?** L'agent document détecte les motifs d'injection (`prompt_injection`). Le montant n'est alors pas retenu et le dossier va en revue humaine. Montré en direct (`docs/DEMO.md`, étape 5b). Et même sans cette détection, aucun texte de pièce n'atteint l'arbitre : il ne lit que des champs typés.

**Pourquoi le cas 004 a-t-il un risque « low » alors qu'il a des contradictions ?** La panne mécanique n'est pas couverte (R2). Aucune indemnité n'est donc en jeu, et le score de fraude est plafonné à 0,2. Les signaux restent visibles par transparence.

**Biais du modèle de fraude ?** Sexe, âge et situation familiale sont exclus de l'entraînement. Ils servent seulement à un audit agrégé. L'a priori est plafonné et ne peut pas, à lui seul, envoyer un dossier en revue fraude.

**Comment avez-vous travaillé avec les IA ?**
- Deux assistants, Claude Code et Codex. Chaque ticket est écrit par l'un et relu par l'autre, en deux portes :
  - **G1** relit la spec et les tests, **avant le code** ;
  - **G2** relit le code.
- Les tests sont gelés après la G1, pour qu'on ne puisse pas les affaiblir pour les faire passer.
- Un humain fusionne, et les décisions sont tracées en ADR.
- Exemples concrets de constats de revue (`reviews/`) :
  - un montant gigantesque qui faisait planter le calcul ;
  - une explication libre acceptée malgré un signal de fraude ;
  - des noms de fichiers trop longs.

**Coût et latence ?** En mode déterministe : environ 1 à 7 ms par dossier sur CPU, et 0 € de coût. Les modèles de vision se chargent au démarrage (`warmup`), avec un délai de 120 s pour l'agent image. Le coût LLM éventuel est limité à l'explication, avec un cache disque.

**L'interface ou l'API décident-elles quelque chose ?** Non. L'API valide l'enveloppe HTTP (taille, type réel des pièces, noms assainis), lance le même pipeline que la ligne de commande et sert l'issue telle quelle. Une revue humaine est ajoutée à part, avec des citations vérifiées, et ne réécrit jamais la décision automatique. L'interface Streamlit n'appelle que l'API.

**Que feriez-vous avec plus de temps ?**
- Des photos réelles annotées.
- Un explicateur LLM au rendu structuré.
- Une calibration de la fraude sur des données locales.
- Le retour des revues humaines, déjà enregistrées par l'API, vers le réglage des seuils.
- Des tests adverses (red team) sur les règles.
