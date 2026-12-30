"""Identity rules for application records with and without listing URLs."""

from dataclasses import dataclass
from urllib.parse import unquote_plus, urlsplit


TRACKING_PARAMETERS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "utm_source_platform", "utm_creative_format", "utm_marketing_tactic",
    "gclid", "dclid", "gbraid", "wbraid", "fbclid", "msclkid", "ttclid", "twclid",
    "li_fat_id", "igshid", "mc_cid", "mc_eid", "_ga", "_gl",
})


@dataclass(frozen=True)
class ApplicationIdentity:
    role: tuple[str, str, str]
    url: str

    @classmethod
    def from_fields(cls, company: str, title: str, location: str, url: str) -> "ApplicationIdentity":
        parsed = urlsplit(url.strip())
        query = "&".join(
            part for part in parsed.query.split("&")
            if unquote_plus(part.partition("=")[0]).casefold() not in TRACKING_PARAMETERS
        )
        normalized_url = parsed._replace(netloc=parsed.netloc.lower(), query=query).geturl()
        return cls((_normalize(company), _normalize(title), _normalize(location)), normalized_url)


class DuplicateIndex:
    def __init__(self) -> None:
        self.urls: set[str] = set()
        self.roles: set[tuple[str, str, str]] = set()
        self.roles_without_url: set[tuple[str, str, str]] = set()

    def contains(self, identity: ApplicationIdentity) -> bool:
        if identity.url:
            return identity.url in self.urls or identity.role in self.roles_without_url
        return identity.role in self.roles

    def add(self, identity: ApplicationIdentity) -> None:
        self.roles.add(identity.role)
        if identity.url:
            self.urls.add(identity.url)
        else:
            self.roles_without_url.add(identity.role)


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())
