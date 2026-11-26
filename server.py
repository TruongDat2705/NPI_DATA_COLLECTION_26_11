import ipaddress
import os

from app import create_app
from waitress import serve


application = create_app()


def is_loopback_host(host):
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_allowed_bind_host(host, allow_lan_http):
    if is_loopback_host(host):
        return True
    if not allow_lan_http:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (
        address.is_private
        and not address.is_loopback
        and not address.is_multicast
        and not address.is_unspecified
        and not address.is_link_local
    )


def run_server():
    port = int(os.getenv("PORT", "9172"))
    host = os.getenv("HOST", "127.0.0.1").strip()
    threads = int(os.getenv("NPI_SERVER_THREADS", "24"))
    allow_lan_http = os.getenv("NPI_ALLOW_INSECURE_LAN_HTTP") == "1"
    if threads < 1:
        raise ValueError("NPI_SERVER_THREADS must be at least 1.")
    if not is_allowed_bind_host(host, allow_lan_http):
        raise ValueError(
            "HOST must be a loopback address unless insecure LAN HTTP is "
            "explicitly enabled and bound to a private LAN IP."
        )

    if allow_lan_http and not is_loopback_host(host):
        print(f"Backend: http://{host}:{port} (private LAN only)")
        print(
            "WARNING: Insecure HTTP is enabled for this private LAN IP. "
            "Credentials and session cookies are not encrypted."
        )
    else:
        print(f"Backend: http://{host}:{port} (loopback only)")

    serve(
        application,
        host=host,
        port=port,
        threads=threads,
        ident="NPI Data Collection",
    )


if __name__ == "__main__":
    run_server()