"""Builds Homer's config from annotated HTTPRoutes and stores it in a ConfigMap.

A route shows up when it has `gethomepage.dev/enabled: "true"`. The other annotations, all optional:
  name         card title (default: the route's name)
  description  text under the title
  group        group to list it in (default: Other); base.json sets the order and icons of the known ones
  icon         image URL, or a file name from homarr-labs/dashboard-icons, like grafana.svg
  icon-dark    a different icon for the dark theme
  weight       position in the group, lowest first (default: 0)
  href         link to open (default: https:// plus the route's first hostname)

The prefix is Homepage's, so it can replace Homer without touching the apps.
Any failure exits before the write, so Homer keeps its last good config.
"""

import json
import os
import ssl
import sys
import urllib.request
from pathlib import Path

PREFIX = "gethomepage.dev/"
ICONS = "https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/"
SERVICE_ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
BASE = Path(__file__).with_name("base.json")
CONFIGMAP = "homer-config"
KEY = "config.yml"


def api(path, patch=None):
    host, port = os.environ["KUBERNETES_SERVICE_HOST"], os.environ["KUBERNETES_SERVICE_PORT"]
    request = urllib.request.Request(
        f"https://{host}:{port}{path}",
        data=json.dumps(patch).encode() if patch else None,
        method="PATCH" if patch else "GET",
        headers={
            "Authorization": "Bearer " + (SERVICE_ACCOUNT / "token").read_text().strip(),
            "Content-Type": "application/merge-patch+json",
        },
    )
    context = ssl.create_default_context(cafile=SERVICE_ACCOUNT / "ca.crt")
    with urllib.request.urlopen(request, timeout=10, context=context) as response:
        return json.load(response)


def icon_url(icon):
    if icon.startswith(("https://", "data:image/")):
        return icon
    return f"{ICONS}{icon.rsplit('.', 1)[-1]}/{icon}"


def card(route):
    """Returns (group, weight, card) for a route, or None if it shouldn't be listed."""
    metadata = route["metadata"]
    notes = {
        key.removeprefix(PREFIX): value
        for key, value in (metadata.get("annotations") or {}).items()
        if key.startswith(PREFIX)
    }
    if notes.get("enabled") != "true":
        return None

    where = f"{metadata['namespace']}/{metadata['name']}"
    hostnames = route["spec"].get("hostnames") or []
    url = notes.get("href") or (f"https://{hostnames[0]}" if hostnames else "")
    if not url.startswith(("https://", "http://")):
        print(f"skipping {where}: no hostname or valid href", file=sys.stderr)
        return None
    try:
        weight = int(notes.get("weight", "0"))
    except ValueError:
        print(f"{where}: weight is not a number, using 0", file=sys.stderr)
        weight = 0

    item = {
        "name": notes.get("name") or metadata["name"],
        "subtitle": notes.get("description", ""),
        "url": url,
        "target": "_blank",
    }
    if icon := notes.get("icon"):
        item["logo"] = icon_url(icon)
        if dark := notes.get("icon-dark"):
            item["logo"] = {"light": icon_url(icon), "dark": icon_url(dark)}
    else:
        item["icon"] = "fas fa-cube"
    return notes.get("group") or "Other", weight, item


def build(base, routes):
    found = {}
    for group, weight, item in filter(None, map(card, routes)):
        found.setdefault(group, []).append((weight, item["name"], item["url"], item))

    known = base["services"]
    extra = [{"name": name} for name in sorted(found.keys() - {group["name"] for group in known})]
    services = [
        {**group, "items": [entry[-1] for entry in sorted(found[group["name"]], key=lambda entry: entry[:3])]}
        for group in known + extra
        if group["name"] in found
    ]
    return {**base, "services": services}


def main():
    namespace = (SERVICE_ACCOUNT / "namespace").read_text().strip()
    target = f"/api/v1/namespaces/{namespace}/configmaps/{CONFIGMAP}"

    config = build(json.loads(BASE.read_text()), api("/apis/gateway.networking.k8s.io/v1/httproutes")["items"])
    count = sum(len(group["items"]) for group in config["services"])
    if not count:
        sys.exit("no annotated routes found, keeping the current config")

    #? JSON is valid YAML, which is what Homer reads.
    rendered = json.dumps(config, indent=2, ensure_ascii=False) + "\n"
    if (api(target).get("data") or {}).get(KEY) == rendered:
        print(f"{count} services, no changes")
        return
    api(target, {"data": {KEY: rendered}})
    print(f"{count} services, config updated")


if __name__ == "__main__":
    main()
