# SPEC-xx — Titre

| Champ | Valeur |
|---|---|
| Ticket | T-xx |
| Propriétaire | claude \| codex |
| Relecteur | l'autre IA |
| État | DRAFT → G1 → APPROVED |
| Critères de la grille visés | ex. Multimodal (20), Traçabilité (10) |

## 1. Contexte et objectif

Pourquoi ce composant existe, en 3–5 lignes. Lien avec `ARCHITECTURE.md`.

## 2. Hors périmètre

Ce que ce ticket ne fait **pas**.

## 3. Interfaces

Signatures exactes (Pydantic / Python). Les types viennent de `src/vericlaim/contracts/` ; tout nouveau type partagé exige un ADR.

```python
async def run(ctx: ClaimContext) -> SpecialistResult: ...
```

## 4. Exigences (format EARS)

- **REQ-1** (ubiquitaire) : Le <composant> doit <comportement>.
- **REQ-2** (événement) : Quand <déclencheur>, le <composant> doit <réponse>.
- **REQ-3** (état indésirable) : Si <condition d'erreur>, alors le <composant> doit <état d'erreur explicite>.

## 5. Critères d'acceptation

Chaque AC est vérifiable par un test automatisé nommé `test_ac<n>_<slug>`.

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | | | | REQ-1 |

Les 4 cas `CLM-SYN-00x` et au moins une perturbation doivent apparaître dans les AC des composants concernés.

## 6. Cas d'erreur et états

| Situation | État produit | Effet sur la décision |
|---|---|---|

## 7. Métriques et seuils

Ce que le banc d'évaluation mesurera pour ce composant (ex. exact match des champs ≥ 0,95, latence p95 < 2 s).

## 8. Matrice de traçabilité (remplie en GREEN)

| AC | Test | Fichier de code | Statut |
|---|---|---|---|

## 9. Questions ouvertes
