# training/

Notebooks d'entraînement (zone ADR-013). Les jeux de données restent **hors du dépôt** (chemin
refusé s'il est dans un dépôt Git) et les sorties des cellules sont vidées avant commit.

## T-07 — `fraud_lightgbm.ipynb` (SPEC-07 §3.4, §7)

A priori tabulaire de fraude : LightGBM sur les cinq variables `FRAUD_PRIOR_FEATURES`, calibré
(isotone ou Platt), avec audit d'équité, sur Kaggle « Vehicle Insurance Claim Fraud Detection »
(`shivamb/vehicle-claim-fraud-detection`, CC0, `fraud_oracle.csv`). Quelques minutes sur CPU ou Kaggle.

```bash
export VERICLAIM_FRAUD_CSV=~/data/vericlaim/fraud_oracle.csv   # hors du dépôt
uv run --with lightgbm --with shap --with matplotlib --with scikit-learn --with pandas \
  --with jupyter jupyter nbconvert --to notebook --execute training/fraud_lightgbm.ipynb \
  --output /tmp/fraud_run.ipynb
```

Artefacts versionnés dans `training/artifacts/` (ou `VERICLAIM_FRAUD_OUT`) : `fraud_lgbm.txt`,
`fraud_calibrator.json`, `fraud_model_card.json`, `fraud_shap_importance.png`. Aucune ligne du
CSV n'y figure. La probabilité produite est un **signal** pour une revue fraude, jamais une preuve.
