"""P3 quality tests: thread-safe i18n contextvars, RBAC isolation, and revoked node tokens."""

from __future__ import annotations

import threading
from collections.abc import Callable

from llmctl.config import AppConfig
from llmctl.i18n import get_lang, language_scope, set_lang, tr
from llmctl.users import (
    authenticate_node_token,
    authenticate_user_credentials,
    create_user,
    create_user_node_token,
    revoke_user_node_token,
    set_user_password,
)


def test_i18n_language_scope_is_thread_isolated() -> None:
    set_lang("en")
    results: dict[str, tuple[str, str]] = {}
    barrier = threading.Barrier(2)

    def _worker(tag: str, lang: str) -> None:
        with language_scope(lang):
            barrier.wait(timeout=5.0)
            results[tag] = (get_lang(), tr("Hola", "Hello"))

    t_es = threading.Thread(target=_worker, args=("es", "es"))
    t_en = threading.Thread(target=_worker, args=("en", "en"))
    t_es.start()
    t_en.start()
    t_es.join(timeout=5.0)
    t_en.join(timeout=5.0)

    assert results["es"] == ("es", "Hola")
    assert results["en"] == ("en", "Hello")
    assert get_lang() == "en"


def test_rbac_user_roles_passwords_and_node_token_revocation(
    app_config: AppConfig,
) -> None:
    admin = create_user(app_config, username="ana", display_name="Ana", role="admin")
    member = create_user(app_config, username="luis", display_name="Luis", role="member")
    assert admin.role == "admin"
    assert member.role == "member"

    set_user_password(app_config, member.id, "s3cr3t-pass")
    ok_user = authenticate_user_credentials(app_config, "luis", "s3cr3t-pass")
    assert ok_user is not None and ok_user.id == member.id
    assert authenticate_user_credentials(app_config, "luis", "wrong-pass") is None

    rec, raw_tok = create_user_node_token(app_config, member.id, label="laptop")
    authed = authenticate_node_token(app_config, raw_tok)
    assert authed == member.id

    assert revoke_user_node_token(app_config, member.id, str(rec["id"])) is True
    assert authenticate_node_token(app_config, raw_tok) is None


def test_make_app_config_fixture_isolates_directories(
    make_app_config: Callable[..., AppConfig],
) -> None:
    c1 = make_app_config("node_a")
    c2 = make_app_config("node_b")
    assert c1.config_file != c2.config_file
    assert c1.state_dir != c2.state_dir
