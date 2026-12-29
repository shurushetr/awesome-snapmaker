"""URL normalization and strict public-URL validation helpers.

Provides:
- `normalize_url(url)`: deduplication key preserving case-sensitive paths and
  YouTube IDs, stripping only tracking query parameters, normalizing
  `m.youtube.com` / `youtu.be` / `/shorts/`, and collapsing `http` -> `https`.
- `clean_tracking_params(url)`: removes tracking query parameters from a URL
  while keeping its canonical path, case, meaningful query params, and fragment.
- `is_executable_url(url)`: detects direct links to executable/installer files
  even with trailing slashes, URL-encoded dots, or query parameters.
- `validate_public_url(url)`: syntactic allow-list validator accepting only
  public `https://` or `http://` URLs with zero outbound network calls.
"""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import parse_qsl, unquote, urlencode, urlparse, urlunparse

MAX_URL_LENGTH = 2048

TRACKING_PARAM_NAMES: frozenset[str] = frozenset(
    {"ref", "fbclid", "gclid", "si", "feature", "pp"}
)
TRACKING_PARAM_PREFIXES: tuple[str, ...] = ("utm_",)

EXECUTABLE_EXTENSIONS: tuple[str, ...] = (
    ".exe",
    ".msi",
    ".bat",
    ".cmd",
    ".com",
    ".scr",
    ".pif",
    ".vbs",
    ".js",
    ".ps1",
    ".sh",
    ".jar",
    ".dmg",
    ".pkg",
    ".apk",
    ".deb",
    ".rpm",
    ".appimage",
    ".iso",
)

FORBIDDEN_HOST_SUFFIXES: tuple[str, ...] = (
    ".localhost",
    ".local",
    ".internal",
    ".lan",
    ".home.arpa",
)

_SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*):")
_CONTROL_OR_WS_RE = re.compile(r"[\x00-\x20\x7f]")
_SINGLE_NUM_HOST_RE = re.compile(r"^(?:0x[0-9a-f]+|[0-9]+)$", re.IGNORECASE)
_NUM_OCTET_RE = re.compile(r"^(?:0x[0-9a-f]+|0[0-7]+|[0-9]+)$", re.IGNORECASE)


def _is_tracking_param(key: str) -> bool:
    lowered = key.lower()
    return lowered in TRACKING_PARAM_NAMES or lowered.startswith(TRACKING_PARAM_PREFIXES)


def _is_ip_literal(host: str) -> bool:
    """Return True if host is an IPv4, IPv6, decimal, hex, or octal IP literal."""
    candidate = host.strip("[]")
    if not candidate:
        return True
    try:
        ipaddress.ip_address(candidate)
        return True
    except ValueError:
        pass

    if _SINGLE_NUM_HOST_RE.fullmatch(candidate):
        return True

    parts = [p for p in candidate.split(".") if p != ""]
    return bool(parts) and all(_NUM_OCTET_RE.fullmatch(p) for p in parts)


def _format_netloc(host: str, port: int | None, scheme: str) -> str:
    if port is None:
        return host
    if (scheme == "https" and port == 443) or (scheme == "http" and port == 80):
        return host
    return f"{host}:{port}"


def is_executable_url(url: str) -> bool:
    """Return True if a valid HTTP(S) URL points directly to an executable file."""
    if not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned:
        return False

    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return False

    # Decode percent-encoding (e.g. %2eexe) and strip trailing slashes before checking.
    decoded_path = unquote(parsed.path).rstrip("/").lower()
    if not decoded_path:
        return False
    return decoded_path.endswith(EXECUTABLE_EXTENSIONS)


def validate_public_url(url: str) -> tuple[bool, str]:
    """Validate that `url` is a safe public `https://` or `http://` URL.

    Rejects non-HTTP(S) schemes, embedded credentials (`user:pass@`), IP literals
    (IPv4/IPv6/decimal/hex/octal), localhost/private suffixes, and executable
    file extensions even with trailing slashes or query parameters.
    """
    if not isinstance(url, str):
        return False, "URL must be a string"

    cleaned = url.strip()
    if not cleaned:
        return False, "URL is empty"
    if len(cleaned) > MAX_URL_LENGTH:
        return False, f"URL exceeds maximum length of {MAX_URL_LENGTH} characters"
    if _CONTROL_OR_WS_RE.search(cleaned):
        return False, "URL contains whitespace or control characters"

    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return False, "URL contains malformed authority or IPv6 brackets"
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        return False, f"URL scheme '{scheme or 'missing'}' is not allowed; use https:// or http://"

    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False, "URLs with embedded credentials (user:pass@) are not allowed"

    try:
        _ = parsed.port
    except ValueError:
        return False, "URL contains an invalid port"

    raw_host = parsed.hostname or ""
    if not raw_host or "\\" in parsed.netloc:
        return False, "URL is missing a valid hostname"

    host = raw_host.lower().rstrip(".")
    if not host or "." not in host:
        return False, f"Host '{raw_host}' must be a fully qualified public domain"

    if host == "localhost" or host.endswith(FORBIDDEN_HOST_SUFFIXES):
        return False, f"Host '{raw_host}' is a local or internal domain"

    if _is_ip_literal(host):
        return False, f"IP literal host '{raw_host}' is not allowed"

    if is_executable_url(cleaned):
        return False, "Direct links to executable or installer files are not allowed"

    return True, ""


def clean_tracking_params(url: str) -> str:
    """Strip tracking query parameters while preserving case-sensitive paths and params."""
    if not isinstance(url, str) or not url.strip():
        return ""

    cleaned = url.strip()
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return cleaned
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.hostname:
        return cleaned

    try:
        port = parsed.port
    except ValueError:
        return cleaned

    netloc = _format_netloc(parsed.hostname.lower(), port, scheme)
    filtered_qs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not _is_tracking_param(k)
    ]
    new_query = urlencode(filtered_qs, doseq=True)
    return urlunparse((scheme, netloc, parsed.path, "", new_query, parsed.fragment))


def normalize_url(url: str) -> str:
    """Normalize a URL into a deterministic deduplication key.

    Lowercases ONLY scheme and host (preserving case-sensitive paths and YouTube
    video/playlist IDs), normalizes `http` -> `https`, strips `www.`, normalizes
    `m.youtube.com`, `youtu.be/<id>`, and `/shorts/<id>`, and strips ONLY
    tracking query parameters (`utm_*`, `ref`, `fbclid`, `gclid`, `si`,
    `feature`, `pp`).
    """
    if not isinstance(url, str):
        return ""
    raw = url.strip()
    if not raw or _CONTROL_OR_WS_RE.search(raw):
        return ""

    scheme_match = _SCHEME_RE.match(raw)
    if scheme_match:
        scheme = scheme_match.group(1).lower()
        if scheme not in ("http", "https"):
            return ""
        candidate = raw
    else:
        # Handle legacy scheme-less URLs cleanly; reject non-domain placeholders like 'n/a'.
        if "." not in raw.split("/", 1)[0]:
            return ""
        candidate = f"https://{raw}"

    try:
        parsed = urlparse(candidate)
    except ValueError:
        return ""
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return ""

    try:
        port = parsed.port
    except ValueError:
        return ""

    if host.startswith("www."):
        host = host[4:]
    if host == "m.youtube.com":
        host = "youtube.com"

    path = parsed.path
    query_pairs = parse_qsl(parsed.query, keep_blank_values=False)

    if host in ("youtube.com", "youtu.be"):
        # Preserve exact case of video/playlist IDs while matching param names case-insensitively.
        yt_params: dict[str, str] = {}
        for k, v in query_pairs:
            kl = k.lower()
            if kl in ("v", "list") and kl not in yt_params and v:
                yt_params[kl] = v

        if host == "youtu.be":
            segments = [seg for seg in path.split("/") if seg]
            host = "youtube.com"
            if segments:
                path = "/watch"
                yt_params.setdefault("v", segments[0])
            ordered = [(k, yt_params[k]) for k in ("v", "list") if k in yt_params]
            query_string = urlencode(ordered)
        elif path.lower().startswith("/shorts/"):
            segments = [seg for seg in path.split("/") if seg]
            if len(segments) >= 2:
                path = "/watch"
                yt_params.setdefault("v", segments[1])
            ordered = [(k, yt_params[k]) for k in ("v", "list") if k in yt_params]
            query_string = urlencode(ordered)
        elif path.lower() in ("/watch", "/playlist"):
            path = path.lower()
            ordered = [(k, yt_params[k]) for k in ("v", "list") if k in yt_params]
            query_string = urlencode(ordered)
        else:
            filtered = sorted(
                (k, v) for k, v in query_pairs if not _is_tracking_param(k)
            )
            query_string = urlencode(filtered)
            path = path.rstrip("/")
    else:
        filtered = sorted(
            (k, v) for k, v in query_pairs if not _is_tracking_param(k)
        )
        query_string = urlencode(filtered)
        path = path.rstrip("/")

    netloc = _format_netloc(host, port, "https")
    core_url = urlunparse(("https", netloc, path, "", query_string, ""))
    return core_url.rstrip("/") if not query_string else core_url
