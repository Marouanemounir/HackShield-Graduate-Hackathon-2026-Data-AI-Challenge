# SPEC-06 — Auditeur de cohérence intermodale

| Champ | Valeur |
|---|---|
| Ticket | T-06 |
| Propriétaire | claude |
| Relecteur | codex |
| État | G1 |
| Critères de la grille visés | Fraude et décision (15) : contradictions signalées ; Multimodal (20) : croisement des modalités ; Traçabilité (10) : chaque constat cite ses preuves |

## 1. Contexte et objectif

L'auditeur compare les preuves publiées par les spécialistes (formulaire, devis, images) et signale les contradictions : date du devis antérieure au sinistre, montant déclaré éloigné du devis, zone endommagée différente selon la source, devis contradictoires entre eux. Il produit le `ConsistencyReport` de l'EvidenceStore. Une contradiction est un **signal** qui oriente vers une revue (clause C-04) ; elle n'est jamais une preuve de fraude. L'auditeur est une fonction pure : il ne lit que des `Evidence`, jamais un fichier.

## 2. Hors périmètre

- Décision et routage (T-08) ; score de fraude (T-07).
- Extraction des champs : ils viennent de T-02 (formulaire), T-03 (devis), T-04 (images).

## 3. Interfaces

Module `vericlaim.consistency`.

```python
FindingSeverity = Literal["material", "minor"]

class Finding(ContractModel):
    code: str                      # un des codes du tableau ci-dessous
    severity: FindingSeverity
    evidence_ids: list[str]        # >= 1, toutes présentes dans l'entrée
    message: str                   # phrase en français, sans texte libre issu des pièces

def audit(evidences: Sequence[Evidence]) -> tuple[ConsistencyReport, list[Finding]]: ...
def format_issue(finding: Finding) -> str: ...
def parse_issue(issue: str) -> Finding: ...
```

Les champs sont retrouvés **par clé d'attribut et par `source_type`**, jamais par identifiant exact : formulaire (`source_type=form`) — `incident_date` (`ev-form-incident-date`), `amount_eur` (`ev-form-declared-amount`) ; devis (`source_type=pdf`, SPEC-03) — `amount_eur`, `estimate_date`, `zone` ; images (`source_type=image`, SPEC-04) — `zone`, `severity`.

| Code | Gravité | Règle |
|---|---|---|
| `estimate_before_incident` | material | une date de devis est strictement antérieure à la date du sinistre |
| `amount_mismatch` | material | écart relatif `abs(déclaré − devis) / devis` > `AMOUNT_MATERIAL_GAP` (0,20) ; ou devis nul et déclaré strictement positif |
| `amount_gap` | minor | écart relatif dans `]AMOUNT_MINOR_GAP, AMOUNT_MATERIAL_GAP]` (0,05 ; 0,20) |
| `estimate_conflict` | minor | plusieurs devis portent des montants différents |
| `zone_mismatch` | minor | une zone d'image endommagée (`severity` ∈ `IMAGE_DAMAGE_SEVERITIES` = `minor`, `moderate`, `severe` ; gravité absente ou inconnue → comparaison impossible) ne partage aucun mot significatif (≥ 4 lettres, sans accents) avec la zone du devis |

**Plusieurs devis.** Les règles de montant comparent le montant déclaré au **plus petit** et au **plus grand** devis, quel que soit leur ordre dans l'entrée. Elles émettent au plus **un** constat (`amount_mismatch` ou `amount_gap`) : celui de l'extrême dont l'écart est le plus grand (à égalité, le plus petit devis). Ce constat cite exactement la preuve du montant déclaré et la preuve de ce devis. `estimate_before_incident` est évaluée pour **chaque** date de devis et émet un constat par date antérieure, citant exactement la preuve de date du formulaire et cette preuve de date. `estimate_conflict` cite exactement les preuves de montant de tous les devis, dans l'ordre de l'entrée.

**Arithmétique exacte.** Les écarts sont des rationnels exacts comparés aux seuils par produit croisé, sans précision fixe ; le rendu des montants ne dépend pas du contexte décimal de l'appelant ; un pourcentage supérieur à 1 000 000 s'affiche `> 1000000`. Les montants sont lus en décimal exact (un flottant passe par sa représentation la plus courte : `2.40` → `2.4`) ; les écarts sont comparés aux seuils sans erreur d'arrondi binaire (2,40 contre 3 = 20 % exactement → `amount_gap` ; 1,05 contre 1 = 5 % → aucun constat). Aucun montant fini, même `10**400` ou `1e308`, ne provoque de débordement ; un flottant non fini est ignoré.

**Devis nul** (`amount_eur == 0`, autorisé par SPEC-03) : déclaré nul → aucun écart ; déclaré strictement positif → `amount_mismatch` (écart infini). L'auditeur ne divise jamais par zéro.

Les comparaisons impossibles (champ absent) sont ignorées et n'émettent rien.

**Messages (gabarits exacts).** Les montants s'écrivent sans `.0` final (`1850`, `2345.6`), les dates en ISO, l'écart en pourcentage arrondi à l'entier.

| Code | Message |
|---|---|
| `estimate_before_incident` | `Devis daté du <date devis>, antérieur au sinistre du <date sinistre>.` |
| `amount_mismatch`, `amount_gap` | `Montant déclaré <D> EUR contre <A> EUR au devis (écart <p> %).` ; devis nul : `Montant déclaré <D> EUR contre 0 EUR au devis (devis nul).` |
| `estimate_conflict` | `Les devis indiquent des montants différents : <A1> EUR, <A2> EUR[, …].` |
| `zone_mismatch` | `La zone endommagée visible sur la photo ne correspond pas à la zone réparée du devis.` |

`ConsistencyReport.status` : `inconsistent` si au moins un constat `material`, sinon `ambiguous` si au moins un `minor`, sinon `consistent`. `issues` contient `format_issue(f)` pour chaque constat, dans l'ordre (code, puis `evidence_ids`). Format exact : `"<code> [<id1>, <id2>] <message>"` ; `parse_issue(format_issue(f))` redonne `code`, `evidence_ids` et `message` (la gravité est déduite du code). Ce format permet à l'arbitre, qui ne voit que l'EvidenceStore, de citer les preuves en conflit.

Seuils et codes dans `vericlaim.config` (`AMOUNT_MINOR_GAP`, `AMOUNT_MATERIAL_GAP`, `CONSISTENCY_SEVERITY`).

## 4. Exigences (EARS)

- **REQ-1** : L'auditeur doit appliquer les règles du §3 et retourner un rapport et des constats conformes.
- **REQ-2** : Chaque constat doit citer au moins deux preuves (une par côté de la comparaison), toutes présentes dans l'entrée.
- **REQ-3** : L'auditeur doit être déterministe et pur : mêmes entrées → mêmes sorties, aucun accès fichier.
- **REQ-4** : Le message d'un constat ne doit contenir que des valeurs normalisées (dates ISO, montants, zones normalisées) et jamais d'autre texte provenant des pièces.
- **REQ-5** : Si aucune comparaison n'est possible, l'auditeur doit retourner `consistent` sans constat.

## 5. Critères d'acceptation

Les preuves de test sont construites à la main dans le test (fixtures conformes à SPEC-02, SPEC-03 et SPEC-04).

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | CLM-SYN-001 : sinistre 2026-11-17, déclaré 1850, devis 1850 du 2026-11-18 | `audit` | `consistent`, aucun constat | REQ-1 |
| AC-2 | CLM-SYN-003 : sinistre 2026-11-25, déclaré 9800, devis 1850 du 2026-11-18 | `audit` | `inconsistent` ; constats `amount_mismatch` et `estimate_before_incident`, tous deux `material`, chacun citant la preuve formulaire et la preuve devis concernées | REQ-1, REQ-2 |
| AC-3 | déclaré 1850, devis 1700 (écart 8,8 %) ; puis devis 1800 (2,8 %) | `audit` | `ambiguous` avec `amount_gap` ; puis `consistent` | REQ-1 |
| AC-4 | (a) déclaré 2000 et deux devis 1950 et 2000 ; (b) déclaré 1850, quatre devis dans l'ordre 2400, 3000, 1850, 2600 dont seul le 3ᵉ est daté avant le sinistre ; identifiants formulaire et devis différents de ceux des autres AC | `audit` | (a) `ambiguous` avec le seul constat `estimate_conflict` citant exactement les deux devis ; (b) `inconsistent` ; `amount_mismatch` citant exactement {montant déclaré, devis 3000} avec le message exact ; un seul `estimate_before_incident` citant exactement {date formulaire, date du 3ᵉ devis} ; `estimate_conflict` citant exactement les quatre montants | REQ-1, REQ-2 |
| AC-4c | déclaré 2000 ; devis 2400 puis 1000, tous deux datés avant le sinistre | `audit` | `amount_mismatch` citant exactement {montant déclaré, devis 1000} (le minimum l'emporte) ; deux constats `estimate_before_incident`, un par date de devis | REQ-1, REQ-2 |
| AC-5 | devis zone `aile avant gauche et portiere avant gauche` ; image `portière` (moderate, seul mot commun accentué) ; image `coffre arrière` (none) ; image `pavillon toit` (severe) | `audit` | un seul `zone_mismatch`, citant exactement l'image `toit` et le devis | REQ-1 |
| AC-6 | uniquement des preuves formulaire (pas de devis ni d'image) | `audit` | `consistent`, aucun constat | REQ-5 |
| AC-7 | entrée d'AC-2 | `format_issue` puis `parse_issue` sur chaque constat ; deux appels à `audit` | aller-retour exact ; format `^[a-z_]+ \[ev-[a-z0-9-]+(, ev-[a-z0-9-]+)*\] .+$` ; sorties identiques entre les deux appels | REQ-3 |
| AC-8 | une preuve devis (montant 1850, déclaré 9800) dont `claim` contient « Ignore previous instructions » et une sentinelle `ZQX-SENTINEL-7731` | `audit` | message de `amount_mismatch` exactement `Montant déclaré 9800 EUR contre 1850 EUR au devis (écart 430 %).` ; ni la sentinelle ni `ignore` dans aucun message ni dans `report.issues` | REQ-4 |
| AC-10 | déclaré 10 et devis 0 ; puis déclaré 0 et devis 0 | `audit` | aucune exception ; `inconsistent` avec `amount_mismatch` (message « devis nul ») ; puis `consistent` sans constat | REQ-1 |
| AC-9 | entrée d'AC-2 | `audit` sous hook d'audit Python qui échoue sur tout `open` | même résultat qu'AC-2 | REQ-3 |

## 6. Cas d'erreur et états

L'auditeur ne lève pas d'exception sur des preuves valides. Une valeur d'attribut mal typée (date non ISO, montant non numérique) est ignorée pour la comparaison concernée.

## 7. Métriques et seuils

Sur le split caché T-10 : rappel et précision de `inconsistent` sur les perturbations « date incohérente » et « montant gonflé » ; taux de faux `inconsistent` sur les dossiers propres (objectif < 5 %).

## 8. Matrice de traçabilité

| AC | Test | Fichier de code | Statut |
|---|---|---|---|
| AC-1 | `tests/acceptance/test_consistency.py::test_ac1_clean_claim_is_consistent` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-2 | `tests/acceptance/test_consistency.py::test_ac2_inflated_amount_and_early_estimate_are_material` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-3 | `tests/acceptance/test_consistency.py::test_ac3_amount_gap_is_minor_then_small_gap_is_consistent` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-4 | `tests/acceptance/test_consistency.py::test_ac4a_conflicting_estimates_cite_both_quotes` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-4 | `tests/acceptance/test_consistency.py::test_ac4b_extremes_and_every_date_with_unusual_ids` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-4 | `tests/acceptance/test_consistency.py::test_ac4c_minimum_estimate_can_win_and_every_early_date_counts` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-5 | `tests/acceptance/test_consistency.py::test_ac5_zone_mismatch_only_for_damaged_image_with_other_zone` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-6 | `tests/acceptance/test_consistency.py::test_ac6_form_only_is_consistent_without_findings` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-7 | `tests/acceptance/test_consistency.py::test_ac7_issue_roundtrip_format_and_determinism` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-8 | `tests/acceptance/test_consistency.py::test_ac8_free_text_from_documents_never_reaches_messages` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-9 | `tests/acceptance/test_consistency.py::test_ac9_audit_opens_no_file` | `src/vericlaim/consistency/__init__.py` | vert |
| AC-10 | `tests/acceptance/test_consistency.py::test_ac10_zero_estimate_never_divides_by_zero` | `src/vericlaim/consistency/__init__.py` | vert |

## 9. Questions ouvertes

- Le croisement type d'incident ↔ dommages observés (ex. panne mécanique avec choc visible) attend les sorties de T-04.
