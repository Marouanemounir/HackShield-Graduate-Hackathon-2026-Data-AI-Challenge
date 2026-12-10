"""VeriClaim — Streamlit UI (T-11): submit a claim, inspect it, human review, dashboard.

Run the API first, then the UI:

    uv run --extra vision uvicorn vericlaim.api:create_app --factory
    uv run --extra vision streamlit run ui/app.py

The UI only displays what the API returns; it never decides. Synthetic data only.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.client import (  # noqa: E402
    DECISION_LABELS,
    DEFAULT_API_URL,
    FRAUD_LABELS,
    ROUTE_LABELS,
    ApiClient,
    ApiResult,
    contract_clause_ids,
    dashboard_counts,
    evidence_ids,
    fraud_text,
    kit_examples,
    review_body,
)

DATASET = ROOT / "data" / "synthetic-dataset"
SAMPLE = ROOT / "data" / "sample-claim"
RESULTS = ROOT / "results"
CONTRACT = DATASET / "contracts" / "auto-policy-synthetic.md"

st.set_page_config(page_title="VeriClaim", layout="wide")


def _client() -> ApiClient:
    url = st.session_state.get("api_url", os.environ.get("VERICLAIM_API_URL", DEFAULT_API_URL))
    return ApiClient.from_url(url)


def _show_error(result: ApiResult) -> None:
    if result.status == 0:
        st.error(f"{result.message} Lancez l'API puis rechargez la page.")
    else:
        st.error(f"Erreur {result.status} — {result.error} : {result.message}")


def _label(mapping: dict[str, str] | Any, key: str) -> str:
    return str(mapping.get(key, key))


@contextmanager
def _safe() -> Iterator[None]:
    """A response of unexpected shape shows an error instead of breaking the page."""
    try:
        yield
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        st.error(f"Réponse de l'API de forme inattendue ({type(exc).__name__}).")


# --- sidebar ------------------------------------------------------------------------------------

with st.sidebar:
    st.title("VeriClaim")
    st.caption("Prototype de triage de sinistres auto. Données synthétiques uniquement.")
    st.text_input(
        "URL de l'API",
        value=os.environ.get("VERICLAIM_API_URL", DEFAULT_API_URL),
        key="api_url",
    )
    health = _client().health()
    if health.ok:
        st.success(f"API connectée (version {health.body.get('version', '?')})")
    else:
        _show_error(health)

client = _client()
tab_submit, tab_claims, tab_review, tab_dashboard = st.tabs(
    ["Déposer un dossier", "Dossiers", "Revue humaine", "Tableau de bord"]
)


# --- claim detail -------------------------------------------------------------------------------


def show_claim(claim_id: str) -> None:
    detail = client.claim(claim_id)
    if not detail.ok:
        _show_error(detail)
        return
    outcome = detail.body["outcome"]
    decision = outcome["decision"]

    st.subheader(f"Dossier {claim_id}")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Décision", _label(DECISION_LABELS, decision["decision"]))
    col2.metric("Traitement", _label(ROUTE_LABELS, decision["route"]))
    col3.metric("Règle appliquée", outcome["rule"])
    amount = decision.get("eligible_amount_eur")
    col4.metric("Montant éligible", "—" if amount is None else f"{amount:.0f} EUR")

    if decision["route"] == "fraud_review":
        st.warning(fraud_text(outcome["fraud_risk"], decision.get("fraud_signals", [])))
    else:
        st.info(fraud_text(outcome["fraud_risk"], decision.get("fraud_signals", [])))
    if decision.get("error_states"):
        st.warning("États d'erreur : " + ", ".join(decision["error_states"]))

    st.markdown("**Explication**")
    st.text(decision["explanation"])
    st.markdown("**Citations** (preuves `ev-*` et clauses `C-xx`, toutes vérifiées)")
    st.write(", ".join(f"`{c}`" for c in decision["citations"]) or "aucune")

    evidence_tab, trace_tab, letter_tab, review_tab = st.tabs(
        ["Preuves", "Trace", "Lettre", f"Revues humaines ({len(detail.body['human_reviews'])})"]
    )
    with evidence_tab:
        evidence = client.evidence(claim_id)
        store = evidence.body.get("store") if evidence.ok else None
        if not evidence.ok:
            _show_error(evidence)
        elif store is None:
            st.info("Aucune preuve : le dossier n'a pas pu être exploité (règle R0).")
        else:
            rows = [
                {
                    "evidence_id": e["evidence_id"],
                    "source": e.get("source_type"),
                    "constat": e.get("claim"),
                    "confiance": e.get("confidence"),
                    "pièce": e.get("source_ref"),
                    "attributs": json.dumps(e.get("attributes", {}), ensure_ascii=False),
                }
                for e in store.get("evidences", [])
            ]
            st.dataframe(rows, use_container_width=True, hide_index=True)
    with trace_tab:
        trace = client.trace(claim_id)
        if not trace.ok:
            _show_error(trace)
        else:
            st.dataframe(trace.body.get("trace", []), use_container_width=True, hide_index=True)
            if trace.body.get("specialist_errors"):
                st.markdown("**Erreurs des spécialistes**")
                st.dataframe(trace.body["specialist_errors"], hide_index=True)
    with letter_tab:
        letter = client.letter(claim_id)
        if not letter.ok:
            _show_error(letter)
        else:
            st.text(letter.body.get("letter", ""))
    with review_tab:
        reviews = detail.body["human_reviews"]
        if not reviews:
            st.write("Aucune revue humaine.")
        for review in reviews:
            st.markdown(
                f"**{review['review_id']}** — {review['reviewer']} — "
                f"{_label(DECISION_LABELS, review['decision'])} — {review['reviewed_at']}"
            )
            if review.get("eligible_amount_eur") is not None:
                st.write(
                    f"Montant retenu par le gestionnaire : {review['eligible_amount_eur']:.2f} EUR"
                )
            st.text(review["rationale"])
            st.write("Citations : " + ", ".join(review["citations"]))
        st.caption(
            "La décision automatique ci-dessus reste celle du pipeline ; "
            "les revues sont tracées à part."
        )


# --- tab: submit --------------------------------------------------------------------------------

with tab_submit, _safe():
    st.header("Déposer un dossier")
    examples = {e.claim_id: e for e in kit_examples(DATASET / "claims.json", SAMPLE)}
    choice = st.selectbox(
        "Partir d'un cas du kit (modifiable)",
        ["(formulaire vide)", *examples],
        key="example_choice",
    )
    example = examples.get(choice)
    default_form = (
        json.dumps(
            {k: v for k, v in example.form.items() if k != "attachments"},
            indent=2,
            ensure_ascii=False,
        )
        if example
        else '{\n  "claim_id": "CLM-DEMO-001"\n}'
    )
    with st.form("submit_form"):
        form_text = st.text_area("Formulaire (JSON)", value=default_form, height=260)
        use_kit_files = st.checkbox(
            "Joindre les pièces du cas du kit",
            value=example is not None,
            help=", ".join(n for n, _ in example.files) if example else None,
        )
        uploads = st.file_uploader(
            "Pièces supplémentaires",
            accept_multiple_files=True,
            type=["svg", "png", "jpg", "jpeg", "webp", "pdf", "txt", "md"],
        )
        submitted = st.form_submit_button("Analyser le dossier", type="primary")

    if submitted:
        try:
            form = json.loads(form_text)
        except json.JSONDecodeError as exc:
            st.error(f"Le formulaire n'est pas un JSON valide : {exc}")
            form = None
        if form is not None:
            files: list[tuple[str, bytes]] = []
            if use_kit_files and example:
                files += example.files
            files += [(f.name, f.getvalue()) for f in uploads or []]
            with st.spinner("Analyse en cours (le premier dossier charge les modèles)…"):
                result = client.submit(form, files)
            if result.ok:
                st.success(f"Dossier {result.body['claim_id']} analysé.")
                st.session_state["selected_claim"] = result.body["claim_id"]
                show_claim(result.body["claim_id"])
            else:
                _show_error(result)


# --- tab: claims --------------------------------------------------------------------------------

with tab_claims, _safe():
    st.header("Dossiers traités")
    listing = client.claims()
    if not listing.ok:
        _show_error(listing)
    elif not listing.body:
        st.info("Aucun dossier pour l'instant : déposez-en un dans le premier onglet.")
    else:
        rows = [
            {
                "dossier": s["claim_id"],
                "décision": _label(DECISION_LABELS, s["decision"]),
                "traitement": _label(ROUTE_LABELS, s["route"]),
                "risque de fraude (signal)": _label(FRAUD_LABELS, s["fraud_risk"]),
                "règle": s["rule"],
                "revues humaines": s["human_reviews"],
                "déposé le": s["submitted_at"],
            }
            for s in listing.body
        ]
        st.dataframe(rows, use_container_width=True, hide_index=True)
        ids = [s["claim_id"] for s in listing.body]
        selected = st.session_state.get("selected_claim")
        picked = st.selectbox(
            "Voir le dossier", ids, index=ids.index(selected) if selected in ids else len(ids) - 1
        )
        show_claim(picked)


# --- tab: human review --------------------------------------------------------------------------

with tab_review, _safe():
    st.header("File de revue humaine")
    st.caption(
        "Dossiers orientés vers une revue humaine ou fraude, sans revue enregistrée. "
        "Un risque de fraude est un signal, jamais une preuve."
    )
    queue = client.review_queue()
    if not queue.ok:
        _show_error(queue)
    elif not queue.body:
        st.success("La file est vide.")
    else:
        st.dataframe(
            [
                {
                    "dossier": q["claim_id"],
                    "traitement": _label(ROUTE_LABELS, q["route"]),
                    "règle": q["rule"],
                    "risque de fraude (signal)": _label(FRAUD_LABELS, q["fraud_risk"]),
                    "signaux": ", ".join(q["fraud_signals"]),
                    "états d'erreur": ", ".join(q["error_states"]),
                }
                for q in queue.body
            ],
            use_container_width=True,
            hide_index=True,
        )
        target = st.selectbox("Dossier à relire", [q["claim_id"] for q in queue.body])
        with st.expander("Détail du dossier", expanded=False):
            show_claim(target)
        with st.form("review_form"):
            reviewer = st.text_input("Gestionnaire", value="gestionnaire-1")
            decision = st.selectbox(
                "Décision",
                list(DECISION_LABELS),
                index=list(DECISION_LABELS).index("undetermined"),
                format_func=lambda d: DECISION_LABELS[d],
            )
            amount = st.number_input("Montant éligible (EUR, si couvert)", min_value=0.0, step=50.0)
            rationale = st.text_area("Motif (10 caractères minimum)")
            target_evidence = client.evidence(target)
            proofs = evidence_ids(target_evidence.body) if target_evidence.ok else []
            chosen_proofs = st.multiselect(
                "Preuves du dossier citées",
                proofs,
                help="Seules les preuves de l'EvidenceStore de ce dossier sont proposées "
                "(aucune pour un dossier inexploitable, règle R0).",
            )
            chosen_clauses = st.multiselect(
                "Clauses du contrat citées", contract_clause_ids(CONTRACT)
            )
            send = st.form_submit_button("Enregistrer la revue", type="primary")
        if send:
            citations = [*chosen_proofs, *chosen_clauses]
            body = review_body(reviewer, decision, amount, rationale, citations)
            result = client.review(target, body)
            if result.ok:
                st.success(f"Revue {result.body['review_id']} enregistrée pour {target}.")
            elif result.error == "citation_invalid":
                rejected = ", ".join(map(str, result.body.get("fields", [])))
                st.error(f"Citations refusées par l'API (inexistantes) : {rejected}")
            elif result.error == "invalid_input" and result.body.get("fields"):
                fields = ", ".join(map(str, result.body["fields"]))
                st.error(f"Champs à corriger : {fields}. {result.body.get('message', '')}")
            else:
                _show_error(result)


# --- tab: dashboard -----------------------------------------------------------------------------

with tab_dashboard, _safe():
    st.header("Tableau de bord")
    listing = client.claims()
    if listing.ok and listing.body:
        counts = dashboard_counts(listing.body)
        total = len(listing.body)
        review_share = sum(1 for s in listing.body if s["route"] != "automatic") / total
        c1, c2, c3 = st.columns(3)
        c1.metric("Dossiers traités", total)
        c2.metric("Part en revue (humaine ou fraude)", f"{review_share:.0%}")
        c3.metric("Revues humaines enregistrées", sum(s["human_reviews"] for s in listing.body))
        left, right = st.columns(2)
        left.markdown("**Par traitement**")
        left.bar_chart({_label(ROUTE_LABELS, k): v for k, v in counts["route"].items()})
        right.markdown("**Par décision**")
        right.bar_chart({_label(DECISION_LABELS, k): v for k, v in counts["decision"].items()})
        st.markdown("**Par règle appliquée**")
        st.bar_chart(counts["rule"])
    elif listing.ok:
        st.info("Aucun dossier traité dans cette session de l'API.")
    else:
        _show_error(listing)

    st.divider()
    st.subheader("Évaluation sur le split de test caché (T-10)")
    metrics_path = RESULTS / "metrics.json"
    if metrics_path.is_file():
        st.caption(
            "100 dossiers synthétiques générés, jamais utilisés pour régler le système. "
            "Voir results/eval-test.md pour les réserves (scénarios dans la distribution)."
        )
        with st.expander("metrics.json"):
            st.json(json.loads(metrics_path.read_text(encoding="utf-8")))
        images = [p for p in sorted(RESULTS.glob("*.png"))]
        for column, image in zip(st.columns(max(1, len(images))), images, strict=False):
            column.image(str(image), caption=image.stem)
    else:
        st.info("Lancez le banc : uv run python -m eval.run --split test")
