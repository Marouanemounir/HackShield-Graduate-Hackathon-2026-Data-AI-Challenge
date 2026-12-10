VERDICT: APPROVE

Ticket: T-07 — Porte: G1 (tour 2) — Relecteur: codex — Base: `e06f196..d43f1d5`

Les trois blocages du tour 1 sont levés dans la spec, le RED et, pour l’export, le notebook. Les 19 critères restent représentés dans la suite. La G1 porte sur la spec et les tests du commit `d43f1d5`. Le scoreur et le chargeur sont encore au stade RED. Réponses de Hiba et constats d’origine dans [la revue du tour 1](T-07-G1-codex.md).

## Vérifications RED

La copie détachée `fbb6657` associe `d43f1d5` à la même base d’équipe `d8b3e7a` qu’au tour 1. `uv sync` a réussi avec LightGBM 4.7.0. La branche de publication est avancée jusqu’au commit de Hiba et conserve le verdict du tour 1 et ses réponses.

| Commande | Résultat |
|---|---|
| `uv run --no-sync pytest tests/acceptance/test_fraud.py -q -r f --tb=line` | **20 échecs, 1 succès (AC-17)**. AC-18 échoue sur `missing artifact fraud_lgbm.txt`. Les 19 autres échecs sont des `NotImplementedError` du squelette T-07, dont AC-19 au chargement. |
| `uv run --no-sync pytest -q --tb=no` | **20 échecs, 222 succès**. Même liste d’échecs, limitée à T-07. |
| `uv run --no-sync ruff check .` et `uv run --no-sync mypy src` | Succès. mypy a vérifié 25 fichiers sources. |

Les deux nouveaux échecs attendus correspondent au modèle synthétique conforme d’AC-12 et à la première inférence par défaut d’AC-15. Le jeu Kaggle et le split caché T-10 sont hors du périmètre des exécutions de revue. AC-18 et AC-19 restent à vérifier avec l’artefact livré.

## Réponses aux constats du tour 1

| Constat | Vérification au tour 2 |
|---|---|
| **Version du modèle dans le texte** | **Corrigé.** REQ-15 applique au champ de version la normalisation et le filtre lexical de la sortie. AC-14 couvre `preuve`, `Preuve-1` et les autres cas de repli, ainsi que deux versions publiables. Les assertions de langue et de citations réutilisent désormais les scénarios d’AC-1 à AC-11 et d’AC-16, dont les replis. |
| **Variables du modèle chargé** | **Corrigé.** La spec exige de comparer les noms et leur ordre dans le booster. AC-12 présente une fiche conforme avec un modèle contenant `Age` et deux modèles dont les variables sont permutées. Les quatre modèles synthétiques, témoin conforme inclus, se chargent directement avec LightGBM et exposent bien les noms prévus. AC-19 attend une contribution finie pour chacune des cinq variables. |
| **Minima de calibration et de discrimination** | **Corrigé.** Le §7, AC-12 et AC-18 imposent les minima de ROC-AUC et d’ECE, la PR-AUC au-dessus de la prévalence, les FPR plafonnés nuls et les tailles du split. Le notebook vérifie les minima avant d’écrire les trois fichiers. Une contre-vérification sur les fonctions extraites du notebook accepte la fiche témoin et rejette les 14 variantes synthétiques invalides, comme la vérification indépendante des tests. |
| **Première inférence et accès aux pièces** | **Corrigé sur le kit.** AC-15 exerce le chargeur par défaut sous le hook d’audit et détecte une ouverture sous `data/`, même si l’exception est interceptée. Voir le suivi sur les téléversements hors de ce répertoire. |
| **Catégories et split** | **Corrigé sur les trois parties.** Le vocabulaire catégoriel de référence est appris sur l’entraînement de chaque pli puis sur le train final. Le split vérifie la disjonction par `PolicyNumber` et passe en mode groupé si la clé se répète. AC-18 contrôle les tailles observées. Voir le suivi sur les plis internes du mode groupé. |
| **Sorties lourdes hors Git** | **Corrigé.** Le notebook borne et vérifie les trois seuls fichiers d’inférence dans `training/artifacts/`. La figure SHAP et les tableaux de validation croisée vont dans un dossier externe, soumis à la garde Git. La révision ne versionne ni artefact T-07 ni CSV, et les cellules du notebook sont dépourvues de sorties enregistrées. |
| **Valeurs limites du plafond et de SHAP** | **Corrigé.** AC-3 conserve le score de 0,05 avec exposition nulle. AC-9 exclut la contribution de 0,9 d’une variable absente, y compris du dénominateur, et teste séparément une contribution de 0,04 d’une variable présente. |

Le §3.6 distingue désormais le score à poids d’expert de la route R4 de l’arbitre. Le plafond de 0,2 s’applique après combinaison sur un `false` explicite. Le notebook choisit la calibration et son seuil sur la validation Kaggle. SPEC-07 réserve les mesures finales du pipeline au split caché T-10.

## Suivis non bloquants inscrits dans BOARD

- **Accès aux pièces téléversées** (`tests/acceptance/test_fraud.py:1192`). Le hook d’AC-15 laisse passer un fichier brut temporaire situé hors de `data/` et du dossier du modèle. Une contre-vérification l’a reproduit sur un devis synthétique. Lors de l’intégration, exercer une première inférence avec un artefact valide et un dossier téléversé hors du dépôt, et vérifier l’absence d’ouverture de ses pièces.
- **Validation croisée en mode groupé** (`training/fraud_lightgbm.ipynb:617`, `:669` et `:719`). Le split externe isole les polices, mais les plis internes restent stratifiés par ligne. Si une même police a plusieurs lignes dans train ou val, elle peut être présente des deux côtés d’un pli de sélection ou de calibration. Dans ce mode, propager la clé de groupe aux plis internes. La revue n’a pas établi la présence de telles répétitions dans le CSV Kaggle.
