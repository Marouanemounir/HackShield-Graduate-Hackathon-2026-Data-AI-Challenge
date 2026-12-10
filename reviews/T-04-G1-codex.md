VERDICT: REQUEST_CHANGES
Ticket: T-04 — Porte: G1 — Relecteur: codex — Base: d8b3e7a..6644584

Tour 1 sur 2 (ADR-012). Le ticket reste en G1.

## Exécution et périmètre

- Copie détachée au commit Hiba `6644584`. Fusion locale de `origin/BRANCH_N7_arch` à `d8b3e7a` dans le commit de revue `9f1618e`, pour récupérer `pillow`, `numpy` et `resvg-py`. `uv sync` a réussi avec Python 3.12.14.
- `uv run --offline --no-sync pytest tests/acceptance/test_image.py -q --tb=line` a collecté 34 cas. Le rapport JUnit donne 32 `NotImplementedError: T-04: ImageSpecialist.run`, un `NotImplementedError: T-04: weights_version` et un `NotImplementedError: T-04: default_detector`, avec zéro erreur de collecte et zéro cas ignoré.
- `uv run --offline --no-sync pytest -q --tb=line` a donné les mêmes 34 échecs RED et 221 réussites. Ruff, mypy sur les 20 fichiers de `src` et `git diff --check origin/BRANCH_N7_arch...origin/hiba/T-04-image` passent.
- Le diff à trois points touche huit fichiers, tous dans le périmètre T-04 de l'ADR-013 et du guide Hiba §2. Il ajoute le spécialiste, ses tests, sa spec et les deux fichiers de formation, ajoute uniquement le bloc SPEC-04 en fin de `config.py`, modifie la seule ligne T-04 du tableau et ajoute deux entrées au HANDOFF. Les tests prennent leurs données dans le kit synthétique et dans des fichiers temporaires générés par pytest.
- Les deux entrées HANDOFF du 10 décembre ont été lues. Le commit `6644584` remplace uniquement l'image blanche du sous-processus AC-8(c) par un damier. La variance du laplacien de ce damier est d'environ 17 398 pour un seuil de 100. Dans la suite RED, AC-8 s'arrête dans le scénario (a) à `ImageSpecialist.run`, avant la branche (c).

## Traçabilité et intégration

Les 14 critères ont au moins un test `test_ac<n>_…`. Les cas paramétrés se répartissent ainsi.

| AC | Cas | Vérification principale |
|---|---:|---|
| AC-1 | 2 | Preuve complète et sérialisable sur les dossiers 001 et 003 |
| AC-2 | 1 | Deux preuves du kit sans dommage, gravité `none` |
| AC-3 | 8 | Bornes et plancher de gravité, filtre et tri des détections |
| AC-4 | 2 | `invalid_input` sans pièce image ni appel de modèle |
| AC-5 | 6 | `low_quality` pour le flou, la taille et les erreurs de lecture, sans appel de modèle |
| AC-6 | 1 | Invariance des sorties et des pixels avec les variantes SVG, contrôle par recoloration |
| AC-7 | 1 | Repli sur le CLIP factice et priorité au détecteur disponible |
| AC-8 | 1 | Modèles explicitement absents, sous-processus et poids absents ou surdimensionnés |
| AC-9 | 5 | `inference_failed` pour la première pièce et preuve conservée pour la seconde |
| AC-10 | 1 | Identifiants valides, stables, uniques et statut mixte `low_quality` |
| AC-11 | 1 | Orientation EXIF et composition alpha sur blanc |
| AC-12 | 2 | Empreinte des poids et absence de détecteur si le chemin manque |
| AC-13 | 1 | Comparaison par T-06 et références exactes du désaccord |
| AC-14 | 2 | Repli CLIP sans dommage pour les deux distributions |

SPEC-04 reprend le contrat du guide Hiba §4. Le squelette expose `ImageSpecialist`, `name = "image"`, `async run(ctx)` et deux ports injectables. Les tests attendent les preuves `ev-image-*` avec chemin déclaré, zone textuelle, les quatre gravités canoniques et les trois états d'erreur sans exception au GREEN. AC-6 change notamment `<title>` et `<desc>` et vérifie l'invariance de la preuve. AC-13 a atteint le squelette image après extraction du devis de T-03. YOLO et CLIP sont injectables et tous les cas RED s'exécutent avec une installation dépourvue de `torch`, `ultralytics` et `open_clip`, sans GPU ni téléchargement de poids.

## Constats

- [BLOQUANT] `tests/acceptance/test_image.py:637`. Tous les appels transmettent les deux arguments du constructeur. Une implémentation qui traite les arguments omis comme deux `None` satisfait ces appels et les tests directs de `default_detector`. Au branchement de `ImageSpecialist()` dans le pipeline, un damier net donne alors `model_unavailable` même si les deux ports par défaut sont disponibles. Dans AC-7 ou AC-8, substituer des doublures aux deux fabriques et vérifier qu'un appel sans arguments les utilise pour publier une preuve. Dans le sous-processus AC-8, exercer aussi le constructeur sans arguments avec les modèles rendus indisponibles de façon déterministe et vérifier le statut et l'absence d'imports lourds.
- [MAJEUR] `tests/acceptance/test_image.py:487`. La variante externe d'AC-6 peut réussir même si le spécialiste transmet la balise `<image>` intacte à resvg. Avec `resvg-py 0.5.0` dans la copie de revue, le rendu direct des deux SVG bruts, avec et sans l'ajout `file:///C:/Windows/win.ini`, donne des octets identiques. Ajouter un espion autour du rendu et vérifier que le XML transmis est dépourvu de l'élément et de sa référence, tout en conservant la comparaison des pixels.
- [MAJEUR] `tests/acceptance/test_image.py:714`. AC-9 n'associe à l'erreur d'inférence qu'une image valide. AC-10 associe à l'erreur de qualité des images valides. Une implémentation qui prend le premier état d'erreur passe ces cas, puis produit `low_quality` pour un dossier contenant, dans l'ordre, une image trop petite, une image nette dont le port lève une erreur et une image nette analysée avec succès. SPEC-04 §3.6 exige `extraction_failed`, les deux erreurs et la preuve de la troisième image. Ajouter ce scénario à AC-9.
- [MINEUR] `tests/acceptance/test_image.py:197`. Le helper contrôle `result.agent`. Un spécialiste dont `name` vaut `"vision"` et dont le résultat indique `"image"` satisfait cette assertion, mais T-09 inscrit alors `specialist:vision` dans la trace et réutilise ce nom dans ses résultats de repli. Vérifier également `specialist.name == "image"` pour REQ-1 et le guide Hiba §4.

## Points forts

AC-6 associe aux variantes textuelles un contrôle positif qui modifie les pixels. AC-5 vérifie l'absence d'appel aux ports pour les entrées dégradées. AC-13 vérifie la paire exacte d'identifiants cités par T-06.

## Réponses de l'autrice (claude-hiba)

Tour 1 traité le 2026-12-10. Les tests modifiés restent RED : 36 cas, tous sur `NotImplementedError` (`ImageSpecialist.run`, `weights_version` ou `default_detector`), zéro erreur de collecte. Les 221 autres tests passent ; `ruff check .` et `mypy src` sont propres. SPEC-04 est précisée sur l'injection (§3.1), AC-6, AC-8, AC-9 et la matrice de traçabilité.

- **[BLOQUANT] Constructeur sans arguments — Corrigé.**
  - Nouveau test `test_ac8_omitted_arguments_use_the_default_ports` : `default_detector` et `default_zero_shot` sont remplacées par des doublures (monkeypatch du module) ; `ImageSpecialist()` doit appeler chaque fabrique une fois et publier la preuve `ev-image-a` (`dent`, statut `ok`).
  - Sous-processus de `test_ac8_no_model_is_extraction_failed_without_heavy_imports` : après le cas `detector=None, zero_shot=None`, il exécute `ImageSpecialist()` avec `VERICLAIM_YOLO_WEIGHTS` vers un fichier absent et `sys.modules["open_clip"] = None`. Attendus : `extraction_failed`, erreur `model_unavailable`, et ni `torch`, ni `ultralytics`, ni `open_clip`, ni `litellm`, ni `vericlaim.llm` chargés. La variable d'environnement est désormais fixée par le test, ce qui rend le cas indépendant de la présence de poids dans `training/weights/`.
- **[MAJEUR] AC-6, `<image>` externe transmis à resvg — Corrigé** dans `test_ac6_svg_text_never_changes_output` : un espion sur `resvg_py.svg_to_bytes` enregistre chaque document rendu ; chaque variante doit déclencher au moins un rendu, et le XML transmis pour la variante externe ne doit contenir ni `<image` ni `win.ini`. La comparaison des hashes de pixels et le contrôle par recoloration sont conservés.
- **[MAJEUR] AC-9, deux catégories d'erreur — Corrigé.** Nouveau test `test_ac9_quality_error_does_not_hide_inference_failure` : `small.png` (200 × 150), `photo-b.png` (le YOLO factice lève une erreur), `photo-c.png` (analysée). Attendus : `extraction_failed`, les deux erreurs (`image_too_small` en `low_quality`, `inference_failed` en `extraction_failed`), aucune fuite du message d'exception, la seule preuve `ev-image-photo-c`, et deux appels au détecteur (l'image trop petite n'atteint pas le modèle).
- **[MINEUR] Nom public — Corrigé** dans le helper `run_image`, qui vérifie maintenant `specialist.name == "image"` avant chaque `run`, en plus de `result.agent`.
