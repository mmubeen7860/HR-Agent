"""Run from repo root: streamlit run src/app.py"""
import hmac
import json
import os
from uuid import uuid4
import requests
import streamlit as st
from config import APP_API_TOKEN, BACKEND_BASE_URL

st.set_page_config(page_title="HR Agent", page_icon="💬", layout="centered")
st.title("HR Agent")
st.caption("Ask questions, analyse CSVs, research public information and create reports.")

# Optional shared demo password. Use proper identity/authentication for real HR use.
password = os.getenv("FRONTEND_PASSWORD", "")
if password and not st.session_state.get("authenticated"):
    entered = st.text_input("Demo password", type="password")
    if st.button("Sign in"):
        if hmac.compare_digest(entered.encode(), password.encode()):
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error("Incorrect password.")
    st.stop()

if not APP_API_TOKEN:
    st.error("Set APP_API_TOKEN in .env locally, or in this frontend service's Render environment. Use the same value on the backend.")
    st.stop()

for key, default in (("session_id", str(uuid4())), ("messages", []), ("events", [])):
    if key not in st.session_state:
        st.session_state[key] = default

HEADERS = {"Authorization": f"Bearer {APP_API_TOKEN}"}


def api(method, path, **kwargs):
    result = requests.request(method, f"{BACKEND_BASE_URL}{path}", headers=HEADERS,
                              timeout=kwargs.pop("timeout", (15, 180)), **kwargs)
    if not result.ok:
        try:
            detail = result.json().get("detail", "Request failed.")
        except ValueError:
            detail = "Backend returned an unexpected response. Check the backend logs."
        raise RuntimeError(f"HTTP {result.status_code}: {detail}")
    return result


sid = st.session_state.session_id
prefix = f"/sessions/{sid}"
with st.sidebar:
    st.header("Workspace")
    st.caption("Files belong to this browser session. Download reports before leaving.")
    rag_enabled = st.toggle("Enable policy retrieval (RAG)", value=False)
    st.caption("Keyword retrieval over uploaded TXT, MD and text PDFs. No embeddings required.")
    if st.button("New chat and workspace"):
        st.session_state.session_id = str(uuid4())
        st.session_state.messages = []
        st.session_state.events = []
        st.session_state.pop("download", None)
        st.rerun()
    if st.button("Load fictional sample files"):
        try:
            api("POST", f"{prefix}/samples")
            st.success("Loaded employees.csv and hr_policy.md.")
        except (requests.RequestException, RuntimeError) as exc:
            st.error(str(exc))
    uploaded = st.file_uploader("Upload CSV / TXT / MD / PDF", type=["csv", "txt", "md", "pdf"])
    if st.button("Upload selected file", disabled=uploaded is None):
        try:
            if uploaded.size > 5 * 1024 * 1024:
                raise RuntimeError("Maximum file size is 5 MiB.")
            api("POST", f"{prefix}/upload", files={"file": (uploaded.name, uploaded.getvalue(), uploaded.type)})
            st.success("Uploaded.")
        except (requests.RequestException, RuntimeError) as exc:
            st.error(str(exc))
    if st.button("Check backend connection"):
        try:
            result = api("GET", "/health").json()
            st.success("Backend reachable.")
            st.json(result)
        except (requests.RequestException, RuntimeError) as exc:
            st.error(str(exc))
    st.caption("Try: Count employees by department. Calculate average salary by department and create a report.")

# Render artifacts after processing the current chat so new reports appear immediately.
artifacts_placeholder = st.sidebar.container()

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

prompt = st.chat_input("Ask the HR agent…")
if prompt:
    history = st.session_state.messages + [{"role": "user", "content": prompt}]
    if len(history) > 40 or sum(len(m["content"]) for m in history) > 40000:
        st.warning("Conversation limit reached. Start a new chat in the sidebar.")
    elif len(prompt) > 16000:
        st.warning("Please shorten your message to 16000 characters or fewer.")
    else:
        st.session_state.messages = history
        with st.chat_message("user"):
            st.markdown(prompt)
        full_response, failure, completed = "", None, False
        with st.chat_message("assistant"):
            status = st.empty()
            response_box = st.empty()
            status.info("Agent is working…")
            try:
                with api("POST", "/stream", json={"session_id": sid,
                        "messages": history, "rag_enabled": rag_enabled}, stream=True) as response:
                    response.encoding = "utf-8"
                    for line in response.iter_lines(chunk_size=1, decode_unicode=True):
                        if not line or not line.startswith("data: "):
                            continue
                        event = json.loads(line[6:])
                        kind = event.get("event")
                        if kind == "token":
                            full_response += event["content"]
                            response_box.markdown(full_response + "▌")
                        elif kind == "tool_start":
                            status.info(f"Using {event['name']}…")
                        elif kind == "tool_result":
                            st.session_state.events.append(event)
                            if event["result"].get("error"):
                                status.warning(event["result"]["error"])
                        elif kind == "warning":
                            st.warning(event["message"])
                        elif kind == "error":
                            failure = event["message"]
                        elif kind == "done":
                            completed = True
                            break
                if not completed:
                    failure = "The stream disconnected before completion. Some tools may have finished; check reports and email drafts before retrying."
            except (requests.RequestException, RuntimeError, ValueError) as exc:
                failure = f"Request failed: {exc}"
            if failure:
                status.error(failure)
                # Keep partial responses visible but clearly mark their completion status.
                full_response = (full_response + f"\n\n**Request incomplete:** {failure}").strip()
            else:
                status.empty()
            full_response = full_response or "No answer returned. Check the backend configuration."
            response_box.markdown(full_response)
            st.session_state.messages.append({"role": "assistant", "content": full_response[:16000]})

with artifacts_placeholder:
    try:
        files = api("GET", f"{prefix}/files", timeout=(10, 90)).json()
        with st.expander("Uploaded files"):
            st.write(files["uploads"] or "No files uploaded.")
        with st.expander("Reports", expanded=bool(files["reports"])):
            for filename in files["reports"]:
                if st.button(f"Prepare {filename}", key=f"prepare_{filename}"):
                    content = api("GET", f"{prefix}/reports/{filename}").content
                    st.session_state.download = (filename, content)
            if "download" in st.session_state:
                filename, content = st.session_state.download
                st.download_button("Download report", data=content, file_name=filename, mime="text/markdown")
        with st.expander("Email drafts", expanded=bool(files["drafts"])):
            for draft in files["drafts"]:
                draft_id = draft["id"]
                st.markdown(f"**To:** {draft['to']}")
                st.text(f"Subject: {draft['subject']}")
                st.text(draft["body"])
                st.caption(f"Attachment: {draft['attachment'] or 'None'} | Status: {draft['status']}")
                confirmed = st.checkbox("I reviewed the recipient, body and attachment", key=f"confirm_{draft_id}")
                if st.button("Send this email", key=f"send_{draft_id}",
                             disabled=not confirmed or draft["status"] != "draft"):
                    try:
                        api("POST", f"{prefix}/drafts/{draft_id}/send", json={"confirmed": True})
                        st.success("Email sent.")
                        st.rerun()
                    except (requests.RequestException, RuntimeError) as exc:
                        st.error(str(exc))
                st.divider()
    except (requests.RequestException, RuntimeError) as exc:
        st.warning(f"Workspace unavailable: {exc}")
    with st.expander("Recent tool activity"):
        for event in st.session_state.events[-20:]:
            st.json(event)
