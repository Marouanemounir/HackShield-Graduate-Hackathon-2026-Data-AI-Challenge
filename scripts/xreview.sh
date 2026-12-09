#!/usr/bin/env bash
# Revue croisée par Codex d'un ticket écrit par Claude Code (porte G1 ou G2).
# Usage : scripts/xreview.sh T-05 G2 [branche-de-base]
# Sortie : reviews/T-05-G2-codex.md ; code retour 0 si VERDICT: APPROVE, 1 sinon.
set -euo pipefail

TICKET=${1:?usage: scripts/xreview.sh T-xx G1|G2 [base]}
GATE=${2:?porte attendue : G1 ou G2}
BASE=${3:-${TEAM_BRANCH:-BRANCH_N7_arch}}

ROOT=$(git rev-parse --show-toplevel)
cd "$ROOT"

CODEX=$(command -v codex || ls ~/.vscode-server/extensions/openai.chatgpt-*/bin/linux-x86_64/codex 2>/dev/null | sort -V | tail -1 || true)
[ -n "$CODEX" ] && [ -x "$CODEX" ] || { echo "codex introuvable (installer le CLI ou l'extension VS Code)" >&2; exit 2; }

if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "Arbre de travail non propre : committer avant de demander une revue." >&2; exit 2
fi

BASE_SHA=$(git merge-base "$BASE" HEAD)
HEAD_SHA=$(git rev-parse HEAD)
NUM=${TICKET#T-}
OUT="reviews/${TICKET}-${GATE}-codex.md"
mkdir -p reviews

"$CODEX" exec --sandbox workspace-write --ephemeral -o "$OUT" - <<PROMPT
Adopte le rôle défini dans .codex/agents/cross-reviewer.toml et applique le skill \$vc-xreview.
Ticket : ${TICKET}. Porte : ${GATE}. Auteur : Claude Code. Relecteur : codex.
Spec : specs/SPEC-${NUM}-*.md. Diff à relire : git diff ${BASE_SHA}..${HEAD_SHA}.
Lance réellement uv run pytest -q, uv run ruff check . et uv run mypy src.
Ne modifie AUCUN fichier suivi par Git.
Ta réponse finale est exactement le contenu du fichier de revue, dont la première ligne est
"VERDICT: APPROVE" ou "VERDICT: REQUEST_CHANGES".
PROMPT

if ! git diff --quiet; then
  echo "ALERTE : le relecteur a modifié des fichiers suivis — revue invalide." >&2
  git diff --stat >&2
  exit 3
fi

head -1 "$OUT"
grep -q '^VERDICT: APPROVE' "$OUT"
