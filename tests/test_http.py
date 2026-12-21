"""TLS trust for Decky's bundled Python.

Regression: on a ROG Ally X with Bazzite, every request to api.anthropic.com
failed with "[SSL: CERTIFICATE_VERIFY_FAILED]". Decky's bundled OpenSSL looks
for root certificates where it was built; Fedora-style systems keep them in
/etc/pki/tls/certs/ca-bundle.crt, so the default store came up empty.

These tests simulate that empty store and check that the system bundle is
found and loaded.
"""

import os
import ssl

import pytest

from decky_llm import http

# A real CA bundle to load. Present on the CI runner (Ubuntu) and most Linux.
SYSTEM_BUNDLE = next(
    (path for path in http.CA_BUNDLE_CANDIDATES if os.path.isfile(path)), None
)
needs_bundle = pytest.mark.skipif(SYSTEM_BUNDLE is None, reason="no system CA bundle here")


@pytest.fixture
def empty_default_store(monkeypatch):
    """Make ssl.create_default_context() return a context with no roots,
    the way Decky's bundled Python does on Bazzite."""
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)

    def empty():
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED
        return context

    monkeypatch.setattr(http.ssl, "create_default_context", empty)


def ca_count(context):
    return context.cert_store_stats()["x509_ca"]


@needs_bundle
def test_an_empty_store_gets_the_first_system_bundle_that_exists(empty_default_store, tmp_path):
    missing = str(tmp_path / "nope.crt")
    context = http.default_context([missing, SYSTEM_BUNDLE])
    assert ca_count(context) > 0
    assert context.verify_mode == ssl.CERT_REQUIRED, "verification stays on"


@needs_bundle
def test_ssl_cert_file_wins(empty_default_store, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", SYSTEM_BUNDLE)
    assert ca_count(http.default_context([])) > 0


def test_a_broken_bundle_is_skipped_not_fatal(empty_default_store, tmp_path):
    broken = tmp_path / "broken.crt"
    broken.write_text("-----BEGIN CERTIFICATE-----\nnot a cert\n-----END CERTIFICATE-----\n")
    candidates = [str(broken)] + ([SYSTEM_BUNDLE] if SYSTEM_BUNDLE else [])
    context = http.default_context(candidates)
    if SYSTEM_BUNDLE:
        assert ca_count(context) > 0


def test_nothing_found_still_returns_a_verifying_context(empty_default_store, tmp_path):
    context = http.default_context([str(tmp_path / "nope.crt")])
    assert ca_count(context) == 0
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_a_populated_default_store_is_left_alone(monkeypatch, tmp_path):
    loaded = []

    class Populated:
        def cert_store_stats(self):
            return {"x509_ca": 140}

        def load_verify_locations(self, cafile=None):
            loaded.append(cafile)

    monkeypatch.setattr(http.ssl, "create_default_context", lambda: Populated())
    http.default_context(["/etc/ssl/certs/ca-certificates.crt"])
    assert loaded == []


def test_requests_use_the_shared_context(monkeypatch):
    sentinel = object()
    monkeypatch.setattr(http, "_DEFAULT_CONTEXT", sentinel)
    seen = {}

    class Response:
        status = 200

        def read(self):
            return b"{}"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout=None, context=None):
        seen["context"] = context
        return Response()

    monkeypatch.setattr(http.urllib.request, "urlopen", fake_urlopen)
    assert http.post_json("https://api.example.com/v1/x", {}, {}) == (200, {})
    assert seen["context"] is sentinel
