"""AGPL-3.0, article 13 : chaque utilisateur peut obtenir le source de la version qui tourne."""

import uuid

from aiffel.channels.base import InboundKind, InboundMessage
from aiffel.channels.dispatcher import Caller
from aiffel.channels.handlers import Handlers, help_text
from aiffel.source import DEFAULT_SOURCE_URL, source_url


def test_source_url_defaults_to_the_ekylibre_repository() -> None:
    assert source_url() == DEFAULT_SOURCE_URL


def test_source_url_points_to_the_deployed_commit_on_a_known_forge() -> None:
    url = source_url("https://codeberg.org/ferme/aiffel/", "a1b2c3d4e5f6a7b8")
    assert url == "https://codeberg.org/ferme/aiffel/tree/a1b2c3d4e5f6"


def test_other_addresses_are_kept_as_given() -> None:
    url = "https://exemple.org/sources/aiffel.tar.gz"
    assert source_url(url, "a1b2c3d") == url
    assert source_url("https://github.com/ekylibre/aiffel", "pas-un-commit") == DEFAULT_SOURCE_URL


def test_help_lists_the_source_command() -> None:
    assert "/source" in help_text()


async def test_source_is_answered_even_without_a_paired_farm() -> None:
    handlers = Handlers(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        "https://app.aiffel.org",
        source_url="https://exemple.org/aiffel",
    )
    caller = Caller(identity_id=uuid.uuid4(), user_id=None)
    message = InboundMessage(
        channel="telegram",
        external_user_id="1",
        external_chat_id="1",
        kind=InboundKind.COMMAND,
        command="source",
    )
    replies = await handlers.unpaired(caller, message)
    assert len(replies) == 1
    assert "AGPL-3.0-only" in replies[0].text and "https://exemple.org/aiffel" in replies[0].text


def test_web_source_redirects_to_the_configured_repository() -> None:
    from fastapi.testclient import TestClient

    from aiffel.app.main import create_app
    from aiffel.settings import Settings

    app = create_app(Settings(source_url="https://codeberg.org/ferme/aiffel", commit="a1b2c3d"))
    response = TestClient(app).get("/source", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "https://codeberg.org/ferme/aiffel/tree/a1b2c3d"
