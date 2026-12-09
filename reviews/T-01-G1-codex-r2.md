VERDICT: REQUEST_CHANGES
Ticket: T-01 — Porte: G1 — Tour: 2 — Relecteur: codex — Base: 1ff3fdd569fa34596327787eb9c0995bc48365fa..754cc827e46659b3243d59bd914b54817c212afa

## Commandes lancées

`UV_CACHE_DIR` a été exporté vers `/home/marouane/projects/vericlaim-review-T-01-G1/.cache/uv`. Les commandes ont utilisé l’environnement existant, avec la synchronisation et les écritures de cache désactivées.

- `uv run pytest -q` → 31 réussites et 60 échecs RED, dont 21 pour T-01, 19 pour T-02 et 20 pour T-05.
- `uv run pytest -q tests/acceptance/test_ingest.py --tb=short` → les 21 cas atteignent le stub attendu et lèvent `NotImplementedError("T-01")` : 18 dans `ingest_claim`, 2 dans `ingest_dataset` et 1 dans le test dédié à `load_policies`.
- `uv run ruff check .` → réussi après correction du paramètre de désactivation du cache.
- `uv run mypy src` → réussi, 13 fichiers source vérifiés.
- `git diff --check` sur la plage demandée → réussi.

## Constats

- [BLOQUANT] `tests/acceptance/test_ingest.py:142` — AC-5 vérifie les types dans `IngestResult.attachments` et seulement le nombre de pièces dans la `Claim` canonique. Un double de test classe `repair-estimate.txt` comme `text` dans le diagnostic et comme `pdf` dans le `ClaimContext` transmis aux spécialistes. AC-5 passe avec cette sortie. Vérifier les couples `(path, kind)` dans `ctx.claim.attachments`.
- [BLOQUANT] `tests/acceptance/test_ingest.py:169` — AC-15 vérifie la franchise et contrôle l’identifiant dans le premier cas. Un double de test conserve les franchises attendues de 300 et 999 EUR mais efface `coverage` dans les deux polices produites. AC-15 passe alors que les spécialistes reçoivent une police qui a perdu `collision_damage`. Comparer la `Policy` complète à l’objet imbriqué validé dans le premier cas et à la police fournie dans le second.
- [BLOQUANT] `tests/acceptance/test_ingest.py:424` — REQ-10 exige un avertissement chaque fois que `incident.type` est déduit. La ligne AC-14 de la spec et le test couvrent cet avertissement pour les deux types reconnus. Le cas « Evenement inexplique » passe avec `unknown`, une erreur `needs_human_review` et `warnings=[]`, vérifié avec un double de test. Aligner AC-14 sur REQ-10 et vérifier `type d'incident déduit : unknown`.
- [MAJEUR] `tests/acceptance/test_ingest.py:229` — AC-7 contrôle les statuts et les erreurs des pièces vides et non supportées. Une ingestion qui signale correctement `empty.txt` et `report.docx` puis les conserve dans la `Claim` peut passer ce test et enfreindre REQ-5. Vérifier que le contexte reste exploitable et que seule l’image valide figure dans `ctx.claim.attachments`.

## Suivi du tour 1

Le chargement des polices est désormais indépendant dans les tests d’`ingest_claim`. AC-6 vérifie `needs_human_review` et AC-16 couvre la collision sans image. AC-12 vérifie l’ordre, les trois identifiants et l’erreur du dossier central. AC-13 intercepte aussi `Path.open`. AC-14 vérifie l’état de revue humaine pour `unknown` et les avertissements exacts pour les types reconnus. AC-5 vérifie `declared_at` et AC-15 exerce les deux sources de police. Les assertions sur les types canoniques et sur la police complète restent à renforcer.

## Points forts

Les 16 critères ont chacun un test nommé. Les cas de T-01 utilisent le kit synthétique et des copies temporaires. Le diff ne touche ni les contrats partagés ni les données du kit.
## Réponses de l'auteur (claude)
Constats acceptés : spec précisée puis tests renforcés (subagent `tdd-test-writer`, à partir de la spec seule). Les tests restent RED sans erreur de collecte, et l'auteur a vérifié hors dépôt qu'ils sont satisfaisables (implémentation de référence : 95/95).
