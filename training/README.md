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

Notebooks d'entraînement (zone ADR-013). Les jeux de données restent **hors du dépôt** (chemin
refusé s'il est dans un dépôt Git) et les sorties des cellules sont vidées avant commit.

## T-07 — `fraud_lightgbm.ipynb` (SPEC-07 §3.4, §7)

A priori tabulaire de fraude : LightGBM sur les cinq variables `FRAUD_PRIOR_FEATURES`, calibré
(isotone ou Platt), avec audit d'équité, sur Kaggle « Vehicle Insurance Claim Fraud Detection »
(`shivamb/vehicle-claim-fraud-detection`, CC0, `fraud_oracle.csv`). Quelques minutes sur CPU ou Kaggle.

```bash
export VERICLAIM_FRAUD_CSV=~/data/vericlaim/fraud_oracle.csv   # hors du dépôt
export VERICLAIM_FRAUD_OUT=~/data/vericlaim/fraud-out          # hors du dépôt (valeur par défaut)
uv run --with lightgbm --with shap --with matplotlib --with scikit-learn --with pandas \
  --with jupyter jupyter nbconvert --to notebook --execute training/fraud_lightgbm.ipynb \
  --output "$VERICLAIM_FRAUD_OUT/fraud_run.ipynb"
```

**Fichiers versionnés** (`FRAUD_ARTIFACT_FILES`) : ce sont les **seuls** fichiers écrits dans
`training/artifacts/`, chacun ≤ 5 000 000 octets, sans aucune ligne du CSV :

- `fraud_lgbm.txt` : modèle LightGBM au format texte ;
- `fraud_calibrator.json` : calibrateur isotone ou Platt, en JSON (pas de pickle) ;
- `fraud_model_card.json` : fiche du modèle (données, exclusions, split, calibration, seuil,
  métriques de test, minima, équité).

**Sorties de travail, non versionnées** : la figure `fraud_shap_importance.png` et les tableaux de
validation croisée vont dans `VERICLAIM_FRAUD_OUT` (par défaut `~/data/vericlaim/fraud-out`). Le
notebook refuse ce dossier s'il est dans un dépôt Git, et s'arrête si `training/artifacts/`
contient un autre fichier que les trois ci-dessus.

**Minima d'un artefact livrable** (SPEC-07 §7) : métriques de test finies dans [0, 1], PR-AUC >
prévalence du test, ROC-AUC ≥ 0,55, ECE ≤ 0,03, FPR de l'a priori plafonné nul à 0,4 et à 0,7,
tailles du split 60/20/20 à une ligne près (9 252 / 3 084 / 3 084 sur 15 420 lignes). Si un
minimum échoue, le notebook lève une erreur **sans écrire** aucun des trois fichiers. Le chargeur
revérifie ces minima et refuse une fiche non livrable. Le scoreur fonctionne alors avec les seules
règles.

La probabilité produite est un **signal** pour une revue fraude, jamais une preuve.
