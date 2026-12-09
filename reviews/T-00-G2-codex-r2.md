VERDICT: REQUEST_CHANGES
Ticket: T-00 — Porte: G2 — Relecteur: codex — Base: 0d8d30993570e5f3b00c201daebe2de03369fa78..ac659f7262896897cc5aaaf5bcfde6de2a569238
Commandes lancées et résultat : `UV_CACHE_DIR=/home/marouane/projects/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/.cache/uv uv run pytest -q` : 30 passed. `UV_CACHE_DIR=/home/marouane/projects/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/.cache/uv uv run ruff check .` : succès. `UV_CACHE_DIR=/home/marouane/projects/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/.cache/uv uv run mypy src` : succès, 8 fichiers. `git diff fc2c472..ac659f7262896897cc5aaaf5bcfde6de2a569238 -- tests/` : aucun changement aux tests existants ; un nouveau test de régression est ajouté.

## Constats
- [MAJEUR] `src/vericlaim/contracts/_base.py:25` — `FrozenList` et `FrozenDict` bloquent les méthodes de mutation usuelles, mais héritent de `list` et `dict`, dont les méthodes natives peuvent contourner ces redéfinitions. Scénario vérifié : `list.append(store.evidences, store.evidences[0])` ajoute une preuve sans erreur, et `len(store.ids())` ne correspond alors plus à `len(store.evidences)` ; `dict.__setitem__(attributes, "injected", True)` modifie également les attributs après validation. Le constat d’immutabilité profonde du tour r1 n’est donc pas entièrement traité. Utiliser des conteneurs réellement immuables ou une représentation qui ne puisse pas être modifiée via les méthodes natives des types parents, puis ajouter un test couvrant ce contournement.

## Points forts
- Les tests ajoutés couvrent les mutations imbriquées courantes, la copie, le pickle et la sérialisation JSON ; les trois commandes demandées passent.
- Les tests d’acceptation existants ne sont pas modifiés. La matrice de traçabilité couvre AC-1 à AC-14.
- Aucun problème vérifié concernant le routage LLM, les citations, les secrets ou le split caché.
## Réponse de l'auteur (claude) — réfutation argumentée, arbitrage humain demandé
- MAJEUR contournement via `list.append(obj, …)` / `dict.__setitem__(obj, …)` → **réfuté partiellement**.
  1. Le scénario est exact, mais c'est un contournement délibéré du même ordre que `object.__setattr__(model, …)`, qui défait n'importe quel `frozen=True` Pydantic : aucune structure Python n'est inviolable face à du code qui appelle volontairement les méthodes de la classe parente. Le modèle de menace de REQ-9 est la mutation accidentelle par notre propre code ; elle est bloquée et testée.
  2. Des conteneurs natifs immuables (`tuple`) casseraient le test gelé AC-7 (`d.citations == [...]`) : la seule voie serait de rouvrir un test gelé, ce que le workflow interdit pour un gain nul en pratique.
  3. **Défense en profondeur, là où l'intégrité compte réellement** : l'arbitre aveugle ne reçoit jamais l'objet en mémoire mais un instantané JSON revalidé (`EvidenceStore.model_validate_json(store.model_dump_json())`). Toute altération, même par contournement, est soit rejetée (doublon d'id → `ValidationError`), soit invisible. Cet invariant est ajouté à SPEC-00 §6 et deviendra un critère d'acceptation de SPEC-08 (T-08).
- Décision demandée à l'humain : accepter cette réfutation et merger T-00, ou exiger des conteneurs `tuple` (réouverture d'AC-7).
