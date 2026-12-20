"""What the fetcher may ask for and which addresses it may connect to (Z1 fetch control, pure functions; record
`p10-host-fetcher-with-address-checks`).

Nothing here touches the network. The fetcher resolves a name once, passes every address through `vet_addresses`,
and connects to the vetted address itself, so the address that was checked is the address that is used.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from factory import events as ev

MAX_REDIRECTS = 5
MAX_BODY_BYTES = 5 * 1024 * 1024
MAX_HEADER_BYTES = 64 * 1024
DEADLINE_SECONDS = 20.0
HOST_INTERVAL_SECONDS = 1.0
CLIENT_NAME = "docs-fetcher/1.0"
ACCEPTED_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
REDIRECT_STATUSES = (301, 302, 303, 307, 308)
# Prefixes that carry an IPv4 address inside an IPv6 one; the embedded address is what gets vetted.
NAT64 = ipaddress.ip_network("64:ff9b::/96")
NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")
SIX_TO_FOUR = ipaddress.ip_network("2002::/16")
TEREDO = ipaddress.ip_network("2001::/32")
CGNAT = ipaddress.ip_network("100.64.0.0/10")


@dataclass(frozen=True)
class Verdict:
    ok: bool
    code: str = ""
    detail: str = ""


OK = Verdict(True)


def check_url(url: str, catalogue_hosts: frozenset[str]) -> Verdict:
    """A URL the fetcher may request: plain https on 443, no credentials, a catalogued host."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return Verdict(False, ev.FETCH_BAD_URL, "unparseable")
    if parts.scheme != "https":
        return Verdict(False, ev.FETCH_BAD_URL, "not https")
    if parts.username is not None or parts.password is not None:
        return Verdict(False, ev.FETCH_BAD_URL, "credentials in the URL")
    if port not in (None, 443):
        return Verdict(False, ev.FETCH_BAD_URL, "port other than 443")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        return Verdict(False, ev.FETCH_BAD_URL, "no host")
    if _is_ip_literal(host):
        return Verdict(False, ev.FETCH_ADDRESS_REFUSED, "an address, not a name")
    if host not in catalogue_hosts:
        return Verdict(False, ev.FETCH_NOT_IN_CATALOGUE, host)
    return OK


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _embedded_ipv4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if address.ipv4_mapped:
        return address.ipv4_mapped
    packed = address.packed
    if address in NAT64 or address in NAT64_LOCAL:
        return ipaddress.IPv4Address(packed[12:16])
    if address in SIX_TO_FOUR:
        return ipaddress.IPv4Address(packed[2:6])
    if address in TEREDO:
        return ipaddress.IPv4Address(bytes(b ^ 0xFF for b in packed[12:16]))
    return None


def address_allowed(text: str) -> bool:
    """Only global unicast addresses. Private, loopback, link-local (which holds the metadata address), unique-local,
    carrier-grade NAT, multicast, reserved and unspecified ranges are refused, in every IPv6 form that wraps them."""
    try:
        address = ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        inner = _embedded_ipv4(address)
        if inner is not None:
            return address_allowed(str(inner))
    if address.version == 4 and address in CGNAT:
        return False
    return bool(address.is_global and not address.is_multicast and not address.is_reserved
                and not address.is_loopback and not address.is_link_local and not address.is_private
                and not address.is_unspecified)


def vet_addresses(addresses: list[str]) -> Verdict:
    """Every address a name resolves to must be allowed; one refused address refuses the name."""
    if not addresses:
        return Verdict(False, ev.FETCH_ADDRESS_REFUSED, "the name did not resolve")
    refused = [a for a in addresses if not address_allowed(a)]
    if refused:
        return Verdict(False, ev.FETCH_ADDRESS_REFUSED, f"{len(refused)} of {len(addresses)} addresses refused")
    return OK


def next_hop(current_url: str, location: str, hops_so_far: int, catalogue_hosts: frozenset[str]) -> tuple[Verdict, str]:
    """The URL a redirect leads to, if the fetcher may follow it."""
    if hops_so_far >= MAX_REDIRECTS:
        return Verdict(False, ev.FETCH_TOO_MANY_REDIRECTS), ""
    target = urljoin(current_url, location.strip())
    verdict = check_url(target, catalogue_hosts)
    if not verdict.ok and verdict.code in (ev.FETCH_NOT_IN_CATALOGUE, ev.FETCH_BAD_URL):
        return Verdict(False, ev.FETCH_REDIRECT_OUTSIDE, verdict.detail), ""
    return verdict, target.split("#")[0]


def content_type_ok(header: str) -> bool:
    return header.split(";")[0].strip().lower() in ACCEPTED_TYPES


def charset_of(header: str) -> str:
    for part in header.split(";")[1:]:
        name, _, value = part.strip().partition("=")
        if name.lower() == "charset":
            return value.strip("\"' ").lower()
    return ""
