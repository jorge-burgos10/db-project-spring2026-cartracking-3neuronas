import os

import streamlit as st

from services.auth import require_auth

require_auth()

st.title("AI Assistant")
st.caption(
    "Fleet assistant powered by Gemini tool calling over the REST API: vehicles, trips, pings, parking areas, road segments, and statistics. Supports English and Spanish."
)

if os.getenv("AI_ASSISTANT_ENABLED", "true").strip().lower() not in {"1", "true", "yes"}:
    st.info("The AI Assistant is disabled in this environment.")
    st.stop()

from services.ai_client import RateLimitExceeded, get_client_quota_status, run_assistant

if not os.getenv("GEMINI_API_KEY"):
    st.error("GEMINI_API_KEY is not set. Add it to your environment or .env file.")
    st.stop()


def _get_client_id() -> str:
    ctx = getattr(st, "context", None)
    if ctx is not None:
        headers = getattr(ctx, "headers", None)
        if headers:
            xff = headers.get("X-Forwarded-For") or headers.get("x-forwarded-for")
            if xff:
                first_ip = xff.split(",")[0].strip()
                if first_ip:
                    return f"ip:{first_ip}"
        ip_addr = getattr(ctx, "ip_address", None)
        if ip_addr:
            return f"ip:{ip_addr}"
    user = st.session_state.get("user") or {}
    return f"user:{user.get('username', 'visitor')}"


client_id = _get_client_id()
remaining, max_requests, retry_after = get_client_quota_status(client_id)
window_hours = max(1, round(int(os.getenv("AI_USER_WINDOW_SECONDS", "7200")) / 3600))

if "messages" not in st.session_state:
    st.session_state["messages"] = []

with st.sidebar:
    st.caption(f"Remaining queries ({window_hours}h limit): **{remaining}/{max_requests}**")
    if remaining == 0 and retry_after > 0:
        mins = max(1, (retry_after + 59) // 60)
        st.caption(f"Cooldown reset in ~{mins} min")
    if st.button("Clear conversation"):
        st.session_state["messages"] = []
        st.rerun()

for message in st.session_state["messages"]:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

if prompt := st.chat_input("Ask about the fleet (English or Spanish)..."):
    prior_history = list(st.session_state["messages"])
    st.session_state["messages"].append({"role": "user", "content": prompt})

    try:
        with st.spinner("Querying fleet data..."):
            response_text = run_assistant(prompt, prior_history, client_id=client_id)
        st.session_state["messages"].append({"role": "assistant", "content": response_text})
    except RateLimitExceeded as exc:
        st.session_state["messages"].pop()
        st.warning(str(exc))
        st.stop()
    except Exception as exc:
        st.session_state["messages"].pop()
        st.error(f"Assistant error: {exc}")
        st.stop()

    st.rerun()
