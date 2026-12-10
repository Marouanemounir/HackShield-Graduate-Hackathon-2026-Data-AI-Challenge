VERDICT: APPROVE
Ticket: T-04 — Porte: G1 — Relecteur: codex — Base: d8b3e7a..7dee6dd

Tour 2 sur 2 (ADR-012). La G1 est close. Les tests d'acceptation sont gelés au commit `7dee6dd` et T-04 peut passer du RED au GREEN.

## Vérifications

- Copie détachée sur `7dee6dd` et fusion locale de la branche d'équipe `d8b3e7a` dans `affbe6f`. `uv sync` a réussi sous Python 3.12.14.
- La suite `uv run --offline --no-sync pytest -q --tb=line` donne 36 échecs attendus et 221 réussites. Le rapport JUnit confirme 34 `NotImplementedError: T-04: ImageSpecialist.run`, un sur `weights_version` et un sur `default_detector`, sans erreur de collecte ni cas ignoré. Ruff, mypy (20 fichiers) et `git diff --check` passent.
- Les 34 identifiants de cas du tour 1 sont présents dans le rapport JUnit du tour 2. Le seul fichier de tests modifié est `tests/acceptance/test_image.py`. Le diff conserve les assertions d'origine, notamment l'invariance des pixels et des résultats dans AC-6 et les assertions du sous-processus AC-8, et ajoute deux cas. Les chemins booléens après les appels au squelette restent à exécuter au GREEN.

## Réponses du tour 1

| Constat | Vérification du tour 2 |
|---|---|
| BLOQUANT — fabriques ignorées par `ImageSpecialist()` | Corrigé. AC-8(d) remplace les deux fabriques, instancie sans argument et exige un appel par fabrique, le statut `ok` et la preuve de la détection factice. Le sous-processus AC-8(c) couvre aussi l'absence déterministe des modèles, le statut `extraction_failed`, le code `model_unavailable` et l'absence d'imports lourds. |
| MAJEUR — balise externe transmise à resvg | Corrigé. AC-6 vérifie maintenant les appels effectifs au moteur. Pour la variante externe, l'espion exige un SVG transmis sans la balise ni la référence. Les comparaisons de hashes, les assertions sur les sorties et le contrôle par recoloration restent en place. |
| MAJEUR — priorité des catégories d'erreur | Corrigé. Le nouveau cas AC-9 met l'image trop petite en tête, puis provoque l'échec du détecteur et traite une troisième image. Il vérifie le statut `extraction_failed`, les deux erreurs avec leurs chemins, la preuve de la troisième image et les deux appels au détecteur. |
| MINEUR — nom public du spécialiste | Corrigé. Le helper vérifie `specialist.name == "image"` avant `run` et conserve son assertion sur `result.agent`. |

## Suivi consigné dans BOARD

- [MINEUR] `specs/SPEC-04-image.md:211`. AC-8(d) figure dans la colonne des entrées, mais sa sortie attendue manque dans la colonne « Alors ». Une lecture de la spec seule laisse indéterminé le résultat de l'instanciation avec les fabriques factices. Lors du prochain passage sur la spec, documenter l'appel unique à chaque fabrique, le statut `ok` et la preuve `ev-image-a` de type `dent`, déjà exigés par le test.
