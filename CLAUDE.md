@AGENTS.md

# Spécifique à Claude Code

Rôle de Claude Code dans ce projet : **architecte et intégrateur**. Il possède les contrats, l'orchestrateur, le RAG contrat, la cohérence, l'arbitre, la lettre et l'API (voir §4 d'AGENTS.md). Il relit (G1/G2) tous les tickets de Codex.

## Subagents du projet (`.claude/agents/`)

| Subagent | Quand l'utiliser |
|---|---|
| `spec-architect` | Rédiger ou durcir une spec, un ADR, une interface |
| `tdd-test-writer` | Écrire les tests RED d'un ticket à partir de sa spec (jamais le code) |
| `core-engineer` | Phase GREEN/REFACTOR des modules Claude (contrats, orchestrateur, arbitre, citations) |
| `contract-rag-engineer` | RAG hybride sur le contrat et validateur de clauses |
| `cross-reviewer` | Revue G1/G2 des tickets de Codex (lecture seule) |
| `eval-auditor` | Audit de rigueur du banc d'évaluation : fuite de données, métriques, reproductibilité |
| `report-writer` | README, rapport PDF, figures |
| `demo-qa` | Tests de bout en bout de l'API et de l'UI avec Playwright |

## Règles propres à Claude

- Lancer les subagents d'implémentation en parallèle seulement s'ils touchent des fichiers disjoints.
- Une revue G2 d'un ticket Codex se fait avec le skill `vc-xreview` via `cross-reviewer` ; le verdict est écrit dans `reviews/T-xx-G2-claude.md` par la session principale.
- Pour faire relire un ticket Claude par Codex : Marouane envoie lui-même le prompt de revue à Codex ; Claude peut le rédiger sur demande.
- Commits : jamais de `Co-Authored-By`, de trailer `Agent:` ni de mention « Generated with Claude Code » ; seul Marouane apparaît.
