# T-04 — Détecteur de dommages YOLO (VehiDE)

## Modèle

| Élément | Valeur |
|---|---|
| Architecture | `yolo11s.pt` (Ultralytics 8.4.231), 9,4 M de paramètres |
| Données | [VehiDE](https://www.kaggle.com/datasets/hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection), licence Apache 2.0, annotations VIA converties en boîtes YOLO |
| Split | celui fourni par le jeu : 11 621 images d'entraînement, 2 324 de validation |
| Entraînement | Kaggle, GPU T4 ×2, 50 époques sur 50, `imgsz` 640, graine 42 (`training/yolo_vehide.ipynb`) |
| Poids versionnés | `training/weights/yolo-vehide.pt`, 19,17 Mo (limite 25 Mo, ADR-010) |
| SHA-256 | `01a17d1b1670c8bba33a13c7323b6ee2126c9935e5db60eb3c4761bf5049a9ad` (`weights_version` = `sha256:01a17d1b1670`) |

## mAP50 sur la validation VehiDE

Métrique de **sélection** : cette validation sert aussi à l'arrêt anticipé et au choix de `best.pt`, elle est donc légèrement optimiste (SPEC-04 §7). La mesure finale du pipeline se fait sur le split caché de T-10.

| Classe VehiDE | Type VeriClaim | Instances | mAP50 | mAP50-95 |
|---|---|---:|---:|---:|
| `vo_kinh` | glass_shatter | 397 | 0,793 | 0,594 |
| `mat_bo_phan` | missing_part | 448 | 0,660 | 0,483 |
| `be_den` | lamp_broken | 458 | 0,560 | 0,317 |
| `thung` | puncture | 417 | 0,470 | 0,292 |
| `tray_son` | scratch | 2 380 | 0,303 | 0,166 |
| `rach` | crack/tear | 963 | 0,301 | 0,175 |
| `mop_lom` | dent | 972 | 0,289 | 0,129 |
| **Global** | | | **0,482** | **0,308** |

Précision 0,588, rappel 0,466. L'objectif de SPEC-04 (mAP50 global ≥ 0,30, aucune classe sous 0,10) est atteint. Les dommages fins (bosses, rayures, déchirures) sont les plus difficiles.

## Comportement mesuré sur le kit (CPU, rapport seulement)

Aucun seuil n'a été réglé sur ces images (protocole SPEC-04 §7).

| Image | Zone obtenue (CLIP) | Zone attendue | Gravité obtenue | Gravité attendue |
|---|---|---|---|---|
| `damage-left-side.svg` | coffre | portière avant gauche | none | moderate |
| `damage-front-bumper.svg` | capot | pare-chocs avant | none | none |
| `damage-rear-view.svg` | capot | arrière | none | none |

- YOLO ne renvoie **aucune boîte** sur les trois dessins du kit, même au seuil 0,05 : ce sont des illustrations vectorielles, hors de la distribution des photos VehiDE. La gravité est correcte sur 2 images sur 3, la zone CLIP sur 0 sur 3.
- Limite à retenir : sur le kit, l'agent image ne contredit pas le devis ; sur de vraies photos, le détecteur s'applique dans son domaine d'entraînement.
- Latence par image, modèles chargés : p50 ≈ 0,36 s, p95 ≤ 0,52 s (objectif p95 ≤ 2 s). Chargement à froid de YOLO + CLIP : ≈ 25 s (cache rempli). `ImageSpecialist.warmup()` charge les deux modèles sans rien analyser et sans lever d'exception ; `Pipeline.warmup()` l'appelle au démarrage, ce qui sort ce coût de l'exécution chronométrée. Le raccordement au démarrage de la CLI et de l'API reste un suivi d'intégration. Pic de RAM ≈ 1,4 Go.

## Reproduire

Notebook `training/yolo_vehide.ipynb` sur Kaggle (GPU, Internet activé, jeu VehiDE en entrée), puis récupérer `vehide_yolo_best.pt` dans l'onglet *Output* et le placer en `training/weights/yolo-vehide.pt`, ou indiquer son chemin dans `VERICLAIM_YOLO_WEIGHTS`.
