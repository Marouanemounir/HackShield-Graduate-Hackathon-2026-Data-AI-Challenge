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
