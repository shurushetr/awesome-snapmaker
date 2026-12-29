"""Unit, regression, and negative security tests for `.github/scripts/url_utils.py`."""

from __future__ import annotations

import pytest

from url_utils import (
    EXECUTABLE_EXTENSIONS,
    clean_tracking_params,
    is_executable_url,
    normalize_url,
    validate_public_url,
)


def test_normalize_url_preserves_youtube_video_and_playlist_case():
    u1 = normalize_url("https://www.youtube.com/watch?v=AbCdEf12345&si=trackme&feature=share")
    u2 = normalize_url("https://www.youtube.com/watch?v=abcdef12345")
    assert u1 == "https://youtube.com/watch?v=AbCdEf12345"
    assert u2 == "https://youtube.com/watch?v=abcdef12345"
    assert u1 != u2

    pl = normalize_url("https://YOUTUBE.COM/playlist?list=PLxYzAbC123&pp=track")
    assert pl == "https://youtube.com/playlist?list=PLxYzAbC123"


def test_normalize_url_unifies_youtube_mobile_shortlink_and_shorts():
    canonical = "https://youtube.com/watch?v=XyZ98765432"
    assert normalize_url("https://youtu.be/XyZ98765432?si=abc") == canonical
    assert normalize_url("http://m.youtube.com/watch?v=XyZ98765432&feature=youtu.be") == canonical
    assert normalize_url("https://www.youtube.com/shorts/XyZ98765432/?feature=share") == canonical
    assert normalize_url("https://m.youtube.com/shorts/XyZ98765432") == canonical


def test_normalize_url_strips_only_tracking_params_and_preserves_path_case():
    u_a = normalize_url("http://WWW.Example.COM/Docs/Item?id=42&utm_source=x&ref=gh&fbclid=1&gclid=2&si=3&feature=4&pp=5")
    u_b = normalize_url("https://example.com/Docs/Item/?id=42")
    u_c = normalize_url("https://example.com/Docs/Item?id=99")
    assert u_a == "https://example.com/Docs/Item?id=42"
    assert u_a == u_b
    assert u_a != u_c


def test_clean_tracking_params_preserves_fragment_and_case():
    cleaned = clean_tracking_params(
        "https://Example.COM/Repo/Tree?tab=readme&ref=gh-awesome-snapmaker&utm_medium=web#Install"
    )
    assert cleaned == "https://example.com/Repo/Tree?tab=readme#Install"


def test_normalize_url_rejects_non_http_schemes_and_na():
    assert normalize_url("javascript:alert(1)") == ""
    assert normalize_url("ftp://example.com/file") == ""
    assert normalize_url("n/a") == ""


@pytest.mark.parametrize(
    "good_url",
    [
        "https://github.com/shurushetr/awesome-snapmaker",
        "https://snapmaker.com",
        "http://forum.snapmaker.com/t/awesome-snapmaker-list/31346",
        "https://example.org/files/model.stl?download=1",
        "https://example.com/path/guide.pdf",
    ],
)
def test_validate_public_url_accepts_valid_public_urls(good_url):
    ok, reason = validate_public_url(good_url)
    assert ok is True, reason
    assert reason == ""


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "n/a",
        "snapmaker.com",
        "javascript:alert(1)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "file:///etc/passwd",
        "ftp://example.com/file.zip",
        "vbscript:msgbox(1)",
        "https://user:pass@example.com/resource",
        "https://token@example.com/resource",
        "https://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "https://[::1]/secret",
        "https://[::ffff:127.0.0.1]/secret",
        "https://2130706433/",
        "https://0x7f000001/",
        "https://0177.0.0.1/",
        "http://localhost/api",
        "http://localhost./api",
        "https://sub.localhost/api",
        "https://" + ".".join(["printer", "local"]) + "/status",
        "https://" + ".".join(["service", "internal"]) + "/api",
        "https://" + ".".join(["nas", "lan"]) + "/share",
        "https://intranet/page",
        "https://example.com/has space",
        "https://example.com:99999/badport",
        "https://[invalid",
        "https://foo]/bar",
        "https://example.com/" + "a" * 2100,
    ],
)
def test_validate_public_url_rejects_unsafe_urls(bad_url):
    ok, reason = validate_public_url(bad_url)
    assert ok is False
    assert reason


def test_validate_public_url_rejects_rfc1918_ips():
    for octets in (["10", "0", "0", "1"], ["192", "168", "1", "5"], ["172", "16", "0", "1"]):
        ip_url = "https://" + ".".join(octets) + "/panel"
        ok, _ = validate_public_url(ip_url)
        assert ok is False


@pytest.mark.parametrize("ext", EXECUTABLE_EXTENSIONS)
def test_validate_public_url_blocks_all_executable_extensions_and_bypasses(ext):
    variants = [
        f"https://example.com/downloads/tool{ext}",
        f"https://example.com/downloads/tool{ext.upper()}",
        f"https://example.com/downloads/tool{ext}/",
        f"https://example.com/downloads/tool{ext}?dl=1",
        f"https://example.com/downloads/tool%2e{ext.lstrip('.')}",
    ]
    for url in variants:
        assert is_executable_url(url) is True, url
        ok, _ = validate_public_url(url)
        assert ok is False, url


def test_is_executable_url_does_not_false_positive_on_dot_com_domain():
    assert is_executable_url("https://snapmaker.com") is False
    assert is_executable_url("https://snapmaker.com/") is False
    assert is_executable_url("snapmaker.com") is False
    assert is_executable_url("https://example.com/evil.com") is True
