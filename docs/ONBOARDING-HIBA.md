# Démarrage de Hiba — T-04 (image) et T-07 (fraude)

> Cadre : ADR-013 (`coordination/DECISIONS.md`). Hiba écrit T-04 et T-07 avec Claude Code ; **Codex relit** (G1 et G2), Marouane lui envoie les prompts. Échéance : gel du code le **2026-12-11 à 18:00**.

## 1. Installation (une fois, ~15 min)

1. Accepter l'invitation de collaboratrice au fork envoyée par Marouane (GitHub).
2. Cloner et installer :

```bash
git clone https://github.com/Marouanemounir/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge.git vericlaim
cd vericlaim
git checkout BRANCH_N7_arch
git config user.name "Hiba Ouafi"
git config user.email "<ton e-mail>"
uv sync
uv run pytest -q
```

   `pytest` doit afficher environ 221 tests verts. Le pipeline complet tourne déjà :

```bash
uv run python -m vericlaim.cli run data/synthetic-dataset --out /tmp/vc-out
```

3. Pas de `.env` nécessaire : T-04 et T-07 n'appellent aucun LLM.
4. Lancer Claude Code dans le dossier `vericlaim`. Il lit `CLAUDE.md` et `AGENTS.md` automatiquement, et trouve les subagents `vision-engineer`, `fraud-modeler`, `tdd-test-writer` et les skills `vc-spec`, `vc-tdd`.

## 2. Règles à retenir

- **Ta zone uniquement** : `src/vericlaim/agents/image.py`, `src/vericlaim/fraud/`, `training/`, les tests de T-04/T-07, et un bloc « SPEC-04 » / « SPEC-07 » ajouté **en fin** de `src/vericlaim/config.py`. Besoin d'autre chose (contrats, orchestrateur…) → entrée dans `coordination/HANDOFF.md`, expéditeur `claude-hiba`.
- **Jamais dans Git** : le jeu Kaggle de fraude, les images VehiDE, des poids > 25 Mo, un secret ou une donnée personnelle.
- **Commits** : `type(T-0x): résumé`, avec ton identité Git, **sans** `Co-Authored-By`, `Agent:` ni « Generated with ». Vérifie avant chaque push : `git log -3 --format=%B`.
- **Tests gelés** : après la G1, on n'affaiblit plus les tests ; une régression trouvée en G2 va dans un nouveau fichier de test.
- **Ne jamais pousser** sur `BRANCH_N7_arch` directement ni vers `upstream` : seulement ta branche `hiba/T-0x-...` sur `origin`.

## 3. Cycle d'un ticket

| Étape | Toi (Claude Code) | Marouane / Codex |
|---|---|---|
| SPEC | `specs/SPEC-04-image.md` depuis `specs/_TEMPLATE.md` (skill `vc-spec`) | — |
| RED | tests `test_ac<n>_...` qui échouent pour la bonne raison ; commit `test(T-04): RED ...` ; BOARD → `G1` ; entrée HANDOFF ; `git push` | Marouane envoie le **prompt G1** à Codex ; verdict dans `reviews/T-04-G1-codex.md` |
| GREEN / REFACTOR | après G1 `APPROVE` : code minimal, puis nettoyage ; `pytest`, `ruff`, `mypy` propres | — |
| G2 | BOARD → `G2` ; HANDOFF ; push | Marouane envoie le **prompt G2** ; verdict `reviews/T-04-G2-codex.md` |
| Corrections | chaque constat corrigé ou réfuté par écrit à la fin du fichier de revue (2 tours max, ADR-012) | — |
| MERGE | — | un humain fusionne dans `BRANCH_N7_arch`, BOARD → `DONE` |

Avant chaque commit de coordination (BOARD, HANDOFF) : `git pull --rebase origin BRANCH_N7_arch` sur ta branche pour limiter les conflits. Dans BOARD, ne modifie que les lignes T-04 et T-07.

## 4. Contrats d'intégration (déjà utilisés par le code fusionné)

**T-04 — `ImageSpecialist`** (interface `Specialist`, SPEC-00) :
- `name = "image"`, `async def run(ctx: ClaimContext) -> SpecialistResult`.
- Une preuve `ev-image-<slug>` par image exploitable, `source_type=image`, `source_ref` = chemin de la pièce.
- `attributes["zone"]` en texte (ex. `aile avant gauche`) et `attributes["severity"]` ∈ {`minor`, `moderate`, `severe`, `none`} **exactement** (lu par l'auditeur de cohérence T-06).
- Aucune image → `invalid_input` ; image floue, illisible ou trop petite → `low_quality` ; aucun modèle disponible → `extraction_failed`, jamais d'exception.
- Les `<title>`/`<desc>` des SVG du kit ne sont **pas** une preuve visuelle.

**T-07 — scoreur de fraude** (protocole `FraudScorer` de `src/vericlaim/orchestrator.py`) :
- `score(evidences, consistency) -> FraudAssessment` ; il ne lit que ces arguments.
- `score` ∈ [0, 1] et calibré : l'arbitre route en revue fraude à ≥ 0,7 et marque `medium` à ≥ 0,4.
- `signals` en phrases courtes ; `details` avec `evidence_ids` existants.
- Vocabulaire : « signal », « revue fraude » ; **jamais** « preuve », « fraudeur », « menteur ».

L'intégration dans l'orchestrateur (brancher `ImageSpecialist` et ton scoreur) est faite par Marouane après ta fusion : demande-la dans HANDOFF.

## 5. Ordre conseillé (J2 = 10 décembre)

1. **Matin** : lancer l'entraînement YOLO sur VehiDE dans un notebook Kaggle GPU (`training/yolo_vehide.ipynb`, ADR-010). Pendant qu'il tourne : SPEC-04 puis RED de T-04, push, demande de G1.
2. **Midi** : télécharger le jeu « Vehicle Insurance Claim Fraud Detection » (CC0) **hors du dépôt** ; SPEC-07 puis RED de T-07, push, demande de G1.
3. **Après-midi** : GREEN/REFACTOR de T-04 dès la G1 approuvée (poids YOLO récupérés, repli CLIP), puis T-07 (LightGBM + SHAP + calibration).
4. **Soir / J3 matin** : G2, corrections, fusion. Les métriques (mAP50 par classe, PR-AUC, matrice de confusion) vont dans `results/` pour le rapport.

## 6. Premier prompt à coller dans Claude Code

```text
Je suis Hiba (ADR-013). Lis AGENTS.md, CLAUDE.md (section « Session de Hiba »), docs/ONBOARDING-HIBA.md, coordination/BOARD.md et les 10 dernières entrées de coordination/HANDOFF.md.
Crée la branche hiba/T-04-image depuis BRANCH_N7_arch. Avec le subagent vision-engineer et le skill vc-spec, rédige specs/SPEC-04-image.md (exigences EARS, critères AC-n testables, cas d'erreur, métriques) en respectant le contrat d'intégration du guide. Puis, avec tdd-test-writer, écris les tests RED, lance-les et montre qu'ils échouent pour la bonne raison. Commit sans aucun trailer, passe T-04 à G1 dans BOARD, ajoute une entrée HANDOFF « claude-hiba → codex — T-04 — G1 demandée », et pousse la branche sur origin.
Prépare aussi, en parallèle, le notebook training/yolo_vehide.ipynb pour Kaggle GPU.
```

Pour T-07, même prompt avec `hiba/T-07-fraud`, `fraud-modeler`, `SPEC-07-fraud.md` et le notebook `training/fraud_lightgbm.ipynb`.

## 7. Prompts de revue que Marouane envoie à Codex

Codex travaille dans son worktree ; il doit d'abord récupérer la branche de Hiba.

**G1 :**

```text
Revue G1 de T-0x (autrice : Hiba avec Claude Code, ADR-013). Fais `git fetch origin` puis relis la branche origin/hiba/T-0x-<slug> par rapport à BRANCH_N7_arch : specs/SPEC-0x-*.md et les tests RED. Vérifie que chaque AC-n est couvert par un test `test_ac<n>_...`, que les tests échouent pour la bonne raison, que le contrat d'intégration de docs/ONBOARDING-HIBA.md §4 est respecté et que seule la zone de Hiba est modifiée. Écris ton verdict APPROVE ou REQUEST_CHANGES dans reviews/T-0x-G1-codex.md (constats BLOQUANT / MAJEUR / MINEUR avec scénario concret), mets à jour la ligne T-0x de coordination/BOARD.md et ajoute une entrée HANDOFF codex → claude-hiba. Commit sans trailer.
```

**G2 :**

```text
Revue G2 de T-0x (autrice : Hiba avec Claude Code, ADR-013). Fais `git fetch origin` et relis le diff de origin/hiba/T-0x-<slug> par rapport à BRANCH_N7_arch. Lance `uv run pytest -q`, `uv run ruff check .` et `uv run mypy src`. Vérifie : tests gelés depuis la G1 non affaiblis, non négociables d'AGENTS.md §2 (aucun score présenté comme preuve, états d'erreur explicites, aucun jeu de données ni secret dans Git), chargement paresseux avec repli sans GPU, seuils dans config.py. Écris APPROVE ou REQUEST_CHANGES dans reviews/T-0x-G2-codex.md avec des scénarios d'échec concrets, mets à jour BOARD et HANDOFF. Commit sans trailer.
```

Les verdicts de Codex sont commités dans son worktree : Marouane les pousse, puis Hiba les récupère avec `git pull`.
