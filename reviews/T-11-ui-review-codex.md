VERDICT: REQUEST_CHANGES

# T-11 · Revue unique de l’UI Streamlit

Relecteur Codex · ADR-014 · Contrat SPEC-11 §10 · Branche `claude/T-11-ui` · Diff `3b7b7d8..6d1f77f`.

## Constats

- **BLOQUANT — `ui/app.py:119`**. Les erreurs de chargement des preuves, de la trace et de la lettre ne sont pas affichées. Dans un `AppTest`, le détail répond 200 avec la règle R3, `/evidence` répond 404 et `/trace` et `/letter` expirent. L’écran affiche « règle R0 » dans l’onglet Preuves, laisse les deux autres onglets vides et n’affiche aucune erreur. Appeler `_show_error` dans les trois onglets en cas d’échec et réserver le message d’absence de preuves à une réponse valide avec `store: null`.
- **BLOQUANT — `ui/client.py:86`**. Une réponse HTTP 200 non JSON devient `bad_response` tout en gardant `ok == True`. Dans un `AppTest` où un proxy simule une page HTML HTTP 200 pour les routes demandées, la barre latérale annonce une connexion et le tableau tente de lire `claim_id` dans une chaîne, ce qui lève `TypeError`. Traiter l’échec du décodage et les réponses de structure inattendue comme des erreurs avant le rendu.
- **BLOQUANT — `ui/app.py:46`**. Une URL mal formée interrompt le rendu avant le contrôle de santé. Dans un `AppTest` avec `VERICLAIM_API_URL=http://127.0.0.1:abc`, `httpx.InvalidURL` est levée dès la construction du client et aucun message d’erreur n’est affiché. Valider l’URL et afficher l’erreur dans la barre latérale.
- **MAJEUR — `ui/app.py:294`**. Le formulaire propose l’exemple `ev-form-attachments` même si le dossier ne possède aucun store et envoie des citations saisies librement. Sur un dossier R0, reprendre cet exemple dans une revue valide par ailleurs provoque un 422 `citation_invalid`. Les valeurs de `fields` apparaissent dans le message générique, sans mise en évidence dédiée. Proposer uniquement les preuves du dossier et des clauses existantes, puis mettre en évidence les citations rejetées selon le code stable de l’API.
- **MAJEUR — `ui/app.py:151`**. L’historique omet `eligible_amount_eur` pour les revues humaines. Après une revue « Couvert » enregistrée avec 125,50 EUR, l’historique affiche le verdict et le motif, tandis que le seul montant visible reste celui du pipeline. Afficher le montant de la revue dans sa propre entrée.
- **MINEUR — `ui/app.py:158`**. Un `st.caption` reçoit le retour d’un autre `st.caption`. Sur un dossier synthétique chargé avec succès en `AppTest`, l’onglet des revues affiche une ligne `DeltaGenerator(...)` à la suite de la légende. Garder un seul appel.

## Contrôles

- Les opérations sur les dossiers et les revues passent par le client HTTP côté serveur. Le rendu reprend les issues retournées par l’API et la décision de revue saisie par le gestionnaire. Les lectures locales concernent les exemples synthétiques et les résultats d’évaluation.
- Le détail, la liste et la file présentent le risque de fraude et les signaux comme des éléments d’orientation vers une revue. Les données ajoutées au diff se limitent aux exemples de test synthétiques et aux métadonnées de dépendances. Aucun secret ni donnée personnelle réelle repérés dans les fichiers relus.
- `pyproject.toml` déclare `httpx` et `streamlit`. Les versions installées et verrouillées concordent (`httpx` 0.29.0 et Streamlit 1.68.0).
- Les tests couvrent le trajet nominal avec l’API en processus, deux réponses d’erreur du client et l’ouverture de l’application lorsque la connexion est refusée dès le départ. Ils ne couvrent pas le rendu des erreurs après chargement du détail ni la réponse non JSON avec un statut 200.

## Commandes

Les vérifications ont utilisé Python 3.12 et les dépendances déjà installées, sans l’extra `vision`. Pytest a été exécuté hors du bac à sable pour permettre les échanges locaux du `TestClient` FastAPI.

| Commande | Résultat |
| --- | --- |
| `uv run pytest tests/unit/test_ui_client.py -q` | 7 réussites, 3 avertissements Starlette sur le paramètre `timeout` de `TestClient`. |
| `uv run ruff check .` | Aucun constat. |
| `uv run mypy src` | Aucune erreur sur 30 fichiers. |
| `uv run pytest -q` | 355 réussites, 2 avertissements Starlette de même nature. |
