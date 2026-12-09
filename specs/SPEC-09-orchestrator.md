# SPEC-09 — Orchestrateur déterministe et CLI

| Champ | Valeur |
|---|---|
| Ticket | T-09 |
| Propriétaire | claude |
| Relecteur | codex |
| État | G1 |
| Critères de la grille visés | Fonctionnement (25) : 4 cas de bout en bout ; Traçabilité (10) : trace par étape ; Code (10) |

## 1. Contexte et objectif

Le coordinateur est du **code déterministe** (non négociable n° 1) : ingestion → spécialistes en parallèle → EvidenceStore → cohérence → fraude → instantané revalidé → arbitre aveugle → lettre. Il gère délais, nouvelles tentatives et états d'erreur, et va toujours jusqu'au bout. Il journalise chaque étape (JSON : `claim_id`, `step`, `duration_ms`, `status`). La CLI `vericlaim run <dataset>` traite un jeu de dossiers et écrit les résultats.

## 2. Hors périmètre

- Contenu des spécialistes (T-02 à T-05), du score de fraude (T-07), de l'arbitre (T-08). API HTTP (T-11).

## 3. Interfaces

Module `vericlaim.orchestrator`.

```python
class FraudScorer(Protocol):
    def score(self, evidences: Sequence[Evidence], consistency: ConsistencyReport) -> FraudAssessment: ...

class NoFraudModel:                     # défaut tant que T-07 n'est pas livré
    def score(self, evidences, consistency) -> FraudAssessment:  # score 0.0, aucun signal

class StepTrace(ContractModel):
    step: str                           # ingest | specialist:<name> | consistency | fraud | arbiter | letter
    status: str                         # ok | low_quality | extraction_failed | invalid_input | error | skipped
    duration_ms: float
    attempts: int = 1
    detail: str = ""

class ClaimOutcome(ContractModel):
    claim_id: str
    decision: Decision
    fraud_risk: FraudRisk
    rule: str
    store: EvidenceStore | None
    letter: str
    trace: list[StepTrace]
    specialist_errors: list[SpecialistError]

class Pipeline:
    def __init__(
        self,
        contract_index: ContractIndex,
        specialists: Sequence[Specialist] | None = None,   # défaut : form, contract, document
        fraud_scorer: FraudScorer | None = None,           # défaut : NoFraudModel
        explainer: Explainer | None = None,
        timeout_s: float = SPECIALIST_TIMEOUT_S,
        retries: int = SPECIALIST_RETRIES,
    ) -> None: ...
    async def process(self, raw: Mapping[str, Any], base_dir: Path,
                      policies: Mapping[str, Policy],
                      fallback_id: str = "SANS-ID-001") -> ClaimOutcome: ...
    async def process_dataset(self, dataset_dir: Path) -> list[ClaimOutcome]: ...

# vericlaim.cli
# vericlaim run <dataset_dir> [--out <dir>]   (défaut --out results/)
```

**Déroulé de `process`** :

0. **Identifiant.** `claim_id` = `raw["claim_id"]` si c'est une chaîne non vide, sinon `fallback_id`. `process_dataset` calcule ce repli avant le traitement : `SANS-ID-<position sur 3 chiffres>` (position 1-based dans `claims.json`) ; si cette chaîne est un identifiant **déclaré** dans le lot ou un repli déjà attribué, on ajoute `-2`, `-3`… jusqu'à obtenir une valeur libre. Un repli n'entre donc jamais en collision avec un identifiant déclaré.
1. Une ligne de `claims.json` qui n'est pas un objet (`null`, liste, nombre) donne directement l'issue R0 ci-dessous, avec une erreur `invalid_input`, sans interrompre le lot ; `claims.json` qui n'est pas une liste est une erreur de jeu de données.
   `ingest_claim`. Si le dossier n'est pas exploitable : aucune autre étape métier ; décision `undetermined` / `human_review`, `error_states` = états d'ingestion, citations vides, `rule == "R0"`, `fraud_risk == "unknown"`, `store` = `None`. La trace contient alors exactement `ingest` (statut `invalid_input`) puis `specialists`, `consistency`, `fraud`, `arbiter`, `letter`, toutes `skipped`.
2. Spécialistes lancés **en parallèle** (`asyncio.gather`), chacun sous `asyncio.wait_for(timeout_s)`. Une exception ou un dépassement provoque jusqu'à `retries` nouvelles tentatives ; après épuisement, le spécialiste est compté en `extraction_failed` avec une `SpecialistError` `extraction_failed` (message avec le nom de l'agent et le type d'exception, sans trace). Un résultat retourné (même non `ok`) n'est **pas** retenté.
3. Fusion des preuves dans l'ordre des spécialistes ; un `evidence_id` déjà présent est écarté avec une `SpecialistError` `extraction_failed`.
4. `audit` (SPEC-06), puis `fraud_scorer.score`. Une exception du scorer donne `FraudAssessment(score=0.0)` et une étape `fraud` en `error` ; l'arbitre reçoit alors `needs_human_review` dans `upstream_errors`, qui se retrouve donc dans `decision.error_states`.
5. `EvidenceStore`, puis **instantané** `EvidenceStore.model_validate_json(store.model_dump_json())` : l'objet retourné par cet appel, et lui seul, est transmis à l'arbitre et à `render_letter`.
6. `decide(snapshot, upstream_errors, explainer)` où `upstream_errors` = états des erreurs d'ingestion et des spécialistes (sans doublon, ordre d'apparition), puis `render_letter`.

Aucune étape n'appelle de LLM : ni import de `litellm` ou de `vericlaim.llm` (direct ou relatif) dans `vericlaim.orchestrator`, ni **tentative** d'import à l'exécution, même rattrapée par un repli. Le seul point d'extension textuel est l'`Explainer` optionnel, qui ne choisit ni étape ni décision.

**Échec d'une étape métier (règle RX).** Si `audit`, la construction du store, `decide` ou `render_letter` lève malgré tout, le dossier reçoit une issue de repli : `rule == "RX"`, `undetermined` / `human_review`, citations vides, `error_states` = états amont + `needs_human_review`, `fraud_risk == "unknown"`, `store` = dernier store validé s'il existe ; l'étape fautive est tracée `error` (type d'exception), les suivantes `skipped`. Le lot continue. Une exception levée pendant l'ingestion (pièce disparue entre contrôle et lecture) donne R0 avec `extraction_failed` ; toute autre exception de `process` est isolée par `process_dataset` (issue RX) et le lot continue.

Chaque étape ajoute un `StepTrace` et émet un log JSON sur le logger `vericlaim` (champs `claim_id`, `step`, `duration_ms`, `status`). `process_dataset` charge `<dataset>/policies.json` et `<dataset>/claims.json` (`base_dir` = `<dataset>`). L'index du contrat est fourni au constructeur ; la CLI le construit depuis le premier fichier `<dataset>/contracts/*.md` (ordre alphabétique). Les dossiers sont traités séquentiellement, dans l'ordre du fichier ; un dossier en erreur n'interrompt pas le lot.

**CLI** : réserve d'abord `--out` par la création exclusive d'un verrou `.vericlaim-run.lock` (une exécution concurrente reçoit le code 2 ; le verrou est retiré en fin d'exécution) ; refuse (code 2) un dossier `--out` non vide sauf avec `--overwrite` ; sans `--overwrite`, chaque fichier est créé en mode exclusif. Le nom de fichier est borné (au-delà de 80 caractères : troncature + empreinte SHA-256 courte), l'identifiant complet restant dans le contenu et le résumé. Écrit un fichier par dossier, jamais écrasé pendant l'exécution : nom sûr `<id>` (caractères hors `[A-Za-z0-9._-]` remplacés par `_`, aucun séparateur ni `..`), essayé dans l'ordre `<id>.json`, `<id>--<position>.json`, `<id>--<position>-<k>.json` ; `summary.json` est réservé (décision, `fraud_risk`, `rule`, trace, lettre, store), `<out>/summary.json` (liste ordonnée `{claim_id, file, decision, route, fraud_risk, citations}`) et imprime un tableau lisible ; code de sortie 0 si tous les dossiers ont produit une décision.

Constantes : `SPECIALIST_TIMEOUT_S` (30), `SPECIALIST_RETRIES` (1) dans `vericlaim.config`.

## 4. Exigences (EARS)

- **REQ-1** : L'orchestrateur doit exécuter les étapes dans l'ordre fixe du §3, sans LLM dans le routage.
- **REQ-2** : Les spécialistes doivent s'exécuter en parallèle.
- **REQ-3** : Quand un spécialiste lève une exception ou dépasse le délai, l'orchestrateur doit retenter puis le marquer `extraction_failed` et continuer.
- **REQ-4** : L'arbitre ne doit recevoir que l'instantané revalidé.
- **REQ-5** : Chaque étape doit être tracée et journalisée en JSON.
- **REQ-6** : Le traitement doit toujours produire une `ClaimOutcome`, y compris pour un dossier invalide.
- **REQ-7** : La CLI doit traiter un jeu complet et écrire les résultats.

## 5. Critères d'acceptation

Les tests utilisent `FakeDocumentSpecialist` (module de fixtures partagé `tests/fixtures/stores.py`), qui publie pour toute pièce `text`/`pdf` les quatre preuves SPEC-03 du devis du kit (identifiants par rang de SPEC-03 §3 : `ev-pdf-estimate-<suffixe>`, puis `ev-pdf-estimate-<n>-<suffixe>`), sans lire de fichier, en attendant T-03.

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | `data/synthetic-dataset` ; spécialistes form, contract (index du kit), `FakeDocumentSpecialist` | `process_dataset` | 4 `ClaimOutcome` dans l'ordre ; `decision`, `route`, `fraud_risk` et l'inclusion de `required_citations` conformes à `expected-results.json` | REQ-1, REQ-6 |
| AC-2 | AC-1, CLM-SYN-001 | trace | étapes dans l'ordre `ingest`, `specialist:*` (×3), `consistency`, `fraud`, `arbiter`, `letter`, toutes `ok` ; `attempts == 1` | REQ-1, REQ-5 |
| AC-3 | trois spécialistes factices qui attendent chacun une barrière relâchée seulement quand les trois sont entrés (délai de sécurité 1 s, sinon exception) | `process` | les trois traces `ok` avec `attempts == 1` ; les trois preuves sont dans le store | REQ-2 |
| AC-4 | les trois spécialistes du kit (cas 001, couvert sans incident) plus : un spécialiste qui lève au 1ᵉʳ appel puis réussit ; un qui lève toujours ; un qui dépasse `timeout_s=0.05` ; arbitre espionné | `process` (retries=1) | 1ᵉʳ : `ok`, `attempts == 2` ; 2ᵉ et 3ᵉ : deux appels chacun, trace `extraction_failed`, `attempts == 2`, une `SpecialistError` `extraction_failed` chacun ; l'arbitre reçoit `extraction_failed` dans `upstream_errors` ; décision `human_review`, `extraction_failed` ∈ `error_states` | REQ-3, REQ-6 |
| AC-5 | un spécialiste qui retourne `low_quality` | `process` | une seule tentative ; `low_quality` ∈ `error_states` | REQ-3 |
| AC-6 | deux spécialistes publiant le même `evidence_id` | `process` | le second est écarté, une `SpecialistError` `extraction_failed`, store valide | REQ-1 |
| AC-7 | arbitre espionné (monkeypatch de `vericlaim.orchestrator.decide`) et `EvidenceStore.model_validate_json` espionné | `process` CLM-SYN-001 | l'objet reçu par l'arbitre **est** celui retourné par `model_validate_json` appelé sur `outcome.store.model_dump_json()` ; il est distinct (`is not`) du store de l'outcome mais égal à lui | REQ-4 |
| AC-8 | un scorer de fraude qui lève ; arbitre espionné | `process` CLM-SYN-001 | étape `fraud` en `error`, `fraud_score == 0.0`, `human_review` ; `needs_human_review` reçu par l'arbitre et présent dans `decision.error_states` | REQ-3, REQ-6 |
| AC-9 | un dossier sans `incident` | `process` | outcome produit : `rule == "R0"`, `undetermined`, `human_review`, `invalid_input` ∈ `error_states`, citations vides, `store is None` ; trace exacte `ingest` (`invalid_input`), puis `specialists`, `consistency`, `fraud`, `arbiter`, `letter` en `skipped` | REQ-6 |
| AC-10 | AC-1 avec `caplog` | logs | chaque étape émet un enregistrement JSON parsable avec `claim_id`, `step`, `duration_ms`, `status` | REQ-5 |
| AC-11 | `data/synthetic-dataset` copié dans `tmp_path`, `FakeDocumentSpecialist` injecté via `monkeypatch` du défaut | `main(["run", <copie>, "--out", <tmp>/out])` | code 0 ; 4 fichiers `<claim_id>.json` + `summary.json` conformes à AC-1 ; chaque fichier se recharge comme `ClaimOutcome` | REQ-7 |
| AC-12 | aucun LLM | lecture du module (imports relatifs résolus), puis `process` de CLM-SYN-001 et d'un dossier invalide avec `litellm` et `vericlaim.llm` rendus inimportables | aucun import de `litellm` ni `vericlaim.llm` ; une sonde d'import enregistre **zéro tentative** d'import de ces modules pendant les deux traitements ; les deux aboutissent avec l'ordre d'étapes d'AC-2 et d'AC-9 | REQ-1 |
| AC-13 | (a) lot : deux dossiers sans `claim_id` puis CLM-SYN-001 ; (b) lot : un dossier sans `claim_id` puis CLM-SYN-001 renommé `SANS-ID-001` ; (c) lot : CLM-SYN-001 deux fois | `process_dataset`, puis CLI `run` | (a) `SANS-ID-001`, `SANS-ID-002`, `CLM-SYN-001`, les deux premiers en R0 ; (b) `SANS-ID-001-2` (R0) puis `SANS-ID-001` (non R0) ; (c) fichiers `CLM-SYN-001.json` et `CLM-SYN-001--002.json` ; dans chaque cas, autant de fichiers que de dossiers, chacun rechargé comme `ClaimOutcome` avec la décision attendue | REQ-6, REQ-7 |

## 6. Cas d'erreur et états

| Situation | Effet |
|---|---|
| Dossier non exploitable | R0, `human_review`, `store=None` |
| Spécialiste en exception / délai | retries puis `extraction_failed`, poursuite |
| Doublon d'id | preuve écartée + `extraction_failed` |
| Scorer de fraude en panne | score 0, `needs_human_review` amont |

## 7. Métriques et seuils

Latence moyenne et p95 par dossier, taux d'échec par agent (depuis les traces) ; reprises par T-10.

## 8. Matrice de traçabilité

| AC | Test | Fichier de code | Statut |
|---|---|---|---|
| AC-1 | `tests/acceptance/test_orchestrator.py::test_ac1_dataset_four_outcomes_match_expected_results` | `src/vericlaim/orchestrator.py` | vert |
| AC-2 | `tests/acceptance/test_orchestrator.py::test_ac2_trace_order_and_status_for_clm_syn_001` | `src/vericlaim/orchestrator.py` | vert |
| AC-3 | `tests/acceptance/test_orchestrator.py::test_ac3_specialists_run_in_parallel` | `src/vericlaim/orchestrator.py` | vert |
| AC-4 | `tests/acceptance/test_orchestrator.py::test_ac4_specialist_retry_then_extraction_failed` | `src/vericlaim/orchestrator.py` | vert |
| AC-5 | `tests/acceptance/test_orchestrator.py::test_ac5_low_quality_result_is_not_retried` | `src/vericlaim/orchestrator.py` | vert |
| AC-6 | `tests/acceptance/test_orchestrator.py::test_ac6_duplicate_evidence_id_is_dropped` | `src/vericlaim/orchestrator.py` | vert |
| AC-7 | `tests/acceptance/test_orchestrator.py::test_ac7_arbiter_receives_revalidated_snapshot` | `src/vericlaim/orchestrator.py` | vert |
| AC-8 | `tests/acceptance/test_orchestrator.py::test_ac8_fraud_scorer_failure_degrades_to_human_review` | `src/vericlaim/orchestrator.py` | vert |
| AC-9 | `tests/acceptance/test_orchestrator.py::test_ac9_invalid_claim_still_yields_outcome` | `src/vericlaim/orchestrator.py` | vert |
| AC-10 | `tests/acceptance/test_orchestrator.py::test_ac10_each_step_logs_json` | `src/vericlaim/orchestrator.py` | vert |
| AC-11 | `tests/acceptance/test_orchestrator.py::test_ac11_cli_run_writes_results` | `src/vericlaim/orchestrator.py, src/vericlaim/cli.py` | vert |
| AC-12 | `tests/acceptance/test_orchestrator.py::test_ac12_imported_modules_resolves_relative_imports` | `src/vericlaim/orchestrator.py` | vert |
| AC-12 | `tests/acceptance/test_orchestrator.py::test_ac12_orchestrator_runs_without_any_llm` | `src/vericlaim/orchestrator.py` | vert |
| AC-13 | `tests/acceptance/test_orchestrator.py::test_ac13_claims_without_id_get_unique_fallback_ids` | `src/vericlaim/orchestrator.py, src/vericlaim/cli.py` | vert |

## 9. Questions ouvertes

- Spécialiste image (T-04) ajouté aux défauts quand il sera livré ; `FakeDocumentSpecialist` remplacé par T-03 dans un test d'intégration après son merge.
