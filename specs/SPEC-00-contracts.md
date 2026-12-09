# SPEC-00 — Socle et contrats partagés

| Champ | Valeur |
|---|---|
| Ticket | T-00 |
| Propriétaire | claude |
| Relecteur | codex |
| État | APPROVED (G1 codex r2) |
| Critères de la grille visés | Traçabilité (10), Code et documentation (10), Fonctionnement (25) |

## 1. Contexte et objectif

Tous les spécialistes (Claude et Codex) écrivent dans un même EvidenceStore typé, et l'arbitre ne lit que lui (`ARCHITECTURE.md`, frontière EvidenceStore). Ce ticket fige les **types partagés** dans `src/vericlaim/contracts/`, l'interface `Specialist`, et le socle (package, CLI, outillage). C'est le contrat entre les deux agents : toute modification ultérieure exige un ADR.

## 2. Hors périmètre

- Lecture des fichiers bruts et normalisation des deux formats de dossier (`data/sample-claim/claim.json` vs `data/synthetic-dataset/claims.json`) : T-01.
- Logique métier (décision, fraude, cohérence, RAG) : T-02 à T-09.
- Vérification qu'une citation existe **dans un EvidenceStore donné** : validateur de T-08. Ici, seuls la forme et les invariants internes sont contrôlés.

## 3. Interfaces

Module `vericlaim.contracts` (réexporte tout ce qui suit). Tous les modèles : Pydantic v2, `extra="forbid"`, `frozen=True`.

```python
class SourceType(StrEnum): FORM="form"; IMAGE="image"; PDF="pdf"; AUDIO="audio"; CONTRACT="contract"

class Evidence(BaseModel):
    evidence_id: str            # ^ev-[a-z0-9-]+$ et préfixe cohérent avec source_type
    source_type: SourceType
    source_ref: str | None = None
    claim: str                  # non vide
    confidence: float           # [0, 1]
    attributes: dict[str, Any] = {}

class FraudSignal(BaseModel):
    code: str                   # ex. "estimate_before_incident"
    description: str
    weight: float               # [0, 1]
    evidence_ids: list[str] = []

class FraudAssessment(BaseModel):
    score: float                # [0, 1]
    signals: list[str] = []     # forme imposée par le schéma JSON du kit
    details: list[FraudSignal] = []

class ConsistencyStatus(StrEnum): CONSISTENT="consistent"; AMBIGUOUS="ambiguous"; INCONSISTENT="inconsistent"

class ConsistencyReport(BaseModel):
    status: ConsistencyStatus
    issues: list[str] = []

class EvidenceStore(BaseModel):
    claim_id: str
    domain: Literal["auto"] = "auto"
    evidences: list[Evidence]
    fraud: FraudAssessment
    consistency: ConsistencyReport
    def get(self, evidence_id: str) -> Evidence | None: ...
    def has(self, evidence_id: str) -> bool: ...
    def ids(self) -> frozenset[str]: ...

class ErrorState(StrEnum):
    INVALID_INPUT="invalid_input"; LOW_QUALITY="low_quality"; EXTRACTION_FAILED="extraction_failed"
    CITATION_INVALID="citation_invalid"; NEEDS_HUMAN_REVIEW="needs_human_review"

class CoverageDecision(StrEnum): COVERED="covered"; NOT_COVERED="not_covered"; UNDETERMINED="undetermined"
class Route(StrEnum): AUTOMATIC="automatic"; HUMAN_REVIEW="human_review"; FRAUD_REVIEW="fraud_review"

class Decision(BaseModel):
    claim_id: str
    decision: CoverageDecision
    route: Route
    fraud_score: float                    # [0, 1]
    fraud_signals: list[str] = []
    eligible_amount_eur: float | None     # >= 0
    citations: list[str]                  # chaque élément : ^ev-[a-z0-9-]+$ ou ^C-\d{2}$
    confidence: float                     # [0, 1]
    needs_human_review: bool
    explanation: str
    error_states: list[ErrorState] = []

class Incident(BaseModel):
    date: date; type: str; description: str; location: str | None = None
class Attachment(BaseModel):
    path: str; kind: Literal["image", "pdf", "text", "audio", "unknown"]
class Claim(BaseModel):
    claim_id: str; policy_id: str; incident: Incident
    estimated_amount_eur: float; attachments: list[Attachment]
    reported_by: str | None = None; declared_at: datetime | None = None
class Policy(BaseModel):
    policy_id: str; product: str; effective_from: date; effective_to: date
    coverage: list[str]; deductible_eur: float

class SpecialistStatus(StrEnum):
    OK="ok"; LOW_QUALITY="low_quality"; EXTRACTION_FAILED="extraction_failed"; INVALID_INPUT="invalid_input"
class SpecialistError(BaseModel):
    state: ErrorState; message: str; source_ref: str | None = None
class SpecialistResult(BaseModel):
    agent: str; status: SpecialistStatus
    evidences: list[Evidence] = []; errors: list[SpecialistError] = []; duration_ms: float = 0.0
class ClaimContext(BaseModel):
    claim: Claim; policy: Policy | None; base_dir: Path

@runtime_checkable
class Specialist(Protocol):
    name: str
    async def run(self, ctx: ClaimContext) -> SpecialistResult: ...
```

Préfixes autorisés de `evidence_id` par source : `form → ev-form-` ; `image → ev-image-` ; `pdf → ev-pdf-` ; `audio → ev-audio-` ; `contract → ev-contract-` ou `ev-policy-` (le second est utilisé par `data/sample-claim/expected-evidence-store.json`).

Une pièce jointe fournie sous forme de chaîne est convertie en `Attachment`, avec `kind` déduit de l'extension : `.svg .png .jpg .jpeg .webp → image`, `.pdf → pdf`, `.txt .md → text`, `.wav .mp3 .m4a → audio`, sinon `unknown`.

## 4. Exigences (EARS)

- **REQ-1** : Le package `vericlaim` doit être importable sous Python 3.12 et exposer `__version__`.
- **REQ-2** : Le modèle `Evidence` doit rejeter un `evidence_id` hors motif, un préfixe incohérent avec `source_type`, une confiance hors [0, 1], une `claim` vide et tout champ inconnu.
- **REQ-3** : Si un EvidenceStore contient deux preuves de même `evidence_id`, alors sa construction doit échouer.
- **REQ-4** : L'EvidenceStore doit permettre de retrouver une preuve par identifiant (`get`, `has`, `ids`).
- **REQ-5** : La sérialisation JSON d'un EvidenceStore doit être valide pour `contracts/evidence-store.schema.json`, et `data/sample-claim/expected-evidence-store.json` doit se charger sans perte.
- **REQ-6** : Le modèle `Decision` doit accepter l'exemple de `RESULTS_EXPECTATIONS.md` et rejeter : une citation hors motif, `needs_human_review` incohérent avec `route` (vrai si et seulement si `route != automatic`), une décision `covered` sans `eligible_amount_eur`, un montant négatif, un score ou une confiance hors [0, 1].
- **REQ-7** : Les modèles `Claim` et `Policy` doivent charger les 4 dossiers de `data/synthetic-dataset/claims.json` et les 4 polices de `policies.json`, en convertissant les pièces jointes texte en `Attachment` typées.
- **REQ-8** : `SpecialistResult` doit refuser un statut `ok` accompagné d'erreurs, et un statut différent de `ok` sans aucune erreur.
- **REQ-9** : Tous les contrats doivent être immuables : une affectation d'attribut après construction doit échouer.
- **REQ-10** : `ErrorState` doit contenir exactement les 5 états de `ARCHITECTURE.md`.
- **REQ-11** : Une classe qui possède `name` et une méthode asynchrone `run(ctx)` doit être reconnue comme `Specialist` à l'exécution.
- **REQ-12** : Quand on exécute `python -m vericlaim.cli --version`, le programme doit afficher la version et retourner le code 0.

## 5. Critères d'acceptation

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | l'environnement uv | `import vericlaim` | `__version__ == "0.1.0"` | REQ-1 |
| AC-2 | des preuves invalides : id `EV-Form`, id `ev-image-x` avec source `form`, confiance 1.2, confiance -0.1, claim `""`, champ inconnu `foo` | construction de `Evidence` | `ValidationError` pour chacune | REQ-2 |
| AC-3 | une preuve `ev-policy-collision-coverage` de source `contract`, et `ev-contract-c-01` de source `contract` | construction | acceptées | REQ-2 |
| AC-4 | deux preuves de même id | construction d'`EvidenceStore` | `ValidationError` | REQ-3 |
| AC-5 | un store avec `ev-form-incident-date` | `get`, `has`, `ids` | la preuve, `True`, ensemble des ids ; `get("ev-absent")` → `None`, `has` → `False` | REQ-4 |
| AC-6 | `data/sample-claim/expected-evidence-store.json` | chargement puis `model_dump(mode="json")` | valide pour le schéma JSON du kit, et identique au fichier d'origine sur `claim_id`, ids, scores et statut | REQ-5 |
| AC-7 | l'exemple JSON de `RESULTS_EXPECTATIONS.md` | construction de `Decision` | acceptée | REQ-6 |
| AC-8 | variantes invalides de cet exemple : citation `evidence-1`, `route=human_review` avec `needs_human_review=false`, `route=automatic` avec `needs_human_review=true`, `covered` avec montant `None`, montant `-1`, `fraud_score=1.5`, `confidence=-0.2` | construction | `ValidationError` pour chacune | REQ-6 |
| AC-9 | `claims.json` et `policies.json` du jeu synthétique | chargement en `Claim` / `Policy` | 4 + 4 objets ; `CLM-SYN-001` a 2 pièces de kinds `image` et `text` ; `CLM-SYN-004` a `incident.type == "mechanical_failure"` | REQ-7 |
| AC-10 | `SpecialistResult(status=ok, errors=[…])` et `SpecialistResult(status=low_quality, errors=[])` | construction | `ValidationError` pour les deux ; `status=low_quality` avec une erreur `low_quality` est accepté | REQ-8 |
| AC-11 | une instance d'`Evidence`, d'`EvidenceStore` et de `Decision` | affectation d'un attribut | `ValidationError` | REQ-9 |
| AC-12 | l'énumération `ErrorState` | lecture des valeurs | exactement `{invalid_input, low_quality, extraction_failed, citation_invalid, needs_human_review}` | REQ-10 |
| AC-13 | une classe factice avec `name` et `async def run(ctx)` qui retourne un `SpecialistResult` | `isinstance(obj, Specialist)` puis `await obj.run(ctx)` | `True`, et le résultat est un `SpecialistResult` | REQ-11 |
| AC-14 | le package installé | `python -m vericlaim.cli --version` en sous-processus | code 0 et sortie contenant `0.1.0` | REQ-12 |

## 6. Cas d'erreur et états

| Situation | Effet |
|---|---|
| Sortie de spécialiste ou de LLM mal formée | `ValidationError` levée à la frontière ; l'orchestrateur (T-09) la convertit en `extraction_failed` |
| Identifiant de preuve dupliqué | `ValidationError` : un store ambigu n'est jamais construit |
| Citation de forme invalide dans une décision | `ValidationError` ; l'existence dans le store est vérifiée en T-08 (`citation_invalid`) |
| Mutation d'une collection imbriquée d'un contrat | `TypeError` (`FrozenList` / `FrozenDict`) ; un contournement délibéré par les méthodes de `list`/`dict` reste possible en Python |

**Invariant d'intégrité (revue G2 codex r2)** : l'arbitre ne reçoit jamais l'objet EvidenceStore en mémoire, mais un instantané JSON revalidé (`EvidenceStore.model_validate_json(store.model_dump_json())`). Une altération après validation est donc soit rejetée, soit sans effet sur la décision. À tester dans SPEC-08.

## 7. Métriques et seuils

- Nombre d'erreurs de schéma par agent et par dossier (compté par le banc T-10 à partir des `ValidationError`).
- 100 % des EvidenceStore produits par le pipeline valident le schéma JSON du kit.

## 8. Matrice de traçabilité (remplie en GREEN)

| AC | Test | Fichier de code | Statut |
|---|---|---|---|
| AC-1 | `test_ac1_package_exposes_version` | src/vericlaim/__init__.py | vert |
| AC-2 | `test_ac2_evidence_rejects_invalid[6 cas]` | contracts/evidence.py `Evidence` | vert |
| AC-3 | `test_ac3_contract_evidence_prefixes_accepted[2 cas]` | contracts/evidence.py `EVIDENCE_PREFIXES` | vert |
| AC-4 | `test_ac4_store_rejects_duplicate_evidence_ids` | contracts/evidence.py `EvidenceStore._unique_ids` | vert |
| AC-5 | `test_ac5_store_lookup_get_has_ids` | contracts/evidence.py `get/has/ids` | vert |
| AC-6 | `test_ac6_sample_store_roundtrips_and_validates_schema` | contracts/evidence.py `_omit_missing_source_ref` | vert |
| AC-7 | `test_ac7_decision_accepts_results_expectations_example` | contracts/decision.py `Decision` | vert |
| AC-8 | `test_ac8_decision_rejects_invalid[7 cas]` | contracts/decision.py `Decision._invariants`, `Citation` | vert |
| AC-9 | `test_ac9_synthetic_claims_and_policies_load` | contracts/claim.py `Attachment._from_plain_path` | vert |
| AC-10 | `test_ac10_specialist_result_status_errors_consistency` | contracts/specialist.py `_status_matches_errors` | vert |
| AC-11 | `test_ac11_contracts_are_immutable` | contracts/_base.py `ContractModel` | vert |
| AC-12 | `test_ac12_error_state_has_exactly_five_values` | contracts/decision.py `ErrorState` | vert |
| AC-13 | `test_ac13_specialist_protocol_runtime_check` | contracts/specialist.py `Specialist` | vert |
| AC-14 | `test_ac14_cli_version_prints_version_and_exits_0 (test_cli.py)` | src/vericlaim/cli.py | vert |

## 9. Questions ouvertes

- Faut-il un champ `trace_id` commun dès maintenant ? Proposition : non, il sera ajouté en T-09 par ADR si nécessaire.
