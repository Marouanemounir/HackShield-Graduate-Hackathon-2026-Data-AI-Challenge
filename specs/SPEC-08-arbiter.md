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

**Lecture du store** (par `source_type` et clé d'attribut, jamais par fichier) : `incident_type` (ev-form-incident-type), `incident_date`, `amount_eur` déclaré (form), `has_damage_image`, `has_repair_document` (ev-form-attachments), `incident_within_period` (ev-policy-period), `required_coverage`/`incident_type_covered` (ev-policy-coverage), `deductible_eur` (ev-policy-deductible), montants de devis (`source_type=pdf`, `amount_eur`), clauses (`ev-contract-*`, attribut `polarity`), constats de cohérence (`parse_issue` sur `store.consistency.issues`), `store.fraud.score`. Les preuves de devis sont retrouvées par `source_type=pdf` et clé, quel que soit leur identifiant (SPEC-03 : `ev-pdf-estimate-*`, `ev-pdf-estimate-<n>-*`).

**Montants utilisables.** Un montant (devis `amount_eur`, franchise `deductible_eur`) n'est utilisé que s'il est un nombre non booléen, fini une fois converti, et ≥ 0 ; sinon il est ignoré, sans exception (`10**400`, `"indisponible"`). Un devis sans montant utilisable compte comme « aucun montant de devis » (R3) ; une franchise inutilisable rend la police inexploitable (R1). La lettre relit ces mêmes montants depuis les preuves citées par R6, jamais en les recalculant.

**Validation avant choix.** Les citations candidates d'une règle passent les trois niveaux **avant** que la règle soit retenue et avant le rendu du texte : une clause non publiable (ex. `C-123`) ne compte pas comme la clause de la règle, qui bascule alors en R5 avec `citation_invalid`.

**Constat illisible.** `ConsistencyReport.issues` est une liste de chaînes libres au niveau du contrat. Une entrée que `parse_issue` rejette est **ignorée** : elle n'est ni citée, ni recopiée dans l'explication, et elle ne lève pas d'exception. Le statut du rapport (`inconsistent`, `ambiguous`) reste pris en compte ; seuls les identifiants des constats lisibles sont cités.

**Règles, appliquées dans l'ordre ; la première qui s'applique décide.**

| Règle | Condition | decision | route | Citations (si présentes dans le store) | fraud_risk |
|---|---|---|---|---|---|
| R1 entrée | une preuve police manque (`ev-policy-period`, `-coverage`, `-deductible`) | undetermined | human_review | ev-form-* disponibles, C-03 | unknown |
| R2 non couvert | `incident_within_period` faux, ou `incident_type_covered` faux | not_covered | automatic | ev-policy-period ou ev-policy-coverage, ev-form-incident-type ; clauses d'exclusion du store (polarity `exclusion`) si type sans garantie, sinon C-01 | selon score |
| R3 pièces | pièce requise absente : devis (`has_repair_document` faux) ou image si `incident_type` ∈ `DAMAGE_IMAGE_REQUIRED_FOR` ; ou devis joint mais aucun montant de devis dans le store ; ou `upstream_errors` contient `invalid_input`, `extraction_failed`, `low_quality` ou `needs_human_review` | undetermined | human_review | ev-form-attachments, C-03 | unknown |
| R4 fraude | consistance `inconsistent`, ou `fraud.score` ≥ `FRAUD_REVIEW_THRESHOLD` | undetermined | fraud_review | ids des constats `material`, ev-form-incident-date, C-01, C-04 | high |
| R5 ambiguïté | consistance `ambiguous`, ou confiance de déclenchement < `MIN_DECISION_CONFIDENCE` | undetermined | human_review | ambiguïté : ids des constats ; confiance : preuves `ev-*` sous le seuil ; puis C-03 si présente sinon C-01 | selon score |
| R6 couvert | sinon | covered | automatic | ev-form-incident-date, ev-policy-period, ev-policy-coverage, preuve devis retenue, ev-policy-deductible, C-01, C-05 | selon score |

- Montant éligible (R6) : `max(0, montant du devis − franchise)` ; le devis retenu est le **plus petit** montant de devis du store. `eligible_amount_eur` vaut `None` hors R6.
- `fraud_risk` « selon score » : `high` si score ≥ `FRAUD_REVIEW_THRESHOLD` (0,7), `medium` si ≥ `FRAUD_MEDIUM_THRESHOLD` (0,4), sinon `low`.
- **Confiance de déclenchement de R5** : minimum des `confidence` des preuves `ev-*` que R6 citerait. Si elle est < `MIN_DECISION_CONFIDENCE` (0,6), R5 s'applique et cite les preuves de R6 dont la confiance est sous le seuil. À 0,60 exactement, R6 s'applique.
- `confidence` publiée : minimum des `confidence` des preuves `ev-*` citées par la décision (1,0 s'il n'y en a aucune). Pour R5 déclenchée par la confiance, elle vaut donc la confiance de déclenchement.
- `fraud_score` et `fraud_signals` recopient `store.fraud`. `error_states` recopie `upstream_errors` (sans doublon, ordre d'apparition).
- Une citation dont la preuve est absente du store n'est pas émise (ex. C-05 non retrouvée) ; si une règle R2, R4 ou R6 ne peut citer **aucune** clause, la décision devient R5 (`human_review`) avec `citation_invalid` dans `error_states`.
- Explication par gabarit, en français, mentionnant pour R6 le montant du devis, la franchise et le montant éligible (« 1850 EUR », « 300 EUR », « 1550 EUR »).
- **Gabarit R4 (exact, imposé).** Avec au moins un constat `material` lisible : `Les pièces présentent des contradictions (<codes>). Ce signal justifie une revue approfondie ; il n'est pas, à lui seul, une preuve et aucune conclusion n'est tirée avant cette revue.` où `<codes>` liste les codes `material` distincts, séparés par `, `, dans l'ordre de `issues`. Sinon : `Le contrôle de cohérence ou le score de risque a levé un signal. Ce signal justifie une revue approfondie ; il n'est pas, à lui seul, une preuve et aucune conclusion n'est tirée avant cette revue.`
- **Route `fraud_review` : l'explicateur n'est jamais appelé** (`explainer_attempts == 0`) et le gabarit R4 est toujours publié. Aucun texte libre, même aux citations valides, ne peut donc présenter le signal comme une preuve (REQ-5).
- **Garde de neutralité (toutes routes).** Une explication proposée qui contient, sans distinction de casse ni d'accents, un terme de `EXPLANATION_FORBIDDEN_TERMS` (`vericlaim.config` : `fraud`, `tromp`, `mensong`, `malhonn`, `suspect`, `preuve de`) est rejetée comme une proposition invalide : l'appel est refait, puis repli sur le gabarit. Ce rejet n'ajoute pas `citation_invalid` (aucune citation n'est en cause).
- **Texte libre seulement sans signal.** Une proposition n'est publiable que si le store ne porte **aucun** signal de fraude (`fraud.score == 0`, `signals` et `details` vides) et `fraud_risk == "low"` ; avec un risque `medium`, `high` ou `unknown`, elle est rejetée (sans `citation_invalid`) et le gabarit est publié. Un score ne peut donc jamais être transformé en conclusion par l'explicateur.
- **Réponse mal formée.** Une réponse qui n'est pas un couple `(str, liste de str)` est rejetée comme une proposition invalide (nouvel appel, puis gabarit), sans `citation_invalid` et sans exception.
- Explicateur (autres routes) : au plus `EXPLAINER_MAX_ATTEMPTS` (3) appels. Une proposition est acceptée si son texte est non vide et passe la garde de neutralité, et si toutes ses citations sont valides (niveaux 1–3) **et** incluent toutes les citations de la règle ; sinon ses `CitationIssue` sont ajoutées à `rejected_citations` et l'appel est refait. Après échec ou exception de l'explicateur : gabarit déterministe, citations de la règle, et `citation_invalid` ajouté à `error_states` seulement si au moins une proposition a été rejetée pour citation invalide. L'explicateur ne modifie jamais `decision`, `route`, `eligible_amount_eur`.
- Lettre : gabarit français, en-tête avec `claim_id`, une section par route ; cite les clauses (identifiant et titre) et, pour R6, les trois montants. Les titres de clause sont imprimés s'ils passent la garde de neutralité (même normalisation casse et accents que l'explicateur), sinon l'identifiant seul. Pour `fraud_review`, formulation neutre (« vérifications complémentaires ») sans les mots « fraude », « preuve », « suspect » ni « tromperie ».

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
| AC-3 | `kit_store("CLM-SYN-003")` (consistance `inconsistent`) | `decide` sans explicateur, puis avec un explicateur qui propose « Le signal est une preuve de tromperie. » et les citations de la règle | R4, `undetermined`, `fraud_review`, citations ⊇ {`C-01`, `C-04`} et les ids des constats material, `fraud_risk == "high"` ; explication **égale** au gabarit R4 (codes `amount_mismatch, estimate_before_incident`) dans les deux cas ; avec explicateur : `explainer_attempts == 0` | REQ-1, REQ-5 |
| AC-4 | `kit_store("CLM-SYN-004")` | `decide` | R2, `not_covered`, `automatic`, citations ⊇ {`ev-policy-coverage`, `C-02`}, `fraud_risk == "low"` | REQ-1 |
| AC-5 | store d'AC-1 sans les preuves police | `decide` | R1, `human_review`, `fraud_risk == "unknown"` | REQ-1 |
| AC-6 | store d'AC-1 avec `upstream_errors=[extraction_failed]` ; puis store d'AC-1 avec consistance `ambiguous` (`amount_gap`) | `decide` | R3 puis R5, tous deux `human_review` ; `error_states` d'AC-6a == `[extraction_failed]` | REQ-1 |
| AC-7 | store d'AC-1 avec `fraud.score = 0.75` ; puis `0.5` | `decide` | R4 `fraud_review` / `high`, explication égale au gabarit R4 sans constat ; puis R6 `covered` / `medium` | REQ-1 |
| AC-8 | store d'AC-1 sans `ev-contract-c-05` ni `ev-contract-c-01` | `decide` | `human_review`, `citation_invalid` ∈ `error_states`, aucune citation `C-01`/`C-05` publiée | REQ-3 |
| AC-9 | `validate_citations(["ev-form-incident-date", "ev-nope", "C-05", "C-09", "bad id"], store d'AC-1)` | appel | issues exactement : `ev-nope` niveau 2, `C-09` niveau 3, `bad id` niveau 1 | REQ-3 |
| AC-10 | explicateur factice qui propose `ev-ghost` deux fois puis une proposition valide ; puis un explicateur qui propose toujours `C-09` ; puis un qui lève | `decide` sur AC-1 | (a) explication de la 3ᵉ proposition, `explainer_attempts == 3`, 2 rejets ; (b) gabarit, `explainer_attempts == 3`, `citation_invalid` ∈ `error_states` ; (c) gabarit, pas de `citation_invalid` ; dans les trois cas `decision`, `route`, `eligible_amount_eur` identiques à AC-1, et les citations publiées passent `validate_citations` sans issue et incluent celles de la règle | REQ-3, REQ-4 |
| AC-11 | les 4 stores du kit construits et sérialisés en JSON **avant** d'armer le hook | sous hook d'audit armé : `decide` sur les stores d'origine (référence), puis renommage temporaire de `data/sample-claim` et `decide(EvidenceStore.model_validate_json(...))` | aucun `open` pendant **tous** les appels à `decide` ; décisions identiques entre référence et instantanés | REQ-2, REQ-6 |
| AC-12 | les 4 cas du kit | `render_letter` | contient le `claim_id` ; 001 : « 1550 EUR » et « C-05 » ; 004 : « C-02 » ; 003 : contient « vérifications complémentaires » et aucun de « fraude », « preuve », « suspect », « tromperie » (insensible à la casse) | REQ-5 |
| AC-13 | les 4 cas du kit | `decide` | `decision`, `route` et l'inclusion de `required_citations` correspondent à `data/synthetic-dataset/expected-results.json` ; `fraud_risk` aussi ; `validate_citations(decision.citations, store) == []` | REQ-1, REQ-3 |
| AC-17 | store d'AC-1 avec `fraud.score = 0.5` (R6) et l'explicateur accusateur d'AC-3 (citations valides de la règle) | `decide` | R6 `covered` ; `explainer_attempts == 3` ; explication égale au gabarit ; aucun terme interdit publié ; pas de `citation_invalid` | REQ-5 |
| AC-14 | store d'AC-1 dont les preuves de devis sont remplacées par deux devis aux identifiants SPEC-03 de rang 1 (2400 EUR) et de rang 2 (1850 EUR) | `decide` | R6 ; `eligible_amount_eur == 1550` ; cite `ev-pdf-estimate-2-amount` et pas `ev-pdf-estimate-amount` | REQ-1 |
| AC-15 | store d'AC-1 avec consistance `inconsistent` et `issues == ["texte sans format ev-ghost"]` | `decide` | aucune exception ; R4 ; explication égale au gabarit R4 sans constat ; `ev-ghost` non cité ; citations valides | REQ-1, REQ-3 |
| AC-16 | store d'AC-1 où la preuve du montant de devis a `confidence` 0,59 ; puis 0,60 | `decide` | R5, `human_review`, cite `ev-pdf-estimate-amount` et C-03, `confidence == 0.59` ; puis R6 | REQ-1 |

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

## 8. Matrice de traçabilité

| AC | Test | Fichier de code | Statut |
|---|---|---|---|
| AC-1 | `tests/acceptance/test_arbiter.py::test_ac1_covered_case_applies_r6` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-2 | `tests/acceptance/test_arbiter.py::test_ac2_missing_quote_applies_r3` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-3 | `tests/acceptance/test_arbiter.py::test_ac3_inconsistent_case_applies_r4_with_neutral_language` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-4 | `tests/acceptance/test_arbiter.py::test_ac4_uncovered_incident_applies_r2` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-5 | `tests/acceptance/test_arbiter.py::test_ac5_missing_policy_evidence_applies_r1` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-6 | `tests/acceptance/test_arbiter.py::test_ac6_upstream_error_then_ambiguity` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-7 | `tests/acceptance/test_arbiter.py::test_ac7_fraud_score_thresholds` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-8 | `tests/acceptance/test_arbiter.py::test_ac8_missing_required_clauses_degrade_to_human_review` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-9 | `tests/acceptance/test_arbiter.py::test_ac9_validate_citations_levels` | `src/vericlaim/arbiter/citations.py` | vert |
| AC-10 | `tests/acceptance/test_arbiter.py::test_ac10_explainer_validation_and_fallback` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-11 | `tests/acceptance/test_arbiter.py::test_ac11_blind_to_files_and_deterministic` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-12 | `tests/acceptance/test_arbiter.py::test_ac12_letter_content` | `src/vericlaim/letter/__init__.py` | vert |
| AC-13 | `tests/acceptance/test_arbiter.py::test_ac13_matches_expected_results` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-14 | `tests/acceptance/test_arbiter.py::test_ac14_quotes_found_by_source_and_key_not_by_id` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-15 | `tests/acceptance/test_arbiter.py::test_ac15_unparseable_issue_is_ignored` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-16 | `tests/acceptance/test_arbiter.py::test_ac16_low_confidence_quote_triggers_r5` | `src/vericlaim/arbiter/__init__.py` | vert |
| AC-17 | `tests/acceptance/test_arbiter.py::test_ac17_neutrality_guard_applies_on_every_route` | `src/vericlaim/arbiter/__init__.py` | vert |

## 9. Questions ouvertes

- Explicateur LLM réel (Groq/NVIDIA via `vericlaim.llm`) : ticket ultérieur ; l'interface `Explainer` est figée ici.
