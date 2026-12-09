---
name: vc-xreview
description: Perform a VeriClaim AI cross-review (gate G1 spec+RED tests, or gate G2 code diff) of a ticket authored by the other AI agent, and produce a verdict file in reviews/. Use when a ticket on coordination/BOARD.md is in G1 or G2 state and you are its reviewer.
---

# vc-xreview — Revue croisée entre IA

Le relecteur est **toujours l'autre IA** que l'auteur. Il ne corrige pas le code : il juge, prouve et propose.

## Entrées
- Le ticket `T-xx`, sa spec `specs/SPEC-xx-*.md`, et le diff : `git diff <branche-équipe>...<branche-ticket>`.
- `AGENTS.md` (§2 non négociables, §4 propriété, §8 style).

## Porte G1 (spec + tests RED)
1. Chaque `AC-n` a-t-il un test `test_ac<n>_*` qui l'encode vraiment (et pas une version plus faible) ?
2. Lancer les tests : échouent-ils pour la bonne raison ?
3. Manque-t-il un cas dégradé, un état d'erreur, un des cas `CLM-SYN-00x` concernés ?
4. Les tests utilisent-ils des données interdites (split caché, données réelles) ?

## Porte G2 (code)
Vérifier, dans cet ordre :
1. **Correction** : lancer `uv run pytest -q`, `ruff`, `mypy`. Lire le diff à la recherche de bugs concrets (entrée → mauvaise sortie).
2. **Non négociables** : arbitre aveugle respecté, citations validées, états d'erreur explicites, pas de LLM dans le routage, pas de secret.
3. **Tests gelés** : `git diff <base>... -- tests/` ne doit montrer aucune modification de tests gelés après G1.
4. **Propriété** : le diff ne touche que la zone de l'auteur (sinon une entrée HANDOFF doit exister).
5. **Traçabilité** : matrice AC → test → code remplie et exacte.
6. **Évaluation** : aucun réglage sur le split caché, aucun chiffre non reproductible.

Ne signaler que ce qui est vérifié. Chaque constat doit contenir un scénario d'échec concret.

## Sortie
Écrire `reviews/T-xx-G<1|2>-<reviewer>.md` :

```
VERDICT: APPROVE | REQUEST_CHANGES
Ticket: T-xx — Porte: G1|G2 — Relecteur: claude|codex — Base: <sha>..<sha>
Commandes lancées et résultat : ...

## Constats
- [BLOQUANT|MAJEUR|MINEUR] fichier:ligne — problème — scénario d'échec — correction proposée

## Points forts
```

`REQUEST_CHANGES` dès qu'il y a un constat BLOQUANT. Mettre à jour l'état du ticket dans `coordination/BOARD.md`.
