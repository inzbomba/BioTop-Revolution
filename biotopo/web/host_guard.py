"""Which names of this server are believed (`Host` header).

A page on the internet can point its own name at 127.0.0.1 (DNS rebinding); the browser then lets it talk to the program as if it were its own page.
Such a page always comes under a name somebody owns on the internet. So the program answers without any settings under IP addresses, `localhost`,
names without a dot and names that exist only at home (`komputer.local`), and other names have to be allowed on purpose:

    BIOTOPO_ALLOWED_HOSTS=cad.example.com,*.my-net.ts.net      ("*" = every name)

Nothing changes where the server is protected in another way: with an access key (BIOTOPO_API_KEY) and in the public demo (BIOTOP_PUBLIC_DEMO=1).
"""

from __future__ import annotations

import ipaddress
import os
import re
from typing import Dict, List
from urllib.parse import urlsplit

HOME_ENDINGS = (".localhost", ".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain")      # nobody can register these on the internet


def host_name(header: str) -> str:
    """Name from a `Host` header: without the port, brackets and the last dot, in small letters."""
    text = str(header or "").strip().lower()
    if text.startswith("["):
        inside, _, rest = text[1:].partition("]")
        return inside if re.fullmatch(r"(:\d*)?", rest) else text          # "[::1].evil.example" is a foreign name, not an address
    return text.rsplit(":", 1)[0].rstrip(".") if text.count(":") == 1 else text.rstrip(".")


def allowed_names() -> List[str]:
    """Names allowed on purpose: BIOTOPO_ALLOWED_HOSTS, the domain of the server from docker-compose and pages already trusted in BIOTOPO_CORS_ORIGINS."""
    out = [host_name(q) for q in re.split(r"[,\s]+", os.getenv("BIOTOPO_ALLOWED_HOSTS", "")) if q.strip()]
    out += [host_name(q) for q in re.split(r"[,\s]+", os.getenv("BIOTOP_DOMAIN", "")) if q.strip()]
    for origin in os.getenv("BIOTOPO_CORS_ORIGINS", "").split(","):
        origin = origin.strip()
        if origin:
            out.append("*" if origin == "*" else host_name(urlsplit(origin).netloc))
    return [q for q in out if q]


def is_host_allowed(header: str) -> bool:
    name = host_name(header)
    if not name or "." not in name and ":" not in name:                  # no header: not a browser; a name without a dot: only a home network or docker
        return True
    try:
        ipaddress.ip_address(name.split("%", 1)[0])
        return True
    except ValueError:
        pass
    if name.endswith(HOME_ENDINGS):
        return True
    return any(q == "*" or q == name or (q.startswith("*.") and name.endswith(q[1:])) for q in allowed_names())


def refusal(header: str) -> Dict[str, str]:
    """What to say, in both languages, and how to let this address in."""
    name = re.sub(r"[^a-z0-9.:_-]", "", host_name(header))[:120]
    return {"code": "host_not_allowed",
            "pl": f"Program nie zna adresu „{name}”. Bez ustawień działa pod adresem IP, localhost i nazwą z sieci domowej. Jeśli to Twój adres, uruchom program z ustawieniem BIOTOPO_ALLOWED_HOSTS={name} (można je wpisać w pliku .env).",
            "en": f"The program does not know the address “{name}”. Without settings it works under an IP address, localhost and a name from the home network. If this address is yours, start the program with BIOTOPO_ALLOWED_HOSTS={name} (it can be written in the .env file)."}
