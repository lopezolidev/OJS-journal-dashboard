"""OJS REST API client and metadata completeness auditor."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

STAGE_LABELS = {
    1: "Envío",
    2: "Revisión interna",
    3: "Revisión",
    4: "Editorial",
    5: "Producción",
}

STATUS_LABELS = {
    1: "En cola",
    3: "Publicado",
    4: "Rechazado",
    5: "Programado",
}

AUTHOR_MISSING_FIELDS = (
    ("missing_given_name", "Nombre"),
    ("missing_family_name", "Apellido"),
    ("missing_affiliation", "Institución"),
    ("missing_orcid", "ORCID"),
    ("missing_email", "Correo"),
)


@dataclass(frozen=True)
class OJSConfig:
    """Runtime configuration for connecting to an OJS journal REST API."""

    base_url: str
    journal_path: str
    api_token: str
    timeout_seconds: float = 15.0
    max_workers: int = 8

    @property
    def api_root(self) -> str:
        base = self.base_url.rstrip("/")
        journal = self.journal_path.strip("/")
        return f"{base}/index.php/{journal}/api/v1"


def load_dotenv(path: str) -> dict[str, str]:
    """Parse key=value pairs from a .env file without mutating os.environ."""
    values: dict[str, str] = {}
    if not os.path.isfile(path):
        return values
    with open(path, "r", encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                values[key] = val
    return values


def load_config(env_path: str = ".env") -> OJSConfig:
    """Load OJS configuration from environment variables with .env fallback."""
    file_env = load_dotenv(env_path)

    def get(key: str, default: str = "") -> str:
        return os.environ.get(key) or file_env.get(key) or default

    return OJSConfig(
        base_url=get("OJS_BASE_URL", "http://localhost"),
        journal_path=get("OJS_JOURNAL_PATH", "ojs_sample"),
        api_token=get("OJS_API_TOKEN", ""),
    )


def extract_localized(value: Any, preferred_locale: str | None = None) -> str:
    """Return a clean string from either a plain string or an OJS locale dictionary."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        if preferred_locale and isinstance(value.get(preferred_locale), str):
            candidate = value[preferred_locale].strip()
            if candidate:
                return candidate
        for candidate in value.values():
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return ""


def extract_affiliations(author: dict[str, Any], preferred_locale: str | None = None) -> list[str]:
    """Extract author institutions supporting both OJS 3.5 `affiliations` and legacy `affiliation`."""
    found: list[str] = []

    raw_list = author.get("affiliations")
    if isinstance(raw_list, list):
        for entry in raw_list:
            text = ""
            if isinstance(entry, str):
                text = entry.strip()
            elif isinstance(entry, dict):
                text = extract_localized(entry.get("name"), preferred_locale)
                if not text and isinstance(entry.get("rorObject"), dict):
                    text = extract_localized(entry["rorObject"].get("name"), preferred_locale)
                if not text:
                    text = extract_localized(entry.get("ror") or entry.get("rorId"), preferred_locale)
            if text and text not in found:
                found.append(text)

    legacy = extract_localized(author.get("affiliation"), preferred_locale)
    if legacy and legacy not in found:
        found.append(legacy)

    return found


def extract_keywords(publication: dict[str, Any], preferred_locale: str | None = None) -> list[str]:
    """Extract article keywords across localized lists or flat arrays."""
    raw = publication.get("keywords")
    if not raw:
        return []

    items: list[Any] = []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        if preferred_locale and isinstance(raw.get(preferred_locale), list):
            items.extend(raw[preferred_locale])
        for locale_key, locale_items in raw.items():
            if locale_key != preferred_locale and isinstance(locale_items, list):
                items.extend(locale_items)

    keywords: list[str] = []
    for item in items:
        text = ""
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            text = extract_localized(item.get("name") or item.get("keyword"), preferred_locale)
        if text and text not in keywords:
            keywords.append(text)
    return keywords


def select_current_publication(submission: dict[str, Any]) -> dict[str, Any]:
    """Return the active/current publication dict for a submission."""
    publications = submission.get("publications")
    if not isinstance(publications, list) or not publications:
        return {}
    current_id = submission.get("currentPublicationId")
    if current_id is not None:
        for pub in publications:
            if isinstance(pub, dict) and pub.get("id") == current_id:
                return pub
    first = publications[0]
    return first if isinstance(first, dict) else {}


def audit_author(author: dict[str, Any], preferred_locale: str | None = None) -> dict[str, Any]:
    """Audit required metadata fields for a single author."""
    given_name = extract_localized(author.get("givenName"), preferred_locale)
    family_name = extract_localized(author.get("familyName"), preferred_locale)
    affiliations = extract_affiliations(author, preferred_locale)
    orcid = (author.get("orcid") or "").strip() if isinstance(author.get("orcid"), str) else ""
    email = (author.get("email") or "").strip() if isinstance(author.get("email"), str) else ""

    flags = {
        "missing_given_name": not bool(given_name),
        "missing_family_name": not bool(family_name),
        "missing_affiliation": len(affiliations) == 0,
        "missing_orcid": not bool(orcid),
        "missing_email": not bool(email),
    }
    missing_fields = [label for key, label in AUTHOR_MISSING_FIELDS if flags[key]]
    full_name = " ".join(part for part in (given_name, family_name) if part) or "(Sin nombre)"

    return {
        "id": author.get("id"),
        "seq": author.get("seq", 0),
        "fullName": full_name,
        "givenName": given_name,
        "familyName": family_name,
        "affiliations": affiliations,
        "orcid": orcid,
        "orcidVerified": bool(author.get("orcidIsVerified")),
        "email": email,
        "flags": flags,
        "missingFields": missing_fields,
        "isComplete": len(missing_fields) == 0,
    }


def audit_submission(submission: dict[str, Any]) -> dict[str, Any]:
    """Audit article-level and author-level metadata for one OJS submission."""
    pub = select_current_publication(submission)
    locale = pub.get("locale") or submission.get("locale")

    title = (
        extract_localized(pub.get("fullTitle"), locale)
        or extract_localized(pub.get("title"), locale)
        or f"Envío #{submission.get('id', '?')}"
    )
    keywords = extract_keywords(pub, locale)
    raw_authors = pub.get("authors") if isinstance(pub.get("authors"), list) else []
    audited_authors = [
        audit_author(author, locale)
        for author in raw_authors
        if isinstance(author, dict)
    ]

    missing_keywords = len(keywords) == 0
    no_authors = len(audited_authors) == 0

    article_missing_fields: list[str] = []
    if missing_keywords:
        article_missing_fields.append("Palabras clave")
    if no_authors:
        article_missing_fields.append("Sin autores registrados")

    has_author_missing = any(not a["isComplete"] for a in audited_authors)
    is_complete = (not missing_keywords) and (not no_authors) and (not has_author_missing)

    missing_summary = {
        "missing_keywords": missing_keywords,
        "missing_given_name": any(a["flags"]["missing_given_name"] for a in audited_authors),
        "missing_family_name": any(a["flags"]["missing_family_name"] for a in audited_authors),
        "missing_affiliation": any(a["flags"]["missing_affiliation"] for a in audited_authors),
        "missing_orcid": any(a["flags"]["missing_orcid"] for a in audited_authors),
        "missing_email": any(a["flags"]["missing_email"] for a in audited_authors),
    }

    stage_id = submission.get("stageId")
    status_id = submission.get("status")

    return {
        "id": submission.get("id"),
        "publicationId": pub.get("id"),
        "title": title,
        "locale": locale or "",
        "stageId": stage_id,
        "stageLabel": STAGE_LABELS.get(stage_id, f"Etapa {stage_id}"),
        "statusId": status_id,
        "statusLabel": STATUS_LABELS.get(status_id, f"Estado {status_id}"),
        "dateSubmitted": submission.get("dateSubmitted") or "",
        "lastModified": submission.get("lastModified") or "",
        "urlWorkflow": submission.get("urlWorkflow") or "",
        "keywords": keywords,
        "missingKeywords": missing_keywords,
        "articleMissingFields": article_missing_fields,
        "authors": audited_authors,
        "authorCount": len(audited_authors),
        "incompleteAuthorCount": sum(1 for a in audited_authors if not a["isComplete"]),
        "missingSummary": missing_summary,
        "isComplete": is_complete,
    }


def build_audit_report(submissions: list[dict[str, Any]], journal_path: str) -> dict[str, Any]:
    """Build aggregated KPIs, per-article audit rows, and flattened author-issue rows."""
    audited_articles = [audit_submission(sub) for sub in submissions]
    audited_articles.sort(key=lambda item: (item["isComplete"], -(item["id"] or 0)))

    field_counts = {
        "missing_orcid": 0,
        "missing_affiliation": 0,
        "missing_family_name": 0,
        "missing_given_name": 0,
        "missing_email": 0,
        "missing_keywords": 0,
    }

    author_issues: list[dict[str, Any]] = []
    total_authors = 0
    incomplete_authors = 0

    for article in audited_articles:
        if article["missingKeywords"]:
            field_counts["missing_keywords"] += 1
        for author in article["authors"]:
            total_authors += 1
            if not author["isComplete"]:
                incomplete_authors += 1
                author_issues.append(
                    {
                        "submissionId": article["id"],
                        "articleTitle": article["title"],
                        "stageLabel": article["stageLabel"],
                        "urlWorkflow": article["urlWorkflow"],
                        "authorName": author["fullName"],
                        "email": author["email"],
                        "orcid": author["orcid"],
                        "affiliations": author["affiliations"],
                        "missingFields": author["missingFields"],
                        "flags": author["flags"],
                    }
                )
            for key, _label in AUTHOR_MISSING_FIELDS:
                if author["flags"][key]:
                    field_counts[key] += 1

    total_articles = len(audited_articles)
    incomplete_articles = sum(1 for a in audited_articles if not a["isComplete"])

    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "journalPath": journal_path,
        "summary": {
            "totalArticles": total_articles,
            "completeArticles": total_articles - incomplete_articles,
            "incompleteArticles": incomplete_articles,
            "totalAuthors": total_authors,
            "completeAuthors": total_authors - incomplete_authors,
            "incompleteAuthors": incomplete_authors,
            "fieldCounts": field_counts,
        },
        "articles": audited_articles,
        "authorIssues": author_issues,
    }


class OJSClient:
    """HTTP client for retrieving full submission & publication metadata from OJS."""

    def __init__(self, config: OJSConfig) -> None:
        self.config = config

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if not self.config.api_token or self.config.api_token == "PON_AQUI_TU_NUEVO_TOKEN":
            raise RuntimeError(
                "Falta configurar OJS_API_TOKEN en el archivo .env antes de consultar la API."
            )

        url = f"{self.config.api_root}/{path.lstrip('/')}"
        if params:
            url = f"{url}?{urlencode(params)}"

        req = Request(
            url,
            headers={
                "Authorization": f"Bearer {self.config.api_token}",
                "Accept": "application/json",
            },
        )
        try:
            with urlopen(req, timeout=self.config.timeout_seconds) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Error HTTP {exc.code} desde OJS ({url}): {body}") from exc
        except URLError as exc:
            raise RuntimeError(f"No se pudo conectar con OJS ({url}): {exc.reason}") from exc

    def fetch_all_submission_summaries(self, page_size: int = 100) -> list[dict[str, Any]]:
        """Fetch all submission summaries across pages."""
        items: list[dict[str, Any]] = []
        offset = 0
        while True:
            payload = self._get_json("submissions", {"count": page_size, "offset": offset})
            batch = payload.get("items", []) if isinstance(payload, dict) else []
            if not isinstance(batch, list) or not batch:
                break
            items.extend(item for item in batch if isinstance(item, dict))
            items_max = payload.get("itemsMax", len(items)) if isinstance(payload, dict) else len(items)
            offset += len(batch)
            if offset >= items_max:
                break
        return items

    def fetch_submission_detail(self, submission_id: int) -> dict[str, Any]:
        """Fetch full submission details, falling back to publication detail if needed."""
        detail = self._get_json(f"submissions/{submission_id}")
        if not isinstance(detail, dict):
            return {}

        pub = select_current_publication(detail)
        pub_id = pub.get("id")
        needs_pub_detail = bool(pub_id) and (
            "keywords" not in pub or not isinstance(pub.get("authors"), list)
        )
        if needs_pub_detail:
            pub_detail = self._get_json(f"submissions/{submission_id}/publications/{pub_id}")
            if isinstance(pub_detail, dict):
                merged = [
                    pub_detail if (isinstance(p, dict) and p.get("id") == pub_id) else p
                    for p in detail.get("publications", [])
                ]
                detail["publications"] = merged
        return detail

    def fetch_audit_report(self) -> dict[str, Any]:
        """Fetch all submissions with full metadata and build the audit report."""
        summaries = self.fetch_all_submission_summaries()
        submission_ids = [s["id"] for s in summaries if "id" in s]
        if not submission_ids:
            return build_audit_report([], self.config.journal_path)

        details_by_id: dict[int, dict[str, Any]] = {}
        worker_count = min(self.config.max_workers, len(submission_ids))
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            future_map = {
                pool.submit(self.fetch_submission_detail, sub_id): sub_id
                for sub_id in submission_ids
            }
            for future in as_completed(future_map):
                sub_id = future_map[future]
                details_by_id[sub_id] = future.result()

        ordered_details = [details_by_id[sub_id] for sub_id in submission_ids if sub_id in details_by_id]
        return build_audit_report(ordered_details, self.config.journal_path)
