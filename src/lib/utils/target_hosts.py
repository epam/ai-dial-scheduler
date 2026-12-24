"""Target host allowlist: entry normalisation and the allow decision for schedule target URLs.

Hosts are compared exactly as httpx (the transport of every executor) encodes them, so the host
that is checked is the host that is contacted. No DNS resolution is performed, so anything a
resolver could read differently from a plain DNS name (numeric shorthands such as ``127.1`` or
``0x7f.0.0.1``, escapes, unparseable names) fails closed.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
import ipaddress
import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx
import idna


if TYPE_CHECKING:
    from src.lib.schemas.schedule import ScheduleProperties
    from src.lib.settings import Settings

_WILDCARD_PREFIX = "*."
_HOST_HEADER = "host"
_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
# WHATWG URL "ends in a number": resolvers read such a name as an IPv4 address.
_NUMERIC_LABEL_RE = re.compile(r"^([0-9]+|0x[0-9a-f]*)$", re.IGNORECASE)
_FORBIDDEN_FRAGMENTS = ("://", "/", "@", "%", "\\")
_DEFAULT_PORTS = {"http": 80, "https": 443}


class TargetRejectionReason(StrEnum):
    """Why ``ALLOWED_TARGET_HOSTS`` rejects a schedule target."""

    HOST_NOT_ALLOWED = "host_not_allowed"
    HOST_HEADER_OVERRIDE = "host_header_override"


@dataclass(frozen=True)
class TargetRejection:
    """A schedule target rejected by ``ALLOWED_TARGET_HOSTS``.

    Attributes:
        reason: The rule that rejected the target.
        host: The target host for messages and logs (see ``describe_host``).
    """

    reason: TargetRejectionReason
    host: str


def _canonical_ip(host: str) -> str | None:
    """Return the canonical text of an IP literal (brackets allowed), or ``None`` if ``host`` is not one."""
    candidate = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def _is_dns_name(host: str) -> bool:
    """Whether ``host`` is a plain ASCII DNS name that no resolver could read as an IP address."""
    labels = host.split(".")
    return all(_LABEL_RE.fullmatch(label) for label in labels) and not _NUMERIC_LABEL_RE.fullmatch(labels[-1])


def _normalise_domain(domain: str) -> str:
    """IDNA-encode and validate a DNS name the way httpx does; raises ``ValueError`` on a malformed name."""
    domain = domain.removesuffix(".")
    try:
        encoded = idna.encode(domain.lower()).decode("ascii")
    except idna.IDNAError as exc:
        raise ValueError(f"not a valid host name ({exc})") from exc
    if not _is_dns_name(encoded):
        raise ValueError(
            "labels must be 1-63 characters of a-z, 0-9 or '-', not starting or ending with '-', "
            "and the last label must not be numeric (use a valid IP address instead)"
        )
    return encoded


def parse_host_entry(entry: str) -> str:
    """Validate and normalise one ``ALLOWED_TARGET_HOSTS`` entry.

    Args:
        entry: An exact host (``api.example.com``), an IP literal (``10.0.0.5``, ``[::1]``) or a
            leading wildcard (``*.example.com``).

    Returns:
        The normalised entry: lower-case ASCII (IDNA) without a trailing dot, ``*.`` followed by
        such a domain, or the canonical IP text without brackets.

    Raises:
        ValueError: If the entry contains a scheme, path, port, userinfo, escape, zone id or
            whitespace, uses ``*`` anywhere other than a leading ``*.``, applies a wildcard to an
            IP, looks like an invalid IP address, or has invalid labels.
    """
    value = entry.strip()
    if not value:
        raise ValueError("entry is empty")
    if any(fragment in value for fragment in _FORBIDDEN_FRAGMENTS) or any(char.isspace() for char in value):
        raise ValueError("expected a bare host without scheme, path, userinfo, escapes or whitespace")

    ip = _canonical_ip(value)
    if ip is not None:
        return ip

    is_wildcard = value.startswith(_WILDCARD_PREFIX)
    domain = value.removeprefix(_WILDCARD_PREFIX) if is_wildcard else value
    if "*" in domain:
        raise ValueError("'*' is only allowed as a leading '*.' label")
    if ":" in domain or "[" in domain or "]" in domain:
        raise ValueError("ports are not allowed")
    normalised = _normalise_domain(domain)
    return f"{_WILDCARD_PREFIX}{normalised}" if is_wildcard else normalised


def target_host(url: str) -> str:
    """Return the normalised host of ``url`` as the HTTP transport will contact it.

    Args:
        url: An absolute HTTP(S) URL.

    Returns:
        The lower-case, IDNA-encoded host without a trailing dot; IP literals in canonical form
        without brackets.

    Raises:
        ValueError: If the transport cannot parse the URL (for example an invalid IDNA host).
    """
    try:
        raw_host = httpx.URL(url).raw_host
    except httpx.InvalidURL as exc:
        raise ValueError(str(exc)) from exc
    host = raw_host.decode("ascii").lower().removesuffix(".")
    return _canonical_ip(host) or host


def _origin(url: str) -> tuple[str, str, int | None]:
    """Return ``(scheme, host, effective port)`` of ``url``; raises ``ValueError`` like ``target_host``."""
    host = target_host(url)
    parsed = httpx.URL(url)
    return parsed.scheme, host, parsed.port or _DEFAULT_PORTS.get(parsed.scheme)


def describe_host(url: str) -> str:
    """Return the host of ``url`` for error messages, even when the transport cannot parse it.

    Args:
        url: The target URL.

    Returns:
        ``target_host(url)``, else the host as written, else an empty string; never raises.
    """
    try:
        return target_host(url)
    except ValueError:
        pass
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def overrides_host(headers: Mapping[str, str]) -> bool:
    """Whether ``headers`` set ``Host``, which would route a call to a host other than the URL's.

    Args:
        headers: A schedule's ``extra_headers``.

    Returns:
        ``True`` when a ``Host`` header is present in any letter case.
    """
    return any(name.lower() == _HOST_HEADER for name in headers)


def is_target_url_allowed(url: str, settings: Settings) -> bool:
    """Decide whether a schedule may call ``url`` under the configured allowlist.

    Args:
        url: The resolved target URL of a schedule.
        settings: Provides ``allowed_target_hosts`` (normalised entries) and ``dial_url``.

    Returns:
        ``True`` when the allowlist is empty, the URL has the ``DIAL_URL`` origin (scheme, host and
        effective port), or the host matches an exact entry or a ``*.`` wildcard entry (subdomains
        only, never the apex or an IP); regular entries allow any port.
        An unparseable host, or one that is neither an IP literal nor a plain DNS name, is never
        allowed by a non-empty allowlist.
    """
    entries = settings.allowed_target_hosts
    if not entries:
        return True
    try:
        host = target_host(url)
        if _origin(url) == _origin(settings.dial_url):
            return True
    except ValueError:
        return False
    if _canonical_ip(host) is not None:
        return host in entries
    if not _is_dns_name(host):
        return False
    if host in entries:
        return True
    return any(
        host.endswith("." + entry.removeprefix(_WILDCARD_PREFIX))
        for entry in entries
        if entry.startswith(_WILDCARD_PREFIX)
    )


def check_target(properties: ScheduleProperties, settings: Settings) -> TargetRejection | None:
    """Apply every ``ALLOWED_TARGET_HOSTS`` rule to a schedule target.

    The single source of the rules for both the API (create/update) and the worker (run time).
    A ``Host`` header override is rejected while an allowlist is set, since it would route the
    call to a host other than the checked one.

    Args:
        properties: The schedule properties; ``target_url`` and ``extra_headers`` are checked.
        settings: Provides ``allowed_target_hosts`` and ``dial_url``.

    Returns:
        ``None`` when the target is allowed, else the rejection. With an empty allowlist no
        host parsing is done.
    """
    url = properties.target_url
    if not is_target_url_allowed(url, settings):
        return TargetRejection(TargetRejectionReason.HOST_NOT_ALLOWED, describe_host(url))
    if settings.allowed_target_hosts and overrides_host(properties.extra_headers):
        return TargetRejection(TargetRejectionReason.HOST_HEADER_OVERRIDE, describe_host(url))
    return None
