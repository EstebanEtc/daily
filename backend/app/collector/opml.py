"""OPML 2.0 parser and renderer (standard library only, DTD declarations rejected)."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

_DTD_DECLARATION = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)


class OpmlError(ValueError):
    """Raised when an OPML document is invalid or uses disallowed XML constructs."""


@dataclass(frozen=True)
class OpmlEntry:
    name: str
    feed_url: str
    site_url: str | None = None
    folder: str | None = None


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _attr(element: ET.Element, name: str) -> str | None:
    target = name.lower()
    for key, value in element.attrib.items():
        if key.lower() == target:
            cleaned = value.strip()
            return cleaned or None
    return None


def _collect_outlines(node: ET.Element, current_folder: str | None, entries: list[OpmlEntry]) -> None:
    for child in node:
        if _local_tag(child.tag) != "outline":
            continue
        xml_url = _attr(child, "xmlUrl")
        label = _attr(child, "text") or _attr(child, "title")
        if xml_url is not None:
            entries.append(
                OpmlEntry(
                    name=label or xml_url,
                    feed_url=xml_url,
                    site_url=_attr(child, "htmlUrl"),
                    folder=current_folder,
                )
            )
            continue
        outline_children = [grand for grand in child if _local_tag(grand.tag) == "outline"]
        if outline_children:
            _collect_outlines(child, label or current_folder, entries)


def parse_opml(xml_text: str) -> list[OpmlEntry]:
    """Parse an OPML 2.0 XML document into a flat list of feed entries."""
    if not xml_text or not xml_text.strip():
        raise OpmlError("OPML document is empty")
    if _DTD_DECLARATION.search(xml_text):
        raise OpmlError("DTD declarations are not allowed in OPML files")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as error:
        raise OpmlError(f"invalid OPML XML: {error}") from error
    if _local_tag(root.tag) != "opml":
        raise OpmlError("missing <opml> root element")
    body = next((child for child in root if _local_tag(child.tag) == "body"), None)
    if body is None:
        raise OpmlError("missing <body> element in OPML")
    entries: list[OpmlEntry] = []
    _collect_outlines(body, None, entries)
    return entries


def _append_feed_outline(parent: ET.Element, source: dict) -> None:
    name = str(source["name"])
    attrs = {
        "type": "rss",
        "text": name,
        "title": name,
        "xmlUrl": str(source["feed_url"]),
    }
    site_url = source.get("site_url")
    if site_url:
        attrs["htmlUrl"] = str(site_url)
    ET.SubElement(parent, "outline", attrs)


def render_opml(folders: list[dict], sources: list[dict], title: str = "DAILY Subscriptions") -> str:
    """Render folders and active sources as UTF-8 OPML 2.0 XML."""
    opml = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(opml, "head")
    title_el = ET.SubElement(head, "title")
    title_el.text = title
    body = ET.SubElement(opml, "body")

    known_folder_ids = {folder["id"] for folder in folders}
    by_folder: dict[int, list[dict]] = {}
    unfiled: list[dict] = []
    for source in sources:
        folder_id = source.get("folder_id")
        if folder_id is not None and folder_id in known_folder_ids:
            by_folder.setdefault(folder_id, []).append(source)
        else:
            unfiled.append(source)

    for folder in folders:
        folder_sources = by_folder.get(folder["id"])
        if not folder_sources:
            continue
        folder_name = str(folder["name"])
        folder_el = ET.SubElement(body, "outline", {"text": folder_name, "title": folder_name})
        for source in folder_sources:
            _append_feed_outline(folder_el, source)

    for source in unfiled:
        _append_feed_outline(body, source)

    tree = ET.ElementTree(opml)
    ET.indent(tree, space="  ")
    return ET.tostring(opml, encoding="utf-8", xml_declaration=True).decode("utf-8") + "\n"
