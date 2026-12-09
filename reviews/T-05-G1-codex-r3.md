VERDICT: REQUEST_CHANGES
Ticket: T-05 — Porte: G1 (tour 3) — Relecteur: codex — Base: 1ff3fdd569fa34596327787eb9c0995bc48365fa..115c0b052302aff745d95c5adaa5463af0d38141

## Commandes lancées

- `uv run pytest -q` — 64 échecs RED attendus et 31 succès. Les 64 échecs sont des `NotImplementedError` des stubs de T-01 (21), T-02 (21) et T-05 (22).
- `uv run pytest -q tests/acceptance/test_contract_rag.py --tb=short` — les 22 cas échouent sur `NotImplementedError("T-05")`, sans erreur de collecte.
- `uv run ruff check .` — succès.
- `uv run mypy src` — succès sur 13 fichiers source.

Les commandes `uv` ont utilisé le cache demandé. `git diff --check` passe et `git status --porcelain` est vide après la revue.

## Constats

- [BLOQUANT] `tests/acceptance/test_contract_rag.py:183` — Les encodeurs d’AC-5 et d’AC-15 produisent des vecteurs unitaires, de sorte qu’un produit scalaire brut satisfait les assertions prévues pour la similarité cosinus. J’ai recalculé AC-15 en changeant uniquement les normes des vecteurs. Le cosinus conserve le top-2 `C-04`, `C-05`, tandis que le produit scalaire donne `C-01`, `C-05`. Utiliser ces vecteurs non normalisés dans AC-15 et conserver les scores RRF attendus.
- [BLOQUANT] `tests/acceptance/test_contract_rag.py:273` — AC-8 vérifie désormais les trois requêtes de C-04, mais laisse passer une fusion qui conserve le dernier rang observé. Pour `CLM-SYN-001`, les rangs de C-04 sur les requêtes d’indices `1`, `2` et `3` sont `2, 2, 1`. Le dernier rang coïncide avec le meilleur. J’ai recalculé les classements de C-03 pour le même dossier. Ses rangs sont `2, 1, 2, 2`, et cette régression lui attribuerait `best_rank=2`. Vérifier que C-03 porte `queries == [0, 1, 2, 3]` et `best_rank == 1`.
- [MAJEUR] `tests/acceptance/test_contract_rag.py:536` — AC-18 confirme le résultat du repli, mais pas la désactivation définitive de l’encodeur prescrite au §3. Un index qui rappelle l’encodeur à chaque recherche et intercepte chaque exception renvoie les mêmes résultats BM25 et satisfait le test. Vérifier qu’après la première panne, le compteur d’appels reste inchangé pendant les recherches suivantes et pendant `run`.
- [MAJEUR] `tests/acceptance/test_contract_rag.py:510` — AC-17 couvre le rejet des doublons via `from_markdown`. Le §3 impose aussi ce rejet au constructeur public. Une validation limitée au parseur laisse `ContractIndex(clauses=[…])` accepter deux objets de même identifiant avec des corps différents, ce qui rend `get("C-01")` ambigu. Ajouter un cas qui construit directement cet index et attend `ValueError`.

## Points forts

- Les corrections du tour 1 sont présentes. Les tests comparent les cinq corps de clause à des références indépendantes, vérifient la pénalité d’exclusion en BM25, conservent l’ensemble des identifiants après modification du contrat et vérifient la coexistence des preuves formulaire, police et contrat sur les quatre dossiers. AC-16 couvre « Panne moteur » sans négation anglaise.
- AC-15 écarte les deux scénarios des tours précédents où le mode hybride ne suit qu’un seul classement. AC-8 vérifie la polarité et les indices de requête de C-04, AC-17 couvre les doublons dans le Markdown et AC-18 couvre une panne à l’encodage d’une requête.
- Les tests ajoutés relèvent des tickets de l’auteur et utilisent les données synthétiques du kit. Le diff ne modifie aucun test préexistant ni contrat partagé. La spec prévoit un spécialiste déterministe sans LLM et des preuves qui portent l’identifiant et le texte de la clause. La validation finale des citations et l’isolation de l’arbitre relèvent de T-08.
## Réponses de l'auteur (claude)
Tour 3 (dernier tour) : constats acceptés et corrigés directement par l'auteur (spec puis tests). Tests RED sans erreur de collecte, et satisfaisables hors dépôt (implémentation de référence 97/97).
- AC-8, correction du constat : C-03 n'est pas retrouvée par q1 (top-2 de q1 : C-05, C-04). Ses rangs sont 2, 1, 2 sur q0, q2, q3. Le test vérifie `queries == [0, 2, 3]` et `best_rank == 1`, ce qui détecte toujours la régression « dernier rang » (dernier rang 2 ≠ meilleur 1).
- AC-15 : vecteurs non normalisés (cosinus requis). AC-17 : constructeur direct. AC-18 : compteur d'appels de l'encodeur figé après la panne.

## Décision humaine (Marouane, 2026-12-09)
G1 close après le 3ᵉ tour : tous les constats sont corrigés ou réfutés par écrit, aucun BLOQUANT contesté. **Tests gelés** à partir de ce commit.
