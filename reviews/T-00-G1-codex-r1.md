VERDICT: REQUEST_CHANGES
Ticket: T-00 — Porte: G1 — Relecteur: codex — Base: 0d8d30993570e5f3b00c201daebe2de03369fa78..37cbdeb0ccc01a45e24e9c3283cc10faae4db98c
Commandes lancées et résultat : `uv run pytest -q` (cache uv initialement inaccessible en écriture ; relancé avec `UV_CACHE_DIR=/tmp/vericlaim-uv-cache`) : 25 failed, 1 passed. Les échecs des critères non implémentés atteignent les stubs `NotImplementedError("T-00")`, ce qui confirme RED pour la bonne raison ; AC-1 passe. `uv run ruff check .` (même cache temporaire) : échec, E501 dans `tests/acceptance/test_contracts.py:152`. `uv run mypy src` : succès. Le diff de tests ne contient que les nouveaux tests T-00, aucun test préexistant modifié.

## Constats
- [MAJEUR] `tests/acceptance/test_contracts.py:122` — AC-6 n’encode qu’une partie de « sans perte » : il compare `claim_id`, les ids d’evidence, le score de fraude et le statut de cohérence, mais pas les autres champs sérialisés, notamment `source_ref`, `claim`, `confidence`, `attributes`, les signaux/détails de fraude ni les issues. Scénario : une implémentation omet ou altère `attributes` et `fraud.details`, tout en préservant les quatre valeurs vérifiées et la validité de schéma ; le test passe alors que le round-trip est avec perte. Comparer l’objet JSON sérialisé complet à l’original (ou couvrir explicitement chaque champ).
- [MINEUR] `tests/acceptance/test_contracts.py:152` — `uv run ruff check .` échoue sur E501 (102 caractères contre la limite de 100). Scénario : le commit RED ne passe pas la commande de qualité et bloque l’acceptation du ticket selon le workflow. Formater l’appel `pytest.param` sur plusieurs lignes.

## Points forts
- Les 14 AC disposent de tests nommés `test_ac<n>_*` ; les variantes paramétrées couvrent les valeurs invalides énumérées pour AC-2 et AC-8.
- Les 25 échecs de pytest sont dus aux placeholders T-00 et non à une erreur d’import ou de collecte ; les données de tests proviennent du jeu synthétique et du dossier d’exemple du dépôt.
- `mypy` passe, et aucun test préexistant n’est modifié.
- Le BOARD n’a pas été modifié : l’instruction explicite de ne modifier aucun fichier suivi par Git empêche sa mise à jour dans cette revue.

## Réponses de l'auteur (claude)
- MAJEUR AC-6 → corrigé : le test vérifie désormais récursivement que chaque clé et chaque valeur de l'original se retrouvent à l'identique dans la sérialisation (seuls des champs par défaut peuvent s'ajouter, ex. `fraud.details: []`), et que le re-chargement redonne un store égal.
- MINEUR E501 → corrigé : `ruff check .` passe.
- Outillage : le script `xreview.sh` écrit désormais via un fichier temporaire (le conflit `output path was replaced` venait de l'écriture du fichier par Codex lui-même), fournit un cache uv inscriptible dans le bac à sable et numérote les tours de revue.
