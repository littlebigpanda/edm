"""Explicit origin and verified TLS for a separately deployed CAD workstation."""
import json
from pathlib import Path
import ssl
from urllib.parse import urlsplit
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def connection(base, config_file=None):
    config = {}
    if config_file:
        path = Path(config_file).resolve(strict=True)
        if path.stat().st_size > 16384:
            raise ValueError('CAD server configuration is too large')
        config = json.loads(path.read_text('utf-8-sig'))
        if not isinstance(config, dict) or set(config) - {'base', 'ca_file'}:
            raise ValueError('CAD server configuration supports only base and ca_file')
        base = config.get('base')
    if not isinstance(base, str) or len(base) > 2048:
        raise ValueError('Provide the explicit EDM server origin')
    parsed = urlsplit(base)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {'', '/'} or not parsed.hostname:
        raise ValueError('EDM server must be one origin without credentials, query or path')
    origin = base.rstrip('/')
    if origin not in {'http://127.0.0.1:8000', 'http://127.0.0.1:8001'}:
        if parsed.scheme != 'https' or not config_file:
            raise ValueError('Remote CAD nodes require an explicit server configuration and verified HTTPS')
    ca = config.get('ca_file')
    if ca:
        if not isinstance(ca,str):raise ValueError('ca_file must name a local CA certificate file')
        ca = Path(ca)
        if not ca.is_absolute():
            ca = path.parent / ca
        ca = str(ca.resolve(strict=True))
    context = ssl.create_default_context(cafile=ca)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
                                        urllib.request.HTTPSHandler(context=context))
    return origin, opener
