#!/usr/bin/env bash
# Revue croisée par Codex d'un ticket écrit par Claude Code (porte G1 ou G2).
# Usage : scripts/xreview.sh T-05 G2 [base] [branche-du-ticket]
#   base               : branche d'équipe (défaut : $TEAM_BRANCH ou BRANCH_N7_arch)
#   branche-du-ticket  : défaut = branche courante
# Codex relit dans un worktree temporaire placé sur la branche du ticket : le checkout
# principal reste libre pendant la revue.
# Sortie : reviews/T-05-G2-codex-r<n>.md dans le checkout principal (non commité) ;
# code retour 0 si VERDICT: APPROVE, 1 si REQUEST_CHANGES, >1 en cas d'erreur d'outillage.
set -euo pipefail

TICKET=${1:?usage: scripts/xreview.sh T-xx G1|G2 [base] [branche]}
GATE=${2:?porte attendue : G1 ou G2}
BASE=${3:-${TEAM_BRANCH:-BRANCH_N7_arch}}

ROOT=$(git rev-parse --show-toplevel)
cd "$ROOT"
BRANCH=${4:-$(git rev-parse --abbrev-ref HEAD)}

CODEX=$(command -v codex || ls ~/.vscode-server/extensions/openai.chatgpt-*/bin/linux-x86_64/codex 2>/dev/null | sort -V | tail -1 || true)
[ -n "$CODEX" ] && [ -x "$CODEX" ] || { echo "codex introuvable (installer le CLI ou l'extension VS Code)" >&2; exit 2; }

if [ "$BRANCH" = "$(git rev-parse --abbrev-ref HEAD)" ] && { ! git diff --quiet || ! git diff --cached --quiet; }; then
  echo "Arbre de travail non propre sur $BRANCH : committer avant de demander une revue." >&2; exit 2
fi

BASE_SHA=$(git merge-base "$BASE" "$BRANCH")
HEAD_SHA=$(git rev-parse "$BRANCH")
NUM=${TICKET#T-}

mkdir -p reviews .cache
ROUND=1
while [ -e "reviews/${TICKET}-${GATE}-codex-r${ROUND}.md" ]; do ROUND=$((ROUND + 1)); done
OUT="$ROOT/reviews/${TICKET}-${GATE}-codex-r${ROUND}.md"
TMP_OUT="$ROOT/.cache/xreview-${TICKET}-${GATE}.md"
rm -f "$TMP_OUT"

WT="$(dirname "$ROOT")/vericlaim-review-${TICKET}-${GATE}"
cleanup() { git -C "$ROOT" worktree remove --force "$WT" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
git worktree add --detach -q "$WT" "$HEAD_SHA"
# Les revues précédentes (non commitées) sont copiées pour que Codex vérifie leur traitement.
cp "$ROOT"/reviews/"${TICKET}"-"${GATE}"-codex-r*.md "$WT/reviews/" 2>/dev/null || true
(cd "$WT" && uv sync -q)
# Le bac à sable de Codex n'écrit que dans son dossier : cache uv local au worktree.
export UV_CACHE_DIR="$WT/.cache/uv"

"$CODEX" exec --sandbox workspace-write --ephemeral -C "$WT" -o "$TMP_OUT" - <<PROMPT
Adopte le rôle défini dans .codex/agents/cross-reviewer.toml et applique le skill \$vc-xreview.
Ticket : ${TICKET}. Porte : ${GATE} (tour ${ROUND}). Auteur : Claude Code. Relecteur : codex.
Les tours précédents éventuels sont dans reviews/${TICKET}-${GATE}-codex-r*.md : vérifie que leurs constats sont traités.
Spec : specs/SPEC-${NUM}-*.md. Diff à relire : git diff ${BASE_SHA}..${HEAD_SHA}.
Lance réellement uv run pytest -q, uv run ruff check . et uv run mypy src.
Ne modifie AUCUN fichier du dépôt et n'écris pas toi-même le fichier de revue ni le BOARD : le script s'en charge.
Exporte UV_CACHE_DIR=${UV_CACHE_DIR} pour les commandes uv.
Ta réponse finale est exactement le contenu du fichier de revue, dont la première ligne est
"VERDICT: APPROVE" ou "VERDICT: REQUEST_CHANGES".
PROMPT

if ! git -C "$WT" diff --quiet; then
  echo "ALERTE : le relecteur a modifié des fichiers suivis — revue invalide." >&2
  git -C "$WT" diff --stat >&2
  exit 3
fi

[ -s "$TMP_OUT" ] || { echo "Aucune sortie de revue produite." >&2; exit 2; }
mv "$TMP_OUT" "$OUT"
echo "$OUT"
head -1 "$OUT"
grep -q '^VERDICT: APPROVE' "$OUT"
