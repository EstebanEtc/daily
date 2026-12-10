"""Fonctions pures de normalisation (aucun accès réseau ni base de données).

Principe : le texte affiché (titre, description) est celui de la source ; on retire
seulement le balisage HTML et les espaces superflus. Les formes « normalisées »
(clé d'URL, clé de titre) ne servent qu'à repérer les doublons, jamais à l'affichage.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from time import struct_time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.timeutil import ISO_FORMAT

# Paramètres de suivi sans effet sur le contenu de la page.
_TRACKING_PARAMS = frozenset(
    {
        "fbclid", "gclid", "dclid", "msclkid", "igshid", "mc_cid", "mc_eid", "xtor", "ocid",
        "at_medium", "at_campaign", "at_source", "at_custom1", "at_custom2", "at_custom3",
        "at_custom4", "ref_src", "cmp", "cmpid", "spm",
    }
)
_TRACKING_PREFIXES = ("utm_",)
_DEFAULT_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True)
class NormalizedArticle:
    """Un article tel que le pipeline le manipule, prêt à être stocké."""

    url_hash: str
    canonical_url: str
    title: str
    title_key: str
    description: str | None
    author: str | None
    language: str | None
    published_at: str | None  # UTC ISO-8601, ou None si la source n'en donne pas
    image_url: str | None
    guid: str | None


# ------------------------------------------------------------------ URL


def canonicalize_url(url: str) -> str:
    """Nettoie une URL : sans fragment ni paramètres de suivi, hôte en minuscules, paramètres triés.

    Le schéma (http/https) et le chemin sont conservés tels quels : cette URL sert aussi à
    ouvrir l'article d'origine. Lève ``ValueError`` si ce n'est pas une URL http(s) valide.
    """
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in _DEFAULT_PORTS or not host:
        raise ValueError(f"URL http(s) invalide : {url!r}")
    try:
        port = parts.port
    except ValueError as error:
        raise ValueError(f"port invalide dans l'URL : {url!r}") from error

    netloc = f"[{host}]" if ":" in host else host  # IPv6
    if port and port != _DEFAULT_PORTS[scheme]:
        netloc = f"{netloc}:{port}"

    query_pairs = [
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if name.lower() not in _TRACKING_PARAMS and not name.lower().startswith(_TRACKING_PREFIXES)
    ]
    query = urlencode(sorted(query_pairs))
    return urlunsplit((scheme, netloc, parts.path or "/", query, ""))


def url_key(canonical_url: str) -> str:
    """Clé d'identité d'une URL : indifférente au schéma (http/https) et au « / » final."""
    parts = urlsplit(canonical_url)
    path = parts.path.rstrip("/")
    return f"{parts.netloc}{path}" + (f"?{parts.query}" if parts.query else "")


def url_hash(canonical_url: str) -> str:
    """Identifiant d'article : SHA-256 de la clé d'URL."""
    return hashlib.sha256(url_key(canonical_url).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ Texte


class _TextExtractor(HTMLParser):
    """Extrait le texte d'un fragment HTML (ignore script/style, sépare les blocs)."""

    _BLOCK_TAGS = frozenset(
        {"p", "br", "div", "li", "ul", "ol", "tr", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"}
    )
    _SKIPPED_TAGS = frozenset({"script", "style"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self._SKIPPED_TAGS:
            self._skip_depth += 1
        elif tag in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIPPED_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def clean_text(value: str | None) -> str:
    """Retire le balisage HTML, décode les entités et réduit les espaces. Le texte reste intact."""
    if not value:
        return ""
    if "<" in value or "&" in value:
        extractor = _TextExtractor()
        extractor.feed(value)
        extractor.close()
        value = "".join(extractor.parts)
    return " ".join(value.split())


def title_key(title: str) -> str:
    """Titre ramené à une clé de comparaison : sans accents, casse ni ponctuation."""
    decomposed = unicodedata.normalize("NFKD", title)
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.sub(r"[\W_]+", " ", without_accents.casefold()).split())


def word_count(key: str) -> int:
    return len(key.split())


# ------------------------------------------------------------------ Dates


def to_utc_iso(parsed: struct_time | tuple | None, now: datetime | None = None) -> str | None:
    """Convertit une date feedparser (déjà en UTC) en ISO-8601.

    Retourne None si la date est absente, invalide ou située dans le futur (plus d'un jour) :
    une date aberrante fausserait le choix du « dernier paru ».
    """
    if not parsed:
        return None
    try:
        moment = datetime(*parsed[:6], tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    reference = now or datetime.now(timezone.utc)
    if moment > reference + timedelta(days=1):
        return None
    return moment.strftime(ISO_FORMAT)
