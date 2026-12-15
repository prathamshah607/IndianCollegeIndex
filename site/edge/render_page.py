from jinja2 import DictLoader

from bundled import ASSETS, ORIGIN, TEMPLATES
from page_payload import decode
from presentation import page_environment


def asset_url(name):
    return f"/static/{name}?v={ASSETS[name]}"


environment = page_environment(DictLoader(TEMPLATES), origin=ORIGIN, asset_url=asset_url)
for template_name in TEMPLATES:
    environment.get_template(template_name)


def render(path, data):
    page = decode(data)
    return environment.get_template(page["template"]).render(path=path, data_date=page["data_date"], **page["context"])
