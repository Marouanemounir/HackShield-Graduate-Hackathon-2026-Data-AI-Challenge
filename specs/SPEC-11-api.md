# SPEC-11 — API HTTP (FastAPI) du pipeline et de la revue humaine

| Champ | Valeur |
|---|---|
| Ticket | T-11 (partie API ; la partie UI Streamlit `ui/` reste à Codex) |
| Propriétaire | claude |
| Relecteur | codex |
| État | G1 |
| Critères de la grille visés | Fonctionnement (25) : les 4 cas de bout en bout par HTTP, erreurs gérées, sorties structurées ; Traçabilité (10) : preuves, trace, citations et revues humaines consultables et horodatées ; Démo (5) : socle de l'UI ; Code (10) : API typée, testée, sans état global |

## 1. Contexte et objectif

L'API expose le pipeline déterministe de SPEC-09 (`Pipeline.process`) à l'UI Streamlit (Codex) et à la démonstration : dépôt d'un dossier (formulaire + pièces), consultation de l'issue (décision, preuves, trace, lettre), file de revue humaine et enregistrement d'une revue humaine citée. Elle **ne contient aucune logique métier** : la validation du contenu du dossier reste à l'ingestion (SPEC-01), la décision à l'arbitre (SPEC-08). L'API ne contrôle que ce qui relève du transport HTTP et de la sécurité du stockage (taille, type de fichier, noms, identifiants, forme des requêtes). Tout ce qu'elle sert est relu depuis le disque, ce qui rend chaque soumission rejouable et auditable (`ARCHITECTURE.md` : décision ou revue humaine, traçabilité).

## 2. Hors périmètre

- L'UI Streamlit (`ui/`, Codex) : elle consomme cette API en HTTP/JSON (contrat au §10).
- Toute règle de décision, de cohérence, de fraude ou de validation de dossier : SPEC-01, SPEC-06, SPEC-07, SPEC-08, SPEC-09.
- L'authentification, les rôles et le chiffrement : prototype local, à lier à `127.0.0.1` uniquement (§9).
- Le téléchargement des pièces stockées : aucune route ne sert une pièce (aucun SVG, HTML ou PDF n'est jamais renvoyé).
- Le déploiement multi-processus : un seul worker uvicorn (§9).
- Toute modification de `src/vericlaim/contracts/` : aucun type partagé n'est ajouté, donc aucun ADR.

## 3. Interfaces

### 3.1 Module et lancement

Paquet `vericlaim.api` :

| Fichier | Contenu |
|---|---|
| `src/vericlaim/api/__init__.py` | réexporte `create_app`, `ApiSettings` |
| `src/vericlaim/api/models.py` | `ApiSettings` et les modèles de vue HTTP (§3.3) |
| `src/vericlaim/api/app.py` | `create_app`, routes, gestionnaires d'erreurs, journalisation |
| `src/vericlaim/api/storage.py` | stockage disque des soumissions, assainissement des noms (§3.6, §3.7) |

```python
def create_app(settings: ApiSettings | None = None, pipeline: Pipeline | None = None) -> FastAPI: ...
```

Lancement : `uv run uvicorn vericlaim.api:create_app --factory` (hôte par défaut d'uvicorn : `127.0.0.1:8000`).

- **Aucun état global** : tout ce dont les routes ont besoin (réglages, pipeline, index du contrat, polices, verrou de revue) est construit dans `create_app` et rangé dans `app.state`. Deux applications créées dans le même processus sont indépendantes.
- `settings` par défaut : `ApiSettings()`. `runs_dir` est résolu en chemin absolu (`resolve()`) et créé s'il n'existe pas (`parents=True`).
- Index du contrat : `ContractIndex.from_markdown(settings.contract_path)`, construit **toujours** par `create_app` (il sert aussi à valider les citations de revue, §3.8). Pipeline par défaut : `Pipeline(index)` (spécialistes par défaut de SPEC-09).
- Polices : `load_policies(settings.policies_path)`, chargées une fois à la création.
- Un fichier de contrat ou de polices absent ou invalide fait **échouer `create_app`** (exception levée au démarrage, pas une erreur HTTP plus tard).
- `/openapi.json` reste exposé (contrat lisible par Codex) ; `/docs` (Swagger UI) reste actif pour la démonstration ; `/redoc` est désactivé. Ces pages ne servent jamais de contenu soumis.

### 3.2 Réglages (`vericlaim.config`)

Nouvelles constantes, documentées dans `src/vericlaim/config.py` (section « SPEC-11 API »). Les chemins sont calculés depuis l'emplacement de `config.py` (`Path(__file__).resolve().parents[2]` = racine du dépôt), **jamais** depuis le répertoire courant.

| Constante | Valeur |
|---|---|
| `REPO_ROOT` | racine du dépôt (dérivée de `config.py`) |
| `API_RUNS_DIR` | `REPO_ROOT / ".runs"` (déjà dans `.gitignore`) |
| `API_POLICIES_PATH` | `REPO_ROOT / "data/synthetic-dataset/policies.json"` |
| `API_CONTRACT_PATH` | `REPO_ROOT / "data/synthetic-dataset/contracts/auto-policy-synthetic.md"` |
| `API_MAX_ATTACHMENT_BYTES` | `10 * 1024 * 1024` (10 Mio par pièce) |
| `API_MAX_ATTACHMENTS` | `10` |
| `API_MAX_FORM_BYTES` | `64 * 1024` (64 Kio, octets UTF-8 du champ `form`) |
| `API_MAX_FILENAME_LENGTH` | `80` |
| `API_ALLOWED_EXTENSIONS` | `frozenset({".svg", ".png", ".jpg", ".jpeg", ".webp", ".pdf", ".txt", ".md"})` (pas d'audio : aucun spécialiste audio) |
| `API_CLAIM_ID_PATTERN` | `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$` |
| `API_REVIEWER_PATTERN` | `^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$` |
| `API_REVIEW_RATIONALE_MIN` / `_MAX` | `10` / `2000` caractères |
| `API_REVIEW_MAX_CITATIONS` | `20` |

### 3.3 Modèles (`vericlaim.api.models`)

Réutilisation stricte des contrats (`Decision`, `EvidenceStore`, `SpecialistError`, `CoverageDecision`, `Route`, `ErrorState`, `Citation`), de `FraudRisk` (`vericlaim.arbiter`) et de `ClaimOutcome` / `StepTrace` (`vericlaim.orchestrator`). Les modèles ci-dessous sont des **modèles de vue HTTP** propres à l'API, pas des contrats partagés : sous-classes de `ContractModel` (`extra="forbid"`, `frozen=True`), ils vivent dans `vericlaim/api/models.py` et rien n'est ajouté à `contracts/`.

```python
class ApiSettings(ContractModel):
    runs_dir: Path = API_RUNS_DIR
    policies_path: Path = API_POLICIES_PATH
    contract_path: Path = API_CONTRACT_PATH
    max_attachment_bytes: int = Field(default=API_MAX_ATTACHMENT_BYTES, gt=0)
    max_attachments: int = Field(default=API_MAX_ATTACHMENTS, gt=0)
    max_form_bytes: int = Field(default=API_MAX_FORM_BYTES, gt=0)
    allowed_extensions: frozenset[str] = API_ALLOWED_EXTENSIONS
    # validateur : chaque extension commence par "." et est en minuscules

class Health(ContractModel):
    status: Literal["ok"]
    version: str                                  # vericlaim.__version__

class HumanReviewRequest(ContractModel):
    reviewer: str                                 # motif API_REVIEWER_PATTERN
    decision: CoverageDecision
    eligible_amount_eur: float | None = None      # fini, >= 0 ; obligatoire si covered, null sinon
    rationale: str                                # 10..2000 caractères, au moins 10 non blancs après strip()
    citations: list[Citation]                     # 1..20 éléments, sans doublon

class HumanReview(HumanReviewRequest):
    review_id: str                                # "rev-001", "rev-002"… par dossier, ordre d'enregistrement
    claim_id: str
    reviewed_at: datetime                         # UTC (tz-aware), fixé par le serveur

class ClaimSummary(ContractModel):
    claim_id: str
    submitted_at: datetime
    decision: CoverageDecision
    route: Route
    fraud_risk: FraudRisk
    rule: str
    needs_human_review: bool
    human_reviews: int                            # nombre de revues enregistrées

class ClaimDetail(ContractModel):
    claim_id: str
    submitted_at: datetime                        # UTC, fixé par le serveur
    attachments: list[str]                        # noms assainis stockés, ordre d'envoi
    outcome: ClaimOutcome                         # issue automatique, jamais modifiée
    human_reviews: list[HumanReview]              # ordre d'enregistrement

class EvidenceView(ContractModel):
    claim_id: str
    store: EvidenceStore | None                   # None pour R0

class TraceView(ContractModel):
    claim_id: str
    trace: list[StepTrace]
    specialist_errors: list[SpecialistError]

class LetterView(ContractModel):
    claim_id: str
    letter: str

class ReviewQueueItem(ContractModel):
    claim_id: str
    submitted_at: datetime
    route: Route                                  # human_review ou fraud_review (validateur : jamais automatic)
    rule: str
    error_states: list[ErrorState]                # = outcome.decision.error_states
    fraud_signals: list[str]                      # = outcome.decision.fraud_signals (des signaux, pas des preuves)
    fraud_risk: FraudRisk

class ApiError(ContractModel):
    error: str                                    # code stable (§3.9)
    message: str                                  # texte lisible, en français
    error_state: ErrorState | None = None
    fields: list[str] = []
```

`HumanReview` est construit par le serveur : un client qui envoie `review_id`, `claim_id` ou `reviewed_at` dans le corps reçoit 422 (`extra="forbid"` de `HumanReviewRequest`). Toutes les dates sont en UTC avec fuseau explicite, sérialisées en ISO 8601.

### 3.4 Routes

Toutes les réponses, succès comme erreurs, sont en `application/json`.

| Méthode | Chemin | Entrée | Succès | Erreurs possibles |
|---|---|---|---|---|
| GET | `/health` | — | 200 `Health` | — |
| POST | `/claims` | multipart : `form` (texte JSON), `files` (0..N fichiers) | 201 `ClaimDetail` + en-tête `Location: /claims/{claim_id}` | 422, 413, 415, 409, 500 |
| GET | `/claims` | — | 200 `list[ClaimSummary]` | — |
| GET | `/claims/{claim_id}` | — | 200 `ClaimDetail` | 404 |
| GET | `/claims/{claim_id}/evidence` | — | 200 `EvidenceView` | 404 |
| GET | `/claims/{claim_id}/trace` | — | 200 `TraceView` | 404 |
| GET | `/claims/{claim_id}/letter` | — | 200 `LetterView` | 404 |
| GET | `/review-queue` | — | 200 `list[ReviewQueueItem]` | — |
| POST | `/claims/{claim_id}/review` | JSON `HumanReviewRequest` | 201 `HumanReview` | 404, 409, 422 |

- **Ordre de soumission** (listes) : `submitted_at` croissant, puis `claim_id`.
- `GET /review-queue` : dossiers dont `outcome.decision.route` est `human_review` ou `fraud_review` **et** qui n'ont encore aucune revue humaine, en ordre de soumission.
- Une route inconnue donne 404 `not_found` ; une méthode non permise, 405 `method_not_allowed` ; toujours au format `ApiError`.

### 3.5 Soumission `POST /claims`

**Entrée.** Corps `multipart/form-data` avec exactement deux noms de partie admis : `form` (partie texte, une seule fois) et `files` (parties fichier, 0 à `max_attachments`). `form` contient le formulaire du dossier, au format A (ligne de `data/synthetic-dataset/claims.json`) ou B (`data/sample-claim/claim.json`) ; l'API ne l'interprète pas au-delà de ce qui suit. Le `Content-Type` déclaré par le client pour une partie fichier est ignoré (non fiable) : seuls l'extension et la signature du contenu comptent.

**Contrôles, dans cet ordre ; le premier qui échoue détermine la réponse :**

1. Lecture du multipart : corps non multipart ou illisible, partie de nom inconnu, `form` envoyé comme fichier ou en double, plus de `max_attachments` fichiers → 422 `invalid_input`. `form` de plus de `max_form_bytes` octets UTF-8 → 413 `payload_too_large`.
2. `form` absent, JSON non décodable (y compris imbrication excessive), constante non standard (`NaN`, `Infinity`, `-Infinity`), ou JSON qui n'est pas un objet → 422 `invalid_input`, `fields == ["form"]`.
3. Identifiant : si `claim_id` est une chaîne non vide, elle doit respecter `API_CLAIM_ID_PATTERN`, sinon 422 `invalid_input`, `fields == ["claim_id"]` (ex. `../evil`, `a/b`, `a.b`, 65 caractères). Si `claim_id` est absent, `null`, vide ou n'est pas une chaîne, le serveur tire `SANS-ID-<12 hexadécimaux minuscules aléatoires>` (`secrets.token_hex(6)`) et le passe comme `fallback_id` ; le formulaire n'est pas modifié (le pipeline rend alors R0, puisque `Claim` exige `claim_id`).
4. Noms des fichiers (§3.7), dans l'ordre d'envoi : nom inexploitable après assainissement → 422 `invalid_input`, `fields == ["files[<i>]"]` (indice 0-based) ; extension hors `allowed_extensions` → 415 `unsupported_media_type`, `fields == ["files[<i>]"]`.
5. Réservation : création exclusive de `<runs_dir>/<claim_id>/` (`mkdir` sans `exist_ok`). Si le dossier existe déjà → 409 `claim_exists` ; **rien n'est modifié ni supprimé** dans le dossier existant. Pour un identifiant tiré par le serveur, une collision provoque un nouveau tirage (jamais de 409).
6. Pièces, dans l'ordre d'envoi, copiées par blocs vers `attachments/<nom assaini>` : plus de `max_attachment_bytes` octets → 413 `payload_too_large` (la copie s'arrête au premier octet en trop) ; contenu non vide qui ne correspond pas à la signature attendue → 415 `unsupported_media_type`. Un fichier vide est accepté et transmis : c'est l'ingestion qui le rejette (pas de double logique).
7. `form.json` = formulaire **effectivement transmis** au pipeline : le formulaire reçu dont la clé `attachments` est remplacée par la liste des noms assainis, dans l'ordre d'envoi (liste vide sans fichier). Le formulaire ne peut donc désigner aucun fichier côté serveur.
8. `await pipeline.process(form, base_dir=<run>/attachments, policies=<polices>, fallback_id=<id>)`, où `<run>` est absolu et `<id>` est l'identifiant retenu (déclaré ou tiré). L'ingestion confine les pièces à `base_dir.parent` = `<run>` (`allowed_root` par défaut de SPEC-01). L'issue renvoyée est stockée et servie **telle quelle**. Si `process` lève, ou renvoie une issue dont `claim_id` diffère de `<id>` → 500 `pipeline_error`.
9. `outcome.json` (création exclusive), puis `meta.json` en dernier : la présence de `meta.json` marque une soumission **complète**. Réponse 201 `ClaimDetail`.

En cas de réponse 413, 415, 422 ou 500 après l'étape 5, le dossier **créé par cette requête** est supprimé : aucun dossier partiel ne subsiste dans `runs_dir`. Un dossier antérieur n'est jamais supprimé.

**Signatures attendues** (contenu non vide) :

| Extension | Signature |
|---|---|
| `.pdf` | commence par `%PDF-` |
| `.png` | commence par `89 50 4E 47 0D 0A 1A 0A` |
| `.jpg`, `.jpeg` | commence par `FF D8 FF` |
| `.webp` | octets 0–3 = `RIFF` et octets 8–11 = `WEBP` |
| `.svg` | UTF-8 valide et contient `<svg` |
| `.txt`, `.md` | UTF-8 valide |

**Contenu métier invalide ≠ erreur HTTP.** Incident absent, police inconnue, pièce vide, pièce requise manquante, dossier hors domaine : 201, avec l'issue (R0, R1, R3…) produite par le pipeline, qui va toujours jusqu'au bout (SPEC-09 REQ-6).

### 3.6 Stockage (`vericlaim.api.storage`)

```
<runs_dir>/<claim_id>/
├── form.json          # formulaire transmis au pipeline (§3.5 étape 7)
├── attachments/<nom>  # pièces reçues, octets identiques à l'envoi
├── outcome.json       # ClaimOutcome (model_dump_json), création exclusive, jamais réécrit
├── meta.json          # RunMeta : claim_id, submitted_at, attachments — écrit en dernier
└── reviews.jsonl      # une HumanReview JSON par ligne, append-only, créé à la 1ʳᵉ revue
```

```python
class RunMeta(ContractModel):
    claim_id: str
    submitted_at: datetime        # UTC, fixé par le serveur
    attachments: list[str]

def sanitize_filename(raw: str, max_length: int = API_MAX_FILENAME_LENGTH) -> str | None: ...
def unique_names(names: Sequence[str], max_length: int = API_MAX_FILENAME_LENGTH) -> list[str]: ...
```

`sanitize_filename` et `unique_names` sont les seules fonctions normatives du module (testées directement) ; le reste de son API interne est libre.

- **Relecture depuis le disque** : chaque GET relit `meta.json`, `outcome.json` et `reviews.jsonl`. Une nouvelle instance de `create_app` sur le même `runs_dir` sert des réponses identiques.
- Un sous-dossier de `runs_dir` dont le nom ne respecte pas `API_CLAIM_ID_PATTERN`, ou sans `meta.json` (soumission en cours ou interrompue), est **ignoré** par toutes les routes de lecture (absent des listes, 404 en détail).
- **Confinement** : rien n'est jamais écrit hors de `runs_dir` de façon persistante. (Les fichiers temporaires anonymes du parseur multipart de Starlette, supprimés à la fermeture de la requête, ne sont pas concernés.)

### 3.7 Assainissement des noms de pièces

`sanitize_filename(raw)` applique, dans l'ordre :

1. normalisation Unicode NFKC (avant le découpage : `．．／` devient `../`) ;
2. on ne garde que le dernier composant après le dernier `/` ou `\` ;
3. tout caractère hors `[A-Za-z0-9._-]` devient `_` (espaces, caractères de contrôle, octet nul, lettres accentuées…) ;
4. les points de tête sont retirés ;
5. l'extension (après le dernier `.`, s'il y en a un) passe en minuscules ;
6. si le nom dépasse `max_length`, la partie avant l'extension est tronquée pour que le total fasse `max_length` (extension conservée) ;
7. résultat vide → `None` (nom inexploitable, 422).

`unique_names(names)` suffixe les doublons (comparaison insensible à la casse) par `-2`, `-3`… avant l'extension, en respectant `max_length`. Aucun nom produit n'est vide, `.` ou `..`, ni ne contient de séparateur. L'extension est ensuite vérifiée contre `allowed_extensions` (un nom sans extension est refusé en 415).

| Nom reçu | Nom stocké |
|---|---|
| `../../evil.txt` | `evil.txt` |
| `..\..\evil2.txt` | `evil2.txt` |
| `/abs/evil3.txt` | `evil3.txt` |
| `C:\Users\x\Devis.PDF` | `Devis.pdf` |
| `photo voiture (1).JPG` | `photo_voiture__1_.jpg` |
| `.hidden.txt` | `hidden.txt` |
| `ｅｖｉｌ．ｔｘｔ` (pleine chasse) | `evil.txt` |
| `"a" * 200 + ".txt"` | 76 `a` + `.txt` (80 caractères) |
| `..`, `/`, `....`, `` (vide) | `None` → 422 |
| `devis.txt`, `devis.txt`, `DEVIS.txt` (même requête) | `devis.txt`, `devis-2.txt`, `DEVIS-3.txt` |

### 3.8 Revue humaine `POST /claims/{claim_id}/review`

Contrôles, dans cet ordre :

1. Identifiant hors motif ou dossier inconnu → 404 `unknown_claim`.
2. Corps invalide pour `HumanReviewRequest` → 422 `invalid_input` (`fields` contient le nom **de premier niveau** du champ fautif, sans préfixe `body` ni indice : `reviewer`, `rationale`, `citations`, `eligible_amount_eur`, ou le champ en trop). La règle montant/décision est un validateur du champ `eligible_amount_eur` (évalué aussi quand il est omis), pour que l'erreur y soit rattachée. Le corps est validé par FastAPI avant la route : un corps invalide sur un dossier inconnu donne donc 422 ; les AC de 404 utilisent un corps valide.
3. `outcome.decision.route == automatic` → 409 `not_reviewable`.
4. Existence des citations : un `ev-*` doit exister dans `outcome.store` (impossible si `store is None`) ; un `C-xx` doit exister dans l'index du contrat (`ContractIndex.get(clause_id) is not None`). Sinon 422 `citation_invalid`, `error_state == "citation_invalid"`, `fields` = citations fautives dans l'ordre de la requête ; **rien n'est écrit**.
5. Sous un verrou propre à l'application (`asyncio.Lock` dans `app.state`) : `review_id = f"rev-{n:03d}"` où `n` = nombre de revues déjà enregistrées + 1, `reviewed_at = datetime.now(UTC)`, ajout d'une ligne à `reviews.jsonl`. Réponse 201 `HumanReview`.

Contrairement au niveau 3 de SPEC-08 (clause retrouvée dans le store), le relecteur humain peut citer **toute clause existante du contrat**, même non retrouvée par le RAG. `outcome.json` n'est **jamais** réécrit : la décision automatique servie par les GET reste celle du pipeline, et les revues sont exposées à part (`ClaimDetail.human_reviews`). Plusieurs revues successives sont permises (historique) ; dès la première, le dossier sort de la file.

### 3.9 Erreurs

Toutes les réponses d'erreur ont la forme `ApiError`, y compris la 422 de validation de FastAPI (gestionnaire de `RequestValidationError`) et les erreurs de Starlette (gestionnaire de `starlette.exceptions.HTTPException`). L'API ne répond jamais 400.

| HTTP | `error` | `error_state` | Situations |
|---|---|---|---|
| 422 | `invalid_input` | `invalid_input` | multipart illisible, partie inconnue, `form` absent / non JSON / non objet / `NaN` / trop imbriqué, `claim_id` hors motif, trop de fichiers, nom inexploitable, corps de revue invalide |
| 413 | `payload_too_large` | `invalid_input` | pièce > `max_attachment_bytes`, `form` > `max_form_bytes` |
| 415 | `unsupported_media_type` | `invalid_input` | extension hors liste, signature non conforme |
| 404 | `unknown_claim` | `null` | dossier inconnu ou identifiant hors motif, sur toute route `/claims/{claim_id}…` |
| 404 | `not_found` | `null` | route inconnue |
| 405 | `method_not_allowed` | `null` | méthode non permise |
| 409 | `claim_exists` | `null` | `claim_id` déjà soumis |
| 409 | `not_reviewable` | `null` | revue d'un dossier à route `automatic` |
| 422 | `citation_invalid` | `citation_invalid` | citation de revue inexistante |
| 500 | `pipeline_error` | `needs_human_review` | `Pipeline.process` a levé malgré ses replis (exception capturée dans la route) |
| 500 | `internal_error` | `needs_human_review` | toute autre exception inattendue |

Un identifiant hors `API_CLAIM_ID_PATTERN` sur une route `/claims/{claim_id}…` donne 404 **sans aucun accès disque** : le motif est vérifié avant toute construction de chemin.

### 3.10 Journalisation, sécurité, LLM

- **Logs.** Chaque requête sur une des neuf routes du §3.4 émet **un et un seul** enregistrement sur le logger `vericlaim.api`, dont le message est un objet JSON parsable avec `claim_id` (chaîne, ou `null` pour les routes globales et pour un identifiant hors motif), `step` (`api:health`, `api:submit`, `api:list`, `api:get`, `api:evidence`, `api:trace`, `api:letter`, `api:review_queue`, `api:review`), `duration_ms` (nombre ≥ 0) et `status` (code HTTP entier), quel que soit ce code. Aucun contenu du formulaire (hors `claim_id`), aucun nom ni contenu de pièce, aucun texte de revue n'est journalisé.
- **Pas de LLM.** Le paquet `vericlaim.api` n'importe ni `litellm` ni `vericlaim.llm` (imports directs ou relatifs) et n'en tente aucun import à l'exécution (même sonde que SPEC-09 AC-12).
- **Pas de secret.** L'API ne lit aucune variable d'environnement et ne renvoie ni ne journalise aucune clé.
- **Pas de contenu servi.** Aucune route ne renvoie une pièce ; les textes (lettre, explication, motif de revue) sont des chaînes JSON que l'UI affiche en texte brut.
- **Données.** Prototype pour données synthétiques uniquement ; `.runs/` est ignoré par Git.

### 3.11 Notes d'implémentation (non normatives)

- Starlette lève `HTTPException(400)` sur une `MultiPartException` (trop de fichiers, partie trop grande) : le gestionnaire ou la route doit la traduire (partie trop grande → 413, autre → 422). `request.form()` accepte `max_files`, `max_fields` et `max_part_size` (limite des parties **non fichier**, 1 Mio par défaut) ; les fichiers sont mis en tampon par Starlette avant la route, la limite par pièce s'applique donc à la copie.
- `json.loads(..., parse_constant=...)` permet de refuser `NaN`/`Infinity` ; `RecursionError` doit être capturée.
- Les écritures disque sont petites ; `run_in_threadpool` est facultatif.
- Le `TestClient` relève par défaut les exceptions serveur : l'exception du pipeline doit être capturée dans la route (500 `pipeline_error`), pas laissée au gestionnaire générique.

## 4. Exigences (EARS)

- **REQ-1** (ubiquitaire) : L'API doit renvoyer, pour chaque soumission, la décision, la route, le risque de fraude, la règle et la lettre produits par `Pipeline.process`, sans réimplémenter aucune règle de décision ni aucune validation du contenu du dossier.
- **REQ-2** (événement) : Quand un dossier est soumis avec un formulaire JSON objet et des pièces acceptables au sens HTTP, l'API doit exécuter le pipeline et répondre 201 `ClaimDetail`, y compris quand l'issue est R0 ou RX.
- **REQ-3** (ubiquitaire) : L'API doit remplacer `attachments` du formulaire par les noms assainis des fichiers reçus, dans l'ordre d'envoi, et tirer un identifiant serveur `SANS-ID-<12 hex>` quand `claim_id` est absent ou n'est pas une chaîne non vide.
- **REQ-4** (ubiquitaire) : L'API doit persister chaque soumission acceptée sous `<runs_dir>/<claim_id>/` et servir toutes ses lectures depuis le disque, de sorte qu'une nouvelle instance sur le même `runs_dir` serve les mêmes réponses.
- **REQ-5** (événement) : Quand `/health`, la liste des dossiers ou un dossier connu est demandé, l'API doit servir respectivement son état et sa version, les résumés en ordre de soumission, et le détail, les preuves, la trace et la lettre du dossier.
- **REQ-6** (état indésirable) : Si le multipart, le formulaire, `claim_id`, le nombre de fichiers ou un nom de pièce est invalide, alors l'API doit répondre 422 `invalid_input` et ne rien laisser dans `runs_dir`.
- **REQ-7** (état indésirable) : Si une pièce dépasse `max_attachment_bytes` ou si `form` dépasse `max_form_bytes`, alors l'API doit répondre 413 `payload_too_large` et ne rien laisser dans `runs_dir`.
- **REQ-8** (état indésirable) : Si une pièce a une extension hors liste ou un contenu non vide qui ne correspond pas à la signature de son extension, alors l'API doit répondre 415 `unsupported_media_type` et ne rien laisser dans `runs_dir`.
- **REQ-9** (ubiquitaire) : L'API doit assainir le nom de chaque pièce selon le §3.7 et ne jamais écrire de fichier persistant hors de `runs_dir`.
- **REQ-10** (état indésirable) : Si `claim_id` est inconnu ou hors motif sur une route `/claims/{claim_id}…`, alors l'API doit répondre 404 `unknown_claim` sans lire le disque pour un identifiant hors motif.
- **REQ-11** (état indésirable) : Si `claim_id` a déjà été soumis, alors l'API doit répondre 409 `claim_exists` en laissant la soumission antérieure intacte octet pour octet.
- **REQ-12** (ubiquitaire) : L'API doit exposer la file de revue : les dossiers à route `human_review` ou `fraud_review` sans revue humaine, en ordre de soumission, avec risque et signaux de fraude présentés comme des signaux.
- **REQ-13** (événement) : Quand une revue humaine valide est soumise sur un dossier non automatique, l'API doit l'ajouter en append-only avec un `review_id` séquentiel et un `reviewed_at` UTC fixé par le serveur, sans modifier `outcome.json` ni la décision automatique servie.
- **REQ-14** (état indésirable) : Si une revue cite une preuve absente du store du dossier ou une clause absente du contrat, alors l'API doit répondre 422 `citation_invalid` avec les citations fautives et ne rien écrire.
- **REQ-15** (état indésirable) : Si une revue vise un dossier à route `automatic`, alors l'API doit répondre 409 `not_reviewable` et ne rien écrire.
- **REQ-16** (ubiquitaire) : Toute réponse d'erreur de l'API doit avoir la forme `ApiError` avec un code `error` stable du §3.9.
- **REQ-17** (ubiquitaire) : Chaque requête sur une route de l'API doit émettre un unique log JSON (`claim_id`, `step`, `duration_ms`, `status`) sans contenu du formulaire, des pièces ni des revues.
- **REQ-18** (ubiquitaire) : L'API ne doit importer ni tenter d'importer `litellm` ou `vericlaim.llm`, et ne doit exposer aucun secret.
- **REQ-19** (état indésirable) : Si `Pipeline.process` lève ou renvoie une issue d'un autre `claim_id`, alors l'API doit répondre 500 `pipeline_error` (`error_state == "needs_human_review"`) et ne laisser aucun dossier partiel.

## 5. Critères d'acceptation

Tests dans `tests/acceptance/test_api.py`, via `fastapi.testclient.TestClient(create_app(ApiSettings(runs_dir=tmp_path / "runs", …)))`, avec le pipeline réel par défaut (spécialistes de SPEC-09, dont l'agent document T-03) sauf mention contraire. **Soumission d'un cas du kit** : `form` = `json.dumps(ligne de claims.json)` ; `files` = pour chaque pièce de la ligne, le fichier `data/sample-claim/<nom de base>` envoyé sous ce nom de base. « runs_dir vide » signifie : aucune entrée dans `tmp_path / "runs"`. Toute réponse d'erreur est vérifiée comme `ApiError.model_validate(response.json())`.

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | une app neuve | `GET /health` | 200, `Content-Type` `application/json`, corps `Health` avec `status == "ok"` et `version == vericlaim.__version__` | REQ-5 |
| AC-2 | les 4 cas du kit `CLM-SYN-001..004` | `POST /claims` pour chacun | 201 ; en-tête `Location == "/claims/<id>"` ; corps `ClaimDetail` ; `decision`, `route`, `fraud_risk` conformes à `expected-results.json` ; `required_citations` ⊆ `decision.citations` ; si `store` non nul, `validate_citations(decision.citations, store) == []` ; `attachments` == noms de base de la ligne, dans l'ordre ; CLM-SYN-001 : `eligible_amount_eur == 1550`, `rule == "R6"`, lettre contenant « 1550 EUR » | REQ-1, REQ-2, REQ-3 |
| AC-3 | AC-2 | lecture de `tmp_path`, puis nouvelle app `create_app` sur le même `runs_dir` | pour chaque cas : `form.json`, `outcome.json`, `meta.json`, `attachments/<nom>` présents et pas de `reviews.jsonl` ; pièces identiques octet pour octet aux fichiers envoyés ; `form.json` == ligne envoyée dont `attachments` == noms stockés ; `ClaimOutcome.model_validate_json(outcome.json) == outcome` de la réponse POST ; avec la nouvelle app, `GET /claims`, `GET /claims/{id}`, `/evidence`, `/trace`, `/letter` donnent des corps identiques à ceux de la première ; aucun fichier dans `tmp_path` hors de `tmp_path / "runs"` | REQ-4, REQ-9 |
| AC-4 | AC-2 | `GET /claims` puis `GET /claims/{id}` | liste de 4 `ClaimSummary` dans l'ordre 001, 002, 003, 004 ; pour chacun `decision`, `route`, `fraud_risk`, `rule`, `needs_human_review` égaux à ceux de l'issue, `human_reviews == 0` ; `GET /claims/{id}` == corps de la réponse POST | REQ-4, REQ-5 |
| AC-5 | AC-2 | `GET /claims/CLM-SYN-001/evidence`, `/trace`, `/letter` | `EvidenceView.store == outcome.store` et toute citation `ev-*` de la décision ∈ `store.ids()` ; `TraceView.trace` dans l'ordre de SPEC-09 AC-2 (`ingest`, `specialist:*`, `consistency`, `fraud`, `arbiter`, `letter`, tous `ok`) et `specialist_errors == outcome.specialist_errors` ; `LetterView.letter == outcome.letter` et contient `CLM-SYN-001` | REQ-5 |
| AC-6 | (a) ligne CLM-SYN-001 renommée `CLM-INV-001`, sans `incident`, avec ses pièces ; (b) ligne CLM-SYN-001 sans `claim_id` ; (c) ligne CLM-SYN-001 renommée `CLM-EMPTY-001`, `repair-estimate.txt` envoyé vide (0 octet) ; (d) ligne CLM-SYN-001 renommée `CLM-NOFILE-001`, ses `attachments` d'origine (`../sample-claim/…`) et aucun fichier | `POST /claims` | tous 201. (a) `rule == "R0"`, `undetermined`, `human_review`, `invalid_input` ∈ `error_states`, citations vides, `store is None`. (b) `claim_id` respecte `^SANS-ID-[0-9a-f]{12}$`, `rule == "R0"`, `GET /claims/<id>` 200 ; une seconde soumission identique reçoit un autre identifiant. (c) fichier vide stocké (0 octet), `rule == "R3"`, `undetermined`, `human_review`, `invalid_input` ∈ `error_states`. (d) `attachments == []`, `form.json["attachments"] == []`, `human_review`, et aucun `specialist_errors[*].message` ni `source_ref` ne contient `sample-claim` | REQ-2, REQ-3 |
| AC-7 | une app neuve | `POST /claims` avec : `form` absent ; `form = "pas du json"` ; `form = "[1, 2]"` ; `form = "[" * 5000 + "]" * 5000` ; `form` dont `estimated_amount_eur` vaut `NaN` ; `claim_id` `../evil`, `a/b`, `"A" * 65` ; `max_attachments + 1` fichiers `.txt` valides ; un fichier nommé `..` ; une partie de nom inconnu `extra` | 422 pour chacun, corps `ApiError` avec `error == "invalid_input"`, `error_state == "invalid_input"` ; `fields == ["form"]` pour les cinq premiers, `["claim_id"]` pour les trois suivants ; runs_dir vide après chaque requête | REQ-6, REQ-16 |
| AC-8 | `max_attachment_bytes = 1024`, `max_form_bytes = 1024` | `POST /claims` (ligne CLM-SYN-001) avec : un `.txt` UTF-8 de 1025 octets ; un `form` de 1025 octets ; puis, sous d'autres identifiants, un `.txt` d'exactement 1024 octets et un `form` d'exactement 1024 octets | 1025 octets : 413, `error == "payload_too_large"`, `error_state == "invalid_input"`, runs_dir vide ; exactement 1024 octets : 201 | REQ-7, REQ-16 |
| AC-9 | une app neuve | `POST /claims` (ligne CLM-SYN-001) avec : `devis.exe` ; `page.html` ; `photo.png` contenant `hello` ; `devis.pdf` contenant `hello` ; `dessin.svg` contenant `<html></html>` ; `notes.txt` contenant `b"\xff\xfe\xfa"` | 415 pour chacun, `error == "unsupported_media_type"`, `error_state == "invalid_input"`, `fields == ["files[0]"]` ; runs_dir vide | REQ-8, REQ-16 |
| AC-10 | (a) ligne CLM-SYN-001 avec les fichiers `../../evil.txt`, `..\..\evil2.txt`, `/abs/evil3.txt`, `photo.PNG` (signature PNG valide), deux fichiers `dup.txt` ; (b) les entrées du tableau du §3.7 | (a) `POST /claims` ; (b) `sanitize_filename` puis `unique_names` | (a) 201 ; `attachments == ["evil.txt", "evil2.txt", "evil3.txt", "photo.png", "dup.txt", "dup-2.txt"]`, tous présents sous `<runs>/CLM-SYN-001/attachments/` ; parcours récursif de `tmp_path` : aucun fichier hors `tmp_path / "runs"`, aucun fichier nommé `evil*` hors de ce dossier `attachments/` ; (b) sorties exactement celles du tableau | REQ-9 |
| AC-11 | AC-2 ; une soumission complète copiée dans `<runs>/a.b/` ; un jeu `outcome.json` + `meta.json` valide écrit dans `tmp_path` (parent de `runs_dir`) | `GET /claims/{id}`, `/evidence`, `/trace`, `/letter` et `POST /claims/{id}/review` (corps valide) pour `CLM-NOPE-001`, `a.b`, `-abc`, `"A" * 65`, `a%20b` ; `GET /claims/%2e%2e` ; `GET /claims` ; `GET /nope` ; `GET /claims/CLM-SYN-001/attachments/damage-left-side.svg` | 404 `unknown_claim` (`error_state` nul) pour chaque route et chaque identifiant de la première liste, y compris `a.b` malgré son dossier ; `GET /claims/%2e%2e` : 404 au format `ApiError`, jamais 200 ; `GET /claims` ne contient pas `a.b` ; `GET /nope` et la route de pièce : 404 `not_found`, aucune réponse `image/svg+xml` | REQ-10, REQ-16 |
| AC-12 | CLM-SYN-001 soumis (AC-2) ; octets de `outcome.json`, `meta.json`, `form.json` et liste de `attachments/` relevés | nouvelle soumission de la ligne CLM-SYN-001 (a) avec ses pièces ; (b) avec un `.txt` de `max_attachment_bytes + 1` octets | 409 `claim_exists` dans les deux cas ; fichiers relevés identiques octet pour octet, liste de pièces inchangée, aucune `reviews.jsonl` créée ; `GET /claims` contient toujours une seule entrée CLM-SYN-001 | REQ-11 |
| AC-13 | les 4 cas du kit puis le dossier invalide d'AC-6a, soumis dans cet ordre | `GET /review-queue` | exactement `CLM-SYN-002`, `CLM-SYN-003`, `CLM-INV-001`, dans cet ordre (ni 001 ni 004) ; chaque élément a `route`, `rule`, `error_states`, `fraud_signals`, `fraud_risk` égaux à ceux de son issue ; 003 : `route == "fraud_review"`, `fraud_risk == "high"` ; aucune valeur de chaîne de la réponse ne contient « preuve » | REQ-12 |
| AC-14 | AC-13 ; octets de `<runs>/CLM-SYN-002/outcome.json` relevés | `POST /claims/CLM-SYN-002/review` avec `reviewer="gestionnaire-1"`, `decision="undetermined"`, `rationale="Devis manquant : pièce demandée au client."`, `citations=["C-03", "ev-form-attachments"]` ; puis seconde revue `decision="covered"`, `eligible_amount_eur=1200`, `citations=["C-01", "ev-form-incident-date"]` | 1ʳᵉ : 201, `review_id == "rev-001"`, `claim_id == "CLM-SYN-002"`, `reviewed_at` UTC compris entre les instants avant et après la requête ; `GET /claims/CLM-SYN-002` : `outcome` inchangé (décision automatique `undetermined` / `human_review`) et `human_reviews` == [revue] ; `outcome.json` identique octet pour octet ; 002 absent de `GET /review-queue` ; `ClaimSummary.human_reviews == 1`. 2ᵉ : 201, `review_id == "rev-002"`, historique de 2 revues dans l'ordre ; `outcome.json` toujours identique | REQ-13 |
| AC-15 | AC-13 | (a) revue de 002 avec `citations=["ev-form-nope", "C-99", "C-03"]` ; (b) revue de `CLM-INV-001` (R0, `store` nul) citant `ev-form-incident-date`, puis citant seulement `C-03` ; (c) corps invalides sur 002 : `citations=[]` ; citations en double ; `"bad id"` en citation ; `covered` sans montant ; `not_covered` avec montant ; `reviewer` absent ; `reviewer="../x"` ; `rationale="court"` ; `rationale` de 12 espaces ; champ `reviewed_at` fourni ; champ `review_id` fourni | (a) 422, `error == "citation_invalid"`, `error_state == "citation_invalid"`, `fields == ["ev-form-nope", "C-99"]`, pas de `reviews.jsonl`, 002 toujours dans la file ; (b) 422 `citation_invalid` (`fields == ["ev-form-incident-date"]`), puis 201 ; (c) 422 `invalid_input` pour chacun, `fields` contenant le champ concerné (`citations`, `eligible_amount_eur`, `reviewer`, `rationale`, ou le champ en trop), pas de `reviews.jsonl` | REQ-14, REQ-16 |
| AC-16 | AC-2 | revue valide (citations `C-01`, `ev-form-incident-date`) de CLM-SYN-001 puis de CLM-SYN-004 ; puis revue de 001 citant `C-99` | 409 `not_reviewable` dans les trois cas (la route prime sur les citations) ; pas de `reviews.jsonl` ; `outcome.json` inchangé | REQ-15, REQ-16 |
| AC-17 | `caplog` au niveau INFO | soumission de CLM-SYN-001, revue valide de 002 (après AC-13), `GET /claims/CLM-NOPE-001`, `GET /review-queue` | exactement un enregistrement `vericlaim.api` par requête ; chaque message se décode en JSON avec `claim_id`, `step`, `duration_ms`, `status` ; valeurs : (`CLM-SYN-001`, `api:submit`, 201), (`CLM-SYN-002`, `api:review`, 201), (`CLM-NOPE-001`, `api:get`, 404), (`null`, `api:review_queue`, 200) ; aucun enregistrement de la hiérarchie `vericlaim` ne contient la description « Lateral impact while parking. » ni le texte du motif de revue ; aucun enregistrement `vericlaim.api` ne contient `damage-left-side` | REQ-17 |
| AC-18 | `GROQ_API_KEY` et `NVIDIA_NIM_API_KEY` posées à une valeur sentinelle ; `litellm` et `vericlaim.llm` rendus inimportables par une sonde d'import | lecture des imports de tous les modules de `vericlaim.api` (imports relatifs résolus) ; puis soumission de CLM-SYN-001 et du dossier d'AC-6a | aucun import de `litellm` ni `vericlaim.llm` ; la sonde enregistre **zéro tentative** pendant les deux soumissions, qui répondent 201 ; la sentinelle n'apparaît dans aucun corps de réponse ni aucun log | REQ-18 |
| AC-19 | (a) une sous-classe de `Pipeline` dont `process` lève `RuntimeError` ; (b) une sous-classe dont `process` renvoie une issue de `claim_id` `AUTRE-001` ; chacune injectée via `create_app(settings, pipeline=…)` | soumission de CLM-SYN-001 | dans les deux cas : 500, `error == "pipeline_error"`, `error_state == "needs_human_review"` ; runs_dir vide ; `GET /claims == []` | REQ-19, REQ-16 |
| AC-20 | une sous-classe de `Pipeline` qui enregistre ses arguments et renvoie un `ClaimOutcome` construit à la main pour `CLM-SYN-001` (`rule="RTEST"`, `undetermined`, `human_review`, `store=None`, `letter="lettre de test"`, trace et erreurs vides) | soumission de la ligne CLM-SYN-001 avec ses deux pièces | 201 ; `outcome` de la réponse et de `GET /claims/CLM-SYN-001` **égal** à l'objet renvoyé (règle `RTEST` comprise) ; arguments reçus : `raw` == ligne envoyée avec `attachments == ["damage-left-side.svg", "repair-estimate.txt"]`, `base_dir == (tmp_path / "runs" / "CLM-SYN-001" / "attachments").resolve()`, clés de `policies` == `policy_id` de `policies.json`, `fallback_id == "CLM-SYN-001"` ; un seul appel | REQ-1, REQ-3 |

## 6. Cas d'erreur et états

| Situation | État produit | Effet sur la décision |
|---|---|---|
| Multipart, `form`, `claim_id`, nombre ou nom de pièce invalide | 422 `invalid_input` | aucune : rien n'est soumis, rien n'est stocké |
| Pièce ou `form` trop volumineux | 413 `payload_too_large` / `invalid_input` | aucune ; dossier en cours supprimé |
| Extension ou signature non conforme | 415 `unsupported_media_type` / `invalid_input` | aucune ; dossier en cours supprimé |
| Contenu métier invalide (incident absent, police inconnue, pièce vide, pièce requise manquante) | 201 + états du pipeline (`invalid_input`, `needs_human_review`) | R0 ou R3, `human_review`, dans la file de revue |
| `claim_id` absent ou non chaîne | 201, identifiant `SANS-ID-<12 hex>` | R0, `human_review` |
| `claim_id` déjà soumis | 409 `claim_exists` | soumission antérieure intacte |
| Dossier inconnu ou identifiant hors motif | 404 `unknown_claim` | aucune ; aucun accès disque si hors motif |
| Revue d'un dossier `automatic` | 409 `not_reviewable` | décision automatique conservée |
| Revue citant une preuve ou clause inexistante | 422 `citation_invalid` | rien n'est écrit ; dossier toujours dans la file |
| Pipeline en exception | 500 `pipeline_error` / `needs_human_review` | aucune issue ; aucun dossier partiel |
| Contrat ou polices introuvables au démarrage | exception de `create_app` | l'API ne démarre pas (échec immédiat et visible) |

## 7. Métriques et seuils

- **Latence de `POST /claims`** p50 et p95 sur les 4 cas du kit (10 répétitions chacun, identifiants suffixés, `runs_dir` temporaire, machine locale CPU) : mesurée et publiée dans le rapport. Seuil indicatif p95 < 5 s avec les spécialistes par défaut, sans modèle de vision chargé ; à recalculer si T-04 ajoute l'agent image aux défauts.
- **Taux de réponses 5xx** sur l'ensemble des requêtes du banc et des tests d'acceptation : **0** attendu.
- **Taux de rejets HTTP** (4xx) par code `error` sur les perturbations de T-10 soumises par l'API (informatif).
- Les métriques de décision (exactitude decision/route, citations valides, taux de revue humaine) restent celles de T-10 sur le split caché : l'API ne change aucune décision, elle les expose.

## 8. Matrice de traçabilité

| AC | Test | Fichier de code | Statut |
|---|---|---|---|
| AC-1 | `tests/acceptance/test_api.py::test_ac1_health_returns_ok_and_version` | `src/vericlaim/api/app.py` | RED |
| AC-2 | `tests/acceptance/test_api.py::test_ac2_kit_cases_submitted_match_expected_results` | `src/vericlaim/api/app.py` | RED |
| AC-3 | `tests/acceptance/test_api.py::test_ac3_runs_persisted_and_served_by_new_app` | `src/vericlaim/api/storage.py` | RED |
| AC-4 | `tests/acceptance/test_api.py::test_ac4_list_and_detail_match_submission` | `src/vericlaim/api/app.py` | RED |
| AC-5 | `tests/acceptance/test_api.py::test_ac5_evidence_trace_and_letter_views` | `src/vericlaim/api/app.py` | RED |
| AC-6 | `tests/acceptance/test_api.py::test_ac6_unusable_claims_still_yield_201_outcome` | `src/vericlaim/api/app.py` | RED |
| AC-7 | `tests/acceptance/test_api.py::test_ac7_invalid_submission_returns_422_and_leaves_nothing` | `src/vericlaim/api/app.py` | RED |
| AC-8 | `tests/acceptance/test_api.py::test_ac8_oversized_payload_returns_413` | `src/vericlaim/api/app.py, src/vericlaim/api/storage.py` | RED |
| AC-9 | `tests/acceptance/test_api.py::test_ac9_unsupported_media_returns_415` | `src/vericlaim/api/storage.py` | RED |
| AC-10 | `tests/acceptance/test_api.py::test_ac10_attachment_names_sanitized_and_confined` | `src/vericlaim/api/storage.py` | RED |
| AC-10 | `tests/acceptance/test_api.py::test_ac10_sanitize_filename_table` | `src/vericlaim/api/storage.py` | RED |
| AC-11 | `tests/acceptance/test_api.py::test_ac11_unknown_or_unsafe_claim_id_returns_404` | `src/vericlaim/api/app.py` | RED |
| AC-12 | `tests/acceptance/test_api.py::test_ac12_duplicate_submission_returns_409_and_keeps_original` | `src/vericlaim/api/storage.py` | RED |
| AC-13 | `tests/acceptance/test_api.py::test_ac13_review_queue_lists_non_automatic_unreviewed_claims` | `src/vericlaim/api/app.py` | RED |
| AC-14 | `tests/acceptance/test_api.py::test_ac14_human_review_appended_without_touching_outcome` | `src/vericlaim/api/app.py, src/vericlaim/api/storage.py` | RED |
| AC-15 | `tests/acceptance/test_api.py::test_ac15_invalid_review_rejected_and_nothing_written` | `src/vericlaim/api/app.py, src/vericlaim/api/models.py` | RED |
| AC-16 | `tests/acceptance/test_api.py::test_ac16_review_on_automatic_claim_returns_409` | `src/vericlaim/api/app.py` | RED |
| AC-17 | `tests/acceptance/test_api.py::test_ac17_each_request_logs_one_json_record_without_content` | `src/vericlaim/api/app.py` | RED |
| AC-18 | `tests/acceptance/test_api.py::test_ac18_api_never_imports_llm_nor_leaks_secrets` | `src/vericlaim/api/` | RED |
| AC-19 | `tests/acceptance/test_api.py::test_ac19_pipeline_failure_returns_500_and_leaves_nothing` | `src/vericlaim/api/app.py` | RED |
| AC-20 | `tests/acceptance/test_api.py::test_ac20_pipeline_outcome_served_unchanged` | `src/vericlaim/api/app.py` | RED |

## 9. Questions ouvertes

- **Pas d'authentification** : prototype local, uvicorn lié à `127.0.0.1` ; le champ `reviewer` est déclaratif, non authentifié. À mentionner dans le README et le rapport comme limite.
- **Un seul worker** : la numérotation `rev-00n` est sérialisée par un verrou propre au processus ; plusieurs workers uvicorn ne sont pas supportés (pas de verrou inter-processus).
- **Soumission interrompue** (arrêt brutal entre la réservation et `meta.json`) : le dossier reste invisible mais bloque l'identifiant (409). Nettoyage manuel de `.runs/` ; pas de reprise automatique.
- **Liste des clauses pour l'UI** : le formulaire de revue a besoin des clauses citables. Proposition : `GET /contract/clauses` → `[{clause_id, title}]` depuis l'index (aucune logique métier). Non incluse ; à trancher avec Codex avant l'UI de revue.
- **Variables d'environnement** pour `runs_dir` et les limites (lancement `--factory` sans argument) : non prévues ; les défauts de `config.py` suffisent pour la démo.
- **Agent image (T-04)** : s'il rejoint les spécialistes par défaut, l'API en hérite sans changement ; la latence du §7 est à remesurer.
- **Ajouts par rapport au cahier des charges reçu** (à valider en G1) : ordre normatif des contrôles de soumission (§3.5) et de revue (§3.8) ; `meta.json` écrit en dernier comme marqueur de soumission complète, et la règle « un 409 ne supprime jamais un dossier existant » ; refus de `NaN`/`Infinity`, de l'imbrication excessive, des parties multipart inconnues ; `claim_id` vide ou `null` traité comme absent (aligné sur `_declared_id` de SPEC-09) ; NFKC **avant** le découpage des séparateurs et doublons comparés sans casse ; `sanitize_filename` / `unique_names` normatives et testées directement ; `eligible_amount_eur` interdit (null) hors `covered` ; 20 citations au plus par revue ; `review_id`, `claim_id`, `reviewed_at` refusés dans le corps ; une revue peut citer toute clause du contrat (pas seulement celles du store) ; codes `not_found`, `method_not_allowed`, `internal_error` ; jamais de 400 ; `413`/`415` portent `error_state = invalid_input` ; en-tête `Location` ; `Content-Type` client ignoré ; dossiers hors motif ou sans `meta.json` ignorés en lecture ; `/docs` conservé, `/redoc` désactivé ; échec de `create_app` si contrat ou polices absents ; AC-6 (c) pièce vide et (d) formulaire désignant des chemins serveur ; sentinelle de secret dans AC-18 ; `fallback_id` = identifiant retenu même quand il est déclaré ; issue de `claim_id` divergent traitée en 500 `pipeline_error` (AC-19 b) ; AC-20 (issue du pipeline servie telle quelle, arguments d'appel vérifiés).

## 10. Contrat pour l'UI (destiné à Codex)

L'UI Streamlit appelle l'API **côté serveur** (`httpx`), donc sans CORS. URL de base suggérée : variable `VERICLAIM_API_URL`, défaut `http://127.0.0.1:8000`. Délai client conseillé pour `POST /claims` : 60 s (le pipeline tourne pendant la requête).

### 10.1 Routes

| Méthode | Chemin | Entrée | Sortie | Codes |
|---|---|---|---|---|
| GET | `/health` | — | `Health` | 200 |
| POST | `/claims` | multipart : `form` = chaîne JSON du formulaire (format A ou B), `files` = 0 à 10 fichiers (`.svg .png .jpg .jpeg .webp .pdf .txt .md`, 10 Mio max chacun) | `ClaimDetail` | 201, 409, 413, 415, 422, 500 |
| GET | `/claims` | — | `list[ClaimSummary]` (ordre de soumission) | 200 |
| GET | `/claims/{claim_id}` | — | `ClaimDetail` | 200, 404 |
| GET | `/claims/{claim_id}/evidence` | — | `EvidenceView` (`store` nul si le dossier est inexploitable) | 200, 404 |
| GET | `/claims/{claim_id}/trace` | — | `TraceView` | 200, 404 |
| GET | `/claims/{claim_id}/letter` | — | `LetterView` | 200, 404 |
| GET | `/review-queue` | — | `list[ReviewQueueItem]` | 200 |
| POST | `/claims/{claim_id}/review` | JSON `HumanReviewRequest` | `HumanReview` | 201, 404, 409, 422 |

Le champ `attachments` du formulaire est **ignoré et remplacé** par les noms des fichiers envoyés : inutile de le renseigner. Un dossier au contenu invalide (incident manquant, pièce absente…) n'est pas une erreur HTTP : il revient en 201 avec une route `human_review`.

### 10.2 Envoi multipart

```python
import json
import httpx

form = {
    "claim_id": "CLM-SYN-001",
    "policy_id": "POL-SYN-AUTO-001",
    "incident": {"date": "2026-11-17", "type": "collision",
                 "description": "Lateral impact while parking."},
    "estimated_amount_eur": 1850,
    "reported_by": "policyholder",
}
files = [
    ("files", ("damage-left-side.svg", svg_bytes, "image/svg+xml")),
    ("files", ("repair-estimate.txt", txt_bytes, "text/plain")),
]
r = httpx.post(f"{base}/claims", data={"form": json.dumps(form)}, files=files, timeout=60)
if r.status_code == 201:
    detail = r.json()
else:
    err = r.json()          # toujours ApiError : err["error"], err["message"], err["fields"]
```

Depuis `st.file_uploader` : `("files", (f.name, f.getvalue(), f.type or "application/octet-stream"))`. Même forme avec `requests`.

### 10.3 Exemples de réponses (abrégés ; `…` et `//` signalent des coupes, ce n'est pas du JSON valide)

`GET /health` → 200

```json
{"status": "ok", "version": "0.1.0"}
```

`POST /claims` (CLM-SYN-001) → 201, `Location: /claims/CLM-SYN-001`

```jsonc
{
  "claim_id": "CLM-SYN-001",
  "submitted_at": "2026-12-10T14:03:22.418305Z",
  "attachments": ["damage-left-side.svg", "repair-estimate.txt"],
  "outcome": {
    "claim_id": "CLM-SYN-001",
    "decision": {
      "claim_id": "CLM-SYN-001",
      "decision": "covered",
      "route": "automatic",
      "fraud_score": 0.0,
      "fraud_signals": [],
      "eligible_amount_eur": 1550.0,
      "citations": ["ev-form-incident-date", "ev-policy-period", "ev-policy-coverage",
                    "ev-pdf-estimate-amount", "ev-policy-deductible", "C-01", "C-05"],
      "confidence": 1.0,                       // illustratif
      "needs_human_review": false,
      "explanation": "… 1850 EUR … 300 EUR … 1550 EUR …",
      "error_states": []
    },
    "fraud_risk": "low",
    "rule": "R6",
    "store": {
      "claim_id": "CLM-SYN-001", "domain": "auto",
      "evidences": [{"evidence_id": "ev-form-incident-date", "source_type": "form",
                     "claim": "…", "confidence": 1.0, "attributes": {"…": "…"}}, …],
      "fraud": {"score": 0.0, "signals": [], "details": []},
      "consistency": {"status": "consistent", "issues": []}
    },
    "letter": "Objet : votre déclaration de sinistre CLM-SYN-001\n\n…",
    "trace": [{"step": "ingest", "status": "ok", "duration_ms": 1.7, "attempts": 1, "detail": ""}, …],
    "specialist_errors": []
  },
  "human_reviews": []
}
```

`GET /review-queue` → 200

```jsonc
[
  {"claim_id": "CLM-SYN-002", "submitted_at": "2026-12-10T14:03:23.102Z",
   "route": "human_review", "rule": "R3",
   "error_states": ["needs_human_review", "invalid_input"],     // illustratif
   "fraud_signals": [], "fraud_risk": "unknown"},
  {"claim_id": "CLM-SYN-003", "submitted_at": "2026-12-10T14:03:23.870Z",
   "route": "fraud_review", "rule": "R4",
   "error_states": [], "fraud_signals": [], "fraud_risk": "high"}
]
```

`POST /claims/CLM-SYN-002/review` avec

```json
{"reviewer": "gestionnaire-1", "decision": "undetermined", "eligible_amount_eur": null,
 "rationale": "Devis manquant : pièce demandée au client.",
 "citations": ["C-03", "ev-form-attachments"]}
```

→ 201

```json
{"reviewer": "gestionnaire-1", "decision": "undetermined", "eligible_amount_eur": null,
 "rationale": "Devis manquant : pièce demandée au client.",
 "citations": ["C-03", "ev-form-attachments"],
 "review_id": "rev-001", "claim_id": "CLM-SYN-002",
 "reviewed_at": "2026-12-10T14:05:41.009Z"}
```

Erreur (422, citation inexistante) :

```json
{"error": "citation_invalid",
 "message": "citations inexistantes pour ce dossier : ev-form-nope, C-99",
 "error_state": "citation_invalid",
 "fields": ["ev-form-nope", "C-99"]}
```

### 10.4 Règles d'affichage

- **Fraude** : `fraud_score`, `fraud_risk` et `fraud_signals` sont des **signaux**. Libellés admis : « signal de risque », « revue fraude », « vérifications complémentaires ». Jamais « preuve », « fraudeur », « frauduleux » ni toute formulation qui présente le score comme une conclusion.
- **Décision automatique et revues humaines séparées** : afficher l'issue automatique (`outcome.decision`, avec `rule`) dans un bloc « Décision automatique », et `human_reviews` dans un bloc « Revues humaines » chronologique (relecteur, date UTC, décision, montant, motif, citations). L'UI ne fusionne jamais une revue dans la décision automatique ; elle peut signaler « dernière revue humaine » à part.
- **Citations** : un `ev-*` renvoie à la preuve de `GET /claims/{id}/evidence` (source, `claim`, confiance) ; un `C-xx` est une clause du contrat. Le formulaire de revue ne doit proposer que des `ev-*` présents dans le store du dossier (aucun si `store` est nul) et des clauses du contrat.
- **États d'erreur** : afficher `decision.error_states` et `specialist_errors` tels quels (`invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`, `needs_human_review`) ; `store` nul = « dossier non exploitable, aucune preuve extraite ».
- **Texte brut uniquement** : lettre, explication, motif de revue et messages d'erreur s'affichent en texte (`st.text`, `st.code`, ou `st.markdown` échappé), jamais avec `unsafe_allow_html`.
- **Erreurs HTTP** : afficher `message` ; brancher la logique sur `error` (code stable), jamais sur le texte. Sur 422 `citation_invalid`, surligner les citations de `fields`.
- **Données** : l'UI rappelle que seules des données synthétiques doivent être déposées.
