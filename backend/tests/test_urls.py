import pytest

from app.core.urls import UrlSafetyError, normalize_url, validate_url


def test_normalize_url_adds_https_and_removes_fragment() -> None:
    assert normalize_url("example.com/path#section") == "https://example.com/path"
    assert normalize_url(" http://example.com ") == "http://example.com/"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "https://user:pass@example.com",
        "https://example.com:99999",
    ],
)
def test_normalize_url_rejects_unsafe_shapes(value: str) -> None:
    with pytest.raises(UrlSafetyError):
        normalize_url(value)


@pytest.mark.asyncio
async def test_validate_url_blocks_private_networks() -> None:
    with pytest.raises(UrlSafetyError):
        await validate_url("http://127.0.0.1:8000")
    with pytest.raises(UrlSafetyError):
        await validate_url("http://localhost:8000")
    with pytest.raises(UrlSafetyError):
        await validate_url("http://[::1]/")


@pytest.mark.asyncio
async def test_validate_url_allows_private_only_when_explicitly_enabled() -> None:
    value = await validate_url("http://127.0.0.1:8765", allow_private=True)
    assert value == "http://127.0.0.1:8765/"
