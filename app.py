from pathlib import Path
from typing import Any

import pandas as pd
import requests
import streamlit as st

from src.samples import MIME_TYPES, list_sample_cvs, load_sample_jobs, sample_job_for_title
from src.evaluation.explainer import (
    EXPLAINABILITY_DISCLAIMER,
    build_radar_chart,
    heuristic_candidate_breakdown,
)


st.set_page_config(
    page_title="Automated CV Filtering",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .main .block-container { padding-top: 1.5rem; max-width: 1280px; }
    h1, h2, h3 { letter-spacing: 0; }
    [data-testid="stMetric"] {
        background: #f8fafc;
        border: 1px solid #e5e7eb;
        border-radius: 8px;
        padding: 14px 16px;
    }
    .status-pass { color: #047857; font-weight: 700; }
    .status-reject { color: #b91c1c; font-weight: 700; }
    .small-muted { color: #64748b; font-size: 0.9rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


PAGES = [
    "Job Setup",
    "Upload & Filter CVs",
    "Mailbox (simulated)",
    "Chatbot Interview",
    "Recruiter Dashboard",
]
DEFAULT_THRESHOLD = 60.0


def init_state() -> None:
    defaults = {
        "api_url": "http://localhost:8000",
        "job_id": None,
        "job_title": "",
        "job_description": "",
        "required_skills": "",
        "pass_threshold": DEFAULT_THRESHOLD,
        "candidates": [],
        "interviews": {},
        "candidate_breakdowns": {},
        "bias_audit": None,
        "synthetic_eval": None,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def api_url(path: str) -> str:
    return f"{st.session_state.api_url.rstrip('/')}{path}"


def request_json(method: str, path: str, **kwargs: Any) -> Any:
    """Call the API and raise an error that contains the backend's 'detail' message."""
    response = requests.request(method, api_url(path), timeout=240, **kwargs)
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise requests.HTTPError(f"{response.status_code}: {detail}", response=response)
    return response.json()


def sync_job_state(show_errors: bool = True) -> bool:
    """Reload candidates and interviews for the active job from the backend.

    The database is the source of truth, so refreshing the browser or loading an
    existing job shows the same data as before.
    """
    job_id = st.session_state.job_id
    if not job_id:
        return False
    try:
        rows = request_json("GET", f"/jobs/{job_id}/candidates")
    except requests.RequestException as exc:
        if show_errors:
            st.warning(f"Could not load candidates from the API: {exc}")
        return False

    candidates: list[dict[str, Any]] = []
    interviews: dict[str, dict[str, Any]] = {}
    for row in rows:
        candidates.append(
            {
                "candidate_id": row["candidate_id"],
                "name": row.get("name"),
                "filename": row.get("filename"),
                "score": row.get("weighted_score", 0),
                "similarity_score": row.get("similarity_score"),
                "llm_score": row.get("llm_score"),
                "weighted_score": row.get("weighted_score", 0),
                "passed_filter": row.get("passed_filter", False),
                "llm_justification": row.get("llm_justification") or [],
                "interview_score": row.get("interview_score"),
                "final_ranking_score": row.get("final_ranking_score"),
                "status": row.get("status"),
                "recommendation": row.get("recommendation"),
                "education": row.get("education") or [],
            }
        )
        if row.get("interview_session_id"):
            interviews[str(row["candidate_id"])] = {
                "session_id": row["interview_session_id"],
                "messages": row.get("interview_messages") or [],
                "complete": bool(row.get("interview_complete")),
                "report": row.get("interview_report"),
                "progress": row.get("interview_progress"),
                "via_invitation": bool(row.get("interview_via_invitation")),
            }
    st.session_state.candidates = candidates
    st.session_state.interviews = interviews
    return True


def reset_job_views() -> None:
    st.session_state.candidates = []
    st.session_state.interviews = {}
    st.session_state.candidate_breakdowns = {}
    st.session_state.bias_audit = None


def candidates_table(candidates: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for candidate in candidates:
        status = "✅ Passed" if candidate.get("passed_filter") else "❌ Rejected"
        justification = candidate.get("llm_justification") or []
        rows.append(
            {
                "Name": candidate.get("name") or f"Candidate {candidate.get('candidate_id')}",
                "Score": round(float(candidate.get("weighted_score") or 0), 2),
                "Status": status,
                "LLM Justification": " | ".join(justification) if justification else "Not available yet",
            }
        )
    return pd.DataFrame(rows)


def page_job_setup() -> None:
    st.title("Job Setup")
    st.caption("Create the role profile that CVs will be parsed and scored against.")

    jobs: list[dict[str, Any]] = []
    try:
        jobs = request_json("GET", "/jobs")
    except requests.RequestException as exc:
        st.warning(f"Could not reach the API at {st.session_state.api_url}: {exc}")

    job_options = {f"#{j['job_id']} - {j['title']}": j for j in jobs}
    selected_job_label = st.selectbox(
        "Load existing job (or leave blank to create new)", [""] + list(job_options.keys())
    )
    if selected_job_label:
        job = job_options[selected_job_label]
        if st.button("Use this job"):
            st.session_state.job_id = job.get("job_id")
            st.session_state.job_title = job.get("title") or ""
            st.session_state.job_description = job.get("description") or ""
            st.session_state.pass_threshold = float(job.get("pass_threshold") or DEFAULT_THRESHOLD)
            reqs = job.get("requirements") or {}
            if isinstance(reqs, dict):
                st.session_state.required_skills = ", ".join(reqs.get("required_skills") or [])
            else:
                st.session_state.required_skills = str(reqs)
            reset_job_views()
            sync_job_state()
            st.success(
                f"Loaded job #{st.session_state.job_id} "
                f"with {len(st.session_state.candidates)} candidate(s)"
            )

    show_sample_jobs()

    with st.form("job_setup_form"):
        title = st.text_input("Job title", value=st.session_state.job_title)
        description = st.text_area(
            "Job description",
            value=st.session_state.job_description,
            height=220,
        )
        required_skills = st.text_area(
            "Required skills",
            value=st.session_state.required_skills,
            placeholder="Python, FastAPI, NLP, SQL, model evaluation",
            height=100,
        )
        pass_threshold = st.slider(
            "CV filter pass threshold",
            min_value=0,
            max_value=100,
            value=int(st.session_state.pass_threshold),
            help="Candidates with a CV score at or above this value pass to the interview stage.",
        )
        submitted = st.form_submit_button("Create job", type="primary")

    if submitted:
        if not title.strip() or not description.strip():
            st.error("Job title and description are required.")
            return
        requirements = {
            "required_skills": [
                skill.strip() for skill in required_skills.replace("\n", ",").split(",") if skill.strip()
            ]
        }
        try:
            payload = {
                "title": title,
                "description": description,
                "requirements": requirements,
                "pass_threshold": pass_threshold,
            }
            result = request_json("POST", "/jobs", json=payload)
            st.session_state.job_id = result["job_id"]
            st.session_state.job_title = title
            st.session_state.job_description = description
            st.session_state.required_skills = required_skills
            st.session_state.pass_threshold = float(result.get("pass_threshold", pass_threshold))
            reset_job_views()
            st.success(f"Job created. Current job ID: {st.session_state.job_id}")
        except requests.RequestException as exc:
            st.error(f"Could not create job: {exc}")

    if st.session_state.job_id:
        st.info(f"Active job: #{st.session_state.job_id} - {st.session_state.job_title}")


def apply_job_to_state(job_id: int, title: str, description: str, skills: str, threshold: float) -> None:
    st.session_state.job_id = job_id
    st.session_state.job_title = title
    st.session_state.job_description = description
    st.session_state.required_skills = skills
    st.session_state.pass_threshold = float(threshold)
    reset_job_views()


def show_sample_jobs() -> None:
    """Ready-made job descriptions from samples/jobs.json, for quick testing."""
    samples = load_sample_jobs()
    if not samples:
        return
    with st.expander("Sample jobs (for testing)", expanded=not st.session_state.job_id):
        titles = [job["title"] for job in samples]
        title = st.selectbox("Sample job", titles, key="sample_job_pick")
        job = samples[titles.index(title)]
        st.caption(job["description"])
        st.caption("Required skills: " + ", ".join(job.get("required_skills") or []))
        left, right = st.columns(2)
        if left.button("Create this job now", type="primary", key="sample_job_create"):
            try:
                result = request_json(
                    "POST",
                    "/jobs",
                    json={
                        "title": job["title"],
                        "description": job["description"],
                        "requirements": {"required_skills": job.get("required_skills") or []},
                        "pass_threshold": job.get("pass_threshold", DEFAULT_THRESHOLD),
                    },
                )
                apply_job_to_state(
                    result["job_id"],
                    job["title"],
                    job["description"],
                    ", ".join(job.get("required_skills") or []),
                    result.get("pass_threshold", DEFAULT_THRESHOLD),
                )
                st.success(f"Job #{result['job_id']} created. Next: 'Upload & Filter CVs' to add the sample CVs.")
            except requests.RequestException as exc:
                st.error(f"Could not create job: {exc}")
        if right.button("Only fill the form below", key="sample_job_fill"):
            st.session_state.job_title = job["title"]
            st.session_state.job_description = job["description"]
            st.session_state.required_skills = ", ".join(job.get("required_skills") or [])
            st.session_state.pass_threshold = float(job.get("pass_threshold", DEFAULT_THRESHOLD))
            st.rerun()


def process_uploads(items: list[tuple[str, bytes, str]]) -> None:
    """Send CVs to the API one by one, with progress bars."""
    overall_progress = st.progress(0)
    status = st.empty()
    per_file_progress = {name: st.progress(0, text=name) for name, _, _ in items}
    for index, (name, content, mime) in enumerate(items, start=1):
        status.write(f"Processing {name} ({index}/{len(items)})")
        per_file_progress[name].progress(0.25, text=f"{name} - uploading")
        try:
            result = request_json(
                "POST",
                f"/jobs/{st.session_state.job_id}/candidates/upload",
                files=[("files", (name, content, mime))],
            )
            duplicate = any(item.get("duplicate") for item in result)
            label = "already uploaded (skipped)" if duplicate else "complete"
            per_file_progress[name].progress(1.0, text=f"{name} - {label}")
        except requests.RequestException as exc:
            st.error(f"Failed to process {name}: {exc}")
            per_file_progress[name].progress(1.0, text=f"{name} - failed")
        overall_progress.progress(index / len(items))
    status.write("Filtering complete")
    st.session_state.bias_audit = None


def show_sample_cvs() -> None:
    """Upload the fictional CVs from samples/cvs/ without picking files by hand."""
    paths = list_sample_cvs()
    if not paths:
        return
    with st.expander(f"Sample CVs (for testing) - {len(paths)} available", expanded=not st.session_state.candidates):
        sample_job = sample_job_for_title(st.session_state.job_title)
        if sample_job and sample_job.get("expected"):
            expected = sample_job["expected"]
            lines = [
                f"**{level.title()}:** " + ", ".join(Path(name).stem.split("_", 1)[1].replace("_", " ") for name in files)
                for level, files in expected.items()
                if files
            ]
            st.markdown("Expected fit for this sample job (everyone else should score low):  \n" + "  \n".join(lines))
        names = [path.name for path in paths]
        selected = st.multiselect("CVs to upload", names, default=names, key="sample_cv_pick")
        st.caption("Each CV takes a few seconds (LLM parsing + scoring). Already uploaded CVs are skipped.")
        if selected and st.button(f"Upload {len(selected)} sample CV(s)", type="primary", key="sample_cv_upload"):
            items = []
            for path in paths:
                if path.name in selected:
                    items.append((path.name, path.read_bytes(), MIME_TYPES[path.suffix.lower()]))
            process_uploads(items)


def page_upload_filter() -> None:
    st.title("Upload & Filter CVs")
    require_job()

    files = st.file_uploader(
        "Upload PDF or DOCX CVs",
        type=["pdf", "docx"],
        accept_multiple_files=True,
    )
    if files and st.button("Parse and score CVs", type="primary"):
        process_uploads([(file.name, file.getvalue(), file.type) for file in files])

    show_sample_cvs()

    sync_job_state()

    with st.expander("Pass threshold", expanded=False):
        new_threshold = st.slider(
            "CV filter pass threshold",
            min_value=0,
            max_value=100,
            value=int(st.session_state.pass_threshold),
            key="threshold_slider",
        )
        if st.button("Apply threshold"):
            try:
                result = request_json(
                    "PATCH",
                    f"/jobs/{st.session_state.job_id}/threshold",
                    json={"pass_threshold": new_threshold},
                )
                st.session_state.pass_threshold = float(result["pass_threshold"])
                st.success(
                    f"Threshold set to {result['pass_threshold']:g}: "
                    f"{result['passed']} of {result['total']} candidates pass."
                )
                sync_job_state()
            except requests.RequestException as exc:
                st.error(f"Could not update threshold: {exc}")

    if st.session_state.candidates:
        sorted_candidates = sorted(
            st.session_state.candidates,
            key=lambda candidate: float(candidate.get("weighted_score") or 0),
            reverse=True,
        )
        table = candidates_table(sorted_candidates)
        st.subheader("Filtering results")
        st.caption(f"Pass threshold: {st.session_state.pass_threshold:g}")
        styled_table = table.style.map(
            lambda value: "color: #047857; font-weight: 700;"
            if value == "✅ Passed"
            else "color: #b91c1c; font-weight: 700;"
            if value == "❌ Rejected"
            else "",
            subset=["Status"],
        )
        st.dataframe(styled_table, width="stretch", hide_index=True)

        chart_data = table[["Name", "Score"]].set_index("Name")
        st.subheader("Score distribution")
        st.bar_chart(chart_data)
    else:
        st.info("Upload CVs to see filtering results.")


def page_chatbot() -> None:
    st.title("Chatbot Interview")
    require_job()
    sync_job_state()
    show_interview_graph()

    shortlist = sorted(
        [candidate for candidate in st.session_state.candidates if candidate.get("passed_filter")],
        key=lambda candidate: float(candidate.get("weighted_score") or 0),
        reverse=True,
    )
    if not shortlist:
        st.info("No passed candidates in the shortlist yet.")
        return

    options = {
        f"{item['name']} - {float(item['weighted_score'] or 0):.2f}": item["candidate_id"]
        for item in shortlist
    }
    selected_label = st.selectbox("Select candidate", list(options.keys()))
    candidate_id = options[selected_label]
    interview = st.session_state.interviews.get(
        str(candidate_id),
        {"messages": [], "session_id": None, "complete": False, "report": None},
    )

    if not interview["session_id"]:
        if st.button("Start interview", type="primary"):
            with st.spinner("Preparing interview questions..."):
                try:
                    request_json("POST", f"/candidates/{candidate_id}/interview/start")
                    st.rerun()
                except requests.RequestException as exc:
                    st.error(f"Could not start interview: {exc}")
        return

    progress = interview.get("progress") or {}
    if not interview["complete"] and progress.get("questions_planned"):
        number = min(progress["question_number"], progress["questions_planned"])
        st.progress(
            number / progress["questions_planned"],
            text=f"Question {number} of {progress['questions_planned']} "
            "(the agent may add follow-ups, rephrase, or stop early)",
        )

    for message in interview["messages"]:
        with st.chat_message(message["role"]):
            kind = message.get("kind")
            if message["role"] == "assistant" and kind in MESSAGE_KIND_LABELS:
                st.caption(MESSAGE_KIND_LABELS[kind])
            st.write(message["content"])

    if interview["complete"]:
        show_final_report(interview)
        if interview.get("via_invitation"):
            show_proctoring(candidate_id)
        return

    if interview.get("via_invitation"):
        st.info(
            "The candidate is doing this interview by voice through their invitation link. "
            "The transcript updates as they answer."
        )
        if st.button("Refresh transcript"):
            st.rerun()
        show_proctoring(candidate_id)
        return

    answer = st.chat_input("Candidate answer")
    if answer:
        # The answer is only added to the chat after the backend accepted it, so a
        # failed request does not leave an orphan message in the transcript.
        with st.spinner("Evaluating answer..."):
            try:
                request_json(
                    "POST",
                    f"/candidates/{candidate_id}/interview/{interview['session_id']}/answer",
                    json={"answer": answer},
                )
                st.session_state.bias_audit = None
                st.rerun()
            except requests.RequestException as exc:
                st.error(f"Could not submit answer: {exc}")


def show_proctoring(candidate_id: int) -> None:
    """Webcam recording and integrity signals of a voice interview, for human review."""
    try:
        data = request_json("GET", f"/candidates/{candidate_id}/proctoring")
    except requests.RequestException:
        return
    st.subheader("Recording and integrity")
    st.caption(data.get("note", ""))
    flags = data.get("flags") or []
    if flags:
        st.warning("Points to review:\n\n" + "\n".join(f"- {flag}" for flag in flags))
    else:
        st.success("No integrity flags.")
    consent = data.get("consent_at")
    st.caption(f"Candidate consented to recording at {consent} (UTC)." if consent else "No recording consent yet.")
    for recording in data.get("recordings") or []:
        size_mb = recording["bytes"] / 1_000_000
        st.markdown(f"**Recording** ({size_mb:.1f} MB)")
        st.video(api_url(recording["url"]))
    events = data.get("events") or []
    if events:
        with st.expander(f"Integrity events ({len(events)})"):
            st.dataframe(
                pd.DataFrame([{"Time (UTC)": e["at"], "Event": e["label"], "Detail": e["detail"]} for e in events]),
                width="stretch",
                hide_index=True,
            )


MESSAGE_KIND_LABELS = {
    "follow_up": "Follow-up question",
    "clarification": "Agent rephrased / redirected",
    "nudge": "Interviewer nudge (candidate was silent)",
    "closing": "Interview closed",
}


def show_interview_graph() -> None:
    """Draw the LangGraph interview agent (nodes and routes) from the API."""
    with st.expander("How the interview agent works (LangGraph)"):
        try:
            graph = request_json("GET", "/interview/graph")
        except requests.RequestException as exc:
            st.info(f"Graph not available: {exc}")
            return
        lines = ["digraph G {", "rankdir=TB;", 'node [shape=box, style="rounded,filled", fillcolor="#eef2ff", fontname="Helvetica"];']
        for node in graph["nodes"]:
            if node in {"__start__", "__end__"}:
                lines.append(f'"{node}" [label="{node.strip("_").upper()}", shape=oval, fillcolor="#e2e8f0"];')
        for edge in graph["edges"]:
            style = "dashed" if edge["conditional"] else "solid"
            lines.append(f'"{edge["source"]}" -> "{edge["target"]}" [style={style}];')
        lines.append("}")
        st.graphviz_chart("\n".join(lines))
        st.caption(
            "Dashed arrows are decisions. The `decide` node stops the interview early when answers are "
            "consistently weak, the candidate is unresponsive or abusive, or the candidate withdraws."
        )


STATUS_LABELS = {
    "sent": "Sent",
    "opened": "Opened",
    "in_progress": "Interview in progress",
    "completed": "Interview completed",
}


def page_mailbox() -> None:
    st.title("Mailbox (simulated)")
    st.caption(
        "Candidates who pass the CV filter are invited automatically. In production these would be "
        "e-mailed; here the e-mails are shown so you can open the interview link yourself."
    )
    jobs: list[dict[str, Any]] = []
    try:
        jobs = request_json("GET", "/jobs")
    except requests.RequestException as exc:
        st.warning(f"Could not reach the API: {exc}")
        return
    labels = {"All jobs": None, **{f"#{j['job_id']} - {j['title']}": j["job_id"] for j in jobs}}
    default = next(
        (i for i, job_id in enumerate(labels.values()) if job_id == st.session_state.job_id), 0
    )
    choice = st.selectbox("Job", list(labels.keys()), index=default)
    params = {"job_id": labels[choice]} if labels[choice] is not None else {}
    try:
        emails = request_json("GET", "/mailbox", params=params)
    except requests.RequestException as exc:
        st.error(f"Could not load the mailbox: {exc}")
        return
    if st.button("Refresh"):
        st.rerun()
    if not emails:
        st.info("No invitations yet. Candidates are invited as soon as their CV passes the threshold.")
        return
    st.write(f"{len(emails)} invitation(s)")
    for email in emails:
        with st.container(border=True):
            top = st.columns([3, 2])
            top[0].markdown(f"**{email['subject']}**")
            status = STATUS_LABELS.get(email["status"], email["status"])
            if email["status"] == "completed" and email.get("recommendation"):
                status += f" · {str(email['recommendation']).title()}"
            top[1].markdown(f"<div style='text-align:right'>{status}</div>", unsafe_allow_html=True)
            st.caption(f"To: {email['candidate_name']} <{email['to']}> · {email['job_title']} · {email['created_at'] or ''}")
            with st.expander("Read e-mail"):
                st.text(email["body"])
            st.link_button("Open interview link", email["link"])


def page_dashboard() -> None:
    st.title("Recruiter Dashboard")
    require_job()
    sync_job_state()

    candidates = st.session_state.candidates
    total = len(candidates)
    passed_filter = sum(1 for candidate in candidates if candidate.get("passed_filter"))
    advanced = sum(1 for candidate in candidates if candidate.get("recommendation") == "advance")

    col1, col2, col3 = st.columns(3)
    col1.metric("Total CVs uploaded", total)
    col2.metric("% passed filter", f"{((passed_filter / total) * 100):.1f}%" if total else "0.0%")
    col3.metric(
        "% advanced after chatbot",
        f"{((advanced / total) * 100):.1f}%" if total else "0.0%",
    )

    consolidated = consolidated_ranking_table(candidates)
    if consolidated.empty:
        st.info("No candidates uploaded yet.")
        show_synthetic_evaluation()
        return

    st.subheader("Candidate Rankings")
    st.dataframe(consolidated, width="stretch", hide_index=True)
    csv_bytes = consolidated.to_csv(index=False).encode("utf-8")
    st.download_button(
        "Export Candidate Rankings to CSV",
        data=csv_bytes,
        file_name="candidate_rankings.csv",
        mime="text/csv",
    )

    show_candidate_explanation_radar(candidates)

    st.subheader("Candidate details")
    for candidate in candidates:
        interview = st.session_state.interviews.get(str(candidate["candidate_id"]), {})
        report = interview.get("report") or {}
        with st.expander(f"{candidate.get('name')} - {float(candidate.get('weighted_score') or 0):.2f}"):
            st.markdown("**LLM justification**")
            justification = candidate.get("llm_justification") or []
            st.write(justification or "Not available for this candidate.")
            st.markdown("**Interview transcript**")
            messages = interview.get("messages") or []
            if messages:
                for message in messages:
                    speaker = "Interviewer" if message["role"] == "assistant" else "Candidate"
                    st.write(f"{speaker}: {message['content']}")
            else:
                st.write("No interview started.")
            if report:
                st.markdown("**Final report**")
                st.json(report)

    show_bias_audit()
    show_synthetic_evaluation()


def show_bias_audit() -> None:
    st.subheader("Bias audit")
    st.caption(EXPLAINABILITY_DISCLAIMER)
    if st.button("Run bias audit") or st.session_state.bias_audit is None:
        try:
            st.session_state.bias_audit = request_json(
                "GET", f"/jobs/{st.session_state.job_id}/bias-audit"
            )
        except requests.RequestException as exc:
            st.warning(f"Bias audit unavailable: {exc}")
            return
    audit = st.session_state.bias_audit
    if not audit:
        return
    if audit.get("sample_size", 0) < 4:
        st.info("Bias audit needs more candidates (at least 2 per group) to detect gaps.")
    if audit.get("warnings"):
        for warning in audit["warnings"]:
            st.warning(warning)
    else:
        st.success("No score anomalies flagged for this job.")
    left, right = st.columns(2)
    with left:
        st.markdown("**By approximate name-origin bucket**")
        st.dataframe(_stats_frame(audit.get("name_origin_stats", {})), width="stretch")
    with right:
        st.markdown("**By education level**")
        st.dataframe(_stats_frame(audit.get("education_level_stats", {})), width="stretch")


def show_synthetic_evaluation() -> None:
    st.subheader("Evaluation metrics (synthetic demo set)")
    st.caption(
        "Precision, recall and F1 of the semantic filter on 10 built-in labeled examples "
        "(5 hire, 5 reject). This is a demo sanity check, not a real accuracy claim."
    )
    threshold = st.slider("Semantic score threshold for 'hire'", 0, 100, 50, key="eval_threshold")
    if st.button("Run evaluation"):
        with st.spinner("Scoring the synthetic test set..."):
            try:
                st.session_state.synthetic_eval = request_json(
                    "GET", "/evaluation/synthetic", params={"threshold": threshold}
                )
            except requests.RequestException as exc:
                st.warning(f"Evaluation unavailable: {exc}")
    result = st.session_state.synthetic_eval
    if result:
        cols = st.columns(3)
        cols[0].metric("Precision", f"{result['precision']:.2f}")
        cols[1].metric("Recall", f"{result['recall']:.2f}")
        cols[2].metric("F1", f"{result['f1']:.2f}")
        st.caption(
            f"Threshold {result['threshold']:g} on {result['sample_size']} examples. "
            f"Mean interview score: hire {result['mean_interview_score_hire']}, "
            f"reject {result['mean_interview_score_reject']}."
        )


def _stats_frame(stats: dict[str, dict[str, Any]]) -> pd.DataFrame:
    if not stats:
        return pd.DataFrame(columns=["Group", "Count", "Mean score", "Variance"])
    return pd.DataFrame(
        [
            {
                "Group": group,
                "Count": values.get("count"),
                "Mean score": values.get("mean"),
                "Variance": values.get("variance"),
            }
            for group, values in stats.items()
        ]
    )


def consolidated_ranking_table(candidates: list[dict[str, Any]]) -> pd.DataFrame:
    """One table with embedding score, LLM CV score, CV combined score, interview score,
    final ranking score and status. Sorted by final ranking score when available,
    otherwise by CV combined score."""
    rows = []
    for candidate in candidates:
        interview = candidate.get("interview_score")
        final_score = candidate.get("final_ranking_score")
        status = candidate.get("status") or "not started"
        rows.append(
            {
                "Name": candidate.get("name"),
                "Embedding Score": round(float(candidate.get("similarity_score") or 0.0), 2),
                "LLM CV Score": round(float(candidate.get("llm_score") or 0.0), 2),
                "CV Combined Score": round(float(candidate.get("weighted_score") or 0.0), 2),
                "Passed Filter": "Yes" if candidate.get("passed_filter") else "No",
                "Interview Score": "—" if interview is None else round(float(interview), 2),
                "Final Ranking Score": "—" if final_score is None else round(float(final_score), 2),
                "Status": str(status).title(),
            }
        )
    if not rows:
        return pd.DataFrame(rows)
    df = pd.DataFrame(rows)
    df["_final_sort"] = df["Final Ranking Score"].apply(
        lambda value: float(value) if value != "—" else float("-inf")
    )
    df = df.sort_values(by=["_final_sort", "CV Combined Score"], ascending=[False, False]).drop(
        columns=["_final_sort"]
    )
    df.insert(0, "Rank", range(1, len(df) + 1))
    return df


def show_final_report(interview: dict[str, Any]) -> None:
    report = interview.get("report")
    if not report:
        st.info("Interview complete. Final report is not loaded yet.")
        return
    st.subheader("Final report")
    if report.get("ended_early"):
        st.warning(report.get("end_reason_label") or "The interview agent stopped this interview early.")
    cols = st.columns(3)
    cols[0].metric("Chat score", report.get("final_chat_score", 0))
    cols[1].metric("Recommendation", str(report.get("recommendation", "hold")).title())
    if report.get("questions_planned"):
        cols[2].metric("Questions covered", f"{report.get('questions_covered', 0)} / {report['questions_planned']}")
    st.write(report.get("overall_impression", ""))

    strengths, concerns = report.get("strengths") or [], report.get("concerns") or []
    if strengths or concerns:
        left, right = st.columns(2)
        with left:
            st.markdown("**Strengths**")
            for item in strengths:
                st.markdown(f"- {item}")
        with right:
            st.markdown("**Concerns**")
            for item in concerns:
                st.markdown(f"- {item}")

    scores = report.get("per_question_scores") or []
    with st.expander("Answers and scores", expanded=True):
        if scores and "score" in scores[0]:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Question": row.get("question"),
                            "Type": row.get("type") or "",
                            "Answer": row.get("answer"),
                            "Score /10": row.get("score"),
                            "Why": row.get("rationale"),
                        }
                        for row in scores
                    ]
                ),
                width="stretch",
                hide_index=True,
            )
        else:
            st.json(report.get("questions_answers", []))

    decisions = report.get("decisions") or []
    if decisions:
        with st.expander("Interview agent decisions"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Turn": d.get("turn"),
                            "Intent": d.get("intent"),
                            "Score /10": d.get("score"),
                            "Action": d.get("action"),
                            "Reason": d.get("reason"),
                        }
                        for d in decisions
                    ]
                ),
                width="stretch",
                hide_index=True,
            )


def require_job() -> None:
    if not st.session_state.job_id:
        st.warning("Create a job on the Job Setup page first.")
        st.stop()


def show_candidate_explanation_radar(candidates: list[dict[str, Any]]) -> None:
    st.subheader("Candidate explanation radar")
    if not candidates:
        st.info("Upload candidates to generate score breakdown charts.")
        return

    options = {
        f"{candidate.get('name')} - {float(candidate.get('weighted_score') or 0):.2f}": candidate
        for candidate in candidates
    }
    selected = st.selectbox("Explain candidate", list(options.keys()))
    candidate = options[selected]
    interview = st.session_state.interviews.get(str(candidate["candidate_id"]), {})
    candidate_with_report = {
        **candidate,
        "interview_report": interview.get("report") or {},
    }
    breakdown_key = str(candidate["candidate_id"])
    if st.button("Generate LLM breakdown", type="secondary"):
        with st.spinner("Asking the LLM for a breakdown..."):
            try:
                st.session_state.candidate_breakdowns[breakdown_key] = request_json(
                    "GET",
                    f"/candidates/{candidate['candidate_id']}/explain",
                )
            except requests.RequestException as exc:
                st.warning(f"LLM breakdown unavailable, using local fallback: {exc}")
                st.session_state.candidate_breakdowns[breakdown_key] = heuristic_candidate_breakdown(
                    candidate_with_report
                )
    breakdown = st.session_state.candidate_breakdowns.get(breakdown_key)
    if not breakdown:
        breakdown = heuristic_candidate_breakdown(candidate_with_report)
    st.plotly_chart(
        build_radar_chart(breakdown, title=f"Score Breakdown: {candidate.get('name')}"),
        width="stretch",
    )
    with st.expander("Breakdown explanation"):
        st.write(breakdown["explanation"])


init_state()


def show_llm_status() -> None:
    """Check once per session whether real LLM calls work, so silent fallbacks are visible."""
    if "llm_status" not in st.session_state or st.button("Re-check LLM", key="llm_recheck"):
        try:
            st.session_state.llm_status = request_json("GET", "/health", params={"check_llm": "true"})
        except requests.RequestException as exc:
            st.session_state.llm_status = {"api_down": True, "llm_error": str(exc)}
    status = st.session_state.llm_status
    if status.get("api_down"):
        st.error("API not reachable. Is the backend running?")
    elif status.get("llm_working"):
        st.success("LLM: connected")
    else:
        st.warning(
            "LLM not working: scores and interviews use simple fallbacks.\n\n"
            f"Reason: {status.get('llm_error')}"
        )


with st.sidebar:
    st.title("CV Filtering")
    st.session_state.api_url = st.text_input("API URL", st.session_state.api_url)
    page = st.radio("Navigation", PAGES)
    st.divider()
    show_llm_status()
    if st.session_state.job_id:
        st.caption(f"Active job #{st.session_state.job_id}")
    else:
        st.caption("No active job")


if page == "Job Setup":
    page_job_setup()
elif page == "Upload & Filter CVs":
    page_upload_filter()
elif page == "Mailbox (simulated)":
    page_mailbox()
elif page == "Chatbot Interview":
    page_chatbot()
else:
    page_dashboard()
