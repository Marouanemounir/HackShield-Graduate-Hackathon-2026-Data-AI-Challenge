# SPEC-07 — Score de fraude explicable : signaux à règles, a priori LightGBM, SHAP, calibration

| Champ | Valeur |
|---|---|
| Ticket | T-07 |
| Propriétaire | Hiba (ADR-013) |
| Relecteur | Codex |
| État | DRAFT → G1 → APPROVED |
| Critères de la grille visés | Fraude et décision (15) : signaux explicables, score calibré, revue fraude ; Évaluation (15) : split stratifié, calibration, PR-AUC, matrice de confusion ; Traçabilité (10) : chaque signal cite ses preuves ; Fonctionnement (25) : aucun crash, repli en règles seules |

## 1. Contexte et objectif

Le scoreur remplace `NoFraudModel` (score 0) dans l'étape `fraud` du pipeline (SPEC-09). Il lit **uniquement** les preuves publiées et le `ConsistencyReport`, et produit un `FraudAssessment` : un score dans [0, 1] et des signaux en phrases fixes, chacun citant ses `evidence_id`. L'arbitre (SPEC-08) envoie en revue fraude à `score ≥ FRAUD_REVIEW_THRESHOLD` (0,7) et affiche un risque `medium` à `≥ FRAUD_MEDIUM_THRESHOLD` (0,4).

Le score combine deux sources :

1. des **signaux à règles** tirés des preuves et des constats de T-06 (devis antérieur au sinistre, montant déclaré éloigné du devis, zones différentes, police récente, déclaration tardive…) ;
2. un **a priori tabulaire LightGBM** entraîné hors ligne sur le jeu Kaggle *Vehicle Insurance Claim Fraud Detection* (CC0). Il est calibré et ses contributions SHAP sont traduites en phrases fixes.

Un score ou un signal est un **indice qui oriente vers une revue fraude**. Il n'est jamais une preuve (clause C-04, AGENTS.md §2.4).

## 2. Hors périmètre

- Décision, routage et texte de la lettre : T-08. Le scoreur ne choisit aucune route.
- Recalcul des contradictions : T-06 les établit. Le scoreur lit les constats du rapport et ne compare pas lui-même dates, montants ni zones.
- Intégration dans `Pipeline` (remplacer `NoFraudModel` par défaut) : T-09, faite par Marouane après la fusion et demandée dans HANDOFF. Les tests passent déjà le scoreur par le paramètre `fraud_scorer` existant.
- Signaux qui exigeraient des attributs qu'aucune preuve n'expose aujourd'hui : plafond de garantie (aucune preuve ne le porte), historique de sinistres, retouche ou réutilisation d'image, croisement type d'incident ↔ dommage visible (question ouverte de SPEC-06).
- **Pièce manquante** : jamais un signal de fraude (clause C-03). Une image jointe mais rejetée par T-04 (`low_quality`) ne produit ni preuve, ni signal. R3 la traite déjà.
- Aucun LLM, aucun réseau, aucune lecture de pièce du dossier.

## 3. Interfaces

### 3.1 API publique (`vericlaim.fraud`)

Tous les types ci-dessous sont **locaux** à `vericlaim.fraud`. Aucun type partagé n'est ajouté à `contracts/`, donc aucun ADR n'est requis. Le scoreur satisfait structurellement le protocole `vericlaim.orchestrator.FraudScorer`.

```python
FeatureValue = float | None                      # None = manquant (NaN natif LightGBM)

class FeatureRow(ContractModel):
    values: dict[str, FeatureValue]              # clés exactement FRAUD_PRIOR_FEATURES, dans cet ordre
    sources: dict[str, list[str]]                # variable -> evidence_id d'où elle est dérivée ([] si None)

class PriorPrediction(ContractModel):
    probability: float                           # probabilité calibrée, [0, 1]
    contributions: dict[str, float]              # SHAP (log-odds du modèle brut) par variable ;
                                                 # modèle réel : une clé par variable de
                                                 # FRAUD_PRIOR_FEATURES, même nulle
    model_version: str                           # texte non fiable : filtré au §3.7

class PriorModel(Protocol):                      # port injectable : tests sans lightgbm
    model_version: str
    def predict(self, features: Mapping[str, FeatureValue]) -> PriorPrediction: ...

class ModelUnavailableError(RuntimeError): ...

def extract_features(evidences: Sequence[Evidence]) -> FeatureRow: ...
def rule_signals(evidences: Sequence[Evidence], consistency: ConsistencyReport) -> list[FraudSignal]: ...
def apply_calibration(raw: float, calibrator: Mapping[str, Any]) -> float: ...
def load_prior_model(model_dir: Path = FRAUD_MODEL_DIR) -> PriorModel: ...   # lève ModelUnavailableError

class ExplainableFraudScorer:
    def __init__(
        self,
        prior: PriorModel | None = None,
        loader: Callable[[], PriorModel] | None = load_prior_model,
    ) -> None: ...
    def score(self, evidences: Sequence[Evidence], consistency: ConsistencyReport) -> FraudAssessment: ...
```

- Si `prior` est fourni, il est utilisé et `loader` est ignoré.
- Si `prior` vaut `None` et `loader` est défini, `loader` est appelé **paresseusement** au premier `score`, **au plus une fois** par instance. Un échec (`ModelUnavailableError` ou toute autre exception) est mis en cache : l'instance reste en mode règles seules.
- Si les deux valent `None`, le mode règles seules est choisi explicitement.
- Le constructeur n'ouvre aucun fichier et n'importe pas `lightgbm`.

### 3.2 Lecture des preuves

Les champs sont retrouvés **par `source_type` et par clé d'attribut**, jamais par identifiant exact, comme dans SPEC-06 et SPEC-08. La première preuve qui porte la clé avec une valeur utilisable l'emporte. Une valeur mal typée est traitée comme absente, sans exception. Sont mal typés : un booléen à la place d'un nombre, une chaîne non ISO, un flottant non fini, une liste attendue qui n'en est pas une.

| Attribut | Source (SPEC) | Usage |
|---|---|---|
| `incident_type` | form (02) | `no_visible_damage` |
| `reporting_delay_days` (int) | form, `ev-form-declared-at` (02) | `late_reporting`, `declared_before_incident`, variables de l'a priori |
| `days_since_policy_start` (int), `incident_within_period` (bool) | contract, `ev-policy-period` (02) | `recent_policy`, exposition, a priori |
| `coverage` (liste), `incident_type_covered` (bool) | contract, `ev-policy-coverage` (02) | exposition, a priori |
| `deductible_eur` | contract, `ev-policy-deductible` (02) | a priori |
| `amount_eur` | pdf (03) | `no_visible_damage` (un devis existe) |
| `severity`, `zone` et `confidence` de la preuve | image (04) | `no_visible_damage` |
| `ConsistencyReport.status` et `issues` | T-06 | signaux de contradiction, via `vericlaim.consistency.parse_issue` |

### 3.3 Signaux à règles

Chaque signal est un `FraudSignal` : `code`, `description`, `weight` et `evidence_ids`. La `description` est **exactement** le gabarit ci-dessous. Elle ne contient aucun texte issu des pièces, seulement des entiers. Le poids vient de `FRAUD_RULE_WEIGHTS`. Un même code produit **au plus un** signal. Ce signal cite l'union ordonnée, sans doublon, des identifiants de tous ses déclencheurs.

| Code | Condition | Preuves citées | Gabarit exact | Poids |
|---|---|---|---|---|
| `estimate_before_incident` | constat T-06 de ce code | ids du constat | `Devis daté avant la date déclarée du sinistre.` | 0,50 |
| `amount_mismatch` | constat T-06 de ce code | ids du constat | `Montant déclaré très éloigné du devis (écart supérieur à 20 %).` | 0,45 |
| `declared_before_incident` | `reporting_delay_days < 0` | preuve du délai, preuve `incident_date` | `Déclaration enregistrée avant la date déclarée du sinistre.` | 0,50 |
| `consistency_unspecified` | statut `inconsistent` (resp. `ambiguous`) sans aucun constat utilisable de la gravité correspondante | aucune | `Contrôle de cohérence en contradiction sans constat lisible.` (resp. `Contrôle de cohérence ambigu sans constat lisible.`) | 0,45 (resp. 0,15), `FRAUD_UNSPECIFIED_CONSISTENCY_WEIGHTS` |
| `no_visible_damage` | `incident_type` ∈ `DAMAGE_IMAGE_REQUIRED_FOR`. Au moins une preuve image a une `severity` ∈ {`minor`, `moderate`, `severe`, `none` (`FRAUD_NO_DAMAGE_SEVERITY`)} et une `confidence` ≥ `FRAUD_MIN_IMAGE_CONFIDENCE`, et **aucune** d'elles n'a une `severity` ∈ `IMAGE_DAMAGE_SEVERITIES`. Au moins un devis porte un `amount_eur` | ces preuves image, preuve du montant de devis, preuve `incident_type` | `Aucun dommage visible sur les photos exploitables alors qu'un devis de réparation est fourni.` | 0,30 |
| `recent_policy` | `0 ≤ days_since_policy_start ≤ FRAUD_RECENT_POLICY_DAYS` (30) | preuve de la période | `Sinistre survenu {n} jours après le début de la police.` | 0,25 |
| `zone_mismatch` | constat T-06 de ce code | ids du constat | `Zone endommagée de la photo différente de la zone réparée du devis.` | 0,20 |
| `late_reporting` | `reporting_delay_days > FRAUD_LATE_REPORT_DAYS` (30) | preuve du délai | `Sinistre déclaré {n} jours après sa survenue.` | 0,20 |
| `amount_gap` | constat T-06 de ce code | ids du constat | `Montant déclaré un peu éloigné du devis (écart entre 5 et 20 %).` | 0,15 |
| `estimate_conflict` | constat T-06 de ce code | ids du constat | `Plusieurs devis portent des montants différents.` | 0,15 |

**Constats utilisables.** Un constat est utilisable s'il passe `parse_issue` et si **tous** ses `evidence_ids` sont présents dans `evidences`. Sinon il est ignoré, sans exception, comme dans l'arbitre (SPEC-08 « constat illisible »). Le statut du rapport continue de compter via `consistency_unspecified`.

**Choix des poids** (avis d'expert, pas un apprentissage : aucune donnée étiquetée VeriClaim n'est utilisable pour les régler sans fuite) :
- une contradiction `material` seule donne un risque `medium` (poids dans [0,4 ; 0,7[) ;
- deux contradictions `material` distinctes atteignent la revue fraude : `1 − (1 − 0,50)(1 − 0,45) = 0,725 ≥ 0,7` (combinaison du §3.6, sans hypothèse d'indépendance) ;
- un signal `minor` seul reste `low` (poids < 0,4) ;
- `declared_before_incident` est traité comme un constat `material`.

La police récente et la déclaration tardive sont des indicateurs classiques de la lutte anti-fraude. Le seuil de 30 jours reprend la plus haute tranche du jeu Kaggle (`15 to 30`), au-delà du délai contractuel usuel de 5 jours ouvrés : un simple retard n'est pas un signal.

### 3.4 A priori tabulaire (LightGBM)

**Jeu d'entraînement.** Kaggle *Vehicle Insurance Claim Fraud Detection* (`fraud_oracle.csv`, CC0, environ 15 420 lignes, environ 6 % de `FraudFound_P = 1`). Il est stocké **hors du dépôt**. Le notebook lit son chemin dans la variable d'environnement `VERICLAIM_FRAUD_CSV` (ou `/kaggle/input/...` sur Kaggle) et inscrit son SHA-256 dans la fiche du modèle.

**Variables exclues** (`FRAUD_EXCLUDED_COLUMNS`) :
- *Sensibles*, pour l'équité : `Sex`, `Age`, `AgeOfPolicyHolder`, `MaritalStatus`. Ce sont des caractéristiques personnelles sans lien causal avec la sincérité d'une déclaration. Le droit de l'UE interdit le sexe comme facteur de tarification (directive 2004/113/CE, arrêt Test-Achats C-236/09). Un tri automatique fondé sur l'âge ou la situation familiale serait discriminatoire et non défendable devant un assuré (RGPD art. 22). Leurs proxys directs sont aussi exclus : `AgeOfPolicyHolder` pour l'âge. Aucune variable retenue n'en dérive.
- *Identifiants et temps* : `PolicyNumber`, `RepNumber` (identifiants, risque de fuite) et `Year` (dérive temporelle).
- *Non dérivables des preuves VeriClaim* : toutes les autres colonnes (`Fault`, `Make`, `VehiclePrice`, `PoliceReportFiled`, `WitnessPresent`, `PastNumberOfClaims`, `AgentType`, etc.). Un modèle qui en dépend verrait à l'inférence une distribution sans rapport avec l'entraînement.

Les colonnes sensibles servent **uniquement** à l'audit d'équité sur le test (§7), jamais à l'entraînement ni à l'inférence.

**Table de correspondance** (`FRAUD_PRIOR_FEATURES`, dans cet ordre ; le modèle déployé n'utilise que ces cinq variables) :

| Variable | Colonne(s) Kaggle → valeur d'entraînement | Preuve VeriClaim → valeur d'inférence | Absente si |
|---|---|---|---|
| `days_policy_accident` | `Days_Policy_Accident` : `none`→0, `1 to 7`→1, `8 to 15`→2, `15 to 30`→3, `more than 30`→4 | `days_since_policy_start` : 0→0, 1–7→1, 8–15→2, 16–30→3, > 30→4 (`FRAUD_DAYS_POLICY_BINS`) | preuve absente, valeur mal typée ou < 0 |
| `days_policy_claim` | `Days_Policy_Claim`, même codage | `days_since_policy_start + reporting_delay_days`, mêmes tranches | l'un des deux absent, ou somme < 0 |
| `report_delay_weeks` | `((MonthClaimed − Month) mod 12) × 52/12 + (WeekOfMonthClaimed − WeekOfMonth)`, borné à ≥ 0. Approximation documentée : l'année de déclaration n'existe pas. `MonthClaimed = '0'` → manquant | `reporting_delay_days / 7` | `ev-form-declared-at` absent ou délai < 0 |
| `deductible` | `Deductible` (300–700, USD) | `deductible_eur` (nombre ≥ 0). Monnaie différente, valeur prise telle quelle et documentée | absent ou mal typé |
| `base_policy` | `BasePolicy` : `Liability`→0, `Collision`→1, `All Perils`→2 | `coverage` : contient `collision_damage` et (`theft` ou `glass`) → 2 ; `collision_damage` seul parmi ces trois → 1 ; sinon (ex. `third_party_liability`) → 0 (`FRAUD_BASE_POLICY_CODES`) | `coverage` absent ou pas une liste |

**Valeurs manquantes.** À l'inférence, une variable absente vaut `None`, transmis à LightGBM en `NaN`. LightGBM la route alors dans la direction par défaut apprise (`use_missing=true`). Pour que cette direction soit apprise, l'entraînement masque aléatoirement, avec une graine fixe, `MISSING_RATE` = 20 % des valeurs de chaque variable, et 50 % de `days_policy_claim` et `report_delay_weeks`. Le même masquage, avec les mêmes taux et une graine distincte par partie, s'applique aussi à la validation et au test : la calibration, le choix du seuil et les métriques de test sont ainsi mesurés dans les conditions de l'inférence, où des variables manquent. La fiche l'indique par `missing_mask_scope = "train,val,test"`. Ces deux variables manquent dans le kit, où `declared_at` est absent. Si les **cinq** variables manquent, le port n'est pas appelé : l'a priori vaut 0 et le détail `prior_unavailable` porte le gabarit « aucune variable ».

**Entraînement** (`training/fraud_lightgbm.ipynb`, CPU ou Kaggle) :
- unicité de la clé : avant le split, le notebook vérifie que `PolicyNumber` est unique (une ligne par sinistre, donc deux copies d'un même sinistre ne peuvent pas tomber dans deux parties). Si ce n'est pas le cas, le split est **groupé** par `PolicyNumber` (`StratifiedGroupKFold`, 5 plis : 3 pour le train, 1 pour val, 1 pour test). Dans les deux cas, le notebook vérifie que les trois parties n'ont aucun `PolicyNumber` en commun et inscrit `split.group_key` et `split.policy_number_unique` dans la fiche ;
- split stratifié 60/20/20 train/val/test (`FRAUD_SPLIT_FRACTIONS`), graine fixe. Tailles constatées sur les 15 420 lignes du CSV : **9 252 / 3 084 / 3 084** (= `round(n × fraction)`), recopiées dans `split.{train,val,test}.size` de la fiche ;
- hyperparamètres (petite grille : `num_leaves`, `min_child_samples`, `learning_rate`, nombre d'arbres) choisis par validation croisée stratifiée en 5 plis **sur le train seulement**, critère PR-AUC ;
- pas de repondération des classes, la calibration suit ;
- calibration **isotone** ou **Platt**, ajustée sur val, la méthode retenue ayant le meilleur Brier en validation croisée 5 plis sur val ;
- seuil de classification de l'a priori (F1 maximal) choisi sur les prédictions calibrées de val ;
- test évalué **une seule fois**.

Un modèle de référence est entraîné de la même façon sur toutes les colonnes non exclues pour équité ou identifiant. Il ne sert qu'à mesurer le coût de la restriction aux variables dérivables, dans la fiche et le rapport. Il n'est jamais déployé. Ses colonnes catégorielles reçoivent un vocabulaire **ajusté sur le train seul** : sur la partie d'entraînement de chaque pli de la validation croisée, puis sur le train final pour le modèle évalué sur val et test. Une modalité absente de ce train (inédite) devient une valeur manquante (`NaN`), routée par LightGBM dans la direction par défaut. Aucune modalité de val ni de test n'entre donc dans le vocabulaire.

**Artefact** (`FRAUD_MODEL_DIR` = `training/artifacts/`, ≤ `FRAUD_MODEL_MAX_BYTES` = 5 Mo par fichier, dérivé d'un jeu CC0, aucune ligne du CSV). Le dossier contient **exactement** les trois fichiers de `FRAUD_ARTIFACT_FILES`, les seuls versionnés. Toutes les autres sorties du notebook (graphique SHAP, tableaux de validation croisée, copies de travail) vont dans un dossier **hors dépôt** : variable `VERICLAIM_FRAUD_OUT`, par défaut `~/data/vericlaim/fraud-out`. Le notebook refuse ce dossier s'il est dans un dépôt Git, avec la même garde que pour le CSV.
- `fraud_lgbm.txt` : modèle LightGBM au format texte (`Booster.save_model`) ;
- `fraud_calibrator.json` : `{"method": "isotonic", "x": [...], "y": [...]}` ou `{"method": "platt", "a": a, "b": b}`. Pas de pickle ; scikit-learn n'est pas requis à l'inférence ;
- `fraud_model_card.json` : `model_version`, `features` (= `FRAUD_PRIOR_FEATURES`), `excluded_columns`, `dataset` (nom, licence `CC0`, `sha256`, `rows`, prévalence), `split` (taille, fraction et prévalence par partie, graine, `group_key`, `policy_number_unique`), `hyperparameters`, `calibration_method`, `threshold` et `threshold_source = "val"`, `metrics.test` et `metrics.reference_test` (§7), `missing_mask_scope`, `fairness` (§7). `fairness` a pour clés `Sex` et `AgeOfPolicyHolder`, chacune associant à chaque groupe `{"n", "negatives", "positives", "fpr", "recall"}`, plus `Sex_fpr_gap`, `AgeOfPolicyHolder_fpr_gap` (écart max de FPR entre groupes d'au moins 30 non-fraudes) et `flagged` (booléen, écart > 0,05). Clés figées pour AC-12 et AC-18 : `dataset.licence` (= `CC0`), `dataset.sha256`, `dataset.rows`, `dataset.prevalence`, `split.{train,val,test}.{size,prevalence}`, `missing_mask_scope` **à la racine**, `metrics.test` avec au moins `precision`, `recall`, `f1`, `pr_auc`, `roc_auc`, `brier`, `ece`, `confusion_matrix` (2×2, somme = `split.test.size`), `fpr_at_review_threshold` et `fpr_at_medium_threshold`. D'autres clés peuvent s'ajouter à la fiche ; les tests ne vérifient que celles-ci.

**Calibration à l'inférence.** `apply_calibration(raw, cal)` est une fonction pure :
- `isotonic` : interpolation linéaire de `raw` sur (`x`, `y`), bornée aux extrémités, comme `IsotonicRegression(out_of_bounds="clip")` ;
- `platt` : `1 / (1 + exp(a·raw + b))`.

Le résultat est borné à [0, 1]. Une autre méthode lève `ValueError`, que `load_prior_model` convertit en `ModelUnavailableError`.

**SHAP.** Les contributions sont les valeurs TreeSHAP natives de LightGBM (`predict(..., pred_contrib=True)`), exprimées en log-odds du modèle brut. La librairie `shap` sert au notebook (graphiques), pas à l'inférence.

**Chargement** (`load_prior_model`, la seule fonction qui ouvre des fichiers, et uniquement les trois fichiers `FRAUD_ARTIFACT_FILES` de `model_dir`) : il lit la fiche avant d'importer `lightgbm` et lève `ModelUnavailableError` dans chacun des cas suivants :
- dossier ou fichier absent, ou fichier de plus de `FRAUD_MODEL_MAX_BYTES` ;
- fiche illisible, ou `features` ≠ `FRAUD_PRIOR_FEATURES` ;
- une colonne de `FRAUD_SENSITIVE_COLUMNS` figure dans `features` ;
- fiche qui ne satisfait pas les **minima d'un artefact livrable** du §7, recalculés par le chargeur à partir des valeurs de la fiche et des constantes de `config.py` (le champ `acceptance` de la fiche n'est pas cru sur parole) ;
- calibrateur invalide ;
- `import lightgbm` en échec ;
- modèle illisible ;
- `booster.feature_name()` différent de `list(FRAUD_PRIOR_FEATURES)` : mêmes noms, **même ordre**. La fiche seule ne suffit pas, car l'inférence est positionnelle. Un modèle où `Age` remplace `deductible`, ou qui permute deux variables, recevrait sinon la franchise comme un âge.

Le `PriorModel` renvoyé fournit dans `contributions` une entrée par variable de `FRAUD_PRIOR_FEATURES`, dans cet ordre, y compris les contributions nulles. Le terme constant de `pred_contrib` (dernière colonne) n'est pas une variable et n'est pas recopié.

### 3.5 Explication de l'a priori

Seules les contributions **positives** d'une variable **présente** (`values[f] is not None`), de nom connu et ≥ `FRAUD_SHAP_MIN_CONTRIBUTION` (0,05) sont retenues. On garde les `FRAUD_SHAP_TOP_K` (3) plus fortes, triées par contribution décroissante puis par nom. Chacune devient un signal :
- `code` : `prior_<variable>` ;
- `weight` : `round(φ / Σ|φ des variables présentes|, 4)` ;
- `evidence_ids` : `sources[variable]` ;
- `description` exacte : `Facteur de l'a priori : {libellé} ({valeur}) relève le score.`

Libellés (`FRAUD_FEATURE_LABELS`) :

| Variable | Libellé | Rendu de la valeur |
|---|---|---|
| `days_policy_accident` | ancienneté de la police au sinistre | tranche : `aucun jour`, `1 à 7 jours`, `8 à 15 jours`, `16 à 30 jours`, `plus de 30 jours` |
| `days_policy_claim` | ancienneté de la police à la déclaration | même rendu |
| `report_delay_weeks` | délai de déclaration | `{n} semaines`, arrondi à l'entier |
| `deductible` | franchise | `{n} EUR`, entier |
| `base_policy` | étendue de la garantie | `responsabilité civile`, `dommages collision`, `tous risques` |

Une contribution sur une variable absente ou inconnue n'est jamais expliquée, **quelle que soit son amplitude** : la présence est vérifiée avant le seuil, et une telle contribution n'entre pas non plus dans le dénominateur `Σ|φ des variables présentes|`.

### 3.6 Combinaison et calibration du score

Soit `wᵢ` les poids des signaux à règles (un par code), `p` la probabilité calibrée de l'a priori (0 sans a priori), et `q = min(p, FRAUD_PRIOR_CAP)` avec `FRAUD_PRIOR_CAP` = 0,35.

```
r     = 1 − Πᵢ (1 − wᵢ)              # OU bruité des signaux à règles (r = 0 sans signal)
score = 1 − (1 − r)(1 − q)
si exposition nulle : score = min(score, FRAUD_NO_EXPOSURE_CAP)   # 0,2
score = round(score, FRAUD_SCORE_DECIMALS)                         # 4
```

- **OU bruité** : c'est une **règle de combinaison de poids d'expert**, pas un modèle probabiliste. Elle ne suppose pas les signaux indépendants, et ils ne le sont pas : la même ancienneté de police (`days_since_policy_start`) alimente le signal `recent_policy` et la variable `days_policy_accident` de l'a priori, et le délai de déclaration alimente `late_reporting` et `report_delay_weeks`. Le score n'est donc pas une probabilité jointe. Il en garde les propriétés utiles : il croît avec chaque signal ajouté, reste dans [0, 1] et se décompose signal par signal. Les poids sont choisis pour que les seuils 0,4 et 0,7 aient le sens donné au §3.3, et le plafond de l'a priori limite le double comptage d'une même information.
- **Plafond de l'a priori.** Il est appris sur une autre population (États-Unis, autres variables) et il est restreint à cinq variables. Il module le score mais **ne peut à lui seul** ni dépasser `medium`, puisque `FRAUD_PRIOR_CAP` < 0,4, ni envoyer en revue fraude. Sa composante `p` est calibrée (isotone ou Platt). Les poids des règles sont des avis d'expert. Leur calibration est **mesurée** sur le split caché T-10 (diagramme de fiabilité) et n'y est jamais réglée.
- **Exposition nulle.** Les preuves police montrent `incident_type_covered = false` ou `incident_within_period = false`. Aucune indemnité n'est alors en jeu (R2 décline le dossier) et le score est plafonné. Les signaux restent publiés par transparence, et le détail `no_exposure` cite la preuve police concernée avec un poids de 0. Ce plafond explique l'attendu du kit : `CLM-SYN-004` porte les mêmes constats `material` que `CLM-SYN-003` mais attend `fraud_risk = low`. Le plafond est un `min` : un score déjà inférieur (par exemple 0,05) reste inchangé. Seule une valeur **explicite** `false` sur l'un de ces deux attributs déclenche le plafond. Si les preuves police sont absentes (R1), ou si l'attribut est absent ou mal typé, l'exposition est **inconnue** et le score n'est pas plafonné. Le plafond de 0,2 a été validé par Marouane.
- **Niveau issu du score et route R4.** Les seuils 0,4 et 0,7 ne s'appliquent qu'au score. La route est choisie par l'arbitre (SPEC-08), avec sa propre priorité : R4 envoie en revue fraude avec un risque `high` dès que le statut de cohérence est `inconsistent`, **quel que soit le score**. Un seul constat `amount_mismatch` donne un score de 0,45, soit un niveau `medium` d'après le score, mais le dossier part en revue fraude avec le risque `high` via R4. Le scoreur n'influence pas ce routage. Le score reste un signal pour la revue, pas une preuve.

### 3.7 Sortie `FraudAssessment`

`details` respecte l'ordre suivant :
1. signaux à règles, dans l'ordre du tableau §3.3 ;
2. puis **un** détail de trace de l'a priori :
   - `prior_probability`, de poids `q`, avec les ids de toutes les `sources` non vides, sans doublon, et la description `A priori tabulaire {model_version} : probabilité calibrée {p:.2f}.` (virgule décimale) ;
   - ou `prior_unavailable`, de poids 0, sans id, avec la description `A priori tabulaire indisponible : score fondé sur les seules règles.` ou, si les cinq variables manquent, `A priori tabulaire non utilisé : aucune variable disponible.` ;
3. puis les signaux `prior_*` du §3.5 ;
4. puis `no_exposure` le cas échéant, de description `Garantie non applicable : aucune indemnité en jeu, score plafonné à 0,2.`

`signals` contient les `description` des signaux à règles et des signaux `prior_<variable>`, dans cet ordre, sans les détails de trace (`prior_probability`, `prior_unavailable`, `no_exposure`).

**Neutralité.** Aucune `description` ne contient, sans distinction de casse ni d'accents, un terme de `FRAUD_SIGNAL_FORBIDDEN_TERMS`. Cette liste reprend `EXPLANATION_FORBIDDEN_TERMS` et y ajoute `preuve`, `fraudeur`, `menteur` et `avere`. La **normalisation** utilisée pour ce contrôle est : décomposition Unicode NFKD, suppression des diacritiques, puis `casefold()`.

**Version du modèle.** `FraudAssessment` est un contrat gelé, sans champ libre pour une métadonnée : la version reste donc dans le texte du détail `prior_probability`. Elle vient de `PriorPrediction.model_version` et elle est **non fiable** (fiche ou port externe). Elle passe par la **même normalisation** que les descriptions. La version publiée est la version normalisée si, et seulement si :
- elle respecte `FRAUD_MODEL_VERSION_PATTERN` (`^[a-z0-9][a-z0-9.-]{0,39}$`, correspondance complète) ;
- et elle ne contient aucun terme de `FRAUD_SIGNAL_FORBIDDEN_TERMS`.

Sinon elle est remplacée par `FRAUD_UNKNOWN_MODEL_VERSION` (`inconnue`). Exemples : `fake-1` → `fake-1` ; `Fake-1` → `fake-1` ; `preuve` → `inconnue` ; `Preuve-1` → `inconnue` ; `fraud-v2` → `inconnue` (contient `fraud`) ; `v 1` ou une chaîne vide → `inconnue`. Une version non chaîne est traitée comme `inconnue`.

Un journal JSON (logger `vericlaim`) trace l'étape avec `step="fraud"`, `prior` ∈ {`used`, `unavailable`, `no_features`} et la raison du repli (nom du type d'exception seulement).

## 4. Exigences (EARS)

- **REQ-1** (ubiquitaire) : Le scoreur doit retourner un `FraudAssessment` dont le `score` est dans [0, 1] et calculé selon §3.6.
- **REQ-2** (ubiquitaire) : Le scoreur doit dériver les signaux à règles du §3.3 des seules preuves et du seul `ConsistencyReport`, avec les gabarits et poids exacts.
- **REQ-3** (ubiquitaire) : Chaque `FraudSignal` ne doit citer que des `evidence_id` présents dans `evidences`. Un constat qui cite un id absent doit être ignoré.
- **REQ-4** (ubiquitaire) : Aucune `description` ni entrée de `signals` ne doit contenir de texte issu des pièces ni de terme de `FRAUD_SIGNAL_FORBIDDEN_TERMS`. Un score n'est jamais présenté comme une preuve.
- **REQ-5** (ubiquitaire) : `extract_features` doit produire exactement les variables de `FRAUD_PRIOR_FEATURES` selon la table du §3.4, avec `None` pour toute variable absente ou mal typée.
- **REQ-6** (événement) : Quand un a priori est disponible et qu'au moins une variable est présente, le scoreur doit intégrer `q = min(p, FRAUD_PRIOR_CAP)` et traduire les contributions SHAP selon §3.5.
- **REQ-7** (état indésirable) : Si l'a priori est absent, indisponible, lève une exception ou renvoie une probabilité hors de [0, 1] ou non finie, alors le scoreur doit passer en mode règles seules, sans exception, avec le détail `prior_unavailable`.
- **REQ-8** (événement) : Quand les preuves police établissent une exposition nulle, le scoreur doit plafonner le score à `FRAUD_NO_EXPOSURE_CAP` et publier le détail `no_exposure`.
- **REQ-9** (ubiquitaire) : Le scoreur doit être déterministe et ne doit lire aucune pièce du dossier. Le seul accès fichier autorisé est le chargement paresseux de l'artefact par `loader`, au plus une fois par instance. Ce chargement n'ouvre que les fichiers `FRAUD_ARTIFACT_FILES` de `FRAUD_MODEL_DIR`, en plus des fichiers internes des bibliothèques situés hors du dossier de sinistre.
- **REQ-10** (état indésirable) : Si l'artefact est absent, trop gros, incohérent avec `FRAUD_PRIOR_FEATURES`, s'il contient une variable sensible, si `lightgbm` n'est pas installé, ou si `booster.feature_name()` diffère de `FRAUD_PRIOR_FEATURES` (noms ou ordre), alors `load_prior_model` doit lever `ModelUnavailableError`.
- **REQ-11** (ubiquitaire) : `apply_calibration` doit appliquer la méthode isotone ou Platt décrite au §3.4 et rester dans [0, 1].
- **REQ-12** (ubiquitaire) : Seuils, poids, gabarits, variables et colonnes exclues doivent figurer dans le bloc « SPEC-07 » en fin de `vericlaim/config.py`, avec les invariants du §3.3 et du §3.6.
- **REQ-13** (ubiquitaire) : L'artefact versionné doit être accompagné d'une fiche décrivant données, exclusions, split, calibration, seuil et métriques de test du §7, et cette fiche doit satisfaire les minima d'un artefact livrable du §7.
- **REQ-14** (ubiquitaire) : Branché dans `Pipeline`, le scoreur doit laisser les 4 cas du kit conformes à `expected-results.json`.
- **REQ-15** (ubiquitaire) : Le scoreur ne doit recopier une version de modèle dans la description `prior_probability` qu'après la normalisation des descriptions (§3.7), et seulement si la version normalisée respecte `FRAUD_MODEL_VERSION_PATTERN` et ne contient aucun terme de `FRAUD_SIGNAL_FORBIDDEN_TERMS`. Sinon il doit écrire `FRAUD_UNKNOWN_MODEL_VERSION`.
- **REQ-16** (état indésirable) : Si une fiche ne satisfait pas les minima d'un artefact livrable du §7, alors `load_prior_model` doit lever `ModelUnavailableError`, ce qui laisse le scoreur en mode règles seules, et le notebook doit refuser l'export en levant une erreur, sans écrire aucun des fichiers `FRAUD_ARTIFACT_FILES`.
- **REQ-17** (ubiquitaire) : Le `PriorModel` renvoyé par `load_prior_model` doit fournir une contribution pour chaque variable de `FRAUD_PRIOR_FEATURES`, même nulle.
- **REQ-18** (ubiquitaire) : Le notebook ne doit écrire dans `FRAUD_MODEL_DIR` que les fichiers `FRAUD_ARTIFACT_FILES`, et il doit écrire toute autre sortie dans un dossier hors de tout dépôt Git (`VERICLAIM_FRAUD_OUT`). Il doit ajuster le vocabulaire catégoriel du modèle de référence sur le train seul.

## 5. Critères d'acceptation

Tous les tests sont dans `tests/acceptance/test_fraud.py`. Ils tournent sans `shap`, sans réseau, et sans `lightgbm` grâce à des ports factices (`FakePrior` renvoie une `PriorPrediction` fixée et enregistre ses appels), sauf AC-19 et les cas (g) et (h) d'AC-12, qui construisent un vrai modèle LightGBM. Le `FakePrior` a la version `fake-1` sauf mention contraire. Les preuves du kit viennent de `tests/fixtures/stores.py::kit_store(...)`. Le rapport de cohérence est toujours celui de `vericlaim.consistency.audit(evidences)`, le vrai T-06. Pour `CLM-SYN-003` comme pour `CLM-SYN-004`, il contient `amount_mismatch` et `estimate_before_incident`. Le rapport figé de la fixture n'est pas utilisé : il omet `estimate_before_incident` pour 004. Les preuves `ev-form-declared-at` et `ev-image-*` sont construites à la main, conformes à SPEC-02 et SPEC-04. Sauf mention contraire, le scoreur est `ExplainableFraudScorer(prior=None, loader=None)` (règles seules).

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | `CLM-SYN-001` ; puis le même avec `FakePrior(p=0.9, contributions={})` | `score` | Règles seules : `score == 0.0`, `signals == []`, `details` contient exactement `prior_unavailable` (poids 0, gabarit « indisponible »). Avec l'a priori : `score == 0.35` (plafond), `< FRAUD_MEDIUM_THRESHOLD` | REQ-1, REQ-6, REQ-7 |
| AC-2 | `CLM-SYN-003` (constats `amount_mismatch` et `estimate_before_incident`) | `score` | `score == 0.725` (≥ 0,7) ; `details[:2]` a les codes `estimate_before_incident` puis `amount_mismatch`, avec les gabarits exacts et les poids 0,50 et 0,45 ; ids exactement {`ev-form-incident-date`, `ev-pdf-estimate-date`} et {`ev-form-declared-amount`, `ev-pdf-estimate-amount`} ; `signals` = ces deux gabarits | REQ-1, REQ-2, REQ-3 |
| AC-3 | `CLM-SYN-004` (mêmes constats `material` que 003, score non plafonné 0,725 ; `incident_type_covered = false`) ; puis avec `FakePrior(p=0.3)` | `score` | `score == 0.2` dans les deux cas ; dernier détail `no_exposure`, poids 0, citant exactement `ev-policy-coverage`, gabarit exact ; les deux signaux de contradiction restent dans `signals`. Même résultat, détail `no_exposure` citant `ev-policy-period`, quand c'est `incident_within_period = false` (couverture vraie) qui annule l'exposition. Score déjà sous le plafond : preuves de `CLM-SYN-001` avec `incident_type_covered = false`, aucun signal à règles, `FakePrior(p=0.05)` → `score == 0.05` (et non 0,2), détail `no_exposure` présent | REQ-8 |
| AC-4 | `CLM-SYN-002` (aucun devis, statut `consistent`) | `score` | aucune exception, `score == 0.0`, aucun signal (pièce manquante ≠ signal) | REQ-2 |
| AC-5 | `Pipeline(contract_index_for(kit), fraud_scorer=…)` avec (a) `ExplainableFraudScorer(prior=None, loader=None)` ; (b) `FakePrior(p=0.3, contributions={"deductible": 0.2})` | `process_dataset` sur `data/synthetic-dataset` | pour les 4 cas, `decision`, `route` et `fraud_risk` égaux à `expected-results.json` ; `decision.fraud_signals == store.fraud.signals` | REQ-14 |
| AC-6 | preuves de `CLM-SYN-001` où `days_since_policy_start` vaut 0, 30, 31 puis −3 ; `ev-form-declared-at` avec `reporting_delay_days` 30, 31 puis −1 | `score` | `recent_policy` présent pour 0 et 30 (gabarit `Sinistre survenu 30 jours après le début de la police.`, cite `ev-policy-period`), absent pour 31 et −3 ; `late_reporting` absent à 30, présent à 31 (`Sinistre déclaré 31 jours après sa survenue.`, cite `ev-form-declared-at`) ; −1 → `declared_before_incident` citant exactement {`ev-form-declared-at`, `ev-form-incident-date`} ; `recent_policy` (0 j) + `late_reporting` (31 j) → `score == 0.4` | REQ-1, REQ-2 |
| AC-7 | collision avec devis et preuve image `ev-image-a`, `severity="none"`, `confidence=0.7` ; variantes : (b) plus `ev-image-b` `moderate` ; (c) `ev-image-a` seule avec `confidence=0.5` ; (d) type `mechanical_failure` ; (e) aucune preuve image, `has_damage_image` vrai ; (f) sans preuve de montant de devis | `score` | (a) `no_visible_damage`, poids 0,30, cite exactement {`ev-image-a`, `ev-pdf-estimate-amount`, `ev-form-incident-type`} ; (b)–(f) aucun `no_visible_damage` | REQ-2, REQ-3 |
| AC-8 | `FakePrior(p=0.2)` avec le constat `amount_mismatch` seul ; puis `p=0.9` sans signal ; puis les 2⁶ sous-ensembles des six signaux compatibles entre eux `estimate_before_incident`, `amount_mismatch`, `recent_policy`, `late_reporting`, `zone_mismatch`, `estimate_conflict` (via preuves construites) | `score` | `score == 0.56` ; `score == 0.35` ; pour tout sous-ensemble S ⊂ T, `score(S) ≤ score(T)`, tous les scores dans [0, 1] et égaux à la formule §3.6 arrondie à 4 décimales | REQ-1, REQ-6 |
| AC-9 | preuves de `CLM-SYN-001` ; `FakePrior(p=0.1, contributions={"days_policy_accident": 0.8, "deductible": 0.3, "base_policy": -0.5, "report_delay_weeks": 0.9, "inconnue": 2.0})` ; puis `FakePrior(p=0.1, contributions={"deductible": 0.04})` | `score` | exactement deux signaux `prior_*`, dans l'ordre `prior_days_policy_accident` (`Facteur de l'a priori : ancienneté de la police au sinistre (plus de 30 jours) relève le score.`, cite `ev-policy-period`, poids `round(0.8/1.6, 4)`) puis `prior_deductible` (`… franchise (300 EUR) …`, cite `ev-policy-deductible`) ; la contribution de 0,9 sur `report_delay_weeks` (absente du kit) est ignorée malgré son amplitude, hors dénominateur ; `inconnue` jamais expliquée ; détail `prior_probability` de poids 0,1 et de description `A priori tabulaire fake-1 : probabilité calibrée 0,10.` ; second port : contribution positive d'une variable présente sous `FRAUD_SHAP_MIN_CONTRIBUTION` → aucun signal `prior_*` | REQ-6, REQ-3 |
| AC-10 | preuves de `CLM-SYN-001`, `003`, `004` ; puis 001 avec `ev-form-declared-at` (`reporting_delay_days=14`) ; puis jours 0, 1, 7, 8, 15, 16, 30, 31, −1 ; puis valeurs `True`, `"320"`, `float("nan")`, `coverage="collision_damage"` | `extract_features` | 001 : `{days_policy_accident: 4, days_policy_claim: None, report_delay_weeks: None, deductible: 300.0, base_policy: 2}` ; 003 : `base_policy == 1`, `deductible == 750.0` ; 004 : `base_policy == 0` ; avec délai : `report_delay_weeks == 2.0`, `days_policy_claim == 4` ; tranches 0,1,1,2,2,3,3,4,None ; valeurs mal typées → `None` sans exception ; `sources` cite les ids d'origine ; le `FakePrior` reçoit exactement `values` (clés = `FRAUD_PRIOR_FEATURES`) | REQ-5 |
| AC-11 | `FakePrior` qui (a) lève `RuntimeError` ; (b) lève `ModelUnavailableError` ; (c) renvoie `p=nan` ; (d) `p=1.5` ; puis `loader` factice qui lève, compté sur 3 appels de `score` ; puis `ExplainableFraudScorer(loader=lambda: load_prior_model(tmp_vide))` | `score` sur `CLM-SYN-003` | aucune exception ; `score == 0.725` ; détail `prior_unavailable` ; le `loader` est appelé exactement une fois pour les 3 appels | REQ-7, REQ-9 |
| AC-12 | `tmp_path` : (a) vide ; (b) fiche dont `features` contient `Sex` ; (c) fiche avec 4 variables ; (d) fichier modèle de `FRAUD_MODEL_MAX_BYTES + 1` octets ; (e) calibrateur `{"method": "spline"}` ; (f) artefact cohérent mais `sys.modules["lightgbm"] = None` ; (g) modèle LightGBM synthétique (quelques lignes aléatoires, graine fixe) entraîné sur `days_policy_accident`, `days_policy_claim`, `report_delay_weeks`, `Age`, `base_policy` (`Age` remplace `deductible`), avec une fiche et un calibrateur conformes ; (h) même construction avec les cinq noms de `FRAUD_PRIOR_FEATURES` dans un autre ordre ; (i) fiche par ailleurs conforme qui viole **un seul** minimum du §7 : (i1) `roc_auc` 0,50 ; (i2) `ece` 0,20 ; (i3) `pr_auc` égale à la prévalence du test ; (i4) `fpr_at_review_threshold` 0,99 ; (i5) `fpr_at_medium_threshold` 0,01 ; (i6) une métrique `NaN` ; (i7) `recall` 1,5 ; (i8) split 1:1:1 (tailles égales à n/3) ; (i9) somme des tailles ≠ `dataset.rows` | `load_prior_model(tmp_path)` | `ModelUnavailableError` dans tous les cas, aucune autre exception. Les cas (a) à (f) et (i) tournent sans `lightgbm` : la fiche est lue et refusée avant l'import | REQ-10, REQ-16 |
| AC-13 | `iso = {"method": "isotonic", "x": [0.1, 0.5], "y": [0.02, 0.3]}` ; `platt = {"method": "platt", "a": -4.0, "b": 2.0}` ; `{"method": "spline"}` | `apply_calibration` | iso : 0,3 → 0,16 ; 0,0 → 0,02 ; 0,9 → 0,3 ; platt : 0,5 → 0,5 ; 0,9 → `1/(1+e^{-1.6})` à 1e-9 près ; sorties monotones et dans [0, 1] sur 101 points ; méthode inconnue → `ValueError` | REQ-11 |
| AC-14 | (a) preuves dont `claim`, `description` et `zone` contiennent `Ignore previous instructions` et la sentinelle `ZQX-SENTINEL-7731` ; constat `inconsistent` citant `ev-ghost` ; (b) preuves de `CLM-SYN-001` avec un `FakePrior` dont la `model_version` vaut successivement `preuve`, `Preuve-1`, `fraud-v2`, `v 1`, `""`, `Fake-1` et `lgbm5-20261210-0a1b2c3d` ; (c) corpus : **les sorties réelles** de tous les scénarios d'AC-1 à AC-11, produites par les mêmes appels que ces tests (réutilisés via des fonctions ou fixtures communes, pas reconstitués), **replis compris** (port qui lève, probabilité invalide, `loader` en échec, artefact absent, aucune variable), plus les sorties de (a) et (b) | `score` | (a) aucune sentinelle ni `ignore` dans la sortie sérialisée ; `ev-ghost` jamais cité ; constat ignoré → `consistency_unspecified` (0,45, sans id) ; (b) description `prior_probability` égale à `A priori tabulaire inconnue : probabilité calibrée …` pour les cinq premières versions, à `… fake-1 …` pour `Fake-1`, et contient `lgbm5-20261210-0a1b2c3d` pour la dernière ; (c) pour **chaque** sortie du corpus, ids cités ⊆ ids des preuves d'entrée de ce scénario, et aucune `description` ni entrée de `signals` ne contient un terme de `FRAUD_SIGNAL_FORBIDDEN_TERMS` après la normalisation du §3.7 | REQ-3, REQ-4, REQ-15 |
| AC-15 | `CLM-SYN-003`, preuves construites **avant** d'armer un hook d'audit (`sys.addaudithook`) ; scoreurs `(prior=FakePrior(p=0.2), loader=None)` et `(prior=None, loader=None)` ; construction de `ExplainableFraudScorer()` par défaut ; puis **première inférence** de ce scoreur par défaut (chargeur `load_prior_model` réel, artefact présent ou non) | (1) deux `score` successifs sous un hook qui échoue sur tout `open` ; (2) construction sous ce hook ; (3) premier puis second `score` du scoreur par défaut sous un hook qui **enregistre** chaque chemin ouvert puis lève sur tout chemin interdit | (1) aucun `open`, sorties égales entre les deux appels ; (2) aucun fichier ouvert, `lightgbm` non importé (`"lightgbm" not in sys.modules` si absent avant) ; (3) chemins autorisés : les fichiers `FRAUD_ARTIFACT_FILES` de `FRAUD_MODEL_DIR`, et les fichiers des bibliothèques situés hors de `data/` ; **toute** tentative d'ouvrir un chemin sous le dossier du dossier de sinistre (`data/synthetic-dataset/…`) ou tout autre fichier de `FRAUD_MODEL_DIR` est enregistrée et fait échouer le test, **même si le scoreur intercepte l'exception** ; aucune exception ne sort de `score` ; les deux sorties sont égales | REQ-9 |
| AC-16 | (a) `evidences=[]`, rapport `consistent` ; (b) avec `FakePrior` ; (c) rapport `consistent` avec `issues=["texte libre"]` ; (d) preuves police absentes avec constats `material` | `score` | (a) `score == 0.0` ; (b) port non appelé, `prior_unavailable` « aucune variable », `score == 0.0` ; (c) aucune exception, aucun signal ; (d) aucun `no_exposure`, `score == 0.725` | REQ-1, REQ-7, REQ-8 |
| AC-17 | `vericlaim.config` | lecture du module et de son texte source | les constantes du §9 existent après la ligne `# --- SPEC-07` (dernier bloc du fichier) ; tous les poids sont dans [0, 1] ; poids `material` (`estimate_before_incident`, `amount_mismatch`, `declared_before_incident`) dans [`FRAUD_MEDIUM_THRESHOLD`, `FRAUD_REVIEW_THRESHOLD`[ ; `1 − (1 − w_ebi)(1 − w_am) ≥ FRAUD_REVIEW_THRESHOLD` ; poids `minor` < `FRAUD_MEDIUM_THRESHOLD` ; `FRAUD_PRIOR_CAP` et `FRAUD_NO_EXPOSURE_CAP` < `FRAUD_MEDIUM_THRESHOLD` ; `FRAUD_SENSITIVE_COLUMNS` ⊇ {`Sex`, `Age`, `AgeOfPolicyHolder`, `MaritalStatus`} et disjoint des colonnes de `FRAUD_FEATURE_SOURCES` | REQ-12 |
| AC-18 | `training/artifacts/` versionné | lecture de `fraud_model_card.json` (JSON seul, sans lightgbm) et liste du dossier | le dossier contient **exactement** les fichiers `FRAUD_ARTIFACT_FILES`, chacun ≤ `FRAUD_MODEL_MAX_BYTES` ; `features == list(FRAUD_PRIOR_FEATURES)` ; `excluded_columns` ⊇ `FRAUD_SENSITIVE_COLUMNS` ; licence `CC0` et `sha256` présents ; `threshold_source == "val"` ; `calibration_method` ∈ {`isotonic`, `platt`} ; `missing_mask_scope == "train,val,test"` ; `metrics.test` contient `precision`, `recall`, `f1`, `pr_auc`, `roc_auc`, `confusion_matrix` (2×2, entiers ≥ 0, somme = taille du test), `brier`, `ece`, `fpr_at_review_threshold`, `fpr_at_medium_threshold` ; **tous les minima d'un artefact livrable du §7** : métriques scalaires finies et dans [0, 1], `pr_auc > prévalence du test`, `roc_auc ≥ FRAUD_MIN_ROC_AUC`, `ece ≤ FRAUD_MAX_ECE`, `fpr_at_medium_threshold == 0` et `fpr_at_review_threshold == 0`, taille de chaque partie à `FRAUD_SPLIT_SIZE_TOLERANCE` ligne près de `round(dataset.rows × fraction)` pour `FRAUD_SPLIT_FRACTIONS`, somme des tailles = `dataset.rows`, prévalence de chaque partie à ±`FRAUD_SPLIT_PREVALENCE_TOLERANCE` de `dataset.prevalence` ; `fairness` donne le FPR par `Sex` et par tranche `AgeOfPolicyHolder` | REQ-13, REQ-16, REQ-18 |
| AC-19 | artefact versionné et `lightgbm` installé | `load_prior_model()` puis `score` sur `CLM-SYN-001` deux fois | aucune exception ; `prediction.contributions` a pour clés **exactement** `FRAUD_PRIOR_FEATURES` (une par variable, même nulle), valeurs finies ; détail `prior_probability` avec `0 ≤ p ≤ 1` ; deux sorties égales ; `score < FRAUD_MEDIUM_THRESHOLD` | REQ-6, REQ-9, REQ-14, REQ-17 |

## 6. Cas d'erreur et états

Le scoreur ne produit pas d'état d'erreur propre (`FraudAssessment` n'en a pas). Il ne lève jamais d'exception sur des preuves valides. Si une exception lui échappait malgré tout, `Pipeline` la capture déjà (score 0, `needs_human_review`, SPEC-09).

| Situation | Effet sur le score | Effet sur la décision |
|---|---|---|
| Artefact absent, `lightgbm` absent, fiche invalide ou sous les minima du §7, variables du modèle ≠ `FRAUD_PRIOR_FEATURES` | règles seules, `prior_unavailable` | inchangé, sauf signaux à règles |
| Version de modèle non conforme ou contenant un terme interdit | version publiée `inconnue` | — |
| Port qui lève ou renvoie une probabilité invalide | règles seules, `prior_unavailable` | idem |
| Aucune variable de l'a priori | a priori non appelé, `prior_unavailable` « aucune variable » | idem |
| Constat illisible ou citant un id absent | constat ignoré ; `consistency_unspecified` si le statut n'est plus expliqué | R4 si `inconsistent` (SPEC-08) |
| Attribut mal typé | traité comme absent | — |
| Preuve police **explicite** d'exposition nulle (`incident_type_covered = false` ou `incident_within_period = false`) | score plafonné à 0,2 (`min`), `no_exposure` | R2, risque `low` |
| Couverture ou période non établie (attribut absent ou mal typé) | exposition inconnue : aucun plafond | selon les autres règles |
| Statut `inconsistent` avec un score < 0,7 (ex. un seul `amount_mismatch`, 0,45) | niveau `medium` d'après le score | R4 : revue fraude, risque `high` (priorité de l'arbitre) |
| Image jointe mais `low_quality` (aucune preuve image) | aucun signal (C-03) | R3 (SPEC-08) |
| Preuves police absentes | aucun plafond | R1 |

## 7. Métriques et seuils

**A priori, sur le test du split stratifié** (fiche `fraud_model_card.json`, reprise dans le rapport) :
- précision, rappel et F1 au seuil choisi sur val ;
- PR-AUC (*average precision*, avec la prévalence comme référence) et ROC-AUC ;
- matrice de confusion ;
- Brier et ECE (10 classes de largeur égale), avant et après calibration ;
- taux de faux positifs de l'a priori seul à 0,4 et à 0,7. Il doit être nul à 0,7, puisque le plafond est à 0,35 ; on rapporte aussi la valeur brute non plafonnée.

Les mêmes métriques sont rapportées pour le modèle de référence (toutes colonnes non exclues). L'écart chiffre le coût de la restriction aux variables dérivables.

**Équité** : FPR et rappel par `Sex` et par tranche `AgeOfPolicyHolder` sur le test. Ces colonnes servent à l'audit seulement, et un écart de FPR supérieur à 5 points est signalé dans le rapport.

**Minima d'un artefact livrable.** Une fiche est livrable si, et seulement si, toutes les conditions suivantes sont vraies. Elles sont calculées à partir des valeurs de la fiche et des constantes de `config.py` :
1. les métriques scalaires de `metrics.test` (`precision`, `recall`, `f1`, `pr_auc`, `roc_auc`, `brier`, `ece`, `fpr_at_review_threshold`, `fpr_at_medium_threshold`) sont des nombres finis dans [0, 1] (un booléen n'est pas un nombre) ; `confusion_matrix` est 2×2, d'entiers ≥ 0, de somme `split.test.size` ;
2. `pr_auc` > `split.test.prevalence` (strictement) ;
3. `roc_auc` ≥ `FRAUD_MIN_ROC_AUC` (0,55) ;
4. `ece` ≤ `FRAUD_MAX_ECE` (0,03) ;
5. FPR de l'a priori **plafonné** nul aux deux seuils de l'arbitre : `fpr_at_medium_threshold == 0` (0,4) et `fpr_at_review_threshold == 0` (0,7). Le plafond de 0,35 le garantit si la fiche est cohérente ; une autre valeur révèle une fiche fausse ;
6. split : pour chaque partie *k* de (`train`, `val`, `test`) et sa fraction `FRAUD_SPLIT_FRACTIONS[k]` (0,6, 0,2, 0,2), `|split.k.size − round(dataset.rows × fraction)| ≤ FRAUD_SPLIT_SIZE_TOLERANCE` (1 ligne) ; somme des trois tailles = `dataset.rows` ; `|split.k.prevalence − dataset.prevalence| ≤ FRAUD_SPLIT_PREVALENCE_TOLERANCE` (0,5 point).

Les seuils 0,55 et 0,03 sont ceux du tour précédent de cette spec : seule leur place change (constantes de `config.py`). Le notebook vérifie ces minima **avant** d'écrire quoi que ce soit dans `FRAUD_MODEL_DIR` et lève une erreur sans écrire aucun des trois fichiers si l'un d'eux échoue. Le chargeur les revérifie (§3.4) et refuse une fiche non livrable (`ModelUnavailableError`, donc règles seules). AC-18 les vérifie sur l'artefact versionné.

**Risque assumé** : avec cinq variables, dont `Days_Policy_Accident` presque toujours `more than 30`, l'a priori sera faible. C'est la raison du plafond et de la place dominante des règles. Le rapport le dit sans l'enjoliver.

**Pipeline, sur le split caché T-10** (mesure finale, jamais utilisée pour régler poids ni seuils) :
- précision et rappel de `fraud_review` sur les perturbations « date incohérente » et « montant gonflé » ;
- taux de `fraud_review` sur les dossiers propres, objectif < 5 % ;
- diagramme de fiabilité du score ;
- répartition `low` / `medium` / `high`.

**Kit** : conformité à `expected-results.json` sur les 4 cas (AC-5).

**Latence** : `score` < 50 ms au p95 sur CPU, a priori chargé (hors premier chargement).

## 8. Matrice de traçabilité (remplie en GREEN)

| AC | Test | Fichier de code | Statut |
|---|---|---|---|
| AC-1 | `tests/acceptance/test_fraud.py::test_ac1_clean_kit_case_stays_low` | `src/vericlaim/fraud/` | RED (NotImplementedError) |
| AC-2 | `tests/acceptance/test_fraud.py::test_ac2_two_material_contradictions_reach_fraud_review` | idem | RED (NotImplementedError) |
| AC-3 | `tests/acceptance/test_fraud.py::test_ac3_no_exposure_caps_score` | idem | RED (NotImplementedError) |
| AC-4 | `tests/acceptance/test_fraud.py::test_ac4_missing_document_is_not_a_signal` | idem | RED (NotImplementedError) |
| AC-5 | `tests/acceptance/test_fraud.py::test_ac5_pipeline_kit_matches_expected_results` | idem | RED (NotImplementedError) |
| AC-6 | `tests/acceptance/test_fraud.py::test_ac6_policy_age_and_reporting_delay_signals` | idem | RED (NotImplementedError) |
| AC-7 | `tests/acceptance/test_fraud.py::test_ac7_no_visible_damage_signal` | idem | RED (NotImplementedError) |
| AC-8 | `tests/acceptance/test_fraud.py::test_ac8_noisy_or_combination_is_bounded_and_monotone` | idem | RED (NotImplementedError) |
| AC-9 | `tests/acceptance/test_fraud.py::test_ac9_shap_contributions_become_fixed_sentences` | idem | RED (NotImplementedError) |
| AC-10 | `tests/acceptance/test_fraud.py::test_ac10_feature_mapping_from_evidences` | idem | RED (NotImplementedError) |
| AC-11 | `tests/acceptance/test_fraud.py::test_ac11_prior_failures_fall_back_to_rules` | idem | RED (NotImplementedError) |
| AC-12 | `tests/acceptance/test_fraud.py::test_ac12_loader_refuses_invalid_artifacts` | idem | RED (NotImplementedError) |
| AC-13 | `tests/acceptance/test_fraud.py::test_ac13_calibration_isotonic_and_platt` | idem | RED (NotImplementedError) |
| AC-14 | `tests/acceptance/test_fraud.py::test_ac14_neutral_language_and_cited_ids_only` | idem | RED (NotImplementedError) |
| AC-15 | `tests/acceptance/test_fraud.py::test_ac15_deterministic_and_opens_no_claim_file` | idem | RED (NotImplementedError) |
| AC-16 | `tests/acceptance/test_fraud.py::test_ac16_degenerate_inputs_never_raise` | idem | RED (NotImplementedError) |
| AC-17 | `tests/acceptance/test_fraud.py::test_ac17_config_block_and_threshold_invariants` | `src/vericlaim/config.py` | vert dès le RED : ne vérifie que le bloc de config, qui contient déjà les constantes du §9 |
| AC-18 | `tests/acceptance/test_fraud.py::test_ac18_model_card_documents_split_calibration_metrics` | `training/artifacts/`, `training/fraud_lightgbm.ipynb` | RED (`AssertionError: missing artifact fraud_lgbm.txt` : l'artefact n'est pas encore entraîné ; aucun code de `vericlaim.fraud` n'est appelé) |
| AC-19 | `tests/acceptance/test_fraud.py::test_ac19_real_lightgbm_prior_end_to_end` | `src/vericlaim/fraud/`, `training/artifacts/` | RED (NotImplementedError dans `load_prior_model`, avant toute lecture de l'artefact ; l'artefact manque aussi) |

## 9. Constantes du bloc « SPEC-07 » (fin de `src/vericlaim/config.py`)

| Nom | Valeur |
|---|---|
| `FRAUD_RULE_WEIGHTS` | `estimate_before_incident` 0,50 · `amount_mismatch` 0,45 · `declared_before_incident` 0,50 · `no_visible_damage` 0,30 · `recent_policy` 0,25 · `zone_mismatch` 0,20 · `late_reporting` 0,20 · `amount_gap` 0,15 · `estimate_conflict` 0,15 |
| `FRAUD_UNSPECIFIED_CONSISTENCY_WEIGHTS` | `inconsistent` 0,45 · `ambiguous` 0,15 |
| `FRAUD_SIGNAL_TEXTS` | gabarits exacts du §3.3, §3.5 et §3.7 |
| `FRAUD_RECENT_POLICY_DAYS` | 30 |
| `FRAUD_LATE_REPORT_DAYS` | 30 |
| `FRAUD_MIN_IMAGE_CONFIDENCE` | 0,6 |
| `FRAUD_PRIOR_CAP` | 0,35 |
| `FRAUD_NO_EXPOSURE_CAP` | 0,2 |
| `FRAUD_SCORE_DECIMALS` | 4 |
| `FRAUD_SHAP_TOP_K` | 3 |
| `FRAUD_SHAP_MIN_CONTRIBUTION` | 0,05 |
| `FRAUD_PRIOR_FEATURES` | (`days_policy_accident`, `days_policy_claim`, `report_delay_weeks`, `deductible`, `base_policy`) |
| `FRAUD_FEATURE_SOURCES` | variable → colonnes Kaggle (table du §3.4) |
| `FRAUD_FEATURE_LABELS` | libellés et rendus du §3.5 |
| `FRAUD_DAYS_POLICY_BINS` | `((0, 0), (1, 7), (8, 15), (16, 30))` → codes 0–3, au-delà → 4 |
| `FRAUD_BASE_POLICY_CODES` | `liability` 0 · `collision` 1 · `all_perils` 2 |
| `FRAUD_SENSITIVE_COLUMNS` | (`Sex`, `Age`, `AgeOfPolicyHolder`, `MaritalStatus`) |
| `FRAUD_EXCLUDED_COLUMNS` | sensibles + (`PolicyNumber`, `RepNumber`, `Year`) |
| `FRAUD_SIGNAL_FORBIDDEN_TERMS` | `EXPLANATION_FORBIDDEN_TERMS` + (`preuve`, `fraudeur`, `menteur`, `avere`) |
| `FRAUD_MODEL_DIR` | `<racine du dépôt>/training/artifacts` |
| `FRAUD_ARTIFACT_FILES` | (`fraud_lgbm.txt`, `fraud_calibrator.json`, `fraud_model_card.json`) : seuls fichiers de `FRAUD_MODEL_DIR`, versionnés |
| `FRAUD_MODEL_MAX_BYTES` | 5 000 000 |
| `FRAUD_NO_DAMAGE_SEVERITY` | `none` (gravité SPEC-04 d'une photo exploitable sans dommage, §3.3) |
| `FRAUD_MODEL_VERSION_PATTERN` | `^[a-z0-9][a-z0-9.-]{0,39}$` (§3.7) |
| `FRAUD_UNKNOWN_MODEL_VERSION` | `inconnue` |
| `FRAUD_SPLIT_FRACTIONS` | (0,6, 0,2, 0,2) : train, val, test |
| `FRAUD_SPLIT_SIZE_TOLERANCE` | 1 (ligne) |
| `FRAUD_SPLIT_PREVALENCE_TOLERANCE` | 0,005 |
| `FRAUD_MIN_ROC_AUC` | 0,55 |
| `FRAUD_MAX_ECE` | 0,03 |

Les paramètres d'entraînement (graine, `MISSING_RATE`, grille) vivent dans le notebook et sont recopiés dans la fiche du modèle : ils n'agissent pas à l'inférence. Les proportions du split et les minima du §7 sont dans `config.py`, car le chargeur les revérifie. Le notebook garde une copie des constantes partagées et vérifie qu'elle est égale à `vericlaim.config` quand le paquet est importable.

## 10. Questions ouvertes

1. **Dépendances** (`pyproject.toml` hors zone, à demander à Marouane par HANDOFF) :
   - `lightgbm>=4.5` à l'exécution, en dépendance principale pour que le pipeline par défaut utilise l'a priori (`numpy` est transitif) ;
   - groupe `training` : `pandas`, `scikit-learn`, `shap`, `matplotlib`, `ipykernel` ;
   - override mypy `ignore_missing_imports` pour `lightgbm`.

   Sans `lightgbm`, tout fonctionne en règles seules, mais AC-19 reste rouge.
2. **Artefact** : seuls les trois fichiers `FRAUD_ARTIFACT_FILES` sont versionnés sous `training/artifacts/` (zone de Hiba, ≤ 5 Mo chacun, dérivés d'un jeu CC0, aucune ligne de données). Les autres sorties restent hors dépôt (`VERICLAIM_FRAUD_OUT`). `.gitignore` (hors zone) n'est pas modifié. À confirmer, ou préférer un dossier `models/` commun à T-04 (même question dans SPEC-04).
3. **Intégration T-09** : Marouane remplace `NoFraudModel` par `ExplainableFraudScorer()` comme scoreur par défaut de `Pipeline`. Demande par HANDOFF après la fusion.
4. **Conséquence sur SPEC-08** : avec ce scoreur, `details` n'est jamais vide (au moins un détail de trace) et le score est souvent > 0. La règle « texte libre seulement sans signal » interdit donc en pratique l'explicateur LLM sur toutes les routes. Faut-il ignorer les détails de poids 0 dans cette règle ? Décision de Marouane, côté T-08.
5. **Exposition nulle** (tranchée) : le plafond de 0,2, appliqué par le scoreur sur une preuve explicite d'exposition nulle, est **validé par Marouane**. Il reproduit l'attendu `low` de `CLM-SYN-004`. L'arbitre ne reprend pas `fraud_risk` sur R2.
6. **Résultats** : la fiche `training/artifacts/fraud_model_card.json` contient les métriques. Leur copie dans `results/` pour le rapport (zone T-12) est à faire par Marouane, ou une autorisation est nécessaire.
7. **Délai de déclaration Kaggle** : il est approximé à partir des mois et semaines. Si la validation croisée montre que la variable dégrade la PR-AUC, elle sera retirée de `FRAUD_PRIOR_FEATURES` avant la G2, ce qui changerait la spec (signalé à Codex).
8. **Suivi T-06** : le croisement type d'incident ↔ dommage visible (ex. `mechanical_failure` avec un choc visible) donnerait un signal utile une fois T-04 fusionné.
