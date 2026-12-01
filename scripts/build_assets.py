"""Rebuild fingerprinted assets after editing sources. Run from any directory."""
import hashlib
import re
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'frontend' / 'assets'


def fingerprint(stem, data, extension):
    digest = hashlib.sha256(data).hexdigest()[:12]
    name = f'{stem}.{digest}.{extension}'
    (ASSETS / name).write_bytes(data)
    return '/assets/' + name


def minify_css(source):
    # Keep strings intact; preserve whitespace within calc() and CSS custom values.
    tokens = []
    def protect(match):
        tokens.append(match.group())
        return f'__STRING_{len(tokens)-1}__'
    source = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', protect, source)
    source = re.sub(r'/\*.*?\*/', '', source, flags=re.S)
    source = re.sub(r'\s+', ' ', source)
    source = re.sub(r'\s*([{}:;,>])\s*', r'\1', source).replace(';}', '}').strip()
    for index, value in enumerate(tokens):
        source = source.replace(f'__STRING_{index}__', value)
    return source


def main():
    with Image.open(ASSETS / 'lotus.png') as image:
        image = image.convert('RGB')
        for width, label in [(330,'330'), (660,'660'), (64,'icon')]:
            resized = image.copy()
            resized.thumbnail((width,width), Image.Resampling.LANCZOS)
            resized.save(ASSETS / f'lotus-{label}.webp', 'WEBP', quality=85, method=6)
    images = {label:fingerprint('lotus-' + label,(ASSETS / f'lotus-{label}.webp').read_bytes(),'webp') for label in ('330','660','icon')}
    css = '\n'.join((ASSETS / name).read_text(encoding='utf-8-sig') for name in ('style.css','readability.css','enhancements.css'))
    styles = {'site':fingerprint('site',minify_css(css).encode(),'css'),
              'admin':fingerprint('admin',minify_css(css + (ASSETS / 'admin.css').read_text(encoding='utf-8')).encode(),'css')}
    scripts = {name:fingerprint(name,(ASSETS / f'{name}.js').read_bytes(),'js') for name in ('app','admin')}
    for page in ('index','admin','privacy'):
        path = ROOT / 'frontend' / f'{page}.html'
        html = path.read_text(encoding='utf-8-sig')
        html = re.sub(r'<link rel="stylesheet" href="/assets/(?:style|readability|enhancements|admin|site)(?:\.[a-f0-9]{12})?\.css">', '', html)
        html = html.replace('</head>', f'  <link rel="stylesheet" href="{styles["admin" if page == "admin" else "site"]}">\n</head>')
        for label, url in images.items():
            html = re.sub(r'/assets/lotus-' + label + r'(?:\.[a-f0-9]{12})?\.webp',url,html)
        for name, url in scripts.items():
            html = re.sub(r'/assets/' + name + r'(?:\.[a-f0-9]{12})?\.js',url,html)
        path.write_text(html,encoding='utf-8')
    print('Assets built:', {k:(ASSETS / v.split('/')[-1]).stat().st_size for k,v in images.items()})
    print('CSS:', {k:(ASSETS / v.split('/')[-1]).stat().st_size for k,v in styles.items()})


if __name__ == '__main__':
    main()
