# Tableau des tickets

États : `TODO` → `SPEC` → `G1` → `RED` → `GREEN` → `REFACTOR` → `G2` → `DONE` (ou `BLOCKED`).
Règle : le relecteur est **toujours l'autre IA**. Le merge est **toujours humain**. **Mode gel (ADR-014)** : un seul tour par porte ; l'humain clôt la porte après correction des bloquants ; revue unique tests + code pour T-10 et T-11. T-04 et T-07 : autrice Hiba avec Claude Code, relecteur Codex (ADR-013).

| Ticket | Spec | Titre | Propriétaire | Relecteur | État | Branche | Jour |
|---|---|---|---|---|---|---|---|
| T-00 | SPEC-00 | Socle uv/Python 3.12, contrats Pydantic, interface `Specialist`, CLI vide | Claude | Codex | DONE (réfutation G2 r2 acceptée par Marouane) | claude/T-00-scaffold | J1 |
| T-01 | SPEC-01 | Ingestion : validation du dossier, pièces manquantes, types non supportés | Claude | Codex | DONE | claude/J1-core-a | J1 |
| T-02 | SPEC-02 | Agent formulaire + police (dates, couverture, franchise) | Claude | Codex | DONE | claude/J1-core-a | J1 |
| T-03 | SPEC-03 | Agent document : extraction devis (montant, date, zone, référence) + défense injection | Codex | Claude | DONE | codex/T-03-document | J1 |
| T-04 | SPEC-04 | Agent image : qualité, SVG→raster, YOLO VehiDE, CLIP zero-shot, gravité | Hiba (Claude) | Codex | DONE (G2 close par Marouane, ADR-014) | hiba/T-04-image | J2 |
| T-05 | SPEC-05 | RAG contrat : découpage par clause, BM25 + dense + reranker, citations | Claude | Codex | DONE | claude/J1-core-a | J1 |
| T-06 | SPEC-06 | Auditeur de cohérence intermodale (dates, montants, zones, type) | Claude | Codex | DONE | claude/J1-core-b | J1 |
| T-07 | SPEC-07 | Fraude : signaux explicables + LightGBM (Kaggle CC0) + SHAP + calibration | Hiba (Claude) | Codex | DONE (G2 close par Marouane, ADR-014) | hiba/T-07-fraud | J2 |
| T-08 | SPEC-08 | Arbitre aveugle + validateur de citations à 3 niveaux + lettre | Claude | Codex | DONE | claude/J1-core-b | J1 |
| T-09 | SPEC-09 | Orchestrateur asynchrone, états d'erreur, retries, traces | Claude | Codex | DONE | claude/J1-core-b | J1 |
| T-10 | SPEC-10 | Banc d'éval : split caché 200 dossiers, perturbations, métriques, graphiques | Codex | Claude | DONE (revue unique APPROVE, ADR-014) | codex/T-10-eval | J2 |
| T-11 | SPEC-11 | API FastAPI (Claude) + UI Streamlit dépôt/revue/dashboard | API : Claude · UI : Claude (exception de zone décidée par Marouane le 2026-12-10) | API : Codex · UI : Codex | API : DONE (revue unique close par Marouane, ADR-014) · UI : revue unique `REQUEST_CHANGES` ; 3 bloquants, 2 majeurs et 1 mineur corrigés avec tests, clôture humaine à faire (ADR-014) | API : claude/T-11-api · UI : claude/T-11-ui | J2–J3 |
| T-12 | SPEC-12 | README, `results/`, rapport PDF, démo | Claude | Codex | GREEN (README, results/, rapport PDF, démo livrés ; revue Codex à faire si le temps le permet) | claude/T-12-report | J3 |

## Chemin critique

T-00 → (T-01, T-02, T-03, T-05 en parallèle) → T-06 → T-08 → T-09 → **4 cas verts fin J1** → T-04, T-07, T-10 → T-11 → T-12.

## Planning de fin (ADR-014)

| Créneau | Travail |
|---|---|
| H+0 → H+2 | GREEN de T-04 et T-07 (Hiba), T-10 (Codex), API T-11 (Claude), UI T-11 (Codex) |
| H+2 → H+2h30 | Revues en un tour, puis fusions par l'humain. **Coupe à H+2h30** : un ticket non prêt n'est pas fusionné. |
| H+2h30 → H+3h | Intégration de l'image et de la fraude dans le pipeline (Claude), banc T-10 sur le split caché (Codex) |
| H+3 → H+3h30 | README et rapport avec les vrais chiffres (Claude), répétition de la démo (Marouane, Hiba) |
| Dernière demi-heure | Aucune nouvelle fusion : tests finaux, vérification des secrets, poussée finale |

## Suivis de revue

- **T-10 · interprétation** — Les 100 % portent sur des scénarios synthétiques dans la distribution du système (un gabarit de devis, les SVG du kit). L'IC bootstrap est dégénéré ; il faut annoncer la borne inférieure de la règle de trois (environ 97 % à 95 %).
- **T-10 · couverture** — Ajouter les perturbations (image floue ou illisible, PDF vide ou corrompu, pièce supprimée, dates incohérentes) et un scénario R5 (écart de 5 à 20 %).
- **T-04 · vision sur le kit** — Sur les dessins SVG du kit, YOLO (entraîné sur photos) ne détecte aucun dommage (`severity = none`) et la zone CLIP est approximative. La cohérence ignore la zone quand la gravité vaut `none`, et les décisions ne changent pas. À mesurer sur de vraies photos.
- **T-04, suivi G2** — Aligner le rapport sur le chargement à froid réel et traiter le préchargement dans l’intégration du spécialiste image.
- **T-07 · G2 (MAJEUR, suivi ADR-014)** — Un attribut numérique non représentable en flottant (ex. `deductible_eur = 10**400`) fait lever `OverflowError` dans `math.isfinite` (`src/vericlaim/fraud/features.py`), y compris en règles seules. À traiter comme valeur manquante (SPEC-07 §3.2).
- **T-07 → T-09/T-11** — À l’intégration, vérifier la première inférence avec un artefact valide et un dossier téléversé hors de `data/`. Le hook d’AC-15 couvre les pièces du kit et le dossier du modèle.
- **T-07 · entrées numériques hors plage** — Traiter une preuve numérique non représentable en flottant comme une valeur manquante et vérifier que le scoreur conserve ses signaux à règles.
- **T-09 · préparation de l'intégration (ADR-014)** — Délais par agent et `Pipeline.warmup()` fusionnés par Marouane sans revue Codex, pour gagner du temps. Une relecture est à faire si le temps le permet.
- **T-08 → explicateur LLM** — Le point d'extension `Explainer` n'accepte du texte libre que sans aucun signal de fraude, avec une garde lexicale. Le ticket de l'explicateur LLM devra le restreindre à un rendu structuré validé et mesurer les faux négatifs de la garde en T-10 (G2 tour 2, Codex).
- **T-09 · CLI** — Un verrou `.vericlaim-run.lock` laissé par un arrêt brutal doit être supprimé à la main ; le message d'erreur l'indique.
- **T-03 → T-10** — Mesurer les faux positifs des motifs d’injection sur les devis propres et couvrir des formulations légitimes dans les tests de T-10.
- **T-03 → T-10** — Calibrer les limites de longueur de `zone` et `reference` et l’alphabet des références à partir de devis valides. Mesurer les abstentions supplémentaires avant de retenir ces limites.

## Tâches humaines

| Qui | Tâche | Pour |
|---|---|---|
| Hiba | Compte Kaggle + notebook GPU d'entraînement YOLO sur VehiDE (`training/`) | T-04 |
| Hiba | Télécharger le jeu Kaggle *Vehicle Insurance Claim Fraud Detection* (CC0) en local, hors Git | T-07 |
| Marouane | Ajouter Hiba comme collaboratrice du fork, valider les ADR (dont ADR-013), merger après G2 | tous |
| Marouane | Envoyer à Codex les prompts G1/G2 de T-04 et T-07 (modèles dans `docs/ONBOARDING-HIBA.md`) | T-04, T-07 |
| Les deux | Répéter la démo (5–8 min), relire le rapport | T-12 |
