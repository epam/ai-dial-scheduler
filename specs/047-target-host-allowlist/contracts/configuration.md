# Contract: `ALLOWED_TARGET_HOSTS` configuration

Applies to both the **API** and **worker** deployments. Set the same value on both: the API enforces the allowlist on create/update and on-demand runs, and the worker enforces it on scheduled runs.

| Variable | Default | Required | Description |
|----------|---------|----------|-------------|
| `ALLOWED_TARGET_HOSTS` | empty | No | Hosts that schedule targets may call. Given as a comma-separated list or a JSON array of exact hosts (`api.example.com`, `10.0.0.5`, `[::1]`) and leading wildcards (`*.example.com`, which matches any subdomain but not `example.com` itself). Empty means any host is allowed. The `DIAL_URL` origin (scheme, host and port) is always allowed. Entries match the host only, ignoring case, port, scheme, and a trailing dot, and does not resolve DNS. A malformed entry stops the service at startup. |

## Examples

```bash
# Feature off (default)
ALLOWED_TARGET_HOSTS=

# Comma-separated
ALLOWED_TARGET_HOSTS=api.example.com, *.trusted.org, 10.0.0.5

# JSON array (same format as USER_ID_PATH_LIST)
ALLOWED_TARGET_HOSTS=["api.example.com", "*.trusted.org"]
```

## Matching table (allowlist `api.example.com, *.trusted.org`; `DIAL_URL=https://core.dial.local`)

| Target URL | Result |
|------------|--------|
| `https://api.example.com/hook` | allowed |
| `https://API.EXAMPLE.COM.:8443/hook` | allowed |
| `https://other.example.com/hook` | blocked |
| `https://svc.trusted.org/x` | allowed |
| `https://a.b.trusted.org/x` | allowed |
| `https://trusted.org/x` | blocked |
| `https://nottrusted.org/x` | blocked |
| `https://trusted.org.evil.net/x` | blocked |
| `https://core.dial.local/openai/` | allowed (DIAL origin) |
| `https://core.dial.local:8080/openai/` | blocked (DIAL host, other port) |
| `http://169.254.169.254/latest` | blocked |

Hosts that are neither IP literals nor plain DNS names, or whose last label is numeric (`http://127.1/`, `http://0x7f.0.0.1/`, `http://127.0.0.0x1/`), are always blocked by a non-empty allowlist; use canonical IP entries instead. A `Host` header override in `extra_headers` is not allowed while the list is non-empty.

## Invalid entries (the service refuses to start)

`https://a.com`, `a.com/path`, `a.com:443`, `*`, `api.*.com`, `*a.com`, `a..com`, `*.10.0.0.1`, `-a.com`, `user@a.com`, `256.1.1.1`, `1.2.3`, `0x7f000001`, `*.0x1`, `fe80::1%eth0`
