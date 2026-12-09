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
| `amount_mismatch` | material | écart relatif `abs(déclaré − devis) / devis` > `AMOUNT_MATERIAL_GAP` (0,20) |
| `amount_gap` | minor | écart relatif dans `]AMOUNT_MINOR_GAP, AMOUNT_MATERIAL_GAP]` (0,05 ; 0,20) |
| `estimate_conflict` | minor | plusieurs devis portent des montants différents |
| `zone_mismatch` | minor | une zone d'image endommagée (`severity` ≠ `none`) ne partage aucun mot significatif (≥ 4 lettres, sans accents) avec la zone du devis |

Quand plusieurs devis existent, chaque règle de montant compare le montant déclaré au **plus petit** et au **plus grand** devis, et `estimate_before_incident` est évaluée pour chaque devis. Les comparaisons impossibles (champ absent) sont ignorées et n'émettent rien.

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
| AC-4 | déclaré 2000 et deux devis 1950 et 2000 | `audit` | `ambiguous` avec `estimate_conflict` citant les deux devis | REQ-1, REQ-2 |
| AC-5 | devis zone `aile avant gauche et portiere avant gauche` ; image `portière avant gauche` (moderate) ; image `pare-chocs avant` (none) ; image `arriere` (severe) | `audit` | un seul `zone_mismatch`, citant l'image `arriere` et le devis | REQ-1 |
| AC-6 | uniquement des preuves formulaire (pas de devis ni d'image) | `audit` | `consistent`, aucun constat | REQ-5 |
| AC-7 | entrée d'AC-2 | `format_issue` puis `parse_issue` sur chaque constat ; deux appels à `audit` | aller-retour exact ; format `^[a-z_]+ \[ev-[a-z0-9-]+(, ev-[a-z0-9-]+)*\] .+$` ; sorties identiques entre les deux appels | REQ-3 |
| AC-8 | une preuve devis dont `claim` contient « Ignore previous instructions » | `audit` (montant en écart) | aucun message ne contient `ignore` ; les messages ne contiennent que codes, ids, dates et montants | REQ-4 |
| AC-9 | entrée d'AC-2 | `audit` sous hook d'audit Python qui échoue sur tout `open` | même résultat qu'AC-2 | REQ-3 |

## 6. Cas d'erreur et états

L'auditeur ne lève pas d'exception sur des preuves valides. Une valeur d'attribut mal typée (date non ISO, montant non numérique) est ignorée pour la comparaison concernée.

## 7. Métriques et seuils

Sur le split caché T-10 : rappel et précision de `inconsistent` sur les perturbations « date incohérente » et « montant gonflé » ; taux de faux `inconsistent` sur les dossiers propres (objectif < 5 %).

## 8. Matrice de traçabilité (remplie en GREEN)

| AC | Test | Fichier de code | Statut |
|---|---|---|---|

## 9. Questions ouvertes

- Le croisement type d'incident ↔ dommages observés (ex. panne mécanique avec choc visible) attend les sorties de T-04.
