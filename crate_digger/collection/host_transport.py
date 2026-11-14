"""Enrolled-leaf HTTPS, bounded responses and DNS-rebinding-resistant destinations."""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import socket
import ssl
from urllib.parse import urlsplit

MAX_RESPONSE = 256 * 1024 * 1024
PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(value)
    for value in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",
        "fc00::/7",
    )
)


def destination(address: str) -> tuple[str, int]:
    parsed = urlsplit(address)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Enter an HTTPS hostname and port, without credentials or a path")
    return parsed.hostname, parsed.port or 443


def resolved_addresses(host: str, port: int) -> list[tuple]:
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError("Host address could not be resolved")
    for _, _, _, _, sockaddr in addresses:
        ip = ipaddress.ip_address(sockaddr[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        allowed = ip.is_global or any(ip in network for network in PRIVATE_NETWORKS)
        # RFC1918 and ULA are intentional. Never permit loopback, metadata or link-local.
        if (
            not allowed
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
            or ip.is_reserved
            or str(ip) in {"100.100.100.200", "168.63.129.16", "fd00:ec2::254"}
            or (isinstance(ip, ipaddress.IPv6Address) and (ip.sixtofour or ip.teredo))
        ):
            raise ValueError(
                "Use a reachable private host address, not a loopback or metadata address"
            )
    return addresses


def request(
    address: str, certificate: str, credential: str, path: str, method: str = "GET"
) -> dict:
    host, port = destination(address)
    addresses = resolved_addresses(host, port)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False  # Identity is the explicitly enrolled exact leaf.
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_verify_locations(cadata=certificate)
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    expected = ssl.PEM_cert_to_DER_cert(certificate)
    # Connect to the checked numeric address; do not resolve the name again in HTTP/TLS.
    family, socktype, proto, _, sockaddr = addresses[0]
    raw = socket.socket(family, socktype, proto)
    raw.settimeout(20)
    client = http.client.HTTPConnection(host, port, timeout=20)
    try:
        raw.connect(sockaddr)
        secure = context.wrap_socket(raw, server_hostname=host)
        secure.settimeout(130)  # Allow the native 120-second capture deadline plus transfer slack.
        client.sock = secure
        if secure.getpeercert(binary_form=True) != expected:
            raise ValueError("Host certificate changed; pair this host again")
        client.request(
            method,
            path,
            headers={
                "Authorization": f"Bearer {credential}",
                "Accept": "application/json",
            },
        )
        response = client.getresponse()
        if response.status not in (200, 204):
            # Never reflect host-controlled response text (or redirect to another destination).
            raise ValueError(
                f"Collection host returned HTTP {response.status}; check its connection"
            )
        if response.length is not None and response.length > MAX_RESPONSE:
            raise ValueError("Collection snapshot exceeds the import size limit")
        expected_length = response.length
        body = response.read(MAX_RESPONSE + 1)
        if expected_length is not None and len(body) != expected_length:
            raise ValueError(
                "Collection host returned a truncated response; previous data retained"
            )
        if len(body) > MAX_RESPONSE:
            raise ValueError("Collection snapshot exceeds the import size limit")
        if not body and method == "DELETE":
            return {}
        value = json.loads(body)
        if not isinstance(value, dict):
            raise ValueError("Collection host returned an invalid response")
        return value
    except ssl.SSLCertVerificationError as error:
        raise ValueError("Host certificate expired or changed; pair this host again") from error
    except (OSError, http.client.HTTPException) as error:
        raise ValueError(
            "Collection host is unreachable; check its address, power and firewall"
        ) from error
    finally:
        client.close()
        raw.close()


def binding(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
