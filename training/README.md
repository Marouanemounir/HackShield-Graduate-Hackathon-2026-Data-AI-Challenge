# training/

Notebooks d'entraînement exécutés sur Kaggle GPU (ADR-010). Ils ne tournent jamais sur la machine locale, qui n'a qu'un CPU.

| Notebook | Ticket | Entrée Kaggle | Sorties (`/kaggle/working/`) |
|---|---|---|---|
| `yolo_vehide.ipynb` | T-04 | [VehiDE](https://www.kaggle.com/datasets/hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection) (Apache 2.0) | `vehide_yolo_best.pt` (< 25 Mo) + `.sha256`, `metrics_vehide.json` (mAP50 global et par classe) |

## Lancer `yolo_vehide.ipynb`

1. Sur Kaggle, créez un notebook et importez ce fichier (*File > Import Notebook*).
2. Ajoutez le jeu VehiDE en *Input*, puis activez l'accélérateur GPU (T4 ou P100) et Internet.
3. Ajustez au besoin la cellule « Paramètres » : `MODEL`, `EPOCHS`, `PATIENCE`, `BATCH`, `RESUME_FROM`.
4. Lancez *Run All*, puis récupérez les sorties dans l'onglet *Output*.

Si la session coupe, utilisez *Save Version*, ajoutez cette sortie en *Input* et renseignez `RESUME_FROM` avec le chemin de son `last.pt`.

## Règles

- Ne commitez ni images, ni jeu de données, ni sorties de cellules. Videz les sorties avant chaque commit.
- Aucun poids de 25 Mo ou plus. Le notebook s'arrête de lui-même si la limite est dépassée : passez alors à `yolo11n.pt`.
- Les métriques publiées sont celles de la validation VehiDE, qui sert aussi à l'arrêt anticipé et au choix de `best.pt` : ce sont des métriques de **sélection**, légèrement optimistes. Elles ne remplacent pas le banc d'évaluation sur le split caché (`eval/`, T-10).
