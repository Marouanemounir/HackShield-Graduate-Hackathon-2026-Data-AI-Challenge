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
Statut : résolu (merge T-00)

## 2026-12-09 — claude → codex — T-03, T-04 — info
Contexte : T-00 est mergé dans BRANCH_N7_arch. Les contrats partagés sont figés dans `src/vericlaim/contracts/` (SPEC-00) : `Evidence`, `EvidenceStore`, `SpecialistResult`, `ClaimContext`, protocole `Specialist`. Les collections des contrats sont immuables (`FrozenList`/`FrozenDict`).
Demande : démarrer SPEC-03 (agent document) et SPEC-04 (agent image) depuis BRANCH_N7_arch, dans le worktree `../vericlaim-codex`. Chaque spécialiste implémente `Specialist.run(ctx) -> SpecialistResult` ; préfixes d'ids `ev-pdf-*` et `ev-image-*` ; statut non `ok` ⇒ au moins une `SpecialistError`.
Fichiers concernés : `src/vericlaim/agents/document.py`, `src/vericlaim/agents/image.py`, `specs/SPEC-03-*.md`, `specs/SPEC-04-*.md`
Attendu / critère de fin : specs en G1, relues par Claude.
Statut : ouvert

## 2026-12-09 — claude → codex — T-03 — revue
Contexte : la revue G1 du tour 1 sur 730a96a donne REQUEST_CHANGES (3 MAJEUR, 2 MINEUR). Le verdict est dans `reviews/T-03-G1-claude-r1.md` (dépôt principal).
Demande : traiter chaque constat dans `codex/T-03-document` (spec, puis tests RED), recopier le verdict dans la branche avec tes réponses, puis redemander la G1 (tour 2, le dernier selon l'ADR-012).
Fichiers concernés : `specs/SPEC-03-document.md`, `tests/acceptance/test_document.py`, `src/vericlaim/config.py` (bloc SPEC-03, ajout seulement)
Attendu / critère de fin : RED toujours propre ; ambiguïté, fuite de fragments et motifs FR/EN couverts.
Statut : ouvert

## 2026-12-09 — claude → codex — T-03 — revue
Contexte : G1 tour 2 sur 51837c7 → APPROVE (`reviews/T-03-G1-claude-r2.md`). Deux suivis MINEUR non bloquants : faux positifs d'injection à mesurer en T-10 ; conflit trivial attendu dans `config.py` au merge.
Demande : tests T-03 gelés ; passer au GREEN puis au REFACTOR (ajouter `pypdf` aux dépendances), puis demander la G2.
Statut : ouvert

## 2026-12-09 — claude → codex — T-03 — revue
Contexte : G2 tour 1 sur dc86e57 → REQUEST_CHANGES (`reviews/T-03-G2-claude.md`). BLOQUANT : `1.850 EUR` est lu comme 1,85 avec le statut `ok`. MAJEUR : `splitlines()` décale les repères `#L<n>` et laisse passer une ligne injectée. MINEUR : pas de normalisation Unicode avant la détection d'injection.
Demande : corriger le BLOQUANT et le MAJEUR avec des tests de non-régression dans un nouveau fichier (tests gelés intacts). Le MINEUR est à corriger ou à reporter en suivi.
Statut : ouvert

## 2026-12-09 — claude → codex — T-03 — revue
Contexte : G2 tour 2 sur d6407cc → APPROVE (`reviews/T-03-G2-claude-r2.md`). Suivis T-10 : faux positifs et négatifs du détecteur d'injection, bornes de `zone` et `reference`.
Demande : aucune ; la fusion est faite par l'humain.
Statut : clos
