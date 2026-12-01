"""Check real DOM hooks and anatomical data; visual/device testing remains separate."""
from html.parser import HTMLParser
from pathlib import Path
import re
from app.seed import ZONE_DATA

ROOT = Path(__file__).resolve().parent.parent


class IDs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == 'id':
                self.ids.append(value)


def test_frontend_hooks_are_unique_and_exist():
    for html_name, js_name in [('index.html','app.js'),('admin.html','admin.js')]:
        parser = IDs()
        parser.feed((ROOT / 'frontend' / html_name).read_text(encoding='utf-8'))
        assert len(parser.ids) == len(set(parser.ids))
        js = (ROOT / 'frontend/assets' / js_name).read_text(encoding='utf-8')
        hooks = set(re.findall(r"\$\('#([a-z0-9_-]+)'",js))
        assert hooks <= set(parser.ids), hooks - set(parser.ids)


def test_all_24_zones_have_svg_regions_and_three_poses():
    js = (ROOT / 'frontend/assets/app.js').read_text(encoding='utf-8')
    body = js.split('const bodyParts = {',1)[1].split('};',1)[0]
    shapes = set(re.findall(r"\b([a-z_]+):'M",body))
    assert shapes == {key for key,_,_ in ZONE_DATA}
    assert len(shapes) == 24
    html = (ROOT / 'frontend/index.html').read_text(encoding='utf-8')
    assert set(re.findall(r'data-pose="([a-z]+)"',html)) == {'front','back','raised'}
    assert 'width=device-width' in html
