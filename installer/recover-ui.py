#!/usr/bin/env python3
"""Recover the existing phase-0 Vite UI from its verified loopback HTTPS server."""
import pathlib
import re
import ssl
import sys
import urllib.parse
import urllib.request
from html.parser import HTMLParser

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class Index(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []
        self.root = False
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'div' and attrs.get('id') == 'root':
            self.root = True
        if tag == 'script' and attrs.get('src'):
            self.refs.append(attrs['src'])
        if tag == 'link' and attrs.get('href') and set(attrs.get('rel', '').split()) & {'stylesheet', 'modulepreload', 'preload', 'icon'}:
            self.refs.append(attrs['href'])


def main():
    base, cert, out = sys.argv[1:]
    base = base.rstrip('/') + '/'
    out = pathlib.Path(out)
    origin = urllib.parse.urlsplit(base)
    if origin.scheme != 'https' or origin.hostname != '127.0.0.1':
        raise ValueError('Expected local HTTPS API')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=cert)), NoRedirect())
    def fetch(url):
        with opener.open(url, timeout=20) as response:
            data = response.read(32 * 1024 * 1024 + 1)
            if not data or len(data) > 32 * 1024 * 1024:
                raise ValueError(f'Empty or oversized UI resource: {url}')
            return data
    html = fetch(base)
    index = Index()
    index.feed(html.decode('utf-8'))
    if not index.root or not any(ref.split('?')[0].endswith('.js') for ref in index.refs):
        raise ValueError('Running UI is not a built Vite application')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'index.html').write_bytes(html)
    pending = [(base, ref) for ref in index.refs]
    seen = set()
    while pending:
        parent, ref = pending.pop(0)
        if ref.startswith(('data:', '#')):
            continue
        url = urllib.parse.urljoin(parent, ref)
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme, parts.netloc) != (origin.scheme, origin.netloc) or parts.query or parts.fragment or not re.fullmatch(r'/assets/[A-Za-z0-9_.-]+', parts.path):
            raise ValueError(f'Unexpected UI resource: {ref}')
        if parts.path in seen:
            continue
        if len(seen) >= 128:
            raise ValueError('Too many UI resources')
        seen.add(parts.path)
        data = fetch(url)
        dest = out / parts.path.lstrip('/')
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        print(f'  recovered {parts.path} ({len(data)} bytes)', flush=True)
        if dest.suffix == '.css':
            css = data.decode('utf-8')
            for match in re.finditer(r'''url\(\s*(?:"([^"]*)"|'([^']*)'|([^)]*?))\s*\)''', css, re.I):
                pending.append((url, next(x for x in match.groups() if x is not None).strip()))
    if not any(path.endswith('.css') for path in seen):
        raise ValueError('No production stylesheet recovered')
    print(f'  UI recovered: index.html + {len(seen)} assets', flush=True)

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'ERROR: UI recovery: {exc}', file=sys.stderr)
        sys.exit(1)
