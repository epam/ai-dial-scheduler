from types import SimpleNamespace

import pytest

from src.lib.utils.target_hosts import (
    TargetRejection,
    TargetRejectionReason,
    check_target,
    describe_host,
    is_target_url_allowed,
    overrides_host,
    parse_host_entry,
    target_host,
)


def _settings(hosts: list[str], dial_url: str = "https://core.dial.local") -> SimpleNamespace:
    return SimpleNamespace(allowed_target_hosts=[parse_host_entry(h) for h in hosts], dial_url=dial_url)


class TestParseHostEntry:
    @pytest.mark.parametrize(
        ("entry", "expected"),
        [
            ("API.Example.com.", "api.example.com"),
            ("bücher.de", "xn--bcher-kva.de"),
            ("*.Trusted.ORG", "*.trusted.org"),
            ("[::0001]", "::1"),
            ("::1", "::1"),
            ("10.0.0.5", "10.0.0.5"),
            ("  api.example.com  ", "api.example.com"),
            ("localhost", "localhost"),
        ],
    )
    def test_normalises_valid_entries(self, entry, expected):
        assert parse_host_entry(entry) == expected

    @pytest.mark.parametrize(
        "entry",
        [
            "https://a.com",
            "a.com/path",
            "a.com:443",
            "*",
            "api.*.com",
            "*a.com",
            "a..com",
            "*.10.0.0.1",
            "-a.com",
            "a-.com",
            "user@a.com",
            "a b.com",
            f"{'a' * 64}.com",
            "",
            ".a.com",
            "*.",
            "a_b.com",
            "[a.com]",
        ],
    )
    def test_rejects_invalid_entries(self, entry):
        with pytest.raises(ValueError):
            parse_host_entry(entry)

    def test_accepts_63_character_label(self):
        label = "a" * 63
        assert parse_host_entry(f"{label}.com") == f"{label}.com"


class TestTargetHost:
    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            ("https://API.EXAMPLE.COM.:8443/x", "api.example.com"),
            ("http://[::1]:80/", "::1"),
            ("http://[0:0:0:0:0:0:0:1]/", "::1"),
            ("https://bücher.de/", "xn--bcher-kva.de"),
            ("http://10.0.0.5:9000/y", "10.0.0.5"),
        ],
    )
    def test_extracts_normalised_host(self, url, expected):
        assert target_host(url) == expected


class TestIsTargetUrlAllowed:
    @pytest.mark.parametrize(
        ("url", "allowed"),
        [
            ("https://api.example.com/hook", True),
            ("https://API.EXAMPLE.COM.:8443/hook", True),
            ("https://other.example.com/hook", False),
            ("https://svc.trusted.org/x", True),
            ("https://a.b.trusted.org/x", True),
            ("https://trusted.org/x", False),
            ("https://nottrusted.org/x", False),
            ("https://trusted.org.evil.net/x", False),
            ("https://core.dial.local/openai/", True),
            ("https://core.dial.local:8080/openai/", False),
            ("http://169.254.169.254/latest", False),
        ],
    )
    def test_matching_table(self, url, allowed):
        settings = _settings(["api.example.com", "*.trusted.org"])

        assert is_target_url_allowed(url, settings) is allowed

    def test_empty_allowlist_allows_everything(self):
        assert is_target_url_allowed("http://169.254.169.254/latest", _settings([])) is True

    def test_ip_entry_matches_canonical_forms(self):
        settings = _settings(["::1", "10.0.0.5"])

        assert is_target_url_allowed("http://[0:0:0:0:0:0:0:1]/", settings) is True
        assert is_target_url_allowed("http://10.0.0.5:8080/", settings) is True
        assert is_target_url_allowed("http://10.0.0.6/", settings) is False

    def test_wildcard_never_matches_ip_host(self):
        settings = _settings(["*.trusted.org", "*.example"])

        assert is_target_url_allowed("http://10.0.0.1/", settings) is False
        assert is_target_url_allowed("http://[::1]/", settings) is False

    def test_dial_origin_allowed_regardless_of_path(self):
        settings = _settings(["api.example.com"], dial_url="https://core.dial.local/some/path")

        assert is_target_url_allowed("https://core.dial.local/openai/", settings) is True
        assert is_target_url_allowed("https://CORE.DIAL.LOCAL.:443/x", settings) is True

    @pytest.mark.parametrize(
        "url",
        [
            "https://core.dial.local:8080/openai/",
            "http://core.dial.local/x",
            "http://core.dial.local:443/x",
        ],
    )
    def test_dial_exemption_requires_same_scheme_and_port(self, url):
        settings = _settings(["api.example.com"], dial_url="https://core.dial.local")

        assert is_target_url_allowed(url, settings) is False

    def test_dial_exemption_with_explicit_port(self):
        settings = _settings(["api.example.com"], dial_url="http://core:8080")

        assert is_target_url_allowed("http://core:8080/openai/", settings) is True
        assert is_target_url_allowed("http://core:9464/metrics", settings) is False

    def test_dial_host_listed_explicitly_allows_any_port(self):
        settings = _settings(["core.dial.local"], dial_url="https://core.dial.local")

        assert is_target_url_allowed("http://core.dial.local:9464/metrics", settings) is True

    def test_internationalised_entry_matches_unicode_url(self):
        settings = _settings(["bücher.de"])

        assert is_target_url_allowed("https://BÜCHER.de/x", settings) is True


class TestHardening:
    """Review findings M1, M2, m1, n1, n2."""

    @pytest.mark.parametrize("entry", ["*.0.0.1", "256.1.1.1", "1.2.3", "fe80::1%eth0", "a\\b.com", "a%2e.com"])
    def test_rejects_ip_like_and_escaped_entries(self, entry):
        with pytest.raises(ValueError):
            parse_host_entry(entry)

    @pytest.mark.parametrize("url", ["https://\u2603.net/x", "https://\u200bapi.example.com/x"])
    def test_target_host_raises_value_error_on_unparseable_host(self, url):
        with pytest.raises(ValueError):
            target_host(url)

    @pytest.mark.parametrize(
        "url",
        ["https://\u2603.net/x", "http://0x7f.0.0.1/", "http://127.1/", "http://a_b.trusted.org/", "http://1.2.3/"],
    )
    def test_unparseable_or_non_dns_hosts_are_blocked(self, url):
        assert is_target_url_allowed(url, _settings(["*.trusted.org", "*.example.com"])) is False

    def test_unparseable_host_allowed_when_allowlist_empty(self):
        assert is_target_url_allowed("https://\u2603.net/x", _settings([])) is True

    @pytest.mark.parametrize(
        ("headers", "expected"),
        [({"Host": "internal.svc"}, True), ({"hOsT": "x"}, True), ({"X-Host": "x"}, False), ({}, False)],
    )
    def test_overrides_host(self, headers, expected):
        assert overrides_host(headers) is expected

    def test_describe_host_falls_back_for_unparseable_url(self):
        assert describe_host("https://API.example.com/x") == "api.example.com"
        assert describe_host("https://\u2603.net/x") == "\u2603.net"


class TestRound2Hardening:
    """Review findings m2, m3."""

    @pytest.mark.parametrize("entry", ["0x7f000001", "*.0.0.0x1", "*.0x1", "a.0X1F", "a.0x"])
    def test_rejects_hex_numeric_last_label(self, entry):
        with pytest.raises(ValueError):
            parse_host_entry(entry)

    def test_hex_numeric_host_is_blocked(self):
        settings = _settings(["*.example.com"])

        assert is_target_url_allowed("http://127.0.0.0x1/", settings) is False
        assert is_target_url_allowed("http://0x7f000001/", settings) is False

    def test_hex_looking_label_that_is_not_last_is_fine(self):
        assert parse_host_entry("0xcafe.example.com") == "0xcafe.example.com"

    def test_describe_host_never_raises(self):
        assert isinstance(describe_host("https://a\uff03@\u2603.net/"), str)


def _properties(url: str, headers: dict[str, str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(target_url=url, extra_headers=headers or {})


class TestCheckTarget:
    def test_allowed_target_returns_none(self):
        assert check_target(_properties("https://api.example.com/x"), _settings(["api.example.com"])) is None

    def test_host_not_allowed(self):
        rejection = check_target(_properties("https://EVIL.com/x"), _settings(["api.example.com"]))

        assert rejection == TargetRejection(TargetRejectionReason.HOST_NOT_ALLOWED, "evil.com")

    def test_host_not_allowed_takes_precedence_over_host_header(self):
        rejection = check_target(_properties("https://evil.com/x", {"Host": "a"}), _settings(["api.example.com"]))

        assert rejection is not None
        assert rejection.reason is TargetRejectionReason.HOST_NOT_ALLOWED

    def test_host_header_override_rejected_with_allowlist(self):
        rejection = check_target(
            _properties("https://api.example.com/x", {"host": "internal.svc"}), _settings(["api.example.com"])
        )

        assert rejection == TargetRejection(TargetRejectionReason.HOST_HEADER_OVERRIDE, "api.example.com")

    def test_empty_allowlist_allows_everything(self):
        assert check_target(_properties("https://\u2603.net/x", {"Host": "internal.svc"}), _settings([])) is None
