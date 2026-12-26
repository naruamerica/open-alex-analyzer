"""ID & Password authentication gate for Streamlit Web App deployments."""

from __future__ import annotations

import hmac
import os
from typing import Optional

import streamlit as st


def _load_configured_users() -> dict[str, str]:
    """
    Load allowed {user_id: password} pairs from environment variables or Streamlit Secrets.

    Supports:
      1. Single account: APP_LOGIN_ID + APP_LOGIN_PASSWORD (env or st.secrets)
      2. Multi-user table in st.secrets:
           [auth_users]
           editor1 = "pass1"
           editor2 = "pass2"
    """
    users: dict[str, str] = {}

    # 1. Environment variables
    env_id = os.getenv("APP_LOGIN_ID", "").strip()
    env_pw = os.getenv("APP_LOGIN_PASSWORD", "").strip()
    if env_id and env_pw:
        users[env_id] = env_pw

    # 2. Streamlit Cloud Secrets (st.secrets)
    try:
        sec_id = str(st.secrets.get("APP_LOGIN_ID", "")).strip()
        sec_pw = str(st.secrets.get("APP_LOGIN_PASSWORD", "")).strip()
        if sec_id and sec_pw:
            users[sec_id] = sec_pw

        if "auth_users" in st.secrets:
            auth_table = st.secrets["auth_users"]
            for uid, pw in auth_table.items():
                u_s = str(uid).strip()
                p_s = str(pw).strip()
                if u_s and p_s:
                    users[u_s] = p_s
    except Exception:
        pass

    return users


def verify_credentials(
    user_id: str,
    password: str,
    configured_users: Optional[dict[str, str]] = None,
) -> bool:
    """Constant-time verification of user_id and password."""
    users = configured_users if configured_users is not None else _load_configured_users()
    uid = user_id.strip()
    if not uid or uid not in users:
        return False
    return hmac.compare_digest(users[uid], password)


def is_auth_enabled() -> bool:
    """Return True if at least one login account is configured."""
    return bool(_load_configured_users())


def require_login(lang: str = "ja") -> Optional[str]:
    """
    Enforce ID + Password login when credentials are configured.
    Returns the authenticated user_id (or None if auth is not configured locally).
    Calls st.stop() to block all app content until login succeeds.
    """
    users = _load_configured_users()
    if not users:
        return None

    if st.session_state.get("authenticated_user"):
        return str(st.session_state["authenticated_user"])

    # Render clean centered login card
    _, col_mid, _ = st.columns([1.2, 1.8, 1.2])
    with col_mid:
        st.markdown("<br><br>", unsafe_allow_html=True)
        with st.container(border=True):
            st.markdown("### Research Intelligence Platform")
            st.caption(
                "ログインが必要です（ID・パスワードを入力してください）"
                if lang == "ja"
                else "Sign in required (enter your ID and password)"
            )
            with st.form("rip_login_form"):
                uid_in = st.text_input("ログインID / User ID")
                pw_in = st.text_input("パスワード / Password", type="password")
                submitted = st.form_submit_button(
                    "ログイン / Sign In",
                    type="primary",
                    use_container_width=True,
                )

            if submitted:
                if verify_credentials(uid_in, pw_in, users):
                    st.session_state["authenticated_user"] = uid_in.strip()
                    st.rerun()
                else:
                    st.error(
                        "ID またはパスワードが正しくありません。"
                        if lang == "ja"
                        else "Invalid User ID or Password."
                    )

    st.stop()
    return None


def render_logout_sidebar_widget(user_id: Optional[str], lang: str = "ja") -> None:
    """Show logged-in user and Logout button in the sidebar when auth is active."""
    if not user_id:
        return
    st.caption(f"👤 {user_id}")
    if st.button(
        "ログアウト / Logout" if lang == "ja" else "Logout",
        key="rip_logout_btn",
        use_container_width=True,
    ):
        st.session_state.pop("authenticated_user", None)
        st.rerun()
