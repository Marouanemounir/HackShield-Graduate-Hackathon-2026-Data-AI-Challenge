# AGENTS.md — Contexte commun Claude Code ⇄ Codex (+ Claude Code de Hiba, ADR-013)

> Source de vérité unique pour **tous** les agents IA du projet (Codex lit ce fichier nativement ; Claude Code l'importe via `CLAUDE.md`).
> Toute règle qui concerne les deux agents vit ici, nulle part ailleurs.

## 1. Mission

Équipe **N7_arch** (Marouane Mounir, Hiba Ouafi) — HackShield Graduate Hackathon E2, sujet **VeriClaim**.
Construire un prototype qui transforme un dossier de sinistre automobile en **décision explicable et traçable** : validation → analyse multimodale (formulaire, image, document, contrat) → EvidenceStore → fraude explicable → arbitre aveugle → décision / revue humaine → lettre.

- Échéance dure : **2026-12-11 23:59**. Gel du code : 2026-12-11 18:00.
- Grille (100 pts) : fonctionnement 25 · multimodal 20 · fraude+décision 15 · évaluation 15 · traçabilité 10 · code+doc 10 · démo 5. Détail : `EVALUATION.md`, `EVALUATOR_GUIDE.md`, `RESULTS_EXPECTATIONS.md`.
- Cible : niveau **Avancé** du `BRIEF.md`.

## 2. Non négociables (un manquement = points perdus)

1. Le **coordinateur est du code déterministe**. Aucun LLM ne choisit les étapes.
2. L'**arbitre ne lit que l'EvidenceStore validé** — jamais un fichier brut. Un test le prouve (pièces brutes supprimées → même décision).
3. Toute décision cite des `evidence_id` **existants** et des clauses **existantes** ; sinon `citation_invalid`, rejet, régénération, repli déterministe.
4. Un score de fraude n'est **jamais** présenté comme une preuve. Formulation : « signal », « revue fraude ».
5. États d'erreur explicites : `invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`, `needs_human_review`. Le graphe va toujours jusqu'au bout.
6. Aucun secret, aucune donnée personnelle réelle, aucun dataset sous licence restrictive dans Git. `.env` local uniquement.
7. Les métriques finales se mesurent sur un **split de test caché**, jamais sur les cas utilisés pour régler le système.

## 3. Stack et commandes

- Python **3.12** via **uv** (le Python système 3.14 n'est pas utilisé). Machine locale : CPU seul, 7,6 Go RAM → entraînements lourds sur Kaggle/Colab GPU.
- Pydantic v2, FastAPI, pytest, ruff, mypy. RAG : rank_bm25 + sentence-transformers + reranker. Vision : Ultralytics YOLO (VehiDE) + CLIP. Fraude : LightGBM + SHAP. UI : Streamlit (Next.js seulement s'il reste du temps en fin de J3).
- LLM via **LiteLLM** sur API distante : **Groq** en principal, **NVIDIA NIM** en secours (`fallbacks`). Clés uniquement dans `.env` (`GROQ_API_KEY`, `NVIDIA_NIM_API_KEY`). Le LLM n'intervient jamais dans le routage ni dans la décision : explication, lettre, juge d'évaluation et complément d'extraction validé. Sans clé ou en cas de quota dépassé, tout fonctionne en mode déterministe. Réponses mises en cache sur disque (`.cache/llm/`, clé = hash du prompt) pour la reproductibilité et les quotas gratuits. Seules des données synthétiques sont envoyées à l'API.
- Avant d'écrire du code qui utilise une librairie : consulter sa doc via le MCP **context7**.

```bash
uv sync                                   # installer
uv run pytest -q                          # tous les tests
uv run pytest tests/acceptance -q         # critères d'acceptation des specs
uv run ruff check . && uv run mypy src    # qualité
uv run python -m vericlaim.cli run data/synthetic-dataset   # pipeline sur les 4 cas
uv run python -m eval.run --split test    # banc d'évaluation
```

(Ces commandes deviennent valides à la fin du ticket T-00.)

## 4. Arborescence et propriété du code

Chaque zone a **un seul propriétaire**. On ne modifie pas la zone de l'autre agent : on lui écrit dans `coordination/HANDOFF.md`.

| Zone | Propriétaire | Contenu |
|---|---|---|
| `src/vericlaim/contracts/` | **partagé (ADR requis)** | Modèles Pydantic : Claim, Policy, Evidence, EvidenceStore, Decision, ErrorState |
| `src/vericlaim/ingest/` | Claude | Validation, classification du dossier |
| `src/vericlaim/agents/form.py` | Claude | Agent formulaire + police |
| `src/vericlaim/agents/contract_rag.py` | Claude | RAG contrat hybride + citations |
| `src/vericlaim/consistency/` | Claude | Auditeur de cohérence intermodale |
| `src/vericlaim/arbiter/` | Claude | Moteur de décision, validateur de citations, arbitre aveugle |
| `src/vericlaim/letter/`, `orchestrator.py`, `api/`, `cli.py` | Claude | Lettre, orchestration, API, CLI |
| `src/vericlaim/agents/document.py` | Codex | Extraction PDF/texte |
| `src/vericlaim/agents/image.py` | Hiba (Claude Code, ADR-013) | Qualité image, YOLO VehiDE, CLIP |
| `src/vericlaim/fraud/` | Hiba (Claude Code, ADR-013) | Signaux, modèle LightGBM, SHAP, score combiné |
| `eval/` | Codex | Générateur de split caché, perturbations, métriques, graphiques |
| `training/` | Hiba (Claude Code, ADR-013) | Notebooks Kaggle (YOLO, fraude) |
| `ui/` | Codex | Streamlit : dépôt, revue humaine, tableau de bord |
| `tests/` | auteur du ticket | Tests du ticket (gelés après revue RED) |
| `specs/`, `coordination/`, `docs/` | les deux | Specs, tableau, décisions, journal |
| `report/`, `README.md` | Claude (assemble), Codex (sections ML/éval) | Rapport PDF et README |

Interface commune d'un spécialiste (figée par SPEC-00) :

```python
class Specialist(Protocol):
    name: str
    async def run(self, ctx: ClaimContext) -> SpecialistResult: ...
    # SpecialistResult = evidences: list[Evidence] + status: ok|low_quality|extraction_failed|invalid_input + errors
```

`evidence_id` respecte `^ev-[a-z0-9-]+$` et le préfixe de sa source : `ev-form-*`, `ev-image-*`, `ev-pdf-*`, `ev-contract-*`.

## 5. Workflow : Spec-Driven + Test-Driven + AI Cross-Review

Chaque ticket du tableau `coordination/BOARD.md` traverse ces états, sans en sauter :

```
SPEC ─► G1 revue spec+tests (autre IA) ─► RED ─► GREEN ─► REFACTOR ─► G2 revue croisée code (autre IA) ─► MERGE (humain)
```

1. **SPEC** — l'auteur écrit `specs/SPEC-xx-*.md` à partir de `specs/_TEMPLATE.md` : interfaces, exigences EARS `REQ-n`, critères `AC-n`, cas d'erreur, métriques. Skill : `vc-spec`.
2. **RED** — l'auteur écrit les tests qui encodent **chaque** `AC-n` (nommés `test_ac<n>_...`), les lance et constate l'échec pour la bonne raison. Commit `test(T-xx): RED ...`. Skill : `vc-tdd`.
3. **G1** — l'autre IA relit spec + tests : chaque AC est-il testé, les tests échouent-ils pour la bonne raison ? Verdict dans `reviews/T-xx-G1-<reviewer>.md`. **Après G1, les tests sont gelés** : interdit de les affaiblir, supprimer ou `skip` pour passer.
4. **GREEN** — code minimal pour faire passer les tests. Commit `feat(T-xx): GREEN ...`.
5. **REFACTOR** — nettoyage, tests toujours verts, ruff + mypy propres. Commit `refactor(T-xx): ...`.
6. **G2** — revue croisée du diff par l'autre IA (skill `vc-xreview` ; le prompt de revue est envoyé à l'autre IA par l'humain). Verdict `APPROVE` ou `REQUEST_CHANGES` dans `reviews/T-xx-G2-<reviewer>.md`. Chaque constat bloquant est corrigé ou réfuté par écrit.
7. **MERGE** — un humain (Marouane ou Hiba) fusionne dans la branche d'équipe et passe le ticket à `DONE`.

**Mode gel (ADR-014, en vigueur jusqu'à la livraison)** : **un seul tour par porte**. L'auteur corrige les BLOQUANTS et inscrit le reste en suivis dans `BOARD.md`. L'humain vérifie les bloquants et clôt la porte, sans 2ᵉ relecture. Les tickets qui n'ont pas encore passé la G1 ont une **revue unique tests + code** à la fin. Règle de coupe : un ticket non prêt 2 h 30 après l'ADR n'est pas fusionné, et rien de nouveau n'est fusionné dans la dernière demi-heure avant le gel. Les non négociables, les tests gelés et la fusion humaine ne changent pas.

**Convergence des revues (ADR-012, suspendue par ADR-014)** : au plus **2 tours par porte**, en **24 h** maximum. À chaque tour, l'auteur traite chaque constat : corrigé, ou réfuté par écrit si la correction est disproportionnée au regard du risque. Après le 2ᵉ tour, les constats non BLOQUANTS restants deviennent des suivis notés dans `coordination/BOARD.md`, et l'humain tranche les BLOQUANTS contestés puis clôt la porte.

Si un test gelé est faux : on ne le modifie pas en silence. On ouvre une entrée `HANDOFF` « test contesté », l'autre IA tranche, l'humain valide.

### Definition of Done

- [ ] Tous les `AC-n` de la spec sont couverts par un test vert (matrice de traçabilité remplie).
- [ ] `uv run pytest -q`, `ruff`, `mypy` propres sur toute la base.
- [ ] Revue G2 `APPROVE` présente dans `reviews/`.
- [ ] `coordination/BOARD.md` à jour, `HANDOFF.md` renseigné si une autre zone est impactée.
- [ ] Aucun secret ni donnée réelle ajoutés.

## 6. Git

- Branche d'équipe (livrable) : **`BRANCH_N7_arch`** sur le fork `origin`. Personne ne pousse directement dessus sans G2. Ne jamais pousser vers `upstream`.
- Branches de travail : `claude/T-xx-slug` et `codex/T-xx-slug`.
- Codex travaille dans un **worktree séparé** pour ne jamais écraser les fichiers de Claude : `git worktree add ../vericlaim-codex -b codex/T-xx-slug`.
- Hiba travaille dans **son propre clone** du fork, sur `hiba/T-xx-slug` (ADR-013) ; ses tickets sont relus par Codex, prompts envoyés par Marouane.
- Messages : `type(T-xx): résumé` avec `type ∈ {spec, test, feat, refactor, fix, docs, eval, chore}` **sans aucun trailer ni mention d'attribution IA** (`Co-Authored-By`, `Agent:`, `Reviewed-by:`, « Generated with ») : seul l'humain apparaît comme auteur et contributeur.

## 7. Coordination entre agents

- `coordination/BOARD.md` — tableau des tickets (propriétaire, relecteur, état). Mettre à jour à **chaque** changement d'état.
- `coordination/HANDOFF.md` — journal append-only des demandes entre agents (le seul canal de communication Claude ⇄ Codex ⇄ Claude de Hiba ; expéditeur `claude-hiba` pour ce dernier).
- `coordination/DECISIONS.md` — décisions d'architecture (ADR). Toute modification de `contracts/` ou de ce fichier exige un ADR accepté par un humain.
- `reviews/` — verdicts G1/G2.
- Au début de chaque session : lire `BOARD.md`, les 10 dernières entrées de `HANDOFF.md` et `git log --oneline -15`.

## 8. Style de code

- Typage complet, `from __future__ import annotations`, Pydantic v2 (`model_config = ConfigDict(extra="forbid", frozen=True)` sur les contrats).
- Fonctions pures pour les règles de décision ; I/O aux bords. Pas d'état global.
- Aucune valeur magique : seuils et poids dans `src/vericlaim/config.py`, documentés.
- Les modèles lourds se chargent paresseusement et ont un repli (`low_quality` / `extraction_failed`) si indisponibles.
- Toute sortie de LLM est validée par Pydantic ; échec → régénération (max 2) → fournisseur de secours → repli déterministe, et l'incident est tracé (fournisseur, tokens, latence, coût estimé).
- Tout appel LLM passe par un seul module `src/vericlaim/llm.py` (propriété Claude, utilisable par tous) : jamais d'appel direct à un SDK ailleurs.
- Logs structurés (JSON) avec `claim_id`, `step`, `duration_ms`, `status`.
