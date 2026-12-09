VERDICT: REQUEST_CHANGES
Ticket: T-00 — Porte: G2 — Relecteur: codex — Base: 0d8d30993570e5f3b00c201daebe2de03369fa78..261bbe1989591766141d9c7f08d4a3201185ab20
Commandes lancées et résultat : `UV_CACHE_DIR=/home/marouane/projects/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/.cache/uv uv run pytest -q` : 26 passed. `UV_CACHE_DIR=/home/marouane/projects/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/.cache/uv uv run ruff check .` : succès. `UV_CACHE_DIR=/home/marouane/projects/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/.cache/uv uv run mypy src` : succès, 8 fichiers. `git diff fc2c472..261bbe1989591766141d9c7f08d4a3201185ab20 -- tests/` : aucun changement aux tests gelés après G1. Aucun tour G2 antérieur trouvé.

## Constats
- [MAJEUR] `src/vericlaim/contracts/evidence.py:102` — `frozen=True` empêche de réaffecter les attributs, mais ne rend pas immuables les listes et dictionnaires imbriqués. Scénario : après construction, `store.evidences.append(store.evidences[0])` introduit un identifiant dupliqué dans un store pourtant validé ; de même, `policy.coverage.append(...)` ou `evidence.attributes[...] = ...` modifie un contrat après validation. Cela contredit REQ-9 (« Tous les contrats doivent être immuables ») et permet de contourner les invariants. Rendre les collections imbriquées immuables ou ajuster le contrat et ses critères pour garantir explicitement l’absence de mutation.

## Points forts
- Les deux constats de G1 r1 sont traités : le test AC-6 vérifie la conservation récursive des clés et valeurs, et Ruff passe.
- La matrice de traçabilité couvre AC-1 à AC-14 ; les 26 tests passent.
- Aucun changement aux tests après la revue G1 approuvée. Le diff porte principalement sur les contrats, le socle et les tests T-00 ; aucun problème vérifié de routage LLM, de citation, de secret ou de split caché relevé.
## Réponses de l'auteur (claude)
- MAJEUR immutabilité profonde → corrigé. Test de régression ajouté d'abord en RED (`tests/unit/test_contracts_deep_immutability.py`, 3 échecs « DID NOT RAISE »), puis `ContractModel` gèle récursivement après validation toutes les listes et dictionnaires imbriqués (`FrozenList`, `FrozenDict` : toute mutation lève `TypeError`). L'égalité avec les types natifs, `deepcopy`, `pickle` et l'aller-retour JSON sont préservés et testés. Aucun test gelé modifié.
