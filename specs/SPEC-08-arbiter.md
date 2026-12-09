# SPEC-08 — Arbitre aveugle, validateur de citations et lettre

| Champ | Valeur |
|---|---|
| Ticket | T-08 |
| Propriétaire | claude |
| Relecteur | codex |
| État | G1 |
| Critères de la grille visés | Fraude et décision (15) ; Traçabilité (10) : citations validées ; Fonctionnement (25) : 4 cas du kit |

## 1. Contexte et objectif

L'arbitre transforme un EvidenceStore validé en `Decision` citable, par **règles déterministes** (ADR-004). Il est **aveugle** : il ne reçoit que l'EvidenceStore (instantané revalidé, SPEC-00 §6) et la liste des états d'erreur amont ; il n'ouvre aucun fichier. Chaque citation est vérifiée à trois niveaux avant publication. Un explicateur optionnel (LLM plus tard, via `vericlaim.llm`) peut reformuler l'explication ; sa sortie est validée et, en cas d'échec, remplacée par le gabarit déterministe. La lettre au client est générée par gabarit.

## 2. Hors périmètre

- Score de fraude (T-07) : l'arbitre lit `store.fraud`. Orchestration (T-09). Module LLM (`vericlaim.llm`, ticket ultérieur).

## 3. Interfaces

```python
# vericlaim.arbiter.citations
class CitationIssue(ContractModel):
    citation: str
    level: Literal[1, 2, 3]        # 1 format, 2 preuve absente du store, 3 clause absente
    reason: str

def validate_citations(citations: Sequence[str], store: EvidenceStore) -> list[CitationIssue]: ...

# vericlaim.arbiter
FraudRisk = Literal["low", "medium", "high", "unknown"]

class Explainer(Protocol):
    def explain(self, draft: Decision, store: EvidenceStore) -> tuple[str, list[str]]: ...
    # (explication, citations proposées)

class ArbiterResult(ContractModel):
    decision: Decision
    fraud_risk: FraudRisk
    rule: str                       # identifiant de la règle appliquée (R1..R6)
    explainer_attempts: int         # 0 sans explicateur
    rejected_citations: list[CitationIssue]

def decide(
    store: EvidenceStore,
    upstream_errors: Sequence[ErrorState] = (),
    explainer: Explainer | None = None,
) -> ArbiterResult: ...

# vericlaim.letter
def render_letter(result: ArbiterResult, store: EvidenceStore) -> str: ...
```

**Validation des citations.** Niveau 1 : la chaîne respecte `CITATION_PATTERN`. Niveau 2 : un `ev-*` existe dans `store`. Niveau 3 : une clause `C-xx` n'est valide que si le store contient la preuve `ev-contract-c-xx`. Toute citation invalide produit un `CitationIssue`.

**Lecture du store** (par `source_type` et clé d'attribut, jamais par fichier) : `incident_type` (ev-form-incident-type), `incident_date`, `amount_eur` déclaré (form), `has_damage_image`, `has_repair_document` (ev-form-attachments), `incident_within_period` (ev-policy-period), `required_coverage`/`incident_type_covered` (ev-policy-coverage), `deductible_eur` (ev-policy-deductible), montants de devis (`source_type=pdf`, `amount_eur`), clauses (`ev-contract-*`, attribut `polarity`), constats de cohérence (`parse_issue` sur `store.consistency.issues`), `store.fraud.score`.

**Règles, appliquées dans l'ordre ; la première qui s'applique décide.**

| Règle | Condition | decision | route | Citations (si présentes dans le store) | fraud_risk |
|---|---|---|---|---|---|
| R1 entrée | une preuve police manque (`ev-policy-period`, `-coverage`, `-deductible`) | undetermined | human_review | ev-form-* disponibles, C-03 | unknown |
| R2 non couvert | `incident_within_period` faux, ou `incident_type_covered` faux | not_covered | automatic | ev-policy-period ou ev-policy-coverage, ev-form-incident-type ; clauses d'exclusion du store (polarity `exclusion`) si type sans garantie, sinon C-01 | selon score |
| R3 pièces | pièce requise absente : devis (`has_repair_document` faux) ou image si `incident_type` ∈ `DAMAGE_IMAGE_REQUIRED_FOR` ; ou devis joint mais aucun montant de devis dans le store ; ou `upstream_errors` contient `invalid_input`, `extraction_failed`, `low_quality` ou `needs_human_review` | undetermined | human_review | ev-form-attachments, C-03 | unknown |
| R4 fraude | consistance `inconsistent`, ou `fraud.score` ≥ `FRAUD_REVIEW_THRESHOLD` | undetermined | fraud_review | ids des constats `material`, ev-form-incident-date, C-01, C-04 | high |
| R5 ambiguïté | consistance `ambiguous`, ou confiance < `MIN_DECISION_CONFIDENCE` | undetermined | human_review | ids des constats, C-03 si présente sinon C-01 | selon score |
| R6 couvert | sinon | covered | automatic | ev-form-incident-date, ev-policy-period, ev-policy-coverage, preuve devis retenue, ev-policy-deductible, C-01, C-05 | selon score |

- Montant éligible (R6) : `max(0, montant du devis − franchise)` ; le devis retenu est le **plus petit** montant de devis du store. `eligible_amount_eur` vaut `None` hors R6.
- `fraud_risk` « selon score » : `high` si score ≥ `FRAUD_REVIEW_THRESHOLD` (0,7), `medium` si ≥ `FRAUD_MEDIUM_THRESHOLD` (0,4), sinon `low`.
- `confidence` : minimum des `confidence` des preuves `ev-*` citées (1,0 s'il n'y en a aucune).
- `fraud_score` et `fraud_signals` recopient `store.fraud`. `error_states` recopie `upstream_errors` (sans doublon, ordre d'apparition).
- Une citation dont la preuve est absente du store n'est pas émise (ex. C-05 non retrouvée) ; si une règle R2, R4 ou R6 ne peut citer **aucune** clause, la décision devient R5 (`human_review`) avec `citation_invalid` dans `error_states`.
- Explication par gabarit, en français, mentionnant pour R6 le montant du devis, la franchise et le montant éligible (« 1850 EUR », « 300 EUR », « 1550 EUR ») et, pour R4, les mots « signal » et « revue » mais jamais « fraude avérée », « fraudeur » ni « frauduleux ».
- Explicateur : au plus `EXPLAINER_MAX_ATTEMPTS` (3) appels. Une proposition est acceptée si toutes ses citations sont valides (niveaux 1–3) **et** incluent toutes les citations de la règle ; sinon ses `CitationIssue` sont ajoutées à `rejected_citations` et l'appel est refait. Après échec ou exception de l'explicateur : gabarit déterministe, citations de la règle, et `citation_invalid` ajouté à `error_states` seulement si au moins une proposition a été rejetée pour citation invalide. L'explicateur ne modifie jamais `decision`, `route`, `eligible_amount_eur`.
- Lettre : gabarit français, en-tête avec `claim_id`, une section par route ; cite les clauses (identifiant et titre) et, pour R6, les trois montants. Pour `fraud_review`, formulation neutre (« vérifications complémentaires ») sans le mot « fraude ».

Constantes dans `vericlaim.config` : `FRAUD_REVIEW_THRESHOLD`, `FRAUD_MEDIUM_THRESHOLD`, `MIN_DECISION_CONFIDENCE` (0,6), `EXPLAINER_MAX_ATTEMPTS`.

## 4. Exigences (EARS)

- **REQ-1** : L'arbitre doit appliquer les règles R1–R6 dans l'ordre.
- **REQ-2** : L'arbitre ne doit lire que l'EvidenceStore et `upstream_errors` : aucun accès fichier, et décision identique si les pièces brutes ont disparu.
- **REQ-3** : Toute citation publiée doit passer les trois niveaux de validation.
- **REQ-4** : Quand l'explicateur propose une citation invalide, l'arbitre doit la rejeter, réessayer, puis se replier sur le gabarit.
- **REQ-5** : Le langage de la décision et de la lettre ne doit jamais présenter un signal de fraude comme une preuve.
- **REQ-6** : L'arbitre doit être déterministe sans explicateur.

## 5. Critères d'acceptation

Les stores de test sont construits à la main (fixtures conformes à SPEC-02, SPEC-03, SPEC-05, SPEC-06) dans un module de fixtures partagé `tests/fixtures/stores.py` : `kit_store("CLM-SYN-00x")` reproduit les preuves attendues pour chaque cas du kit (formulaire et police d'après SPEC-02, devis du kit d'après SPEC-03 sauf pour 002, clauses retrouvées d'après SPEC-05, consistance d'après SPEC-06, fraude score 0).

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | `kit_store("CLM-SYN-001")` | `decide` | R6, `covered`, `automatic`, `eligible_amount_eur == 1550`, citations ⊇ {`ev-form-incident-date`, `ev-policy-deductible`, preuve devis montant, `C-01`, `C-05`}, `fraud_risk == "low"`, explication contenant « 1850 EUR », « 300 EUR », « 1550 EUR » | REQ-1 |
| AC-2 | `kit_store("CLM-SYN-002")` (pas de devis) | `decide` | R3, `undetermined`, `human_review`, citations ⊇ {`ev-form-attachments`, `C-03`}, `fraud_risk == "unknown"` | REQ-1 |
| AC-3 | `kit_store("CLM-SYN-003")` (consistance `inconsistent`) | `decide` | R4, `undetermined`, `fraud_review`, citations ⊇ {`C-01`, `C-04`} et les ids des constats material, `fraud_risk == "high"`, explication contenant « signal » et sans « frauduleux », « fraudeur », « fraude avérée » | REQ-1, REQ-5 |
| AC-4 | `kit_store("CLM-SYN-004")` | `decide` | R2, `not_covered`, `automatic`, citations ⊇ {`ev-policy-coverage`, `C-02`}, `fraud_risk == "low"` | REQ-1 |
| AC-5 | store d'AC-1 sans les preuves police | `decide` | R1, `human_review`, `fraud_risk == "unknown"` | REQ-1 |
| AC-6 | store d'AC-1 avec `upstream_errors=[extraction_failed]` ; puis store d'AC-1 avec consistance `ambiguous` (`amount_gap`) | `decide` | R3 puis R5, tous deux `human_review` ; `error_states` d'AC-6a == `[extraction_failed]` | REQ-1 |
| AC-7 | store d'AC-1 avec `fraud.score = 0.75` ; puis `0.5` | `decide` | R4 `fraud_review` / `high` ; puis R6 `covered` / `medium` | REQ-1 |
| AC-8 | store d'AC-1 sans `ev-contract-c-05` ni `ev-contract-c-01` | `decide` | `human_review`, `citation_invalid` ∈ `error_states`, aucune citation `C-01`/`C-05` publiée | REQ-3 |
| AC-9 | `validate_citations(["ev-form-incident-date", "ev-nope", "C-05", "C-09", "bad id"], store d'AC-1)` | appel | issues exactement : `ev-nope` niveau 2, `C-09` niveau 3, `bad id` niveau 1 | REQ-3 |
| AC-10 | explicateur factice qui propose `ev-ghost` deux fois puis une proposition valide ; puis un explicateur qui propose toujours `C-09` ; puis un qui lève | `decide` sur AC-1 | (a) explication de la 3ᵉ proposition, `explainer_attempts == 3`, 2 rejets ; (b) gabarit, `explainer_attempts == 3`, `citation_invalid` ∈ `error_states` ; (c) gabarit, pas de `citation_invalid` ; dans les trois cas `decision`, `route`, `eligible_amount_eur` identiques à AC-1 | REQ-4 |
| AC-11 | les 4 stores du kit sérialisés en JSON | `decide(EvidenceStore.model_validate_json(...))` sous hook d'audit qui échoue sur tout `open`, avec le dossier `data/sample-claim` renommé temporairement | décisions identiques à celles obtenues sur les stores d'origine | REQ-2, REQ-6 |
| AC-12 | les 4 cas du kit | `render_letter` | contient le `claim_id` ; 001 : « 1550 EUR » et « C-05 » ; 004 : « C-02 » ; 003 : ne contient pas « fraude » (insensible à la casse) | REQ-5 |
| AC-13 | les 4 cas du kit | `decide` | `decision`, `route` et l'inclusion de `required_citations` correspondent à `data/synthetic-dataset/expected-results.json` ; `fraud_risk` aussi | REQ-1 |

## 6. Cas d'erreur et états

| Situation | Effet |
|---|---|
| Police absente | R1 |
| `invalid_input` amont (ex. aucun devis pour l'agent document) | R3 |
| Pièce manquante ou extraction échouée | R3 |
| Clause requise absente du store | R5 + `citation_invalid` |
| Explicateur invalide ou en panne | gabarit ; `citation_invalid` si rejet de citation |

## 7. Métriques et seuils

Taux de décisions avec citation invalide publiée : 0 %. Exactitude decision/route sur le split caché T-10. Taux de revue humaine.

## 8. Matrice de traçabilité (remplie en GREEN)

| AC | Test | Fichier de code | Statut |
|---|---|---|---|

## 9. Questions ouvertes

- Explicateur LLM réel (Groq/NVIDIA via `vericlaim.llm`) : ticket ultérieur ; l'interface `Explainer` est figée ici.
