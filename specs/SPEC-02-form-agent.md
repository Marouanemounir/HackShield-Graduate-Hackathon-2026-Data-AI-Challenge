# SPEC-02 — Agent formulaire et police

| Champ | Valeur |
|---|---|
| Ticket | T-02 |
| Propriétaire | claude |
| Relecteur | codex |
| État | G1 |
| Critères de la grille visés | Multimodal (20) : modalité « formulaire » ; Traçabilité (10) : preuves citables ; Fraude et décision (15) : faits de couverture |

## 1. Contexte et objectif

Spécialiste déterministe qui transforme le formulaire de déclaration et la police en **preuves atomiques citables** dans l'EvidenceStore. L'arbitre (T-08), qui ne voit jamais `claims.json` ni `policies.json`, s'appuiera uniquement sur ces preuves pour : la période de garantie, la couverture du type d'incident, la franchise, le montant déclaré et l'inventaire des pièces.

## 2. Hors périmètre

- Décision de couverture (T-08) : l'agent constate des faits (« le type `collision` correspond à la garantie `collision_damage`, présente dans la police »), il ne décide pas.
- Comparaison avec le devis ou les images (T-06).

## 3. Interfaces

```python
class FormSpecialist:                       # implémente Specialist (SPEC-00)
    name = "form"
    async def run(self, ctx: ClaimContext) -> SpecialistResult: ...
```

Correspondance type d'incident → garantie (`vericlaim.config.INCIDENT_COVERAGE`) :

| incident.type | garantie requise |
|---|---|
| `collision` | `collision_damage` |
| `vandalism` | `collision_damage` |
| `theft`, `theft_damage` | `theft` |
| `glass` | `glass` |
| `mechanical_failure`, `fire`, `natural_event` | aucune (`None`) |

Preuves produites (toutes `confidence = 1.0` car lues directement). `source_ref` est **exactement** : `claim#/incident/date`, `claim#/incident/type`, `claim#/estimated_amount_eur`, `claim#/attachments`, `claim#/declared_at`, `policy:<policy_id>#effective_dates`, `policy:<policy_id>#coverage`, `policy:<policy_id>#deductible_eur`. Les clés d'`attributes` sont exactement celles du tableau (aucune clé supplémentaire). `declared_at` est la valeur ISO 8601 complète (date, heure et fuseau) ; une valeur sans fuseau est interprétée comme UTC (les formulaires du kit sont en UTC, suffixe `Z`) et sérialisée avec `+00:00`.

Phrase exacte de `ev-policy-coverage` : couverte → `La police {policy_id} contient la garantie {required}, requise pour un incident de type {type}.` ; type sans garantie correspondante → `La police {policy_id} ne contient pas la garantie requise pour un incident de type {type} : aucune garantie ne correspond à ce type.` ; garantie absente de la police → `La police {policy_id} ne contient pas la garantie {required} requise pour un incident de type {type}.`

Phrase exacte de `ev-policy-period` : `L'incident du {date} survient pendant la période de garantie de la police {policy_id} ({effective_from} au {effective_to}).` si l'incident est dans la période, sinon la même phrase avec `en dehors de la période` à la place de `pendant la période`.

| evidence_id | source_type | attributes (clés exactes) | Condition |
|---|---|---|---|
| `ev-form-incident-date` | form | `incident_date` (ISO) | toujours |
| `ev-form-incident-type` | form | `incident_type`, `description` | toujours |
| `ev-form-declared-amount` | form | `amount_eur` (float) | toujours |
| `ev-form-attachments` | form | `n_image`, `n_document`, `n_audio`, `has_damage_image`, `has_repair_document` | toujours (pièces déjà filtrées par T-01) |
| `ev-form-declared-at` | form | `declared_at` (ISO), `reporting_delay_days` (int) | si `declared_at` présent |
| `ev-policy-period` | contract | `effective_from`, `effective_to`, `incident_within_period` (bool), `days_since_policy_start` (int) | si police |
| `ev-policy-coverage` | contract | `coverage` (liste), `required_coverage` (str ou None), `incident_type_covered` (bool) | si police |
| `ev-policy-deductible` | contract | `deductible_eur` (float) | si police |

`incident_type_covered` est vrai si et seulement si `required_coverage` n'est pas `None` et figure dans `coverage`.
`reporting_delay_days` = nombre de jours entre `incident.date` et la date de `declared_at`.
`days_since_policy_start` = nombre de jours entre `effective_from` et `incident.date`.

Le texte `claim` de chaque preuve est une phrase française autonome qui reprend la valeur (ex. « La police POL-SYN-AUTO-004 ne contient pas la garantie requise pour un incident de type mechanical_failure. »).

## 4. Exigences (EARS)

- **REQ-1** : L'agent doit produire les preuves du tableau §3 avec exactement ces identifiants et ces clés d'attributs.
- **REQ-2** : L'agent doit être déterministe : deux exécutions sur le même contexte produisent des résultats égaux (hors `duration_ms`).
- **REQ-3** : Si `ctx.policy` est `None`, alors l'agent doit produire les seules preuves `ev-form-*`, avec le statut `invalid_input` et une erreur qui mentionne le `policy_id`.
- **REQ-4** : Quand l'incident est hors de la période `[effective_from, effective_to]` (bornes incluses), `incident_within_period` doit être faux et la phrase doit le dire.
- **REQ-5** : L'agent ne doit lire aucun fichier : il n'utilise que `ctx.claim` et `ctx.policy`.
- **REQ-6** : Toutes les preuves produites doivent être valides selon SPEC-00 et pouvoir être rassemblées dans un `EvidenceStore` sans doublon.

## 5. Critères d'acceptation

Les contextes sont construits avec `vericlaim.ingest.ingest_dataset` (T-01) ou directement avec les contrats.

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | `CLM-SYN-001` | `run` | statut `ok` ; les 7 preuves sans `ev-form-declared-at` ; `incident_date="2026-11-17"`, `amount_eur=1850.0`, `has_damage_image` et `has_repair_document` vrais | REQ-1 |
| AC-2 | `CLM-SYN-001` | `run` | `ev-policy-period.incident_within_period` vrai ; `ev-policy-coverage` : `required_coverage="collision_damage"`, `incident_type_covered` vrai ; `ev-policy-deductible.deductible_eur=300.0` | REQ-1 |
| AC-3 | `CLM-SYN-004` | `run` | `required_coverage is None`, `incident_type_covered` faux ; la phrase de `ev-policy-coverage` est exactement celle du §3 (type sans garantie correspondante) | REQ-1 |
| AC-4 | `CLM-SYN-003` | `run` | `days_since_policy_start == 177`, `deductible_eur == 750.0` | REQ-1 |
| AC-5 | `CLM-SYN-002` | `run` | `has_repair_document` faux, `n_image == 1` | REQ-1 |
| AC-6 | `CLM-SYN-001` avec incident au `2025-12-31`, `2026-01-01`, `2026-12-31`, `2027-01-05` | `run` | `incident_within_period` = faux, vrai, vrai, faux (bornes incluses) ; la phrase est **exactement** celle du §3 | REQ-4 |
| AC-13 | une collision avec une police qui ne contient que `glass` | `run` | `required_coverage == "collision_damage"`, `incident_type_covered` faux | REQ-1 |
| AC-14 | les preuves de `CLM-SYN-001` | lecture | `source_ref` et ensembles de clés d'`attributes` exactement ceux du §3 pour chaque preuve | REQ-1 |
| AC-7 | un contexte avec `policy=None` et sans `declared_at` ; puis le même avec `declared_at` | `run` | statut `invalid_input`, une erreur `invalid_input` citant le `policy_id`, aucune preuve `ev-policy-*` ; ensemble des ids exactement égal aux 4 ids `ev-form-*` de base sans date de déclaration, plus `ev-form-declared-at` avec | REQ-3 |
| AC-15 | un contexte avec `declared_at = 2026-11-20T08:00:00` (sans fuseau) | `run` | `attributes["declared_at"] == "2026-11-20T08:00:00+00:00"`, `reporting_delay_days == 3` | REQ-1 |
| AC-8 | un contexte avec `declared_at = 2026-11-20T08:00:00Z` et incident au `2026-11-17` | `run` | `reporting_delay_days == 3`, `datetime.fromisoformat(attributes["declared_at"])` égal à l'instant fourni (UTC), `source_ref == "claim#/declared_at"`, clés exactement `{declared_at, reporting_delay_days}`, `confidence == 1.0` | REQ-1 |
| AC-9 | `CLM-SYN-001` | deux `run` successifs | résultats égaux champ par champ hors `duration_ms` (y compris `agent`, `status`, ordre des preuves) | REQ-2 |
| AC-10 | des contextes construits **avant** le contrôle, `base_dir` inexistant | `run` sous un hook d'audit Python (`sys.addaudithook`, armé seulement pendant `run`) qui échoue sur tout événement `open` ; en plus, neutralisation de `builtins.open`, `io.open`, `os.open` et des méthodes de lecture de `Path` | mêmes assertions qu'AC-1 (dont `has_damage_image` et `has_repair_document` vrais) | REQ-5 |
| AC-11 | les 4 cas synthétiques | `run` puis `EvidenceStore(evidences=…, fraud=…, consistency=…)` | construction réussie, `model_dump(mode="json")` valide pour `contracts/evidence-store.schema.json` | REQ-6 |
| AC-12 | une instance de `FormSpecialist` | `isinstance(obj, Specialist)` | vrai | SPEC-00 |

## 6. Cas d'erreur et états

| Situation | État | Effet aval |
|---|---|---|
| Police absente | `invalid_input` | l'arbitre ne peut pas établir la couverture → `undetermined` / revue humaine |
| Type d'incident sans garantie correspondante | `ok`, `incident_type_covered=false` | l'arbitre cherche une exclusion contractuelle (C-02) |

## 7. Métriques et seuils

- Exact match des attributs extraits sur le split de test : cible 100 % (lecture structurée).
- Latence p95 < 5 ms par dossier.

## 8. Matrice de traçabilité (remplie en GREEN)

| AC | Test | Fichier de code | Statut |
|---|---|---|---|
| AC-1 | `tests/acceptance/test_form_agent.py::test_ac1_clm001_produces_seven_form_and_policy_evidences` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-2 | `tests/acceptance/test_form_agent.py::test_ac2_clm001_policy_period_coverage_deductible` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-3 | `tests/acceptance/test_form_agent.py::test_ac3_clm004_mechanical_failure_not_covered` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-4 | `tests/acceptance/test_form_agent.py::test_ac4_clm003_days_since_policy_start_and_deductible` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-5 | `tests/acceptance/test_form_agent.py::test_ac5_clm002_has_no_repair_document` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-6 | `tests/acceptance/test_form_agent.py::test_ac6_period_boundary_is_inclusive` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-7 | `tests/acceptance/test_form_agent.py::test_ac7_missing_policy_gives_invalid_input_with_policy_id` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-8 | `tests/acceptance/test_form_agent.py::test_ac8_reporting_delay_days` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-9 | `tests/acceptance/test_form_agent.py::test_ac9_two_runs_are_equal_and_ordered` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-10 | `tests/acceptance/test_form_agent.py::test_ac10_no_file_access_during_run` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-11 | `tests/acceptance/test_form_agent.py::test_ac11_evidences_build_a_schema_valid_store` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-12 | `tests/acceptance/test_form_agent.py::test_ac12_form_specialist_satisfies_specialist_protocol` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-13 | `tests/acceptance/test_form_agent.py::test_ac13_collision_with_glass_only_policy_is_not_covered` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-14 | `tests/acceptance/test_form_agent.py::test_ac14_source_refs_and_attribute_keys_are_exact` | `src/vericlaim/agents/form.py` | ✅ vert |
| AC-15 | `tests/acceptance/test_form_agent.py::test_ac15_naive_declared_at_is_interpreted_as_utc` | `src/vericlaim/agents/form.py` | ✅ vert |

## 9. Questions ouvertes

Aucune.
