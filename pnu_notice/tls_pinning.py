"""Issuer pinning for the fixed set of external hosts this service talks to.

Defense-in-depth on top of normal certificate-chain validation, not a
replacement for it: even if a certificate chains to a trusted root (e.g. via
a compromised intermediate CA, as in the Oct 2026 eMudhra key leak), a
connection is refused unless the issuer Organization matches what that host
has actually used. Verified against the live certs on 2026-10-27:

    api.openai.com             -> Google Trust Services, Let's Encrypt
    api.resend.com             -> Google Trust Services, Let's Encrypt
    challenges.cloudflare.com  -> Google Trust Services, Let's Encrypt
    cse.pusan.ac.kr            -> GlobalSign nv-sa
    international.pusan.ac.kr  -> GlobalSign nv-sa

The three hosts above sit behind Cloudflare, which keeps backup certificates
from a second CA and can serve either, so both issuers are allowed. Certificate
Transparency logs show valid Let's Encrypt certs for api.openai.com (issued
2026-09-04, served on 2026-11-03) and challenges.cloudflare.com (2026-08-14);
api.resend.com is allowed the same since it is fronted the same way.

If one of these providers legitimately rotates CAs, update the allowlist
below rather than removing pinning.
"""

from __future__ import annotations

import http.client
import ssl
import urllib.request

PINNED_ISSUER_ORGS: dict[str, set[str]] = {
    "api.openai.com": {"Google Trust Services", "Let's Encrypt"},
    "api.resend.com": {"Google Trust Services", "Let's Encrypt"},
    "challenges.cloudflare.com": {"Google Trust Services", "Let's Encrypt"},
    "cse.pusan.ac.kr": {"GlobalSign nv-sa"},
    "international.pusan.ac.kr": {"GlobalSign nv-sa"},
}


class IssuerPinningError(ssl.SSLError):
    pass


def _issuer_org(cert: dict) -> str | None:
    for rdn in cert.get("issuer", ()):
        for key, value in rdn:
            if key == "organizationName":
                return value
    return None


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def connect(self) -> None:
        super().connect()
        pinned = PINNED_ISSUER_ORGS.get(self.host)
        if pinned is None:
            return
        cert = self.sock.getpeercert()
        org = _issuer_org(cert or {})
        if org not in pinned:
            self.sock.close()
            raise IssuerPinningError(
                f"Refusing connection to {self.host}: certificate issuer "
                f"{org!r} is not in the pinned allowlist {sorted(pinned)}"
            )


class PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(PinnedHTTPSConnection, req)


def install() -> None:
    """Install a process-wide opener so every urllib.request call is pinned."""
    urllib.request.install_opener(urllib.request.build_opener(PinnedHTTPSHandler()))
