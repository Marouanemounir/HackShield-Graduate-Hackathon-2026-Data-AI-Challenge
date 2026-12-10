# Revue unique de T-11 API

VERDICT: REQUEST_CHANGES

Relecteur Codex · ADR-014, tour unique tests et code · `claude/T-11-api` à `c5ed097` · base `origin/BRANCH_N7_arch` à `780aa29`, ancêtre vérifié.

## Vérifications exécutées

| Commande | Résultat |
|---|---|
| `uv run pytest tests/acceptance/test_api.py -q` | 37 réussites |
| `uv run pytest -q` | 339 réussites |
| `uv run ruff check .` | Aucun constat |
| `uv run mypy src` | Aucun constat sur 30 fichiers |
| `git diff --exit-code c8187f9 HEAD -- tests/acceptance/test_api.py` | Tests gelés identiques au commit RED |

Pytest a été exécuté hors du sandbox après confirmation que celui-ci empêchait le réveil de la boucle locale de `TestClient`. Les deux suites émettent un avertissement de dépréciation de Starlette au sujet de `httpx`. Les vérifications complémentaires utilisent des dossiers temporaires et des données synthétiques.

## Traçabilité des AC

Les noms ci-dessous désignent les tests de `tests/acceptance/test_api.py`. Les lignes de la matrice §8 de la spec pointent vers ces tests. Les observations sous le tableau précisent les garanties qui dépassent les cas actuellement exercés.

| AC | Vérification encodée | Code |
|---|---|---|
| 1 | `test_ac1_health_returns_ok_and_version` contrôle le schéma, le statut et la version | `app.health` |
| 2 | `test_ac2_kit_cases_submitted_match_expected_results` contrôle les quatre cas, les citations et le montant R6 | `app.submit_claim` |
| 3 | `test_ac3_runs_persisted_and_served_by_new_app` compare les octets des pièces, le formulaire, l'issue et les lectures d'une seconde instance | `storage.RunStore` |
| 4 | `test_ac4_list_and_detail_match_submission` compare l'ordre, les résumés et les détails | `app.list_claims`, `app.get_claim` |
| 5 | `test_ac5_evidence_trace_and_letter_views` compare les preuves, la trace et la lettre | `app.get_evidence`, `app.get_trace`, `app.get_letter` |
| 6 | `test_ac6_unusable_claims_still_yield_201_outcome` exerce les quatre dossiers dégradés | `app.submit_claim`, `app.run_pipeline` |
| 7 | `test_ac7_invalid_submission_returns_422_and_leaves_nothing` exerce les onze variantes listées | `app.read_parts`, `app._parse_form`, `app.stored_names` |
| 8 | `test_ac8_oversized_payload_returns_413` exerce la limite et le premier octet supplémentaire pour le formulaire et les pièces | `app.read_parts`, `app.copy_attachments` |
| 9 | `test_ac9_unsupported_media_returns_415` exerce les six variantes d'extension et de signature | `app.stored_names`, `app.copy_attachments` |
| 10 | `test_ac10_attachment_names_sanitized_and_confined` et `test_ac10_sanitize_filename_table` contrôlent les noms, les doublons et les écritures des soumissions | `storage.sanitize_filename`, `storage.unique_names`, `app.copy_attachments` |
| 11 | `test_ac11_unknown_or_unsafe_claim_id_returns_404` contrôle les 404 et l'absence de route servant une pièce | `app.known`, `storage.RunStore.is_complete` |
| 12 | `test_ac12_duplicate_submission_returns_409_and_keeps_original` compare tous les fichiers avant et après les deux 409 | `app.reserve`, `storage.RunStore.reserve` |
| 13 | `test_ac13_review_queue_lists_non_automatic_unreviewed_claims` compare l'ordre, les dossiers et les signaux | `app.review_queue`, `app._queue_item` |
| 14 | `test_ac14_human_review_appended_without_touching_outcome` contrôle deux revues, l'heure UTC et l'issue octet pour octet | `app.submit_review`, `storage.RunStore.append_review` |
| 15 | `test_ac15_invalid_review_rejected_and_nothing_written` exerce les citations absentes, le dossier sans store et les corps invalides | `app.submit_review`, `models.HumanReviewRequest` |
| 16 | `test_ac16_review_on_automatic_claim_returns_409` contrôle le 409, sa priorité sur les citations et les fichiers existants | `app.submit_review` |
| 17 | `test_ac17_each_request_logs_one_json_record_without_content` compare les quatre requêtes prescrites et contrôle l'absence de contenu dans les logs | `app._log_request` |
| 18 | `test_ac18_api_never_imports_llm_nor_leaks_secrets` combine inspection des imports, sonde et sentinelle | `src/vericlaim/api/` |
| 19 | `test_ac19_pipeline_failure_returns_500_and_leaves_nothing` simule une exception et une issue d'un autre dossier | `app.run_pipeline`, `app.submit_claim` |
| 20 | `test_ac20_pipeline_outcome_served_unchanged` compare l'issue injectée, les quatre arguments et l'appel unique | `app.run_pipeline`, `app.submit_claim`, `storage.RunStore.detail` |

## Constats bloquants

1. **BLOQUANT — Une erreur pendant la réservation laisse un dossier partiel.** Entre le `mkdir` exclusif et l'entrée dans le bloc chargé du nettoyage, le stockage crée le sous-dossier `attachments`. En simulant une erreur `ENOSPC` au second `mkdir`, le POST a répondu `500 internal_error` et laissé le dossier racine du run. Une nouvelle tentative pour le même identifiant a répondu `409 claim_exists` après rétablissement du stockage. SPEC-11 §3.5 exige le nettoyage dès que la réservation réussit. Faire entrer la création d'`attachments` dans la transaction qui possède le dossier fraîchement réservé et conserver le `mkdir` exclusif comme seule source du 409. [storage.py](../src/vericlaim/api/storage.py#L95) · [app.py](../src/vericlaim/api/app.py#L387)

2. **BLOQUANT — Un motif Unicode accepté rend les lectures indisponibles.** Un motif de revue contenant le séparateur de ligne Unicode U+2028 est valide et le POST répond 201. `reviews()` interprète ce caractère à l'intérieur de la chaîne JSON comme un séparateur d'enregistrement. Le GET du dossier, la liste et la file de revue répondent alors tous 500. `outcome.json` est resté identique octet pour octet. Lire le JSONL par lignes de fichier délimitées par LF. [storage.py](../src/vericlaim/api/storage.py#L135)

3. **BLOQUANT — Le stockage suit les liens symboliques préexistants.** Dans un répertoire de runs réutilisé, un ancien lien symbolique vers un dossier déplacé hors de `runs_dir` peut encore être considéré comme une soumission complète. Les lectures suivent les liens, et l'ouverture de l'historique en ajout peut écrire au-delà de la racine configurée. Le motif de l'identifiant contrôle seulement le composant lexical du chemin. Constat établi par lecture du code, avec un prérequis d'accès local au stockage. Refuser les liens pour les dossiers et fichiers gérés et ouvrir les fichiers sous une racine contrôlée sans suivre les liens. [storage.py](../src/vericlaim/api/storage.py#L120)

## Suivis

- **MAJEUR — Le transport non multipart peut créer un dossier.** Un client HTTP qui envoie uniquement `form` avec l'encodage de formulaire standard `application/x-www-form-urlencoded` reçoit 201 et crée le run. Le §3.5 exige 422 avant toute réservation. Vérifier le type de média de la requête avant `request.form()`. [app.py](../src/vericlaim/api/app.py#L288)
- **MAJEUR — Les 500 inattendues échappent au journal JSON de l'API.** L'erreur de stockage simulée a produit `500 internal_error` et zéro entrée `vericlaim.api`. Le gestionnaire générique s'exécute hors de la pile traversée par `call_next`, et la journalisation ne s'exécute qu'après son retour. Enregistrer également les exceptions inattendues avec un statut 500, dans la même logique que les réponses normales. [app.py](../src/vericlaim/api/app.py#L255)
- **MAJEUR — OpenAPI omet le corps du dépôt.** L'opération `POST /claims` dans `/openapi.json` n'a aucun `requestBody`. Swagger UI ne peut donc pas proposer le champ `form` et le sélecteur de fichiers pour la démo. Déclarer le schéma `multipart/form-data` de la route tout en conservant la validation d'enveloppe. [app.py](../src/vericlaim/api/app.py#L376)
- **MINEUR — L'erreur de nom annoncée peut concerner la mauvaise pièce.** Quand la première pièce n'a pas d'extension et que le nom de la seconde devient vide après nettoyage, le POST répond 422 sur `files[1]`. Le §3.5 prescrit le premier échec dans l'ordre d'envoi, soit 415 sur `files[0]`. Vérifier le nom puis l'extension de chaque pièce avant de passer à la suivante. [app.py](../src/vericlaim/api/app.py#L315)
- **MINEUR — Une extension longue dépasse la limite de l'assainisseur.** Un nom composé de `nom.` puis 90 caractères produit un résultat de 91 caractères avec la limite de 80. La liste d'extensions par défaut écarte ce résultat avant le stockage. Traiter explicitement les extensions impossibles à conserver dans la limite. [storage.py](../src/vericlaim/api/storage.py#L49)
- **MINEUR — AC-11 vérifie le 404 sans observer l'accès au stockage.** Une régression qui interrogerait d'abord l'existence du dossier et renverrait ensuite le même 404 resterait verte. Une sonde complémentaire a confirmé cinq 404 et zéro appel à `RunStore.is_complete` sur un identifiant hors motif. Conserver ce contrôle dans un test de régression indépendant. [test_api.py](../tests/acceptance/test_api.py#L654)

## Garanties confirmées

- Les huit signatures prévues ont été acceptées, et leurs équivalents invalides ont donné 415. Un échec de signature sur la deuxième pièce a supprimé la première pièce et le run réservé dans chacune des huit vérifications.
- Pour un identifiant conforme déjà réservé, la soumission ordinaire et la soumission avec une pièce trop volumineuse répondent 409 avec un instantané du dossier identique.
- La route transmet le dossier au pipeline et relit son issue sans recalcul métier. AC-20 conserve notamment la règle arbitraire `RTEST`. L'inspection des imports de l'API et la sonde d'AC-18 confirment l'absence d'import LLM sur les parcours testés.
- AC-14 préserve les octets d'`outcome.json` lors des deux revues. Les routes exposent `fraud_risk` et `fraud_signals`, et la description OpenAPI présente le score comme un signal.
