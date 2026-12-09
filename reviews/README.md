# Revues croisées

Un fichier par revue : `T-xx-G1-<reviewer>.md` (spec + tests RED) ou `T-xx-G2-<reviewer>.md` (code).
La première ligne est toujours `VERDICT: APPROVE` ou `VERDICT: REQUEST_CHANGES`.

Format d'un constat :

```
- [BLOQUANT|MAJEUR|MINEUR] fichier:ligne — problème — scénario d'échec concret — correction proposée
```

L'auteur répond sous chaque constat bloquant : `→ corrigé (commit)` ou `→ réfuté : raison`. Ces fichiers servent de preuve de la démarche dans le rapport final.
