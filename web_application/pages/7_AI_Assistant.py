import os
import time

import streamlit as st

from services.auth import require_auth

require_auth()

st.title("AI Assistant")
st.caption(
    "Asistente de flota con Gemini y tool calling sobre la API REST: vehículos, viajes, pings, estacionamientos y estadísticas."
)

if os.getenv("AI_ASSISTANT_ENABLED", "true").strip().lower() not in {"1", "true", "yes"}:
    st.info("El asistente de IA está deshabilitado en este entorno.")
    st.stop()

from services.ai_client import RateLimitExceeded, run_assistant

if not os.getenv("GEMINI_API_KEY"):
    st.error("GEMINI_API_KEY is not set. Add it to your environment or .env file.")
    st.stop()

max_messages_per_session = int(os.getenv("AI_MAX_MESSAGES_PER_SESSION", "15"))
cooldown_seconds = int(os.getenv("AI_COOLDOWN_SECONDS", "5"))

if "messages" not in st.session_state:
    st.session_state["messages"] = []
if "ai_user_turns" not in st.session_state:
    st.session_state["ai_user_turns"] = 0
if "ai_last_request_ts" not in st.session_state:
    st.session_state["ai_last_request_ts"] = 0.0

with st.sidebar:
    remaining = max(0, max_messages_per_session - st.session_state["ai_user_turns"])
    st.caption(f"Consultas restantes en esta sesión: **{remaining}/{max_messages_per_session}**")
    if st.button("Clear conversation"):
        st.session_state["messages"] = []
        st.rerun()

for message in st.session_state["messages"]:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

if prompt := st.chat_input("Pregunta sobre la flota..."):
    now = time.monotonic()
    elapsed = now - st.session_state["ai_last_request_ts"]

    if st.session_state["ai_user_turns"] >= max_messages_per_session:
        st.warning(
            f"Alcanzaste el límite de {max_messages_per_session} consultas por sesión de la demo."
        )
        st.stop()

    if elapsed < cooldown_seconds:
        wait_s = max(1, int(cooldown_seconds - elapsed) + 1)
        st.warning(f"Espera {wait_s} s antes de enviar otra consulta.")
        st.stop()

    prior_history = list(st.session_state["messages"])
    st.session_state["messages"].append({"role": "user", "content": prompt})

    try:
        with st.spinner("Consultando datos de la flota..."):
            response_text = run_assistant(prompt, prior_history)
        st.session_state["ai_last_request_ts"] = time.monotonic()
        st.session_state["ai_user_turns"] += 1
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
