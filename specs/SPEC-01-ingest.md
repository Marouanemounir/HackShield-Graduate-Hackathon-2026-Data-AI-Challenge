# SPEC-01 — Ingestion et validation du dossier

| Champ | Valeur |
|---|---|
| Ticket | T-01 |
| Propriétaire | claude |
| Relecteur | codex |
| État | G1 |
| Critères de la grille visés | Fonctionnement (25) : « erreurs gérées » ; Évaluation (15) : perturbations « pièce supprimée », « fichier illisible » |

## 1. Contexte et objectif

Premier maillon de la chaîne (`ARCHITECTURE.md` : Validation). Il reçoit un dossier brut dans l'un des deux formats du kit, le normalise en `Claim` canonique (SPEC-00), retrouve la `Policy`, contrôle les pièces jointes et produit un `IngestResult` exploitable par l'orchestrateur. Il ne lit **pas** le contenu des pièces (rôle des spécialistes) : il vérifie leur présence, leur type et leur emplacement.

## 2. Hors périmètre

- Extraction du contenu des pièces (T-02, T-03, T-04).
- Décision et routage (T-08, T-09) : l'ingestion signale, elle ne décide pas.

## 3. Interfaces

Module `vericlaim.ingest`.

```python
class AttachmentCheck(ContractModel):
    path: str                      # tel que déclaré dans le dossier
    kind: AttachmentKind
    status: Literal["ok", "missing", "empty", "unsupported", "outside_root"]

class IngestResult(ContractModel):
    claim_id: str | None
    context: ClaimContext | None   # None seulement si le dossier est inexploitable
    attachments: list[AttachmentCheck]
    missing_documents: list[Literal["damage_image", "repair_document"]]
    errors: list[SpecialistError]  # états : invalid_input ou needs_human_review
    warnings: list[str]
    @property
    def usable(self) -> bool: ...  # context is not None

def ingest_claim(
    raw: Mapping[str, Any],
    base_dir: Path,
    policies: Mapping[str, Policy] | None = None,
    allowed_root: Path | None = None,   # défaut : base_dir.parent
) -> IngestResult: ...

def load_policies(path: Path) -> dict[str, Policy]: ...

def ingest_dataset(dataset_dir: Path) -> list[IngestResult]:
    """Lit <dataset_dir>/claims.json et <dataset_dir>/policies.json."""
```

Formats acceptés pour `raw` :

| Format | Reconnu par | Normalisation |
|---|---|---|
| A — `data/synthetic-dataset/claims.json` | `policy_id` à la racine | direct ; pièces jointes en chaînes |
| B — `data/sample-claim/claim.json` | objet `policy` imbriqué | `policy_id ← policy.policy_id` ; `estimated_amount_eur ← incident.estimated_amount_eur` ; pièces `{type, path}` → `path` (le `kind` est déduit de l'extension, le `type` déclaré est ignoré) ; `declared_at` conservé ; `incident.type` déduit si absent (REQ-10) ; si `domain` présent et ≠ `auto` → hors domaine |

Politique de police : la police est cherchée dans `policies` par `policy_id`. En format B, si elle n'y est pas, l'objet imbriqué est utilisé **seulement** s'il contient tous les champs de `Policy` ; sinon `policy=None` avec une erreur.

Pièces requises (constantes dans `vericlaim.config`) :
- `repair_document` (au moins une pièce `pdf` ou `text` présente) : requise pour tout dossier ;
- `damage_image` (au moins une pièce `image` présente) : requise si `incident.type` ∈ `{"collision", "vandalism", "glass", "theft_damage"}`.

Types d'incident auto connus (`vericlaim.config.AUTO_INCIDENT_TYPES`) : `collision`, `mechanical_failure`, `theft`, `theft_damage`, `glass`, `vandalism`, `fire`, `natural_event`.

## 4. Exigences (EARS)

- **REQ-1** : Quand un dossier au format A ou B est valide, l'ingestion doit produire un `ClaimContext` dont la `Claim` est canonique et la `Policy` retrouvée.
- **REQ-2** : Si le dossier ne peut pas être normalisé en `Claim` (champ obligatoire absent, date invalide, montant négatif), alors l'ingestion doit retourner `context=None` et une erreur `invalid_input` décrivant le champ, sans lever d'exception.
- **REQ-3** : Si la police est introuvable ou incomplète, alors l'ingestion doit retourner un contexte avec `policy=None` et une erreur `invalid_input` mentionnant le `policy_id`.
- **REQ-4** : Pour chaque pièce jointe, l'ingestion doit établir un statut : `missing` si le fichier n'existe pas, `empty` s'il fait 0 octet, `unsupported` si son type est `unknown`, `outside_root` si son chemin résolu sort de `allowed_root`, sinon `ok`. Chaque statut autre que `ok` produit une erreur `invalid_input` avec `source_ref` = chemin déclaré.
- **REQ-5** : Une pièce de statut autre que `ok` ne doit pas figurer dans `context.claim.attachments` ; le dossier reste exploitable.
- **REQ-6** : Si une pièce requise par le type d'incident manque (après REQ-5), alors l'ingestion doit l'ajouter à `missing_documents` et produire une erreur `needs_human_review` (clause C-03 : une pièce manquante ne prouve pas une fraude).
- **REQ-7** : Si `incident.type` n'appartient pas aux types auto connus, ou si `domain` ≠ `auto`, alors l'ingestion doit produire une erreur `needs_human_review` « hors domaine » tout en conservant le contexte.
- **REQ-8** : `ingest_dataset` doit traiter chaque dossier indépendamment : un dossier invalide ne doit pas empêcher le traitement des autres.
- **REQ-9** : L'ingestion ne doit jamais lire le contenu des pièces jointes au-delà de leur taille.
- **REQ-10** (classification) : Si `incident.type` est absent (cas du format B), alors l'ingestion doit le déduire de `incident.description` par mots-clés (`vericlaim.config.INCIDENT_TYPE_KEYWORDS`, premier type dont un mot-clé apparaît dans la description en minuscules et sans accents, ordre du dictionnaire) et ajouter l'avertissement `type d'incident déduit : <type>`. Si aucun mot-clé ne correspond, le type vaut `unknown` (donc hors domaine, REQ-7) et l'avertissement est `type d'incident déduit : unknown`.

## 5. Critères d'acceptation

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | `data/synthetic-dataset` | `ingest_dataset` | 4 résultats exploitables, chacun avec sa `Policy` (ids `POL-SYN-AUTO-00x`) | REQ-1, REQ-8 |
| AC-2 | `CLM-SYN-001` | ingestion | 2 pièces `ok` (`image`, `text`), `missing_documents == []`, aucune erreur | REQ-1, REQ-4 |
| AC-3 | `CLM-SYN-002` (image seule, collision) | ingestion | `missing_documents == ["repair_document"]`, une erreur `needs_human_review` | REQ-6 |
| AC-4 | `CLM-SYN-004` (devis seul, `mechanical_failure`) | ingestion | `missing_documents == []` (image non requise), aucune erreur | REQ-6 |
| AC-5 | `data/sample-claim/claim.json` (format B, police absente de `policies`, objet imbriqué incomplet) | ingestion avec `policies={}` | contexte exploitable, `claim.policy_id == "POL-SYN-001"`, `estimated_amount_eur == 1850`, `declared_at == 2026-11-18T09:30:00Z`, 4 pièces `ok` ; dans `IngestResult.attachments` **et** dans `context.claim.attachments`, les couples `(path, kind)` sont `damage-left-side.svg/image`, `damage-front-bumper.svg/image`, `damage-rear-view.svg/image`, `repair-estimate.txt/text` (kind déduit de l'extension, pas du `type` déclaré), `policy is None`, une erreur `invalid_input` citant `POL-SYN-001` | REQ-1, REQ-3 |
| AC-6 | `CLM-SYN-001` dont le devis pointe vers un fichier inexistant | ingestion | pièce `missing`, erreur `invalid_input` avec ce `source_ref`, la pièce est retirée de la `Claim`, `missing_documents == ["repair_document"]` et une erreur `needs_human_review` | REQ-4, REQ-5, REQ-6 |
| AC-7 | une image valide, une pièce vide (0 octet) et une pièce `.docx` | ingestion | dans `IngestResult.attachments`, les couples `(path, status)` sont exactement ceux des trois pièces avec `ok`, `empty` et `unsupported` ; une erreur `invalid_input` pour chacune des deux dernières ; contexte exploitable dont `claim.attachments` ne contient que l'image | REQ-4, REQ-5 |
| AC-8 | une pièce `../../../../etc/hosts` | ingestion | statut `outside_root`, erreur `invalid_input`, pièce exclue | REQ-4, REQ-5 |
| AC-9 | des dossiers sans `incident`, avec date `2026-13-45`, avec montant `-10` | ingestion | `context is None`, `usable is False`, une erreur `invalid_input` par dossier, aucune exception | REQ-2 |
| AC-10 | `CLM-SYN-001` avec `policy_id` inconnu | ingestion | contexte exploitable, `policy is None`, erreur `invalid_input` | REQ-3 |
| AC-11 | un incident de type `house_fire` ; un dossier format B avec `domain="home"` | ingestion | erreur `needs_human_review` contenant « hors domaine », contexte conservé | REQ-7 |
| AC-12 | un jeu de 3 dossiers dont le 2ᵉ invalide | `ingest_dataset` | 3 résultats dans l'ordre d'entrée, avec leurs `claim_id` respectifs ; le 1ᵉʳ et le 3ᵉ exploitables ; le 2ᵉ porte une erreur `invalid_input` | REQ-8 |
| AC-13 | une pièce existante | ingestion avec `Path.read_bytes`, `Path.read_text`, `Path.open` et `builtins.open` neutralisés pour les pièces jointes (monkeypatch qui lève) | ingestion réussie | REQ-9 |
| AC-15 | (a) un dossier format B dont l'objet `policy` imbriqué contient tous les champs de `Policy` et absent de `policies` ; (b) le même dossier avec une police de même `policy_id` mais de franchise différente fournie dans `policies` | ingestion | (a) `context.policy == Policy.model_validate(objet imbriqué)` (égalité complète), aucune erreur de police ; (b) `context.policy` est égale à la police fournie (égalité complète) | REQ-1, REQ-3 |
| AC-16 | une collision avec un devis valide et **sans image** | ingestion | contexte exploitable, `missing_documents == ["damage_image"]`, une erreur `needs_human_review` | REQ-6 |
| AC-14 | `data/sample-claim/claim.json` (sans `incident.type`, description « Choc lateral gauche lors d'une manoeuvre de stationnement. ») ; puis une variante dont la description est « Panne moteur sur autoroute » ; puis « Evenement inexplique » ; puis « Grêle sur le capot » ; puis « Choc contre le pare-brise » | ingestion avec `policies={}` | types `collision`, `mechanical_failure`, `unknown`, `natural_event` (accents retirés), `glass` (ordre du dictionnaire prioritaire sur l'ordre du texte) ; avertissement « type d'incident déduit » pour les deux premiers ; avertissement exact `type d'incident déduit : collision` (resp. `mechanical_failure`, `unknown`, `natural_event`, `glass`) ; pas d'erreur « hors domaine » sauf pour `unknown` ; pour le troisième, une erreur d'état `needs_human_review` contenant « hors domaine » | REQ-10, REQ-7 |

Les dossiers perturbés sont construits dans `tmp_path` par copie des fichiers du kit.

## 6. Cas d'erreur et états

| Situation | État | Effet aval |
|---|---|---|
| Dossier non normalisable | `invalid_input`, `context=None` | l'orchestrateur produit une décision `undetermined` / `human_review` sans appeler les spécialistes |
| Police introuvable / incomplète | `invalid_input` | spécialiste contrat sans police → revue humaine |
| Pièce manquante, vide, non supportée, hors racine | `invalid_input` par pièce | pièce ignorée ; peut déclencher REQ-6 |
| Pièce requise absente | `needs_human_review` | route `human_review`, citation C-03 |
| Hors domaine | `needs_human_review` | route `human_review` |

## 7. Métriques et seuils

- Taux de dossiers perturbés correctement signalés (pièce supprimée, vide, illisible, hors racine) : cible 100 %.
- Latence d'ingestion p95 < 50 ms par dossier.

## 8. Matrice de traçabilité (remplie en GREEN)

| AC | Test | Fichier de code | Statut |
|---|---|---|---|
| AC-1 | `tests/acceptance/test_ingest.py::test_ac1_dataset_four_usable_results_with_policy` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-2 | `tests/acceptance/test_ingest.py::test_ac2_clm_syn_001_two_ok_attachments_no_error` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-3 | `tests/acceptance/test_ingest.py::test_ac3_clm_syn_002_missing_repair_document_needs_review` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-4 | `tests/acceptance/test_ingest.py::test_ac4_clm_syn_004_image_not_required_for_mechanical_failure` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-5 | `tests/acceptance/test_ingest.py::test_ac5_format_b_sample_claim_policy_absent` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-6 | `tests/acceptance/test_ingest.py::test_ac6_missing_repair_file_removed_from_claim` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-7 | `tests/acceptance/test_ingest.py::test_ac7_empty_and_unsupported_attachments` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-8 | `tests/acceptance/test_ingest.py::test_ac8_path_outside_root_is_rejected` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-9 | `tests/acceptance/test_ingest.py::test_ac9_unnormalisable_claim_yields_invalid_input` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-10 | `tests/acceptance/test_ingest.py::test_ac10_unknown_policy_id` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-11 | `tests/acceptance/test_ingest.py::test_ac11_out_of_domain_incident_type_and_domain_home` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-12 | `tests/acceptance/test_ingest.py::test_ac12_dataset_isolation_invalid_claim_does_not_block_others` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-13 | `tests/acceptance/test_ingest.py::test_ac13_attachment_content_is_never_read` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-14 | `tests/acceptance/test_ingest.py::test_ac14_incident_type_inferred_when_absent` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-15 | `tests/acceptance/test_ingest.py::test_ac15_embedded_full_policy_used_and_policies_take_priority` | `src/vericlaim/ingest/__init__.py` | ✅ vert |
| AC-16 | `tests/acceptance/test_ingest.py::test_ac16_collision_with_estimate_but_no_image` | `src/vericlaim/ingest/__init__.py` | ✅ vert |

## 9. Questions ouvertes

- Un PDF illisible (corrompu mais non vide) est détecté par l'agent document (T-03), pas ici.
