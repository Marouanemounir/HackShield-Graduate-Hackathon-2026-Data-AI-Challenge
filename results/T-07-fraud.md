# T-07 — Score de fraude explicable : résultats

Le score de fraude est un **signal** qui oriente vers une **revue fraude** humaine. Ce n'est
jamais une preuve (clause C-04). L'a priori tabulaire est plafonné à 0,35 dans le score. Seul, il
ne peut donc ni atteindre `medium` (0,4) ni envoyer un dossier en revue fraude (0,7).

Sources : `training/artifacts/fraud_model_card.json` (fiche) et `training/fraud_lightgbm.ipynb`.
Spécification : `specs/SPEC-07-fraud.md`.

## Jeu de données

| Élément | Valeur |
|---|---|
| Source | Kaggle « Vehicle Insurance Claim Fraud Detection » (`shivamb/vehicle-claim-fraud-detection`, `fraud_oracle.csv`) |
| Licence | CC0 1.0. Stocké hors du dépôt, aucune ligne versionnée |
| Lignes | 15 420 |
| Fraudes (`FraudFound_P = 1`) | 923, prévalence 5,99 % |
| SHA-256 | `8b6aa59764ef4f8b058598d3e8f325ef3623f52f4b1cd4ef946baebb5ccfa9a6` |
| Clé de sinistre | `PolicyNumber` **unique** (une ligne par sinistre) : split stratifié simple, aucune clé commune entre les parties (`split.policy_number_unique = true`) |

## Split

Split stratifié 60/20/20, graine 42. Les hyperparamètres sont choisis par validation croisée
5 plis sur le train (critère PR-AUC). La calibration et le seuil sont choisis sur val. Le test est
lu une seule fois.

| Partie | Lignes | Fraudes | Prévalence |
|---|---|---|---|
| train | 9 252 | 554 | 5,99 % |
| val | 3 084 | 185 | 6,00 % |
| test | 3 084 | 184 | 5,97 % |

Les valeurs sont masquées aléatoirement dans les trois parties (20 % par variable, 50 % pour
`days_policy_claim` et `report_delay_weeks`). Les métriques reflètent ainsi les manques de
l'inférence.

## Variables

**Utilisées (modèle déployé)** : `days_policy_accident`, `days_policy_claim`,
`report_delay_weeks`, `deductible` et `base_policy`. Ce sont les seules variables qui se
dérivent des preuves VeriClaim (SPEC-07 §3.4).

**Exclues** :
- *Sensibles* : `Sex`, `Age`, `AgeOfPolicyHolder` et `MaritalStatus`. Ces caractéristiques
  personnelles n'ont aucun lien causal avec la sincérité d'une déclaration. Le sexe est interdit
  comme facteur de tarification dans l'UE (directive 2004/113/CE, arrêt Test-Achats). Un tri
  automatique fondé sur l'âge ou la situation familiale ne serait pas défendable devant un assuré
  (RGPD art. 22). Ces colonnes servent uniquement à l'audit d'équité sur le test.
- *Identifiants et temps* : `PolicyNumber`, `RepNumber` (risque de fuite) et `Year` (dérive).
- *Non dérivables des preuves* : toutes les autres colonnes. Elles ne servent qu'au modèle de
  référence, qui n'est jamais déployé.

## Modèle déployé et métriques de test

LightGBM avec `num_leaves` 7, `min_child_samples` 50, `learning_rate` 0,03 et 100 arbres, sans
repondération. La calibration est de type **Platt** (meilleur Brier en validation croisée sur val :
0,0547 contre 0,0551 pour l'isotone). Le seuil F1 maximal, choisi sur val, est 0,079.

| Métrique (test, n = 3 084) | Déployé (5 variables) | Référence (25 colonnes) |
|---|---|---|
| Précision | 0,107 | 0,182 |
| Rappel | 0,359 | 0,467 |
| F1 | 0,165 (IC 95 % 0,131–0,199) | 0,262 |
| PR-AUC (prévalence 0,060) | 0,112 (IC 95 % 0,088–0,146) | 0,198 |
| ROC-AUC | 0,672 | 0,818 |
| Brier (calibré / brut) | 0,0556 / 0,0548 | 0,0511 |
| ECE, 10 classes (calibré / brut) | 0,0105 / 0,0029 | 0,0097 |
| Matrice `[[VN, FP], [FN, VP]]` | `[[2349, 551], [118, 66]]` | `[[2513, 387], [98, 86]]` |

**Faux positifs de l'a priori seul aux seuils de l'arbitre** :
- avec le plafond de 0,35 : FPR nul à 0,4 et nul à 0,7, comme l'exige le §7 ;
- sans plafond : FPR de 0,31 % à 0,4 et de 0,03 % à 0,7.

**Coût de la restriction aux variables dérivables** : −0,086 de PR-AUC et −0,146 de ROC-AUC par
rapport à la référence. L'a priori est donc un signal **faible**. Il reste au-dessus du hasard
(PR-AUC ≈ 1,9 × la prévalence). C'est la raison du plafond et de la place dominante des règles.

Sur ce test, la calibration de Platt ne fait pas mieux que les probabilités brutes : ECE 0,0105
contre 0,0029, et Brier 0,0556 contre 0,0548. Le choix a été fait en validation croisée sur val,
sans consulter le test, et il n'a pas été corrigé après coup. Les deux valeurs restent sous le
maximum de 0,03.

**Variables** (moyenne |SHAP| sur le test, en log-odds) : `base_policy` 0,79,
`report_delay_weeks` 0,08, `days_policy_claim` 0,05, `deductible` 0,03 et
`days_policy_accident` 0,01. Une ablation en validation croisée sur le train justifie de garder
`report_delay_weeks` : PR-AUC de 0,118 avec la variable, contre 0,110 sans (SPEC-07 §10 Q7).

## Équité (test, au seuil de val de 0,079)

- `Sex` : FPR de 16,3 % (femmes) contre 19,6 % (hommes), soit un écart de 3,3 points. Il est sous
  l'alerte de 5 points.
- `AgeOfPolicyHolder` : l'écart de FPR atteint **11,7 points**, entre la tranche 31–35 ans
  (14,8 %) et la tranche 51–65 ans (26,6 %), pour les groupes d'au moins 30 non-fraudes. **Cet écart
  est signalé** (`fairness.flagged = true`). L'âge n'est pas une variable du modèle, mais il est
  corrélé à l'ancienneté de la police et à l'étendue de la garantie.
- Portée : ces taux concernent la **classification de l'a priori seul**, au seuil de 0,079. Dans le
  scoreur, l'a priori est plafonné à 0,35. Son FPR est nul aux seuils 0,4 et 0,7 pour tous les
  groupes : il ne fait que moduler un score que seules les règles peuvent porter en revue fraude.

## Minima d'un artefact livrable (SPEC-07 §7)

| Minimum | Valeur | Verdict |
|---|---|---|
| Métriques finies dans [0, 1], matrice 2×2 de somme 3 084 | oui | OK |
| PR-AUC > prévalence du test | 0,112 > 0,060 | OK |
| ROC-AUC ≥ 0,55 | 0,672 | OK |
| ECE ≤ 0,03 | 0,0105 | OK |
| FPR plafonné nul à 0,4 et à 0,7 | 0 et 0 | OK |
| Tailles à ±1 ligne de 9 252 / 3 084 / 3 084, somme de 15 420 | exactes | OK |
| Prévalences à ±0,5 point | écart maximal de 0,02 point | OK |

**Verdict : artefact livrable.** Le chargeur recalcule ces minima à partir de la fiche et les
accepte.

## Artefact versionné

- Version du modèle : `lgbm5-20261210-0a34ab2a`.
- `training/artifacts/` contient exactement trois fichiers : `fraud_lgbm.txt` (93 111 octets),
  `fraud_calibrator.json` (76 octets) et `fraud_model_card.json` (9 941 octets). Aucune ligne du
  CSV n'y figure.
- Une seconde exécution du notebook donne une fiche identique, à l'horodatage près.

## Kit de démonstration (4 cas)

Scores obtenus avec la cohérence réelle de T-06 :

| Cas | Règles seules | Avec l'a priori | Principaux signaux | Pipeline (scoreur par défaut) |
|---|---|---|---|---|
| CLM-SYN-001 | 0,0 | 0,0836 (p = 0,08) | facteur de l'a priori : garantie tous risques | covered, automatic, `low` |
| CLM-SYN-002 | 0,0 | 0,35 (p = 0,67, plafonnée) | facteurs : franchise 500 EUR, tous risques | undetermined, human_review, `unknown` |
| CLM-SYN-003 | 0,725 | 0,7465 (p = 0,08) | devis daté avant le sinistre ; montant très éloigné du devis | undetermined, fraud_review, `high` |
| CLM-SYN-004 | 0,2 (plafond, exposition nulle) | 0,2 | mêmes contradictions ; garantie non applicable | not_covered, automatic, `low` |

Les quatre cas restent conformes à `expected-results.json`, en mode règles seules comme avec
l'a priori réel. Pour CLM-SYN-002, l'a priori seul atteint son plafond de 0,35 et reste sous
`medium`. Latence de `score`, a priori chargé : p95 inférieur à 1 ms sur CPU.

## Limites

- Le jeu est américain et date des années 1990 : sa population diffère de celle de VeriClaim. La
  franchise est en USD à l'entraînement et en EUR à l'inférence, prise telle quelle.
- `report_delay_weeks` est approché à partir des mois et des semaines, sans année de déclaration.
- Les poids des règles sont des avis d'expert. Leur calibration se mesure sur le split caché T-10,
  sans jamais y être réglée.
