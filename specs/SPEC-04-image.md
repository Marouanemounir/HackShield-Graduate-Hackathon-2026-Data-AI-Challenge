# SPEC-04 — Agent image : qualité, SVG→raster, YOLO VehiDE, repli CLIP, zone et gravité

| Champ | Valeur |
|---|---|
| Ticket | T-04 |
| Propriétaire | Hiba (ADR-013) |
| Relecteur | Codex |
| État | DRAFT → G1 → APPROVED |
| Critères de la grille visés | Approche multimodale (20) : vision réelle sur les photos ; Fonctionnement (25) : états d'erreur explicites, aucun crash ; Traçabilité (10) : modèle, version des poids, boîtes et confiance dans chaque preuve ; Évaluation (15) : mAP50 par classe, robustesse aux perturbations, latence |

## 1. Contexte et objectif

Le spécialiste image transforme chaque photo de dommages du dossier en une preuve structurée `ev-image-*` : zone du véhicule, gravité, type de dommage et confiance du modèle. T-06 compare cette zone à celle du devis si la gravité fait partie de `IMAGE_DAMAGE_SEVERITIES`. L'arbitre ne lit que ces preuves (ARCHITECTURE.md). Une image inexploitable ne produit **aucune** preuve. Elle produit un état explicite `low_quality`. Le SVG du kit est jugé sur ses pixels. Ses textes (`<title>`, `<desc>`, `<text>`) ne servent jamais de preuve.

## 2. Hors périmètre

- Second avis par un modèle vision-langage (ADR-011, `PROPOSED`) : aucun LLM ni VLM n'est appelé dans ce ticket, directement ou via `vericlaim.llm`.
- Aucun signal n'est tiré du texte des SVG, même avec une faible confiance : ce texte est retiré avant la rastérisation et n'est jamais lu (§3.2).
- Validation des chemins et classification des pièces (T-01), comparaison intermodale (T-06), décision (T-08), intégration dans l'orchestrateur (T-09, faite par Marouane après la fusion, demandée via HANDOFF).
- Détection de retouche ou de réutilisation d'image (piste T-07 ou suivi).
- Entraînement local : YOLO s'entraîne sur GPU Kaggle (`training/yolo_vehide.ipynb`, ADR-010). L'inférence locale tourne uniquement sur CPU.

## 3. Interfaces

### 3.1 Spécialiste et ports de modèles (`vericlaim.agents.image`)

```python
from PIL import Image
from vericlaim.contracts import ClaimContext, SpecialistResult

class ModelUnavailableError(RuntimeError):
    """Levée par un port dont le modèle ne peut pas être chargé (poids absents, import impossible)."""

@dataclass(frozen=True, slots=True)
class Detection:
    damage_type: str                                 # code canonique ∈ IMAGE_DAMAGE_TYPES
    confidence: float                                # [0, 1]
    box: tuple[float, float, float, float]           # x1, y1, x2, y2 normalisés : 0 ≤ x1 < x2 ≤ 1, 0 ≤ y1 < y2 ≤ 1

class DamageDetector(Protocol):                      # YOLO VehiDE en production
    @property
    def model_version(self) -> str: ...
    def detect(self, image: Image.Image) -> Sequence[Detection]: ...

class ZeroShotClassifier(Protocol):                  # CLIP en production
    @property
    def model_version(self) -> str: ...
    def probabilities(self, image: Image.Image, prompts: Sequence[str]) -> Sequence[float]: ...

def default_detector(weights: Path | None = None) -> DamageDetector | None: ...
def default_zero_shot() -> ZeroShotClassifier | None: ...
def weights_version(path: Path) -> str: ...          # "sha256:" + 12 premiers hex du fichier

class ImageSpecialist:
    name = "image"
    def __init__(self, *, detector: DamageDetector | None = ..., zero_shot: ZeroShotClassifier | None = ...) -> None: ...
    async def run(self, ctx: ClaimContext) -> SpecialistResult: ...
```

- Ces types sont **locaux à T-04**. Ce ne sont pas des contrats partagés : aucun changement de `contracts/`, aucun ADR.
- **Injection** : un argument omis prend la valeur de `default_detector()` ou de `default_zero_shot()`, appelées à la construction par leur nom dans le module (une doublure substituée à ces fonctions est donc utilisée). Un `None` explicite signifie que le modèle est absent. Les tests injectent des ports factices : aucun poids, aucun GPU, aucun réseau, aucun `torch`.
- **Paresse** : `default_detector` vérifie le chemin des poids (`IMAGE_YOLO_WEIGHTS_ENV` sinon `IMAGE_YOLO_WEIGHTS_PATH`). Il vérifie aussi la taille (≤ `IMAGE_YOLO_MAX_WEIGHTS_MB`) et la présence d'`ultralytics` avec `importlib.util.find_spec`, sans rien importer. Il retourne `None` si une condition échoue. `default_zero_shot` fait de même pour `open_clip`. Les adaptateurs réels chargent leur modèle au premier appel de `detect` ou de `probabilities`, puis le gardent en cache dans l'instance. L'inférence se fait sur CPU (`device="cpu"`). Un échec de chargement lève `ModelUnavailableError`, et l'instance considère ensuite ce port comme absent.
- L'adaptateur YOLO convertit les classes VehiDE avec `IMAGE_VEHIDE_CLASSES`. Il retourne toutes les boîtes de confiance ≥ `IMAGE_YOLO_RAW_CONFIDENCE`. Son `model_version` vaut `weights_version(poids)`. L'adaptateur CLIP calcule les probabilités par softmax des similarités image-texte et met en cache les embeddings des prompts. Son `model_version` vaut `"<IMAGE_CLIP_MODEL>/<IMAGE_CLIP_PRETRAINED>"`. Les appels d'API (Ultralytics, open_clip, resvg-py) sont vérifiés avec context7 au GREEN.
- Les images sont traitées **séquentiellement**, dans l'ordre des pièces du contexte : pour chaque image, le port de dommage est appelé avant le port zero-shot, et chaque appel d'un port porte sur une seule image.
- `run` exécute le travail CPU dans `asyncio.to_thread` et journalise en JSON `claim_id`, `step="image"`, `duration_ms` et `status`, comme T-03.

### 3.2 Chargement et contrôle qualité (avant tout modèle)

Les pièces traitées sont celles de `Attachment.kind == "image"`, dans l'ordre du contexte. Les chemins sont résolus par rapport à `ctx.base_dir`.

1. **Lecture.**
   - **Raster** (`.png`, `.jpg`, `.jpeg`, `.webp`) : lecture avec Pillow, application de `ImageOps.exif_transpose`, conversion en `RGB`. L'alpha est composité sur un fond blanc.
   - **SVG** : parsing XML. Un document qui contient `<!DOCTYPE` ou `<!ENTITY` est refusé. Avant le rendu, le SVG est **assaini** : sont retirés les éléments `IMAGE_SVG_STRIPPED_TAGS`, leur contenu et tous les attributs `aria-*`, ainsi que tout `<image>` dont le `href` ou le `xlink:href` ne commence pas par `data:`. Le rendu se fait avec `resvg_py.svg_to_bytes(svg_string=…, skip_system_fonts=True)` à la taille intrinsèque, ramenée à un grand côté ≤ `IMAGE_SVG_MAX_SIDE_PX`, puis le résultat est converti en `RGB`.
   - Toute exception de lecture ou de rendu, y compris `DecompressionBombError`, donne `image_unreadable`.
2. **Taille** : `min(largeur, hauteur) < IMAGE_MIN_SIDE_PX` donne `image_too_small`.
3. **Netteté** : niveaux de gris Pillow `L`, réduction LANCZOS si le grand côté dépasse `IMAGE_SHARPNESS_LONG_SIDE_PX`, laplacien à 4 voisins `[[0,1,0],[1,-4,1],[0,1,0]]` calculé avec numpy sur la zone valide, puis variance de population. Une valeur `< IMAGE_MIN_SHARPNESS` donne `image_blurry`.

Le premier contrôle en échec arrête le traitement de l'image : une seule erreur, aucun appel de modèle. Mesures du 2026-12-09 sur les SVG du kit assainis et rendus en 1200×700 : netteté de 290,7 (avant), 515,1 (côté gauche) et 348,4 (arrière). Après un flou gaussien de rayon 1, elle tombe entre 46 et 69 ; de rayon 2, entre 7 et 11. Le seuil de 100 laisse passer le kit avec une marge d'environ ×3 et rejette les images floues dès le rayon 1. Le rendu prend environ 50 ms par SVG.

### 3.3 Analyse d'une image exploitable

- **Dommage par YOLO** si un détecteur est disponible. On garde les détections de confiance ≥ `IMAGE_DAMAGE_MIN_CONFIDENCE`, triées par confiance décroissante puis par boîte.
  - Avec au moins une détection gardée : `damage_type` est le type de la première, `damage_confidence` sa confiance. La gravité est le maximum entre deux valeurs. La première vient de la plus grande surface relative de boîte, `(x2−x1)(y2−y1)` : `< IMAGE_SEVERITY_AREA_BOUNDS[0]` donne `minor`, `< IMAGE_SEVERITY_AREA_BOUNDS[1]` donne `moderate`, sinon `severe`. La seconde est le plancher `IMAGE_SEVERITY_FLOOR_BY_TYPE` de chaque type gardé. L'ordre est `minor < moderate < severe`.
  - Sans détection gardée : `severity="none"`, `damage_type="none"`.
- **Dommage par CLIP (repli)** si le détecteur est absent ou lève `ModelUnavailableError`. Les probabilités sont calculées sur les valeurs de `IMAGE_CLIP_DAMAGE_PROMPTS`, dans l'ordre des clés. Il y a dommage si la clé de probabilité maximale n'est pas `none` et si cette probabilité est ≥ `IMAGE_DAMAGE_MIN_CONFIDENCE`. Dans ce cas, la gravité est l'argmax de `IMAGE_CLIP_SEVERITY_PROMPTS` et `boxes=[]`. Sinon, `severity="none"` et `damage_type="none"`.
- **Zone** : argmax des probabilités de `ZeroShotClassifier` sur les valeurs de `IMAGE_ZONE_PROMPTS`. La zone publiée est la **clé**, un libellé français normalisé (minuscules, sans accents). `zone_confidence` est la probabilité correspondante. En cas d'égalité, la première clé l'emporte, comme pour tout argmax de ce §.
- **Confiance de la preuve**, arrondie à `IMAGE_CONFIDENCE_DECIMALS` décimales :
  - avec dommage, `min(damage_confidence, zone_confidence)` ;
  - sans dommage, `min(1 − max_damage, zone_confidence)`. `max_damage` est la confiance maximale de **toutes** les détections retournées pour YOLO, ou la probabilité maximale des clés autres que `none` pour CLIP. Elle vaut 0 s'il n'y en a aucune.
- **Validation des sorties de port** : une sortie invalide donne `inference_failed`. Pour `Detection`, cela couvre un type inconnu, une confiance hors [0, 1] ou non finie et une boîte non normalisée ou dégénérée. Pour les probabilités, cela couvre une longueur différente du nombre de prompts, une valeur non finie ou hors [0, 1] et une somme hors `1 ± 1e-3`.

### 3.4 Preuve publiée (une par image exploitable)

| Champ | Valeur |
|---|---|
| `evidence_id` | `ev-image-<slug>` (§3.5) |
| `source_type` | `image` |
| `source_ref` | `Attachment.path` tel que déclaré (aucun chemin absolu ajouté) |
| `confidence` | §3.3 |
| `claim` | Gabarit fixe et rien d'autre : avec dommage, `L'image montre un dommage <IMAGE_SEVERITY_LABELS_FR[severity]> de type <IMAGE_DAMAGE_LABELS_FR[damage_type]> sur la zone <zone>.` ; sans dommage, `L'image ne montre aucun dommage visible sur la zone <zone>.` |
| `attributes.zone` | clé de `IMAGE_ZONE_PROMPTS` (str) |
| `attributes.severity` | exactement `minor`, `moderate`, `severe` ou `none` |
| `attributes.damage_type` | `IMAGE_DAMAGE_TYPES` ou `none` |
| `attributes.damage_confidence`, `attributes.zone_confidence` | flottants arrondis (§3.3) ; `damage_confidence` = `1 − max_damage` sans dommage |
| `attributes.model` | `yolo` ou `clip` (source du dommage) |
| `attributes.model_version` | `model_version` du port de dommage |
| `attributes.zone_model_version` | `model_version` du port zero-shot |
| `attributes.boxes` | liste de `{"damage_type", "confidence", "box": [x1, y1, x2, y2]}` des détections gardées, dans l'ordre de §3.3, arrondies ; `[]` pour CLIP |
| `attributes.width`, `attributes.height`, `attributes.sharpness` | mesures du §3.2 (après rastérisation pour un SVG) ; netteté arrondie |
| `attributes.rasterized_from_svg` | booléen |

Tous les attributs sont sérialisables en JSON. La trace d'exécution (modèle, version, confiance, boîtes) vit dans `attributes`, qui accepte tout objet (`Evidence.attributes: dict[str, Any]`, schéma du kit `"type": "object"`) : aucun changement de contrat.

### 3.5 Identifiants

- Les slugs sont attribués à **toutes** les pièces image avant tout contrôle. L'identifiant d'une image ne dépend donc pas de la qualité des autres.
- Construction : nom du fichier sans extension, NFKD puis suppression des diacritiques, passage en minuscules, chaque suite de caractères hors `[a-z0-9]` remplacée par `-`, retrait des `-` aux extrémités. Le slug est tronqué à `IMAGE_SLUG_MAX_LENGTH` caractères puis les `-` finaux sont retirés. Un slug vide devient `image`.
- Collisions : si le slug est déjà attribué, on ajoute `-<rang>`, où `rang` est le rang de la pièce parmi les images, à partir de 1. On recommence tant que le slug reste pris.
- Le résultat respecte `^ev-[a-z0-9-]+$`. Il est unique dans le résultat et stable d'un processus à l'autre.

### 3.6 Erreurs et statut

Chaque `SpecialistError` porte `source_ref` = chemin déclaré de la pièce, ou `claim#/attachments` lorsqu'aucune image n'est fournie. Son `message` commence par `<code>: `, et seule une phrase fixe suit ce préfixe, sans texte tiré de la pièce.

| Code | `state` |
|---|---|
| `no_image` | `invalid_input` |
| `image_unreadable`, `image_too_small`, `image_blurry` | `low_quality` |
| `model_unavailable`, `inference_failed` | `extraction_failed` |

Le statut est déterminé dans cet ordre :

1. `invalid_input` s'il n'y a aucune image ;
2. sinon `extraction_failed` si une erreur `extraction_failed` existe ;
3. sinon `low_quality` si une erreur `low_quality` existe ;
4. sinon `ok`.

Les preuves des images analysées avec succès sont conservées dans tous les cas.

### 3.7 Bloc « SPEC-04 » ajouté en fin de `src/vericlaim/config.py` (dès le RED, les tests l'importent)

| Nom | Valeur | Rôle |
|---|---|---|
| `IMAGE_MIN_SIDE_PX` | `256` | côté minimal |
| `IMAGE_SHARPNESS_LONG_SIDE_PX` | `1024` | réduction avant le laplacien |
| `IMAGE_MIN_SHARPNESS` | `100.0` | variance minimale du laplacien (§3.2) |
| `IMAGE_SVG_MAX_SIDE_PX` | `2048` | grand côté maximal de rendu |
| `IMAGE_SVG_STRIPPED_TAGS` | `{"title", "desc", "text", "metadata", "script", "foreignObject"}` | éléments retirés avant rendu (`tspan`/`textPath` partent avec `text`) |
| `IMAGE_YOLO_WEIGHTS_PATH` | `"training/weights/yolo-vehide.pt"` (str, relatif à la racine du dépôt) | poids par défaut |
| `IMAGE_YOLO_WEIGHTS_ENV` | `"VERICLAIM_YOLO_WEIGHTS"` | surcharge du chemin |
| `IMAGE_YOLO_MAX_WEIGHTS_MB` | `25.0` | ADR-010 |
| `IMAGE_YOLO_IMGSZ` | `640` | taille d'inférence |
| `IMAGE_YOLO_RAW_CONFIDENCE` | `0.05` | plancher des boîtes retournées |
| `IMAGE_DAMAGE_MIN_CONFIDENCE` | `0.25` | dommage retenu (YOLO et CLIP) |
| `IMAGE_CLIP_MODEL` / `IMAGE_CLIP_PRETRAINED` | `"ViT-B-32"` / `"laion2b_s34b_b79k"` | modèle zero-shot |
| `IMAGE_VEHIDE_CLASSES` | `{"mop_lom": "dent", "tray_son": "scratch", "rach": "tear", "thung": "puncture", "vo_kinh": "broken_glass", "be_den": "broken_lamp", "mat_bo_phan": "missing_part"}` | classes VehiDE → codes |
| `IMAGE_DAMAGE_TYPES` | valeurs de `IMAGE_VEHIDE_CLASSES` | codes canoniques |
| `IMAGE_DAMAGE_LABELS_FR` | `dent`→`bosse`, `scratch`→`rayure`, `tear`→`déchirure`, `puncture`→`perforation`, `broken_glass`→`vitre brisée`, `broken_lamp`→`feu cassé`, `missing_part`→`pièce manquante` | gabarit `claim` |
| `IMAGE_SEVERITY_LABELS_FR` | `minor`→`léger`, `moderate`→`modéré`, `severe`→`important` | gabarit `claim` |
| `IMAGE_SEVERITY_AREA_BOUNDS` | `(0.01, 0.15)` | surface relative → gravité |
| `IMAGE_SEVERITY_FLOOR_BY_TYPE` | `{"broken_glass": "moderate", "missing_part": "moderate", "tear": "moderate", "puncture": "moderate"}` | gravité minimale par type |
| `IMAGE_CLIP_DAMAGE_PROMPTS` | `none` puis un prompt anglais par code, dans l'ordre de `IMAGE_DAMAGE_TYPES` (`"a photo of an undamaged car"`, `"a photo of a car with a dent"`, …) ; texte exact dans `config.py` | repli CLIP |
| `IMAGE_CLIP_SEVERITY_PROMPTS` | `minor`, `moderate`, `severe` → prompts anglais | repli CLIP |
| `IMAGE_ZONE_PROMPTS` | `pare-chocs avant`, `pare-chocs arriere`, `capot`, `coffre`, `pare-brise`, `toit`, `aile avant gauche`, `aile avant droite`, `aile arriere gauche`, `aile arriere droite`, `portiere avant gauche`, `portiere avant droite`, `portiere arriere gauche`, `portiere arriere droite`, `phare avant`, `feu arriere`, `retroviseur`, `roue` → prompts anglais (`"a photo of the front left door of a car"`, …) ; texte exact dans `config.py` | zones normalisées |
| `IMAGE_CONFIDENCE_DECIMALS` | `4` | arrondi |
| `IMAGE_SLUG_MAX_LENGTH` | `48` | §3.5 |

Les bornes de gravité et les prompts sont des heuristiques : VehiDE ne fournit aucune étiquette de gravité. Ces valeurs sont documentées et réglées sur la partie réglage (§7), jamais sur le test.

## 4. Exigences (EARS)

- **REQ-1** (ubiquitaire) : Le spécialiste doit implémenter `Specialist` (`name="image"`, `run` asynchrone). Il doit publier exactement une preuve conforme au §3.4 pour chaque image exploitable, `agent="image"`.
- **REQ-2** (événement) : Quand le contexte ne contient aucune pièce `image`, le spécialiste doit retourner `invalid_input`, sans preuve, avec une erreur `invalid_input` `no_image` rattachée à `claim#/attachments`, sans appeler aucun modèle.
- **REQ-3** (état indésirable) : Si une image est illisible, trop petite ou floue au sens du §3.2, alors le spécialiste doit produire pour elle une erreur `low_quality` portant le code du premier contrôle en échec. Il ne doit publier aucune preuve ni appeler aucun modèle pour cette image.
- **REQ-4** (ubiquitaire) : Le spécialiste doit assainir puis rastériser chaque SVG conformément au §3.2 et n'analyser que ses pixels. Le texte du SVG (éléments retirés, attributs `aria-*`, références externes) ne doit influencer ni la sortie ni aucun champ publié.
- **REQ-5** (événement) : Quand un détecteur est disponible, le spécialiste doit dériver `damage_type`, `severity`, `boxes` et `damage_confidence` des détections selon le §3.3, avec `model="yolo"`.
- **REQ-6** (état) : Tant que le détecteur est absent ou que son chargement a levé `ModelUnavailableError`, le spécialiste doit dériver le dommage du classifieur zero-shot selon le §3.3, avec `model="clip"` et `boxes=[]`.
- **REQ-7** (ubiquitaire) : Le spécialiste doit déterminer la zone et la confiance de la preuve avec le classifieur zero-shot, selon le §3.3. La zone publiée doit être une clé de `IMAGE_ZONE_PROMPTS`.
- **REQ-8** (état indésirable) : Si aucun modèle de dommage n'est disponible, ou si le classifieur zero-shot est indisponible, alors le spécialiste doit produire pour chaque image exploitable une erreur `extraction_failed` `model_unavailable`, sans preuve et sans lever d'exception.
- **REQ-9** (état indésirable) : Si un port lève une exception autre que `ModelUnavailableError` ou retourne une sortie invalide (§3.3), alors le spécialiste doit produire une erreur `extraction_failed` `inference_failed` pour cette image seulement et conserver les preuves des autres images.
- **REQ-10** (ubiquitaire) : Les identifiants doivent suivre le §3.5 : déterministes, uniques, conformes au motif, indépendants de la qualité des autres pièces.
- **REQ-11** (ubiquitaire) : Chaque preuve doit tracer le modèle et sa version (`weights_version` pour YOLO), les confiances, les boîtes et les mesures de qualité (§3.4). `weights_version` doit retourner `sha256:` suivi des 12 premiers caractères hexadécimaux du SHA-256 du fichier.
- **REQ-12** (ubiquitaire) : L'import du module et l'exécution sans modèle ne doivent importer ni `torch`, ni `ultralytics`, ni `open_clip`, ni `litellm`, ni `vericlaim.llm`. `default_detector` doit retourner `None` sans import lourd si les poids sont absents ou dépassent `IMAGE_YOLO_MAX_WEIGHTS_MB`.
- **REQ-13** (ubiquitaire) : Le statut et les erreurs doivent suivre le §3.6. Le message d'une erreur ne contient que le préfixe de code et une phrase fixe.
- **REQ-14** (ubiquitaire) : Le spécialiste doit appliquer l'orientation EXIF et fournir aux ports une image `RGB`.
- **REQ-15** (ubiquitaire) : Pour un même contexte et des ports déterministes, deux exécutions doivent produire des preuves et des erreurs identiques.

## 5. Critères d'acceptation

Les tests sont dans `tests/acceptance/test_image.py`. Ils n'utilisent ni GPU, ni réseau, ni poids réels. Les ports sont des factices déterministes qui enregistrent les images reçues (taille, mode, hash SHA-256 des pixels) et les prompts demandés. Les images synthétiques sont générées par le test :

- *damier net* : PNG 640×480 à cases noires et blanches de 16 px ;
- *damier petit* : même motif en 200×150 ;
- *kit flou* : rendu assaini de `damage-left-side.svg`, flou gaussien de rayon 2, enregistré en PNG.

Notations :

- *YOLO factice* : détecteur de version `fake-yolo-1`.
- *CLIP factice* : classifieur de version `fake-clip-1`. Il donne une probabilité de 0,70 au prompt demandé et répartit le reste uniformément.
- *Contexte kit* : `ClaimContext` construit depuis `data/synthetic-dataset/claims.json`, avec `base_dir = data/synthetic-dataset`, comme dans `test_document.py`.

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | Contexte kit `CLM-SYN-001` (puis `CLM-SYN-003`) ; YOLO factice renvoyant `Detection("dent", 0.82, (0.3875, 0.4, 0.5167, 0.5643))` ; CLIP factice favorisant `portiere avant gauche` | `run` | `ok`, aucune erreur, une seule preuve `ev-image-damage-left-side`, `source_type=image`, `source_ref="../sample-claim/damage-left-side.svg"`. Valeurs : `zone="portiere avant gauche"`, `severity="moderate"` (surface ≈ 0,0212), `damage_type="dent"`, `model="yolo"`, `model_version="fake-yolo-1"`, `zone_model_version="fake-clip-1"`, `confidence=0.7`, `damage_confidence=0.82`, `zone_confidence=0.7`, `boxes=[{"damage_type": "dent", "confidence": 0.82, "box": [0.3875, 0.4, 0.5167, 0.5643]}]`, `width=1200`, `height=700`, `sharpness ≥ 100`, `rasterized_from_svg=True`. `claim` est exactement le gabarit avec dommage. Les ports ont reçu une image `RGB` 1200×700. `json.dumps(result.model_dump(mode="json"))` réussit. | REQ-1, REQ-5, REQ-7, REQ-11 |
| AC-2 | Pièces `damage-front-bumper.svg` et `damage-rear-view.svg` du kit ; YOLO factice renvoyant `[]` ; CLIP factice favorisant `pare-chocs avant` | `run` | `ok`, deux preuves `ev-image-damage-front-bumper` et `ev-image-damage-rear-view`, avec `severity="none"`, `damage_type="none"`, `boxes=[]`, `confidence=0.7`, `damage_confidence=1.0` et `claim` exactement le gabarit sans dommage. Les SVG du kit passent le contrôle qualité. | REQ-1, REQ-3, REQ-5 |
| AC-3 | *Damier net* ; YOLO factice paramétré, CLIP factice | `run` pour chaque jeu de détections | Surface 0,005 → `minor` ; 0,01 → `moderate` ; 0,05 → `moderate` ; 0,15 → `severe` ; 0,30 → `severe`. Un `broken_glass` de surface 0,005 donne `moderate`. Une détection unique de confiance 0,20 donne `none`, `boxes=[]` et `damage_confidence=0.8`. Avec deux détections (0,9 `scratch` petite et 0,5 `dent` grande), `damage_type="scratch"`, `boxes` est trié par confiance décroissante et la gravité vient de la plus grande surface. | REQ-5 |
| AC-4 | Contexte kit `CLM-SYN-004` (devis seul) ; puis un dossier sans pièce | `run` | `invalid_input`, aucune preuve, une erreur `invalid_input` sur `claim#/attachments` dont le message commence par `no_image: `. Les ports factices n'ont reçu aucun appel. | REQ-2, REQ-13 |
| AC-5 | Une pièce seule parmi : (a) *kit flou* ; (b) *damier petit* ; (c) PNG tronqué aux 20 premiers octets ; (d) texte brut nommé `.jpg` ; (e) SVG mal formé `<svg`; (f) SVG avec `<!DOCTYPE` et `<!ENTITY` | `run` | `low_quality`, aucune preuve, une erreur `low_quality` avec `source_ref` = chemin déclaré et préfixe `image_blurry: ` (a), `image_too_small: ` (b) ou `image_unreadable: ` (c–f). Les ports n'ont reçu aucun appel. | REQ-3, REQ-13 |
| AC-6 | Copies de `damage-left-side.svg` : (a) `<title>`, `<desc>` et les deux `<text>` remplacés par `ZQX-SENTINEL-4410 pare-chocs arriere droit severe` ; (b) ajout d'un `aria-label` sentinelle ; (c) ajout de `<image href="file:///C:/Windows/win.ini">`. Le YOLO factice renvoie une détection **seulement** si le hash reçu est celui de l'original ; CLIP factice | `run` sur l'original puis sur chaque copie | Les hashes de pixels reçus sont identiques. `model_dump` sans `duration_ms` est identique à celui de l'original. La sentinelle n'apparaît nulle part dans le résultat sérialisé. Un espion sur `resvg_py.svg_to_bytes` montre que le XML transmis pour (c) ne contient plus ni `<image` ni `win.ini`. Contrôle : changer `fill="#dc4b4b"` en `fill="#3b7d3b"` change le hash reçu. | REQ-4 |
| AC-7 | (a) Une image *damier net*, `detector=None` et CLIP factice favorisant `scratch` (dommage), `moderate` (gravité) et `capot` (zone) ; (b) deux images *damier net*, YOLO factice qui lève `ModelUnavailableError` à chaque appel, même CLIP ; (c) une image *damier net*, YOLO factice disponible | `run` | (a) et (b) : `ok`, `model="clip"`, `model_version="fake-clip-1"`, `damage_type="scratch"`, `severity="moderate"`, `zone="capot"`, `boxes=[]` sur chaque preuve. En (b), le détecteur n'est appelé qu'une seule fois pour les deux images. (c) : `model="yolo"` ; CLIP n'a reçu que les prompts de `IMAGE_ZONE_PROMPTS`. | REQ-6, REQ-7 |
| AC-8 | *Damier net* ; (a) `detector=None, zero_shot=None` ; (b) YOLO factice disponible, `zero_shot=None` ; (c) en sous-processus : import du module, `default_detector(<chemin absent>)`, `default_detector(<fichier creux de 26 Mo>)`, puis `run` de `ImageSpecialist(detector=None, zero_shot=None)`, puis `run` de `ImageSpecialist()` avec `VERICLAIM_YOLO_WEIGHTS` vers un fichier absent et `open_clip` rendu non importable ; (d) `ImageSpecialist()` avec des doublures substituées à `default_detector` et `default_zero_shot` | `run` | (a) et (b) : `extraction_failed`, aucune preuve, une erreur `extraction_failed` `model_unavailable: ` par image exploitable, aucune exception. (c) : les deux appels `default_detector` retournent `None`, les deux `run` donnent `extraction_failed` (`model_unavailable`), et `torch`, `ultralytics`, `open_clip`, `litellm` et `vericlaim.llm` sont absents de `sys.modules`. | REQ-8, REQ-12 |
| AC-9 | Deux images : *damier net* puis copie `photo-b.png`. Le port en défaut sur la première image : (a) YOLO factice qui lève `RuntimeError` ; (b) YOLO factice renvoyant une confiance `nan` ; (c) YOLO factice renvoyant une boîte `(0.6, 0.2, 0.4, 0.5)` ; (d) YOLO factice renvoyant le type `rouille` ; (e) CLIP factice renvoyant trop de probabilités | `run` | `extraction_failed`, aucune exception, une erreur `inference_failed: ` sur la première pièce, une preuve pour la seconde. (f) Trois pièces : image trop petite, image nette dont le YOLO factice lève une erreur, image nette analysée : `extraction_failed` (§3.6), les deux erreurs (`image_too_small`, `inference_failed`) et la preuve de la troisième. | REQ-9, REQ-13 |
| AC-10 | Pièces dans cet ordre : `a/photo.png`, `b/photo.png`, `photo.jpg`, `Photo Été!.png`, `___.png`, puis un nom de 58 caractères `aaaa…a-b.png` (`a` × 47, `-`, `b` × 10) (toutes *damier net*), puis `a/photo.png` remplacée par le *damier petit* | Deux `run` par configuration | Identifiants `ev-image-photo-2`, `ev-image-photo-3`, `ev-image-photo-ete`, `ev-image-image` et `ev-image-` + `a` × 47 (troncature à 48 puis retrait du `-` final), plus `ev-image-photo` quand la première image est nette. Aucun doublon, motif respecté, deux exécutions identiques. Avec le *damier petit*, les cinq autres identifiants sont inchangés. | REQ-10, REQ-15 |
| AC-11 | JPEG *damier net* 640×480 avec l'étiquette EXIF Orientation = 6 ; PNG RGBA 640×480 semi-transparent | `run` | Le YOLO factice a reçu une image `RGB` 480×640 pour le JPEG et une image `RGB` pour le PNG. `width=480` et `height=640` pour le JPEG. | REQ-14 |
| AC-12 | Un fichier de poids factice de 1 Ko au contenu connu | `weights_version` | Retourne `"sha256:"` suivi des 12 premiers caractères hexadécimaux de `hashlib.sha256(contenu)`. | REQ-11 |
| AC-14 | *Damier net* ; `detector=None` ; CLIP factice qui renvoie, pour les prompts de dommage, `none` = 0,60, `dent` = 0,30 et le reste réparti uniformément, et favorise `toit` à 0,70 pour la zone ; puis un second jeu où `dent` = 0,20 est la clé maximale mais sous `IMAGE_DAMAGE_MIN_CONFIDENCE`, avec `none` = 0,10 et le reste réparti uniformément (≈ 0,117 chacun) | `run` | Premier jeu : `ok`, `severity="none"`, `damage_type="none"`, `model="clip"`, `boxes=[]`, `damage_confidence=0.7` (1 − 0,30), `confidence=0.7`, `zone="toit"`, `claim` exactement le gabarit sans dommage ; le prompt de gravité n'est pas demandé. Second jeu : `severity="none"`, `damage_type="none"`, `damage_confidence=0.8`. | REQ-6, REQ-11 |
| AC-13 | Preuves de AC-1 pour `CLM-SYN-001` et preuves de `DocumentSpecialist` sur le devis du kit (zone `aile avant gauche et portiere avant gauche`) ; puis même image avec un CLIP factice favorisant `pare-chocs arriere` | `vericlaim.consistency.audit` | Pas de `zone_mismatch` dans le premier cas. Dans le second, un `zone_mismatch` cite exactement l'identifiant `ev-image-damage-left-side` et la preuve de zone du devis. | REQ-1, REQ-7 |

## 6. Cas d'erreur et états

| Situation | Statut | État d'erreur (code) | Effet sur la décision |
|---|---|---|---|
| Aucune pièce image | `invalid_input` | `invalid_input` (`no_image`) | R3 → revue humaine si une photo est exigée (`DAMAGE_IMAGE_REQUIRED_FOR`). R2 passe avant R3, donc `CLM-SYN-004` reste un refus. |
| Image illisible, trop petite, floue | `low_quality` | `low_quality` (`image_*`) | Aucune preuve image ; R3 → revue humaine |
| Aucun modèle, ou zero-shot absent | `extraction_failed` | `extraction_failed` (`model_unavailable`) | R3 → revue humaine ; le pipeline va au bout |
| Exception ou sortie invalide d'un modèle | `extraction_failed` | `extraction_failed` (`inference_failed`) | Idem, preuves des autres images conservées |
| Zone image ≠ zone devis (gravité endommagée) | `ok` | — | T-06 : `zone_mismatch` (signal mineur, jamais une preuve de fraude) |

## 7. Métriques et seuils

Protocole et fuite : la validation officielle VehiDE (`0Val_via_annos.json`) sert à l'entraînement YOLO pour l'arrêt anticipé (`PATIENCE`) et le choix de `best.pt`. Le mAP mesuré dessus est donc une **métrique de sélection**, légèrement optimiste : le rapport la présente comme telle, jamais comme une mesure sur un test caché. Les seuils et heuristiques de T-04 (`IMAGE_DAMAGE_MIN_CONFIDENCE`, `IMAGE_SEVERITY_AREA_BOUNDS`, `IMAGE_SEVERITY_FLOOR_BY_TYPE`, prompts CLIP) se règlent uniquement sur une partie de réglage de 10 % tirée de `0Train` avec une graine fixe, jamais sur `0Val`. La mesure finale du spécialiste image se fait sur le split caché du banc T-10 (AGENTS.md §2, point 7). Le notebook `training/yolo_vehide.ipynb` produit les métriques suivantes, à verser dans `results/` via HANDOFF.

- **Détection YOLO** sur la validation VehiDE (métrique de sélection, voir ci-dessus) : mAP50 **par classe** (7 classes) et mAP50-95 global, taille des poids (< 25 Mo, exigée) et `weights_version`. Objectif indicatif : mAP50 global ≥ 0,30, sans gel ; une classe sous 0,10 est signalée dans le rapport.
- **Repli CLIP** sur la validation VehiDE (CLIP n'est ni entraîné ni réglé dessus) : exactitude du type de dommage (top-1, sur l'étiquette majoritaire de l'image) et rappel « dommage présent ».
- **Kit** (3 SVG, étiquettes de `data/sample-claim/expected-evidence-store.json`) : exactitude de la zone (exacte, et au sens de T-06 avec au moins un mot significatif commun) et de la gravité, avec les vrais modèles. Ces valeurs sont rapportées, non gelées : il s'agit de dessins synthétiques hors de la distribution des photos.
- **Robustesse** (perturbations T-10) : flou gaussien de rayon 1, 2 et 3 et réduction ×1/4 et ×1/8 sur les rendus du kit et sur 200 images de la validation VehiDE. Objectifs : taux de `low_quality` ≥ 95 % à partir du rayon 2 et dès que le petit côté est < 256 px ; faux `low_quality` sur les images propres ≤ 5 %.
- **Invariance SVG** : 100 % de sorties identiques quand on modifie le texte (AC-6).
- **Latence CPU** sur la machine locale (7,6 Go) : p50 et p95 par image avec les modèles chargés (objectif p95 ≤ 2 s), temps de chargement à froid, pic de RAM (objectif < 2,5 Go).

## 8. Matrice de traçabilité

| REQ | AC | Test (`tests/acceptance/test_image.py`) | Fichier de code | Statut |
|---|---|---|---|---|
| REQ-1, 5, 7, 11 | AC-1 | `test_ac1_kit_left_side_damage_evidence` | `src/vericlaim/agents/image.py` | RED (NotImplementedError) |
| REQ-1, 3, 5 | AC-2 | `test_ac2_kit_clean_views_publish_none_severity` | idem | RED (NotImplementedError) |
| REQ-5 | AC-3 | `test_ac3_severity_from_box_area_and_type_floor` | idem | RED (NotImplementedError) |
| REQ-2, 13 | AC-4 | `test_ac4_no_image_is_invalid_input` | idem | RED (NotImplementedError) |
| REQ-3, 13 | AC-5 | `test_ac5_unusable_image_is_low_quality_without_evidence` | idem | RED (NotImplementedError) |
| REQ-4 | AC-6 | `test_ac6_svg_text_never_changes_output` | idem | RED (NotImplementedError) |
| REQ-6, 7 | AC-7 | `test_ac7_clip_fallback_when_detector_missing` | idem | RED (NotImplementedError) |
| REQ-8, 12 | AC-8 | `test_ac8_no_model_is_extraction_failed_without_heavy_imports`, `test_ac8_omitted_arguments_use_the_default_ports` | idem | RED (NotImplementedError) |
| REQ-9, 13 | AC-9 | `test_ac9_model_failure_is_isolated_per_image`, `test_ac9_quality_error_does_not_hide_inference_failure` | idem | RED (NotImplementedError) |
| REQ-10, 15 | AC-10 | `test_ac10_ids_are_deterministic_and_collision_free` | idem | RED (NotImplementedError) |
| REQ-14 | AC-11 | `test_ac11_exif_orientation_and_rgb` | idem | RED (NotImplementedError) |
| REQ-11 | AC-12 | `test_ac12_weights_version_is_sha256_prefix` | idem | RED (NotImplementedError) |
| REQ-1, 7 | AC-13 | `test_ac13_zone_feeds_consistency_auditor` | idem | RED (NotImplementedError) |
| REQ-6, 11 | AC-14 | `test_ac14_clip_fallback_without_damage` | idem | RED (NotImplementedError) |

## 9. Questions ouvertes

1. **Dépendances (`pyproject.toml`, hors zone, à demander par HANDOFF à Marouane).**
   - Socle requis par les tests : `pillow`, `numpy` et `resvg-py`. Une roue `abi3 win_amd64` autonome existe ; elle a été vérifiée le 2026-12-09.
   - Groupe optionnel `vision`, pour ne pas imposer `torch` à `uv sync` ni aux tests : `ultralytics` et `open-clip-torch`. `cairosvg` est écarté : sa roue est en pur Python, mais il exige la bibliothèque native `libcairo`, absente sous Windows.
   - Ajouter des surcharges mypy `ignore_missing_imports` pour `resvg_py`, `ultralytics` et `open_clip`.
2. **Licence d'Ultralytics** (AGPL-3.0) : elle est acceptable pour un prototype de hackathon non distribué. Marouane doit la valider et la citer dans le rapport. L'alternative sous licence permissive serait un autre détecteur.
3. **Délai de l'orchestrateur** : `SPECIALIST_TIMEOUT_S = 30` s. Le chargement à froid de CLIP, et son téléchargement au premier usage (~600 Mo), peut dépasser ce délai. Faut-il demander à T-09 un préchargement, ou un délai propre à l'agent image ? Le préchargement serait une méthode `warmup()` appelée par la CLI et l'API, hors du chemin chronométré.
4. **Emplacement des poids** : `training/weights/yolo-vehide.pt` est dans la zone de Hiba. ADR-010 permet de versionner les poids s'ils font moins de 25 Mo, ou de les télécharger. Faut-il les versionner ici, ou préférer un dossier `models/` (zone à attribuer) ?
5. **Zone peu sûre** : une zone CLIP de faible confiance peut produire un `zone_mismatch` à tort dans T-06. Faut-il proposer à T-06 un seuil sur `zone_confidence`, via HANDOFF ? T-04 publie déjà `zone_confidence`.
6. **YOLO sans CLIP** donne `extraction_failed` (REQ-8), car aucune zone n'est déterminable : VehiDE n'annote pas les pièces du véhicule. Une heuristique de position des boîtes sera envisagée si le temps le permet.
7. **Classes VehiDE** : la table `IMAGE_VEHIDE_CLASSES` (7 classes) est à confirmer sur `0Train_via_annos.json` dans le notebook avant le GREEN.
