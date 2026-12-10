VERDICT: REQUEST_CHANGES

Ticket: T-07 — Porte: G1 (tour 1) — Relecteur: codex — Base: `d8b3e7a..38ab4d3`

Hiba est l’autrice du ticket selon l’ADR-013. Les vérifications ont été exécutées sur la fusion locale détachée `3f34a36` de `38ab4d3` et d’`origin/BRANCH_N7_arch` (`d8b3e7a`), avec LightGBM 4.7.0 installé par `uv sync`.

## Vérifications RED

| Commande | Résultat |
|---|---|
| `uv run --no-sync pytest tests/acceptance/test_fraud.py -q -r f --tb=short` | **18 échecs, 1 succès**. AC-1 à AC-16 lèvent `NotImplementedError` dans le squelette de T-07. AC-17 passe. |
| `uv run --no-sync pytest -q --tb=no` | **18 échecs, 222 succès**. Même liste d’échecs T-07. |
| Analyse des 64 fixtures AC-8 avec le vrai `consistency.audit` | Les 64 rapports portent les constats T-06 attendus. |
| Vérification de la fiche avec une fixture synthétique temporaire | AC-18 passe avec un split 1:1:1, une ROC-AUC de 0,50, une ECE de 0,20 et un FPR plafonné annoncé à 0,99 au seuil de revue. |

Parmi les 18 échecs, **17** lèvent `NotImplementedError`, dont **AC-19** dans `load_prior_model`, avant de tenter de lire l’artefact. **AC-18** donne `AssertionError: missing artifact fraud_lgbm.txt`. AC-18 et AC-19 attendent l’artefact entraîné, et AC-19 attend aussi le chargeur. Corriger l’attribution de l’échec d’AC-18 dans la matrice de SPEC-07. Aucun entraînement ni calcul sur le split caché T-10 pendant cette revue.

## Couverture des critères

Les 19 critères ont un test nommé. Les numéros de ligne renvoient à `tests/acceptance/test_fraud.py`. « Couvert » indique que les assertions encodent le scénario annoncé, avec les limites reprises dans les constats.

| Critère | Ligne | Vérification |
|---|---:|---|
| AC-1 | 219 | Couvert. Dossier propre, repli neutre, score de 0,35 avec un a priori de 0,9. |
| AC-2 | 237 | Couvert. Score de 0,725, ordre, poids, gabarits et citations exactes. |
| AC-3 | 249 | Couvert pour les deux causes d’exposition nulle, avec et sans a priori. Tester aussi un score initial inférieur au plafond. |
| AC-4 | 291 | Couvert. Aucun signal pour un devis manquant dans un dossier cohérent. |
| AC-5 | 304 | Couvert. Les quatre dossiers passent par `process_dataset` dans les deux modes. Décision, route, risque, signaux transmis et succès de l’étape sont contrôlés. |
| AC-6 | 330 | Couvert. Bornes temporelles, signal de déclaration anticipée avec ses citations, score de 0,4 pour deux signaux faibles. |
| AC-7 | 365 | Couvert. Variantes avec ou sans dégâts, image, montant et type éligible. Seuil de confiance inclusif à 0,6. |
| AC-8 | 435 | Couvert. Combinaison avec l’a priori, puis formule, bornes et monotonie sur les 64 sous-ensembles annoncés. |
| AC-9 | 460 | Couvert pour les deux contributions attendues et la trace de l’a priori. Le cas de la variable absente est confondu avec le seuil SHAP. |
| AC-10 | 500 | Couvert. Ordre, correspondances, bornes, valeurs invalides, provenance et entrée exacte du port. |
| AC-11 | 563 | Couvert. Exceptions et probabilités invalides, repli, échec du chargement mis en cache. |
| AC-12 | 621 | Les six cas annoncés sont présents. Le contrôle des variables porte sur la fiche, alors que le poids chargé peut correspondre à un autre modèle. |
| AC-13 | 650 | Couvert. Interpolation, bornes, Platt, monotonie et méthode inconnue. |
| AC-14 | 698 | Partiel. Le test traite le constat à identifiant inconnu et les textes non fiables, puis contrôle un corpus reconstitué. Certaines sorties d’AC-1 à AC-11 en sont absentes, dont les replis d’AC-11. La version du modèle reste un cas manquant. |
| AC-15 | 764 | Couvert pour les deux modes sans chargeur et le constructeur par défaut, selon l’AC. La première inférence avec le chargeur par défaut reste hors du hook. |
| AC-16 | 791 | Couvert. Entrée vide, absence de variables, constat illisible, police inconnue. |
| AC-17 | 843 | Couvert. Bloc de configuration, invariants des poids et exclusion des quatre variables sensibles. |
| AC-18 | 896 | Le test contrôle la présence et la forme de la fiche et la PR-AUC. Le split 60/20/20, les minima ROC-AUC/ECE et le FPR plafonné sont insuffisamment contrôlés. |
| AC-19 | 933 | Le test prévoit le chargement réel et la répétition du score sur 001. Le test d’inclusion des clés accepte aussi des contributions vides. |

## Constats à traiter avant le gel des tests

- **[BLOQUANT] Une version de modèle peut rendre le texte non conforme à REQ-4.** `specs/SPEC-07-fraud.md:210` et `:217`, `tests/acceptance/test_fraud.py:698`. Une version `preuve` satisfait l’expression régulière du §3.7 et se retrouve dans la description, alors que le même paragraphe interdit ce terme. Le corpus d’AC-14 utilise uniquement `fake-1`. Filtrer la version avec la même normalisation que les descriptions, ou la conserver dans une métadonnée distincte. Couvrir ce cas et réutiliser les sorties des scénarios annoncés, y compris les replis, pour contrôler la langue et les citations.

- **[BLOQUANT] Le chargeur peut accepter des variables sensibles ou permutées derrière une fiche conforme.** `specs/SPEC-07-fraud.md:162`, `tests/acceptance/test_fraud.py:621`. Un modèle à cinq colonnes dans lequel `Age` remplace `deductible`, livré avec une fiche qui liste les cinq noms attendus, passe les contrôles décrits sur la fiche. L’inférence positionnelle donnerait alors le montant de la franchise au modèle comme s’il s’agissait de l’âge. Ajouter la vérification des noms et de leur ordre dans le modèle chargé. Ajouter un modèle synthétique incompatible au RED et vérifier en AC-19 la présence d’une contribution par variable, y compris des contributions éventuellement nulles.

- **[BLOQUANT] Les minima de calibration et de discrimination ne bloquent ni l’acceptation ni l’export.** `specs/SPEC-07-fraud.md:294`, `tests/acceptance/test_fraud.py:916`, `training/fraud_lightgbm.ipynb:711`. Une fiche synthétique avec PR-AUC 0,061 pour une prévalence de 0,06, ROC-AUC 0,50, ECE 0,20 et FPR plafonné 0,99 à 0,7 passe réellement AC-18. Le notebook avertit quand les minima échouent mais poursuit l’export, où seule la PR-AUC est bloquante. Aligner les critères et le test sur le §7 et empêcher la livraison d’un artefact échouant aux minima. Contrôler la finitude, les bornes et les FPR plafonnés de 0 aux deux seuils. Si le modèle ne satisfait pas les minima, prévoir le repli en règles seules.

- **[MAJEUR] Le test d’absence d’accès aux pièces ne couvre pas le premier score avec le chargeur par défaut.** `tests/acceptance/test_fraud.py:764`. Un chargeur qui ouvre le dossier brut en plus du modèle passerait AC-15, car les deux scoreurs sous hook le désactivent, tandis qu’AC-19 fait l’inférence réelle sans hook. Étendre le test pour couvrir la première inférence sur le chemin par défaut. Autoriser uniquement les fichiers du modèle prévus par la spec et faire échouer le test à toute tentative d’accès à une pièce du dossier, même si le scoreur intercepte ensuite l’exception.

- **[MAJEUR] Le split isole les indices de lignes et laisse le prétraitement de référence voir les catégories du test.** `training/fraud_lightgbm.ipynb:383` et `:415`, `tests/acceptance/test_fraud.py:907`. Par exemple, une modalité de `Make` présente uniquement dans le test apparaît déjà dans le vocabulaire catégoriel préparé sur toutes les lignes. Deux copies d’un même sinistre placées sous des indices distincts satisfont aussi les assertions de disjonction. Ajuster les catégories de référence dans le train de chaque pli et dans le train final, avec gestion des catégories inédites. Vérifier l’unicité de la clé pertinente du CSV ou grouper les enregistrements liés avant le split. Documenter les tailles 60/20/20 constatées et les vérifier dans AC-18. Aucun doublon réel n’a été établi pendant cette revue.

- **[MAJEUR] L’export par défaut vise un dossier versionnable.** `training/fraud_lightgbm.ipynb:159`, `:260` et `:970`. Une sortie expérimentale volumineuse dans `training/artifacts/` serait ajoutable à Git, et l’image SHAP n’est pas parmi les fichiers bornés par la vérification de taille. Le dépôt relu ne contient ni le CSV ni les artefacts T-07. Garder le CSV et les sorties lourdes hors Git. Si les trois petits fichiers d’inférence sont versionnés comme le prévoit AC-18, expliciter cette liste d’exceptions et garder les autres sorties hors du dossier versionné.

- **[MINEUR] Deux cas limites du OU bruité et de SHAP méritent des assertions distinctes.** `tests/acceptance/test_fraud.py:261` et `:463`. Avec un score initial de 0,05 et une exposition nulle, le résultat doit rester 0,05. Une affectation systématique à 0,2 passerait AC-3. Une contribution de 0,9 sur `report_delay_weeks` absente doit être ignorée malgré son amplitude. La valeur 0,01 actuelle serait également rejetée par un filtre de seuil qui oublierait de vérifier la présence.

## Protocole, seuils et évaluation

- La signature du squelette correspond à `FraudScorer.score(Sequence[Evidence], ConsistencyReport) -> FraudAssessment` dans `src/vericlaim/orchestrator.py:61`. Le pipeline passe les preuves et le rapport. `FraudAssessment` borne le score à [0, 1]. `FraudSignal` valide le format des identifiants, et le store valide leur unicité. Une vérification locale a confirmé qu’un identifiant bien formé mais absent peut être accepté dans un détail du store. Le filtrage de l’appartenance incombe donc bien au scoreur.
- Le OU bruité donne 0,725 pour 0,50 et 0,45, puis 0,56 pour 0,45 avec un a priori de 0,20. L’a priori seul est borné à 0,35 et les seuils de l’arbitre sont 0,40 et 0,70, inclusifs. Le plafond d’exposition nulle à 0,20, validé par Marouane, conserve les signaux et s’applique après combinaison sur un `false` explicite. Clarifier le libellé « couverture ou période absente » du §6 et mettre à jour la question ouverte du §10. Une preuve manquante laisse l’exposition inconnue. Décrire le OU bruité comme une combinaison de poids d’expert. La même ancienneté de police peut alimenter `recent_policy` et `days_policy_accident`, ce qui empêche de présumer l’indépendance. Distinguer aussi le niveau produit par le score et la route R4. Un seul écart de montant peut donner 0,45 et déclencher R4 avec risque `high` via le statut `inconsistent`, selon la priorité de l’arbitre (`src/vericlaim/arbiter/__init__.py:273`).
- Le modèle déployé utilise une liste de cinq variables dérivables. Les quatre colonnes sensibles nommées sont exclues des deux entraînements. `Sex` et `AgeOfPolicyHolder` sont réutilisés pour l’audit agrégé. Le notebook refuse de lire le CSV depuis un dépôt Git et ses cellules enregistrées n’ont pas de sorties. La licence CC0 est corroborée par la déclaration de disponibilité des données d’une publication. [Jeu Kaggle](https://www.kaggle.com/datasets/shivamb/vehicle-claim-fraud-detection), [publication](https://www.mdpi.com/2571-5577/6/1/20).
- Le notebook choisit les hyperparamètres sur train, compare les deux méthodes de calibration sur val avec le Brier, puis fixe le seuil F1 sur val et rapporte les métriques avant et après calibration sur le test Kaggle. Aucun chargement du split caché T-10 n’apparaît dans le notebook. SPEC-07 réserve explicitement ce split à la mesure finale du pipeline, dont le diagramme de fiabilité, avec poids, plafonds et seuils figés. Les résultats empiriques et l’intégration de l’artefact restent à vérifier après la G1.
