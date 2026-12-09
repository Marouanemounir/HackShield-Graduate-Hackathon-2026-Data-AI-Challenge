---
name: vc-spec
description: Write or harden a VeriClaim spec (specs/SPEC-xx-*.md) before any code, with EARS requirements and testable acceptance criteria. Use when a ticket on coordination/BOARD.md is in TODO or SPEC state, or when a spec is challenged in review.
---

# vc-spec — Spec-Driven Development pour VeriClaim

## Entrées
- Le ticket dans `coordination/BOARD.md`, `AGENTS.md`, `specs/_TEMPLATE.md`.
- Les sources de vérité du sujet : `BRIEF.md`, `ARCHITECTURE.md`, `EVALUATOR_GUIDE.md`, `RESULTS_EXPECTATIONS.md`, `contracts/evidence-store.schema.json`, `data/synthetic-dataset/*`.

## Procédure
1. Copier `specs/_TEMPLATE.md` vers `specs/SPEC-xx-<slug>.md`.
2. Écrire les **interfaces** avec les types de `src/vericlaim/contracts/`. Un nouveau type partagé = un ADR `PROPOSED` dans `coordination/DECISIONS.md`.
3. Écrire les exigences au format **EARS** (`Le…doit`, `Quand…`, `Si…alors…`). Chaque exigence est atomique et vérifiable.
4. Écrire les **critères d'acceptation** en tableau Given/When/Then, chacun relié à une REQ. Inclure :
   - le comportement attendu sur les cas `CLM-SYN-001..004` qui concernent le composant ;
   - au moins un cas dégradé (pièce manquante, fichier illisible, sortie invalide, contradiction) ;
   - l'état d'erreur explicite produit (`invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`, `needs_human_review`).
5. Lister les **métriques** que le banc d'évaluation mesurera pour ce composant.
6. Relire contre la grille : quel critère de `EVALUATION.md` ce composant fait-il gagner ? L'écrire dans l'en-tête.
7. Passer le ticket à `SPEC` dans le tableau, puis enchaîner sur `vc-tdd` (RED).

## Contrôles qualité avant G1
- Aucun AC ambigu (« correctement », « rapide ») : toujours une valeur ou un état observable.
- Aucun AC qui dépend d'un détail d'implémentation.
- Le texte ne présente jamais un score de fraude comme une preuve.
