"""
Hermes Streamlit UI — uses the same Gmail fetch, vector stores, and CrewAI flow as `hermes.main.run`.
Run from repo root: `uv run streamlit run src/hermes/streamlit_app.py`
Or: `uv run hermes-ui`
"""

from __future__ import annotations

import asyncio
import io
import os

# Create a fresh event loop so CrewAI/Litellm doesn't lock Streamlit's worker threads
try:
    asyncio.get_running_loop()
except RuntimeError:
    asyncio.set_event_loop(asyncio.new_event_loop())

import traceback
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

import streamlit as st

from hermes.crew import Hermes
from hermes.draft_history import get_draft_history_store
from hermes.draft_learning import DraftLearningProcessor, get_edit_learning_store
from hermes.email_fetcher import fetch_emails_from_gmail

REPO_ROOT = Path(__file__).resolve().parents[2]

# Session keys (survive Streamlit reruns)
_SK_INBOX_RESULTS = "hermes_inbox_results"
_SK_INBOX_INFO = "hermes_inbox_info"
_SK_HIST_ENTRIES = "hermes_hist_entries"
_SK_HIST_INFO = "hermes_hist_info"
_SK_LEARN_SUMMARY = "hermes_learn_summary"
_SK_LEARN_ERROR = "hermes_learn_error"
_SK_LEARNINGS_ENTRIES = "hermes_learnings_entries"
_SK_LEARNINGS_INFO = "hermes_learnings_info"


def _ensure_repo_cwd() -> None:
    os.chdir(REPO_ROOT)


def _init_stores() -> str | None:
    draft_history_store = get_draft_history_store()
    edit_learning_store = get_edit_learning_store()
    warnings: list[str] = []
    try:
        draft_history_store.initialize()
    except Exception as exc:
        warnings.append(f"Draft history DB: {exc}")
    try:
        edit_learning_store.initialize()
    except Exception as exc:
        warnings.append(f"Edit learning DB: {exc}")
    return "\n".join(warnings) if warnings else None


def _enrich_email_inputs(email_inputs: dict) -> dict:
    draft_history_store = get_draft_history_store()
    edit_learning_store = get_edit_learning_store()
    out = dict(email_inputs)

    sender_header = out.get('sender', '')
    if '<' in sender_header:
        out['sender_name'] = sender_header.split('<')[0].strip().replace('"', '')
    else:
        out['sender_name'] = sender_header.strip()

    out.pop('Your Name', None)

    try:
        out["prior_draft_context"] = draft_history_store.build_context(
            sender=email_inputs["sender"],
            subject=email_inputs["subject"],
            body=email_inputs["body"],
        )
    except Exception as exc:
        out["prior_draft_context"] = "Draft history lookup was unavailable for this run."
        out["_prior_draft_error"] = str(exc)
    try:
        out["edit_learning_context"] = edit_learning_store.build_context(
            sender=email_inputs["sender"],
            subject=email_inputs["subject"],
        )
    except Exception as exc:
        out["edit_learning_context"] = "Learned edit preferences were unavailable for this run."
        out["_edit_learning_error"] = str(exc)
    return out


def _run_crew_for_email(
    email_inputs: dict, *, capture_stdout: bool
) -> tuple[object | None, str | None, str | None]:
    if capture_stdout:
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                result = Hermes().crew().kickoff(inputs=email_inputs)
            return result, buf.getvalue(), None
        except Exception:
            return None, buf.getvalue(), traceback.format_exc()
    try:
        result = Hermes().crew().kickoff(inputs=email_inputs)
        return result, None, None
    except Exception:
        return None, None, traceback.format_exc()


def _render_inbox_results(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        title = row["subject"] or "(no subject)"
        with st.expander(f"{'✓' if row['ok'] else '✗'} {title}", expanded=False):
            st.text(f"From: {row['sender']}")
            if row["ok"]:
                st.markdown("**Crew output**")
                st.markdown(row["result"] or "_(empty)_")
            else:
                st.code(row["error"] or "Unknown error", language="text")
            if row["stdout"]:
                st.markdown("**Captured stdout**")
                st.code(row["stdout"], language="text")


@st.fragment
def _fragment_process_inbox() -> None:
    st.markdown(
        "Requires `credentials.json` / `token.json` in the repo root, Ollama running "
        "for the crew LLM and embedder, and optional `.env` for Gmail limits."
    )
    max_emails = st.number_input(
        "Max emails to fetch",
        min_value=1,
        max_value=100,
        value=int(os.getenv("MAX_EMAILS_TO_FETCH", "15")),
        help="Unread messages; same cursor as `last_processed_email.txt`.",
        key="inbox_max_emails",
    )
    capture_stdout = st.checkbox(
        "Capture agent stdout (verbose)", value=False, key="inbox_capture_stdout"
    )
    b1, b2 = st.columns(2)
    with b1:
        run = st.button("Fetch and process", type="primary", key="inbox_run_btn")
    with b2:
        if st.button("Clear results", key="inbox_clear_btn"):
            st.session_state.pop(_SK_INBOX_RESULTS, None)
            st.session_state.pop(_SK_INBOX_INFO, None)

    if run:
        warn_text = _init_stores()
        if warn_text:
            st.warning(warn_text)

        emails: list = []
        fetch_error: str | None = None
        with st.spinner("Fetching from Gmail…"):
            try:
                emails = fetch_emails_from_gmail(max_results=int(max_emails))
            except FileNotFoundError as exc:
                fetch_error = str(exc)
            except Exception as exc:
                fetch_error = f"Fetch failed: {exc}"

        if fetch_error:
            st.session_state[_SK_INBOX_RESULTS] = None
            st.session_state[_SK_INBOX_INFO] = f"error:{fetch_error}"
        elif not emails:
            st.session_state[_SK_INBOX_RESULTS] = []
            st.session_state[_SK_INBOX_INFO] = "no_emails"
        else:
            st.success(f"Fetched {len(emails)} message(s). Running crew…")
            progress = st.progress(0.0, text="Starting…")
            results: list[dict] = []

            for idx, raw in enumerate(emails, start=1):
                label = f"Email {idx}/{len(emails)} — {raw.get('subject', '')[:50]}"
                progress.progress((idx - 1) / max(len(emails), 1), text=label)
                enriched = _enrich_email_inputs(raw)
                prior_err = enriched.pop("_prior_draft_error", None)
                learn_err = enriched.pop("_edit_learning_error", None)
                if prior_err:
                    st.caption(f"Draft history warning: {prior_err}")
                if learn_err:
                    st.caption(f"Edit learning warning: {learn_err}")

                result, stdout_text, err_tb = _run_crew_for_email(
                    enriched, capture_stdout=capture_stdout
                )
                results.append(
                    {
                        "sender": raw.get("sender"),
                        "subject": raw.get("subject"),
                        "ok": err_tb is None,
                        "result": str(result) if result is not None else "",
                        "stdout": stdout_text or "",
                        "error": err_tb or "",
                    }
                )

            progress.progress(1.0, text="Done")
            st.session_state[_SK_INBOX_RESULTS] = results
            st.session_state[_SK_INBOX_INFO] = "done"

    info = st.session_state.get(_SK_INBOX_INFO)
    results = st.session_state.get(_SK_INBOX_RESULTS)
    if info == "no_emails":
        st.info("No new emails to process.")
    elif isinstance(info, str) and info.startswith("error:"):
        msg = info.removeprefix("error:")
        st.error(msg)
        if "credentials" in msg.lower() or "credentials.json" in msg.lower():
            st.info("Add OAuth `credentials.json` to the project root. See GMAIL_SETUP.md.")
    if isinstance(results, list) and results:
        _render_inbox_results(results)


@st.fragment
def _fragment_draft_history() -> None:
    sender_filter = st.text_input(
        "Filter by sender (optional)",
        placeholder="email, name substring, or leave empty",
        key="hist_sender_filter",
    )
    limit = st.number_input(
        "Max entries", min_value=1, max_value=200, value=10, key="hist_limit"
    )
    full_doc = st.checkbox(
        "Show full stored draft body", value=False, key="hist_full_doc"
    )
    if st.button("Load draft history", key="hist_load_btn"):
        store = get_draft_history_store()
        try:
            store.initialize()
        except Exception as exc:
            st.session_state[_SK_HIST_ENTRIES] = None
            st.session_state[_SK_HIST_INFO] = str(exc)
            st.error(f"Could not open vector store: {exc}")
        else:
            sender = sender_filter.strip() or None
            entries = store.list_drafts(sender=sender, limit=int(limit))
            st.session_state[_SK_HIST_ENTRIES] = entries
            st.session_state[_SK_HIST_INFO] = None

    if st.button("Clear history view", key="hist_clear_btn"):
        st.session_state.pop(_SK_HIST_ENTRIES, None)
        st.session_state.pop(_SK_HIST_INFO, None)

    err = st.session_state.get(_SK_HIST_INFO)
    if err:
        st.error(err)

    entries = st.session_state.get(_SK_HIST_ENTRIES)
    if entries is not None:
        if not entries:
            st.info("No entries found.")
        else:
            st.write(f"Showing {len(entries)} entr(y/ies).")
            full = bool(full_doc)
            for i, entry in enumerate(entries, start=1):
                meta = entry["metadata"]
                doc = (entry["document"] or "").strip()
                preview = doc if full else doc[:800]
                if not full and len(doc) > 800:
                    preview += "\n…"
                with st.expander(
                    f"[{i}] {meta.get('subject', 'Unknown')}", expanded=False
                ):
                    st.json(
                        {
                            "created_at": meta.get("created_at"),
                            "sender": meta.get("sender"),
                            "sender_email": meta.get("sender_email"),
                            "draft_id": meta.get("draft_id"),
                            "original_email_id": meta.get("original_email_id"),
                        }
                    )
                    st.text(preview or "(empty)")


@st.fragment
def _fragment_learn_sent() -> None:
    learn_limit = st.number_input(
        "Max pending drafts to inspect (0 = no cap)",
        min_value=0,
        max_value=500,
        value=50,
        key="learn_limit",
    )
    if st.button("Run learn-from-sent", key="learn_run_btn"):
        with st.spinner("Scanning Gmail and registry…"):
            try:
                processor = DraftLearningProcessor()
                lim = int(learn_limit) or None
                summary = processor.process_pending_drafts(limit=lim)
            except Exception:
                st.session_state[_SK_LEARN_SUMMARY] = None
                st.session_state[_SK_LEARN_ERROR] = traceback.format_exc()
            else:
                st.session_state[_SK_LEARN_SUMMARY] = summary
                st.session_state[_SK_LEARN_ERROR] = None

    if st.button("Clear learn results", key="learn_clear_btn"):
        st.session_state.pop(_SK_LEARN_SUMMARY, None)
        st.session_state.pop(_SK_LEARN_ERROR, None)

    err = st.session_state.get(_SK_LEARN_ERROR)
    if err:
        st.error("Learn-from-sent failed. Details:")
        st.code(err, language="text")

    summary = st.session_state.get(_SK_LEARN_SUMMARY)
    if summary is not None:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Pending inspected", summary["pending"])
        c2.metric("Learned (edited)", summary["learned"])
        c3.metric("Sent unchanged", summary["unchanged"])
        c4.metric("Still pending / no match", summary["unsent"])


@st.fragment
def _fragment_inspect_learnings() -> None:
    st.markdown("Inspect stylistic rules mathematically extracted by Hermes.")
    sender_filter = st.text_input(
        "Filter by sender email (optional)",
        placeholder="e.g. name@example.com",
        key="inspect_sender_filter",
    )
    limit = st.number_input(
        "Max entries to display", min_value=1, max_value=200, value=10, key="inspect_limit"
    )

    col1, col2 = st.columns([1, 1])
    with col1:
        if st.button("Load Learnings", type="primary", key="inspect_load_btn"):
            store = get_edit_learning_store()
            try:
                store.initialize()
            except Exception as exc:
                st.session_state[_SK_LEARNINGS_ENTRIES] = None
                st.session_state[_SK_LEARNINGS_INFO] = str(exc)
            else:
                sender = sender_filter.strip() or None
                entries = store.list_learnings(sender_email=sender, limit=int(limit))
                st.session_state[_SK_LEARNINGS_ENTRIES] = entries
                st.session_state[_SK_LEARNINGS_INFO] = None

    with col2:
        if st.button("🔴 Wipe AI Memory", help="Deletes all human stylistic learnings. Hermes will forget past edits."):
            store = get_edit_learning_store()
            try:
                store.initialize()
                client = store._storage._get_client()
                client.delete_collection(collection_name=store.collection_name)
                st.toast("✅ AI Memory Vector DB Successfully Wiped.")
                st.session_state.pop(_SK_LEARNINGS_ENTRIES, None)
            except Exception as exc:
                st.error(f"Failed to wipe memory: {exc}")

    if st.button("Clear view", key="inspect_clear_btn"):
        st.session_state.pop(_SK_LEARNINGS_ENTRIES, None)
        st.session_state.pop(_SK_LEARNINGS_INFO, None)

    err = st.session_state.get(_SK_LEARNINGS_INFO)
    if err:
        st.error(err)

    entries = st.session_state.get(_SK_LEARNINGS_ENTRIES)
    if entries is not None:
        if not entries:
            st.info("No edit learnings found.")
        else:
            st.write(f"Showing {len(entries)} stylistic rule(s).")
            for i, entry in enumerate(entries, start=1):
                meta = entry["metadata"]
                with st.expander(f"[{i}] {meta.get('subject', 'Unknown')} (From: {meta.get('sender', 'Unknown')})", expanded=True):
                    st.caption(f"Created: {meta.get('created_at', 'Unknown')}")
                    st.markdown("**Core Learning Rule:**")
                    st.code(meta.get("learning_summary", "None"), language="markdown")


@st.fragment
def _fragment_agent_settings() -> None:
    st.markdown("### ⚙️ System Configuration")
    st.info(f"**LLM Backend:** {os.getenv('MODEL', 'openrouter/google/gemini-2.5-flash')} (via {os.getenv('OPENROUTER_API_KEY') and 'OpenRouter' or 'Local'})")

    st.markdown("### 📜 Apollo's Strict Instructions (`tasks.yaml`)")
    yaml_path = REPO_ROOT / "src" / "hermes" / "config" / "tasks.yaml"
    if yaml_path.exists():
        st.code(yaml_path.read_text(encoding="utf-8"), language="yaml")
    else:
        st.warning("tasks.yaml not found.")


LIQUID_GLASS_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=SF+Pro+Display:wght@200;300;400;500;600;700&display=swap');
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:ital,opsz,wght@0,9..40,200;0,9..40,300;0,9..40,400;0,9..40,500;0,9..40,600;1,9..40,300&family=Playfair+Display:wght@400;500&display=swap');

/* ─── Root Tokens ────────────────────────────────────────────────── */
:root {
  --glass-bg:          rgba(255, 255, 255, 0.06);
  --glass-bg-hover:    rgba(255, 255, 255, 0.10);
  --glass-border:      rgba(255, 255, 255, 0.14);
  --glass-border-focus:rgba(255, 255, 255, 0.40);
  --glass-shadow:      0 8px 32px rgba(0, 0, 0, 0.35),
                       0 2px 8px  rgba(0, 0, 0, 0.20),
                       inset 0 1px 0 rgba(255,255,255,0.12);
  --glass-shadow-hover:0 20px 60px rgba(0, 0, 0, 0.45),
                       0 4px 16px rgba(0, 0, 0, 0.30),
                       inset 0 1px 0 rgba(255,255,255,0.18);
  --blur:              blur(28px) saturate(180%);

  --accent-1: #5fc3e4;   /* sky */
  --accent-2: #a78bfa;   /* violet */
  --accent-3: #f472b6;   /* pink */

  --text-primary:   rgba(255, 255, 255, 0.92);
  --text-secondary: rgba(255, 255, 255, 0.55);
  --text-tertiary:  rgba(255, 255, 255, 0.30);

  --radius-sm:  10px;
  --radius-md:  16px;
  --radius-lg:  24px;
  --radius-xl:  32px;
  --radius-pill:9999px;
}

/* ─── Background ──────────────────────────────────────────────────── */
[data-testid="stAppViewContainer"],
[data-testid="stAppViewContainer"] > .main {
  background:
    radial-gradient(ellipse 80% 60% at 15% 10%,  rgba(95,  195, 228, 0.22) 0%, transparent 55%),
    radial-gradient(ellipse 70% 60% at 85% 5%,   rgba(167, 139, 250, 0.20) 0%, transparent 55%),
    radial-gradient(ellipse 60% 70% at 50% 95%,  rgba(244, 114, 182, 0.16) 0%, transparent 55%),
    radial-gradient(ellipse 90% 90% at 50% 50%,  rgba(10,  10,  25,  1.00) 0%, #050510 100%);
  background-attachment: fixed;
  min-height: 100vh;
}

/* Animated aurora orbs */
[data-testid="stAppViewContainer"]::before {
  content: "";
  position: fixed;
  inset: 0;
  background:
    radial-gradient(circle 600px at 20% 20%,  rgba(95,  195, 228, 0.08), transparent),
    radial-gradient(circle 800px at 80% 80%,  rgba(167, 139, 250, 0.10), transparent),
    radial-gradient(circle 500px at 60% 40%,  rgba(244, 114, 182, 0.07), transparent);
  animation: aurora 16s ease-in-out infinite alternate;
  pointer-events: none;
  z-index: 0;
}

@keyframes aurora {
  0%   { opacity: 0.6; transform: scale(1)    rotate(0deg); }
  50%  { opacity: 1.0; transform: scale(1.05) rotate(2deg); }
  100% { opacity: 0.7; transform: scale(0.97) rotate(-1deg); }
}

/* ─── Streamlit Chrome ────────────────────────────────────────────── */
header, #MainMenu, footer,
[data-testid="stHeader"],
[data-testid="stToolbar"],
[data-testid="stDecoration"] { display: none !important; }

[data-testid="stSidebar"] { display: none; }

.block-container {
  padding-top: 3.5rem !important;
  padding-bottom: 4rem !important;
  max-width: 980px !important;
  position: relative;
  z-index: 1;
}

/* ─── Typography ──────────────────────────────────────────────────── */
html, body, [class*="css"], p, span, div, label {
  font-family: 'DM Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
  -webkit-font-smoothing: antialiased;
  color: var(--text-primary);
}

h1 {
  font-family: 'Playfair Display', Georgia, serif !important;
  font-weight: 500 !important;
  font-size: clamp(3rem, 6vw, 5.5rem) !important;
  letter-spacing: -0.025em !important;
  line-height: 1.05 !important;
  margin-bottom: 0 !important;

  /* Liquid shimmer gradient */
  background: linear-gradient(
    135deg,
    rgba(255,255,255,0.95) 0%,
    var(--accent-1)        30%,
    var(--accent-2)        60%,
    rgba(255,255,255,0.90) 100%
  );
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  background-size: 200% 200%;
  animation: shimmer 6s ease-in-out infinite;
}

@keyframes shimmer {
  0%   { background-position: 0%   50%; }
  50%  { background-position: 100% 50%; }
  100% { background-position: 0%   50%; }
}

h2 {
  font-family: 'DM Sans', sans-serif !important;
  font-weight: 500 !important;
  font-size: 1.4rem !important;
  color: var(--text-primary) !important;
  letter-spacing: -0.02em;
}

h3 {
  font-family: 'DM Sans', sans-serif !important;
  font-weight: 500 !important;
  font-size: 1.15rem !important;
  color: rgba(255,255,255,0.75) !important;
  letter-spacing: -0.01em;
}

/* Caption text */
[data-testid="stCaptionContainer"] p,
.stCaption, small {
  color: var(--text-secondary) !important;
  font-size: 0.8rem !important;
  font-weight: 300 !important;
}

/* ─── Tabs ─────────────────────────────────────────────────────────── */
[data-testid="stTabs"] {
  /* Glass tab bar */
  background: var(--glass-bg) !important;
  border: 1px solid var(--glass-border) !important;
  border-radius: var(--radius-xl) !important;
  backdrop-filter: var(--blur) !important;
  -webkit-backdrop-filter: var(--blur) !important;
  box-shadow: var(--glass-shadow);
  padding: 6px !important;
  margin-bottom: 1.5rem !important;
  overflow: hidden;
}

[data-testid="stTabs"] > div:first-child {
  gap: 4px !important;
}

[data-testid="stTabs"] button {
  font-family: 'DM Sans', sans-serif !important;
  font-weight: 400 !important;
  font-size: 0.88rem !important;
  color: var(--text-secondary) !important;
  background: transparent !important;
  border: none !important;
  border-radius: var(--radius-lg) !important;
  padding: 0.55rem 1.1rem !important;
  transition: all 0.3s cubic-bezier(0.34, 1.56, 0.64, 1);
  letter-spacing: 0.01em;
  white-space: nowrap;
}

[data-testid="stTabs"] button:hover {
  color: var(--text-primary) !important;
  background: rgba(255,255,255,0.06) !important;
}

[data-testid="stTabs"] button[aria-selected="true"] {
  color: rgba(255,255,255,0.95) !important;
  font-weight: 500 !important;
  background: rgba(255,255,255,0.10) !important;
  box-shadow:
    inset 0 1px 0 rgba(255,255,255,0.18),
    0 4px 16px rgba(0,0,0,0.25) !important;
}

/* Remove the default Streamlit tab underline indicator */
[data-testid="stTabs"] [data-baseweb="tab-highlight"] {
  background: transparent !important;
  height: 0 !important;
}

[data-testid="stTabs"] [data-baseweb="tab-border"] {
  background: transparent !important;
}

/* ─── Expanders / Cards ───────────────────────────────────────────── */
[data-testid="stExpander"] {
  background: var(--glass-bg) !important;
  border: 1px solid var(--glass-border) !important;
  border-radius: var(--radius-lg) !important;
  backdrop-filter: var(--blur) !important;
  -webkit-backdrop-filter: var(--blur) !important;
  box-shadow: var(--glass-shadow);
  margin-bottom: 0.85rem !important;
  overflow: hidden;
  transition: all 0.4s cubic-bezier(0.25, 0.46, 0.45, 0.94);
}

[data-testid="stExpander"]:hover {
  background: var(--glass-bg-hover) !important;
  border-color: rgba(255,255,255,0.22) !important;
  box-shadow: var(--glass-shadow-hover);
  transform: translateY(-2px);
}

[data-testid="stExpander"] summary {
  padding: 1rem 1.25rem !important;
  color: var(--text-primary) !important;
  font-weight: 400 !important;
  font-size: 0.93rem !important;
}

[data-testid="stExpander"] summary:hover {
  color: #fff !important;
}

/* ─── Buttons ─────────────────────────────────────────────────────── */
div.stButton > button {
  font-family: 'DM Sans', sans-serif !important;
  font-weight: 400 !important;
  font-size: 0.88rem !important;
  letter-spacing: 0.02em;

  border-radius: var(--radius-pill) !important;
  padding: 0.55rem 1.4rem !important;

  background: var(--glass-bg) !important;
  border: 1px solid var(--glass-border) !important;
  color: var(--text-primary) !important;

  backdrop-filter: blur(20px) !important;
  -webkit-backdrop-filter: blur(20px) !important;
  box-shadow:
    inset 0 1px 0 rgba(255,255,255,0.10),
    0 2px 8px rgba(0,0,0,0.25) !important;

  transition: all 0.28s cubic-bezier(0.34, 1.56, 0.64, 1) !important;
  position: relative;
  overflow: hidden;
}

div.stButton > button::before {
  content: "";
  position: absolute;
  inset: 0;
  background: linear-gradient(135deg, rgba(255,255,255,0.08) 0%, transparent 60%);
  opacity: 0;
  transition: opacity 0.25s;
}

div.stButton > button:hover::before { opacity: 1; }

div.stButton > button:hover {
  background: rgba(255,255,255,0.10) !important;
  border-color: rgba(255,255,255,0.28) !important;
  color: #fff !important;
  box-shadow:
    inset 0 1px 0 rgba(255,255,255,0.18),
    0 8px 24px rgba(0,0,0,0.35),
    0 0 0 1px rgba(255,255,255,0.08) !important;
  transform: translateY(-2px) !important;
}

div.stButton > button:active {
  transform: translateY(0px) scale(0.98) !important;
}

/* Primary / CTA button */
div.stButton > button[kind="primary"] {
  background: linear-gradient(
    135deg,
    rgba(95, 195, 228, 0.35) 0%,
    rgba(167, 139, 250, 0.35) 100%
  ) !important;
  border-color: rgba(167, 139, 250, 0.45) !important;
  color: #fff !important;
  box-shadow:
    inset 0 1px 0 rgba(255,255,255,0.22),
    0 4px 20px rgba(167,139,250,0.25),
    0 0 40px rgba(95,195,228,0.10) !important;
}

div.stButton > button[kind="primary"]:hover {
  background: linear-gradient(
    135deg,
    rgba(95,  195, 228, 0.50) 0%,
    rgba(167, 139, 250, 0.50) 100%
  ) !important;
  border-color: rgba(167,139,250,0.65) !important;
  box-shadow:
    inset 0 1px 0 rgba(255,255,255,0.30),
    0 8px 32px rgba(167,139,250,0.40),
    0 0 60px rgba(95,195,228,0.15) !important;
}

/* ─── Form Inputs ─────────────────────────────────────────────────── */
[data-baseweb="input"],
[data-baseweb="textarea"],
[data-baseweb="select"] > div {
  background: rgba(255,255,255,0.05) !important;
  border: 1px solid var(--glass-border) !important;
  border-radius: var(--radius-md) !important;
  backdrop-filter: blur(20px) !important;
  color: var(--text-primary) !important;
  transition: all 0.25s ease;
  box-shadow: inset 0 1px 3px rgba(0,0,0,0.20) !important;
}

[data-baseweb="input"]:focus-within,
[data-baseweb="textarea"]:focus-within {
  border-color: rgba(167,139,250,0.55) !important;
  box-shadow:
    inset 0 1px 3px rgba(0,0,0,0.15),
    0 0 0 3px rgba(167,139,250,0.12) !important;
  background: rgba(255,255,255,0.07) !important;
}

[data-baseweb="input"] input,
[data-baseweb="textarea"] textarea {
  color: var(--text-primary) !important;
  font-family: 'DM Sans', sans-serif !important;
  font-size: 0.92rem !important;
}

/* Number input stepper area */
[data-testid="stNumberInput"] {
  background: transparent !important;
}

/* ─── Checkboxes ──────────────────────────────────────────────────── */
[data-baseweb="checkbox"] > label > span:first-of-type {
  background: rgba(255, 255, 255, 0.08) !important;
  border: 1px solid var(--glass-border) !important;
  border-radius: 6px !important;
  transition: all 0.2s !important;
}

/* Checked state — target the SVG tick indicator that BaseWeb injects */
[data-baseweb="checkbox"] input[type="checkbox"]:checked
  ~ span,
[data-baseweb="checkbox"] input[type="checkbox"]:checked
  + span {
  background: linear-gradient(135deg, var(--accent-1), var(--accent-2)) !important;
  border-color: transparent !important;
}

/* Streamlit wraps the real input inside the label — target it directly */
[data-testid="stCheckbox"] input[type="checkbox"] {
  position: absolute !important;
  opacity: 0 !important;
  width: 18px !important;
  height: 18px !important;
  cursor: pointer !important;
  z-index: 1 !important;
}

[data-testid="stCheckbox"] input[type="checkbox"]:checked
  + div,
[data-testid="stCheckbox"] input[type="checkbox"]:checked
  ~ div {
  background: linear-gradient(135deg, var(--accent-1), var(--accent-2)) !important;
  border-color: transparent !important;
}

/* Fallback — override BaseWeb's own checked style wholesale */
[data-baseweb="checkbox"] [class*="checked"],
[data-baseweb="checkbox"] [data-checked="true"] {
  background: linear-gradient(135deg, var(--accent-1), var(--accent-2)) !important;
  border-color: transparent !important;
}

/* ─── Metrics ─────────────────────────────────────────────────────── */
[data-testid="stMetric"] {
  background: var(--glass-bg) !important;
  border: 1px solid var(--glass-border) !important;
  border-radius: var(--radius-lg) !important;
  backdrop-filter: var(--blur) !important;
  box-shadow: var(--glass-shadow);
  padding: 1.2rem 1.4rem !important;
  transition: all 0.3s ease;
}

[data-testid="stMetric"]:hover {
  transform: translateY(-3px);
  box-shadow: var(--glass-shadow-hover);
  border-color: rgba(255,255,255,0.22) !important;
}

[data-testid="stMetricLabel"] {
  color: var(--text-secondary) !important;
  font-size: 0.78rem !important;
  font-weight: 400 !important;
  text-transform: uppercase;
  letter-spacing: 0.08em;
}

[data-testid="stMetricValue"] {
  color: var(--text-primary) !important;
  font-family: 'Playfair Display', serif !important;
  font-size: 2.4rem !important;
  font-weight: 400 !important;
  letter-spacing: -0.02em;
}

/* ─── Alerts ──────────────────────────────────────────────────────── */
[data-testid="stAlert"] {
  background: var(--glass-bg) !important;
  border: 1px solid var(--glass-border) !important;
  border-radius: var(--radius-md) !important;
  backdrop-filter: var(--blur) !important;
  -webkit-backdrop-filter: var(--blur) !important;
}

/* Info */
[data-testid="stAlert"][data-baseweb="notification"][kind="info"] {
  border-color: rgba(95, 195, 228, 0.30) !important;
  background: rgba(95, 195, 228, 0.06) !important;
}

/* Success */
[data-testid="stAlert"][kind="success"],
div[data-testid="stAlert"].st-emotion-cache-p5msec {
  border-color: rgba(52, 211, 153, 0.30) !important;
  background: rgba(52, 211, 153, 0.06) !important;
}

/* Warning */
[data-testid="stAlert"][kind="warning"] {
  border-color: rgba(251, 191, 36, 0.30) !important;
  background: rgba(251, 191, 36, 0.06) !important;
}

/* Error */
[data-testid="stAlert"][kind="error"] {
  border-color: rgba(239, 68, 68, 0.30) !important;
  background: rgba(239, 68, 68, 0.06) !important;
}

/* ─── Code Blocks ─────────────────────────────────────────────────── */
pre, code {
  font-family: 'SF Mono', 'Fira Code', 'Cascadia Code', monospace !important;
  font-size: 0.82rem !important;
}

pre {
  background: rgba(0, 0, 0, 0.40) !important;
  border: 1px solid rgba(255,255,255,0.07) !important;
  border-radius: var(--radius-md) !important;
  box-shadow: inset 0 2px 8px rgba(0,0,0,0.30) !important;
}

code {
  color: var(--accent-1) !important;
}

/* ─── Progress Bar ───────────────────────────────────────────────── */
[data-testid="stProgress"] > div {
  background: rgba(255,255,255,0.08) !important;
  border-radius: var(--radius-pill) !important;
  overflow: hidden;
}

[data-testid="stProgress"] > div > div {
  background: linear-gradient(90deg, var(--accent-1), var(--accent-2), var(--accent-3)) !important;
  background-size: 200% 100%;
  animation: progressFlow 2s linear infinite;
  border-radius: var(--radius-pill) !important;
}

@keyframes progressFlow {
  0%   { background-position: 0%   0%; }
  100% { background-position: 200% 0%; }
}

/* ─── Spinner ─────────────────────────────────────────────────────── */
[data-testid="stSpinner"] > div {
  border-color: var(--accent-2) transparent transparent transparent !important;
}

/* ─── Selectbox / Dropdown ────────────────────────────────────────── */
[data-baseweb="select"] {
  background: transparent !important;
}

[data-baseweb="popover"] {
  background: rgba(15, 15, 30, 0.95) !important;
  border: 1px solid var(--glass-border) !important;
  border-radius: var(--radius-md) !important;
  backdrop-filter: blur(40px) !important;
  box-shadow: 0 24px 60px rgba(0,0,0,0.60) !important;
}

/* ─── JSON Display ────────────────────────────────────────────────── */
[data-testid="stJson"] {
  background: rgba(0,0,0,0.35) !important;
  border: 1px solid rgba(255,255,255,0.07) !important;
  border-radius: var(--radius-md) !important;
  font-size: 0.82rem !important;
}

/* ─── Divider ─────────────────────────────────────────────────────── */
hr {
  border: none !important;
  border-top: 1px solid rgba(255,255,255,0.07) !important;
  margin: 2em 0 !important;
}

/* ─── Scrollbar ───────────────────────────────────────────────────── */
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb {
  background: rgba(255,255,255,0.15);
  border-radius: 3px;
}
::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.25); }

/* ─── Stagger entrance animation ─────────────────────────────────── */
[data-testid="stVerticalBlock"] > div {
  animation: fadeUp 0.5s ease both;
}

[data-testid="stVerticalBlock"] > div:nth-child(1)  { animation-delay: 0.05s; }
[data-testid="stVerticalBlock"] > div:nth-child(2)  { animation-delay: 0.10s; }
[data-testid="stVerticalBlock"] > div:nth-child(3)  { animation-delay: 0.15s; }
[data-testid="stVerticalBlock"] > div:nth-child(4)  { animation-delay: 0.20s; }
[data-testid="stVerticalBlock"] > div:nth-child(5)  { animation-delay: 0.25s; }
[data-testid="stVerticalBlock"] > div:nth-child(6)  { animation-delay: 0.30s; }

@keyframes fadeUp {
  from { opacity: 0; transform: translateY(16px); }
  to   { opacity: 1; transform: translateY(0px);  }
}

/* ─── Markdown body text ──────────────────────────────────────────── */
[data-testid="stMarkdownContainer"] p {
  color: var(--text-secondary) !important;
  font-size: 0.90rem !important;
  line-height: 1.65 !important;
}

[data-testid="stMarkdownContainer"] strong {
  color: var(--text-primary) !important;
  font-weight: 500 !important;
}

/* ─── Number input ────────────────────────────────────────────────── */
[data-testid="stNumberInput"] input {
  background: transparent !important;
}

/* ─── Column gap ──────────────────────────────────────────────────── */
[data-testid="stHorizontalBlock"] {
  gap: 0.75rem !important;
}

/* ─── Section labels / input labels ──────────────────────────────── */
label[data-testid="stWidgetLabel"] p {
  color: var(--text-secondary) !important;
  font-size: 0.82rem !important;
  font-weight: 400 !important;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  margin-bottom: 0.3rem !important;
}

/* ─── Toast ───────────────────────────────────────────────────────── */
[data-testid="stToast"] {
  background: rgba(30, 30, 50, 0.92) !important;
  border: 1px solid var(--glass-border) !important;
  border-radius: var(--radius-md) !important;
  backdrop-filter: blur(30px) !important;
  color: var(--text-primary) !important;
}
</style>
"""

# ── Hero header injected as HTML for full typographic control ──────────
HERO_HTML = """
<div style="
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  margin-bottom: 0.25rem;
  padding-bottom: 1.5rem;
  border-bottom: 1px solid rgba(255,255,255,0.06);
">
  <div>
    <p style="
      font-family: 'DM Sans', sans-serif;
      font-size: 0.72rem;
      font-weight: 400;
      letter-spacing: 0.18em;
      text-transform: uppercase;
      color: rgba(255,255,255,0.35);
      margin: 0 0 0.4rem 0;
    ">AI Executive Assistant</p>
    <div style="
      font-family: 'Playfair Display', Georgia, serif;
      font-size: clamp(3.2rem, 6vw, 5.5rem);
      font-weight: 500;
      line-height: 1.0;
      letter-spacing: -0.03em;
      background: linear-gradient(135deg,
        rgba(255,255,255,0.95) 0%,
        #5fc3e4 35%,
        #a78bfa 65%,
        rgba(255,255,255,0.88) 100%);
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
      background-clip: text;
      background-size: 200% 200%;
      animation: shimmer 6s ease-in-out infinite;
    ">Hermes</div>
  </div>
  <div style="
    font-family: 'DM Sans', sans-serif;
    font-size: 0.78rem;
    color: rgba(255,255,255,0.28);
    text-align: right;
    line-height: 1.6;
    padding-bottom: 0.5rem;
  ">
    Engine Control Center<br>
    <span style="color: rgba(255,255,255,0.15);">v2</span>
  </div>
</div>
<style>
@keyframes shimmer {
  0%   { background-position: 0%   50%; }
  50%  { background-position: 100% 50%; }
  100% { background-position: 0%   50%; }
}
</style>
"""


def main_ui() -> None:
    _ensure_repo_cwd()
    st.set_page_config(
        page_title="Hermes",
        layout="wide",
        page_icon="✦",
        initial_sidebar_state="collapsed",
    )

    st.markdown(LIQUID_GLASS_CSS, unsafe_allow_html=True)
    st.markdown(HERO_HTML, unsafe_allow_html=True)

    tab_inbox, tab_history, tab_learn, tab_inspect_learnings, tab_config = st.tabs(
        ["  📫  Inbox  ", "  ⏳  History  ", "  🧠  Train  ", "  🧬  Insights  ", "  ⚙️  Config  "]
    )

    with tab_inbox:
        _fragment_process_inbox()
    with tab_history:
        _fragment_draft_history()
    with tab_learn:
        _fragment_learn_sent()
    with tab_inspect_learnings:
        _fragment_inspect_learnings()
    with tab_config:
        _fragment_agent_settings()


if __name__ == "__main__":
    main_ui()