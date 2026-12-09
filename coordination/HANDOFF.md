# Journal de passation Claude ⇄ Codex

Append-only : on ajoute en bas, on ne réécrit jamais une entrée. C'est le **seul** canal de communication entre les deux agents.
Une entrée est close quand la réponse porte `Statut: résolu`.

Format :

```
## AAAA-MM-JJ HH:MM — <de> → <à> — <T-xx> — <type: demande | question | test contesté | changement de contrat | info>
Contexte : ...
Demande : ...
Fichiers concernés : ...
Attendu / critère de fin : ...
Statut : ouvert | résolu (réf. commit)
```

---

## 2026-12-09 — humain → claude, codex — T-00 — info
Contexte : lancement du projet. Workflow SDD + TDD + revue croisée défini dans `AGENTS.md` §5.
Demande : Claude démarre T-00 (socle + contrats). Codex démarre la spec SPEC-03 (document) et SPEC-04 (image) en attendant que `contracts/` soit figé.
Fichiers concernés : `specs/`, `src/vericlaim/contracts/`
Attendu / critère de fin : SPEC-00 en état G1 et relue par Codex.
Statut : ouvert
