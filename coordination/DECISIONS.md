# Décisions d'architecture (ADR)

États : `PROPOSED` → `ACCEPTED` (validé par un humain) | `REJECTED` | `SUPERSEDED`.

| ADR | Décision | État |
|---|---|---|
| ADR-001 | Coordinateur déterministe en Python (asyncio), aucun LLM dans le routage | ACCEPTED |
| ADR-002 | Python 3.12 via uv ; Python système 3.14 non utilisé | ACCEPTED |
| ADR-003 | Arbitre aveugle : il reçoit uniquement le JSON de l'EvidenceStore validé ; test de preuve obligatoire | ACCEPTED |
| ADR-004 | Décision par moteur de règles déterministe ; LLM optionnel limité à l'explication et à la lettre, validé par Pydantic avec repli | PROPOSED |
| ADR-005 | Répartition : Claude = cœur et décision ; Codex = perception (image, document), fraude, évaluation, UI | PROPOSED |
| ADR-006 | Banc d'évaluation écrit par Codex à partir des specs, pas du code de Claude, pour limiter la fuite entre réglage et test | PROPOSED |
| ADR-007 | Branche livrable : `BRANCH_N7_arch` (format du 2ᵉ mail) — renommée par Marouane le 2026-12-09 | ACCEPTED |
| ADR-008 | LLM via LiteLLM sur API : Groq principal, NVIDIA NIM en secours ; pas d'Ollama local (machine CPU) ; cache disque des réponses ; mode déterministe sans clé | ACCEPTED |
| ADR-009 | UI : Streamlit d'abord ; migration Next.js uniquement si temps restant en fin de J3 | ACCEPTED |
| ADR-010 | Entraînement YOLO sur GPU Kaggle (VehiDE déjà hébergé) ; poids < 25 Mo versionnés ou téléchargés au démarrage | ACCEPTED |
| ADR-011 | Second avis visuel optionnel par un modèle vision-langage disponible sur NVIDIA NIM ou Groq, comparé à YOLO (désaccord → signal de cohérence) | PROPOSED |
| ADR-014 | Mode gel : 1 tour par porte (bloquants corrigés, le reste en suivis, porte close par l'humain) ; revue unique tests + code pour les tickets pas encore passés en G1 ; règle de coupe avant le gel du code | ACCEPTED (Marouane, 2026-12-10) |
| ADR-013 | T-04 (image) et T-07 (fraude) réattribués à Hiba avec son Claude Code ; relecteur Codex (prompts envoyés par Marouane) ; branches `hiba/T-xx-slug` sur le fork | ACCEPTED (Marouane, 2026-12-09) |
| ADR-012 | Convergence des revues : 2 tours maximum par porte en 24 h ; ensuite les constats non bloquants deviennent des suivis du tableau et l'humain tranche les BLOQUANTS contestés (motif : G1 de T-01/T-02/T-05 a pris 3 tours). Commits sans aucune attribution IA ; les prompts de revue sont envoyés par l'humain | ACCEPTED (Marouane, 2026-12-09) |

---

## Modèle d'ADR

```
## ADR-0xx — Titre
Date / auteur (claude|codex|humain) / État
Contexte : ...
Décision : ...
Alternatives écartées : ...
Conséquences (tests, contrats, docs à modifier) : ...
```

## ADR-013 — T-04 et T-07 confiés à Hiba (Claude Code), relus par Codex
2026-12-09 / claude, à la demande de Marouane / ACCEPTED (Marouane, 2026-12-09)

Contexte : Hiba rejoint le développement pour J2 avec seulement Claude Code. T-04 (agent image) et T-07 (fraude) n'ont pas démarré, ne dépendent que du code fusionné à J1 et touchent des zones disjointes des autres tickets. La règle « le relecteur est toujours l'autre IA » doit rester vraie, et Codex a déjà T-10 et l'UI (T-11).

Décision :
- **Propriété** : `src/vericlaim/agents/image.py`, `src/vericlaim/fraud/` et `training/` passent de Codex à **Hiba (Claude Code)**. Hiba est autrice de T-04 et T-07 ; Codex garde T-10 et `ui/`.
- **Revue croisée** : les portes G1 et G2 de T-04 et T-07 sont tenues par **Codex** (autre IA que l'autrice). Hiba n'ayant pas Codex, Marouane envoie les prompts de revue ; les verdicts vont dans `reviews/T-0x-G{1,2}-codex*.md`. La session Claude de Marouane ne relit pas T-04 ni T-07 (même famille de modèle que l'autrice).
- **Branches** : `hiba/T-04-image` et `hiba/T-07-fraud`, créées depuis `BRANCH_N7_arch` et poussées sur le fork `origin`. Hiba travaille dans son propre clone ; aucun worktree partagé.
- **Coordination** : comme pour les autres agents, uniquement via `coordination/HANDOFF.md` (expéditeur `claude-hiba`), `BOARD.md` (Hiba ne modifie que les lignes de ses tickets) et `reviews/`. Hiba fait `git pull --rebase` avant chaque commit de coordination.
- **Attribution** : les commits de Hiba portent son identité Git (nom et e-mail personnels configurés localement, jamais écrits dans les documents des agents), sans aucun trailer ni mention d'IA (ADR-012).
- **Fusion** : un humain (Marouane ou Hiba) fusionne après G2 ; ADR-012 s'applique (2 tours maximum par porte).
- **Interfaces figées pour l'intégration** : T-04 implémente `Specialist` (SPEC-00) avec des preuves `ev-image-*` dont `severity` ∈ {`minor`, `moderate`, `severe`, `none`} (lu par T-06 via `IMAGE_DAMAGE_SEVERITIES`) ; T-07 implémente le protocole `FraudScorer` de `vericlaim.orchestrator`.

Alternatives écartées :
- Hiba relue par la session Claude de Marouane : même famille de modèle que l'autrice, la revue croisée perd son intérêt.
- Laisser T-04/T-07 à Codex : Codex devient le goulot d'étranglement de J2 (quatre tickets) alors que Hiba est disponible.

Conséquences : AGENTS.md §4, §6 et §7, CLAUDE.md (section « Session de Hiba »), BOARD.md (propriétaire, relecteur, branche de T-04/T-07), sous-agents `.claude/agents/vision-engineer.md` et `.claude/agents/fraud-modeler.md`, guide `docs/ONBOARDING-HIBA.md`. Aucun changement de `contracts/` ni de test gelé.

## ADR-014 — Mode gel : un seul tour de revue par porte
2026-12-10 / claude, à la demande de Marouane / ACCEPTED (Marouane, 2026-12-10)

Contexte : il reste environ 4 heures de travail utile. Il faut encore finir T-04, T-07, T-10 et T-11, les intégrer, produire les métriques, rédiger le rapport et préparer la démo. Une boucle de 2 tours par porte (ADR-012) coûte plusieurs heures par ticket. Les points restants dépendent surtout des livrables : évaluation 15, code et documentation 10, démo 5.

Décision (remplace ADR-012 jusqu'à la livraison) :
1. **Un seul tour par porte.** Le relecteur rend son verdict. L'auteur corrige les constats **BLOQUANTS**, puis inscrit les MAJEURS et MINEURS comme suivis dans `coordination/BOARD.md`, sans les corriger. Il n'y a pas de 2ᵉ relecture : **l'humain** (Marouane ou Hiba) vérifie la correction des bloquants et clôt la porte. Un bloquant contesté est tranché par l'humain.
2. **Revue unique pour les tickets qui n'ont pas encore passé la G1** (T-10, T-11 API et UI). Les tests sont toujours écrits avant le code, mais sans attendre de G1. Une seule revue porte sur les tests et le code ensemble, à la fin, en un tour.
3. **Ce qui ne change pas** :
   - les non négociables d'AGENTS.md §2 ;
   - aucun secret, aucune donnée réelle et aucun jeu de données dans Git ;
   - les tests gelés à une G1 déjà close ne sont jamais affaiblis, modifiés ni ignorés ;
   - `uv run pytest -q`, `uv run ruff check .` et `uv run mypy src` sont propres avant chaque fusion ;
   - la fusion reste humaine ;
   - les commits ne portent aucune attribution IA.
4. **Règle de coupe.**
   - Un ticket qui n'est pas prêt à fusionner **2 h 30** après l'adoption de cet ADR n'est pas fusionné. Le rapport le présente comme une limite connue, et le pipeline actuel, déjà complet de bout en bout sur les 4 cas du kit, reste la référence.
   - Pendant la **dernière demi-heure** avant le gel du code, rien de nouveau n'est fusionné : seuls les tests finaux, la vérification des secrets et la poussée finale sont autorisés.

Alternatives écartées :
- Garder 2 tours : trop long pour 4 tickets en 4 heures.
- Supprimer les revues : on perdrait la revue croisée, qui fait partie de la démarche présentée au jury, et les bloquants de sécurité qu'elle trouve.

Conséquences : AGENTS.md §5 (convergence des revues), BOARD.md (règle et planning) et une entrée HANDOFF pour Codex et Hiba. Les tickets déjà en G1 tour 2 (T-07) terminent ce tour : si le verdict est REQUEST_CHANGES, l'humain clôt la porte selon le point 1.

