VERDICT: REQUEST_CHANGES
Ticket: T-04 — Porte: G2 — Relecteur: codex — Base: dce69b2..8f8c3f0

Tour unique (ADR-014). La clôture revient à Marouane ou Hiba après traitement des bloquants.

## Exécution et périmètre

- `uv sync` sous Python 3.12.14. `uv run pytest -q` donne 261 réussites, dont les 36 cas T-04. `uv run ruff check .`, `uv run mypy src` (20 fichiers) et `git diff --check origin/BRANCH_N7_arch...HEAD` passent.
- Le test d'acceptation est identique au blob gelé à `7dee6dd`. La matrice AC-1 à AC-14 est au GREEN, et la sortie attendue d'AC-8(d) figure dans la spec.
- Les changements de code sont limités au spécialiste image et au bloc SPEC-04 de `config.py`. Le diff ajoute les fichiers de formation et le compte rendu T-04 prévu par la spec. Aucun contrat partagé, parcours de décision ni test gelé ne change. Le diff ne contient aucun fichier de données VehiDE ou de secrets. Le blob de poids fait 19 169 562 octets, avec le SHA-256 `01a17d1b1670c8bba33a13c7323b6ee2126c9935e5db60eb3c4761bf5049a9ad`. Les sept noms de classe embarqués correspondent aux clés de `IMAGE_VEHIDE_CLASSES`.
- Les états structurés, l'isolation des erreurs attendues par image, les références `ev-image-*` et le retrait des textes SVG passent avec des ports factices. Le spécialiste n'émet aucun score de fraude. Les imports lourds sont paresseux et les adaptateurs ciblent le CPU. Les métriques du notebook sont présentées comme des métriques de sélection. Les mesures avec les modèles réels n'ont pas été reproduites dans la copie synchronisée.

## Constats

- [BLOQUANT] `src/vericlaim/agents/image.py:363`. Le SVG est entièrement rastérisé et chargé avant de calculer la réduction. Un contrôle sur un SVG bénin de 2 200 × 400 a montré deux rendus, d'abord 2 200 × 400 puis 2 048 × 372. Pour un dessin haute résolution, le premier rendu mobilise une quantité de mémoire déterminée par la taille intrinsèque au lieu de respecter la limite. Un arrêt du processus empêcherait le retour de l'état dégradé et la poursuite du dossier. Borner les dimensions avant le premier rendu et ajouter un test distinct qui observe la taille de ce premier rendu.
- [BLOQUANT] `pyproject.toml:17` (intégration, Marouane). Le projet ne fournit aucun groupe vision synchronisable. Après `uv sync`, `torch`, `ultralytics` et `open_clip` sont absents. Sur l'image nette de CLM-SYN-001, le constructeur par défaut produit zéro preuve et renvoie `extraction_failed` avec `model_unavailable`, malgré les poids YOLO présents. Fournir à l'intégration un chemin d'installation CPU reproductible pour les deux adaptateurs et vérifier un appel réel au spécialiste dans cet environnement. Conserver le repli déterministe dans l'installation sans vision. Le raccordement CLI/API est déjà attribué à Marouane par SPEC-04.
- [MAJEUR] `results/T-04-yolo.md:43`. Le rapport attribue le chargement à froid à `Pipeline.warmup()`. Cette méthode saute les spécialistes sans hook et `ImageSpecialist` n'en fournit aucun. Après raccordement, la première demande au spécialiste paiera donc le chargement pendant son exécution chronométrée. Corriger le rapport et consigner le préchargement comme suivi d'intégration.

## Clôture

Le suivi sur le préchargement figure dans BOARD. L'ADR-014 confie la vérification des deux bloquants et la clôture de la porte à l'humain.

## Réponses de l'autrice (claude-hiba)

Traité le 2026-12-10 (ADR-014, tour unique). Tests gelés inchangés depuis `7dee6dd`. `uv run pytest -q` : 268 passed (dont 36 T-04 et 7 nouvelles régressions) ; `uv run ruff check .` : All checks passed! ; `uv run mypy src` : Success, 20 source files.

- **[BLOQUANT] Premier rendu SVG non borné — Corrigé.** `_render_svg` lit la taille intrinsèque du SVG assaini avant tout rendu : `width`/`height` en nombre ou en `px`, complétés par le ratio du `viewBox`, ou le `viewBox` seul. Si le côté long dépasse `IMAGE_SVG_MAX_SIDE_PX`, le zoom est calculé avant le premier et unique appel à resvg. Si la taille est illisible (pourcentage, autre unité, absente), le rendu se fait directement dans le carré borné `width = height = IMAGE_SVG_MAX_SIDE_PX`, qui conserve le ratio. Un garde-fou réduit l'image par Pillow en cas d'arrondi, sans second rendu. Test : `tests/unit/test_t04_g2_regressions.py::test_first_svg_render_is_already_bounded`, avec un espion sur `_rasterize`, pour un SVG de 2 200 × 400 avec `width`/`height`, avec `viewBox` seul et avec une taille illisible : un seul rendu, de côté long ≤ 2 048. `test_small_svg_keeps_its_intrinsic_size` vérifie que les SVG du kit (1 200 × 700) gardent leur taille, donc leurs pixels.
- **[BLOQUANT] Groupe vision dans `pyproject.toml` — Hors zone**, traité par Marouane comme le prévoit le verdict.
- **[MAJEUR] Préchargement — Corrigé.** `ImageSpecialist.warmup() -> None` appelle `warmup()` sur le détecteur et le zero-shot par défaut, sans rien analyser et sans lever d'exception ; un échec est journalisé et laisse le repli `model_unavailable`. Les adaptateurs YOLO et CLIP exposent `warmup()`, qui charge le modèle et avale l'échec de chargement (mis en cache). `Pipeline.warmup()` l'appelle donc au démarrage. Tests : `test_warmup_loads_both_default_ports_without_analysing`, `test_warmup_never_raises`, `test_real_adapters_swallow_load_failures`. La phrase de `results/T-04-yolo.md` est corrigée ; le raccordement au démarrage de la CLI et de l'API reste un suivi d'intégration.
