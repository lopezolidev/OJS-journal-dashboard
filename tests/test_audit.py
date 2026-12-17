"""Unit tests for OJS metadata auditing and HTTP client."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import unittest
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

from ojs_client import (
    OJSClient,
    OJSConfig,
    audit_submission,
    build_audit_report,
    extract_affiliations,
    extract_keywords,
)
from server import create_server


class MetadataAuditTests(unittest.TestCase):
    """Tests pure metadata extraction and completeness rules."""

    def test_extract_affiliations_supports_ojs35_and_legacy(self) -> None:
        ojs35_author = {
            "affiliations": [
                {"name": {"es": "Universidad Central", "en": "Central University"}},
                {"rorObject": {"name": {"en": "National Lab"}}},
            ]
        }
        self.assertEqual(
            extract_affiliations(ojs35_author, "es"),
            ["Universidad Central", "National Lab"],
        )

        legacy_author = {"affiliation": {"es": "Instituto Tecnológico"}}
        self.assertEqual(extract_affiliations(legacy_author, "es"), ["Instituto Tecnológico"])

        empty_author = {"affiliations": [{"name": {"es": "   "}}], "affiliation": {"es": ""}}
        self.assertEqual(extract_affiliations(empty_author, "es"), [])

    def test_extract_keywords_handles_localized_and_empty(self) -> None:
        pub = {"keywords": {"es": ["Datos", "OJS"], "en": ["OJS", "Metadata"]}}
        self.assertEqual(extract_keywords(pub, "es"), ["Datos", "OJS", "Metadata"])

        empty_pub = {"keywords": {"es": [], "en": ["  "]}}
        self.assertEqual(extract_keywords(empty_pub, "es"), [])

    def test_audit_submission_detects_all_missing_fields(self) -> None:
        submission = {
            "id": 42,
            "currentPublicationId": 102,
            "stageId": 3,
            "status": 1,
            "urlWorkflow": "http://localhost/index.php/ojs_sample/workflow/index/42/3",
            "publications": [
                {
                    "id": 101,
                    "locale": "es",
                    "title": {"es": "Versión vieja"},
                    "keywords": {"es": ["vieja"]},
                    "authors": [],
                },
                {
                    "id": 102,
                    "locale": "es",
                    "fullTitle": {"es": "Análisis de metadatos"},
                    "keywords": {"es": []},
                    "authors": [
                        {
                            "id": 1,
                            "givenName": {"es": "Ana"},
                            "familyName": {"es": ""},
                            "affiliations": [],
                            "orcid": "",
                            "email": "ana@example.org",
                        },
                        {
                            "id": 2,
                            "givenName": {"es": "Luis"},
                            "familyName": {"es": "Pérez"},
                            "affiliations": [{"name": {"es": "UNAM"}}],
                            "orcid": "https://orcid.org/0000-0002-1825-0097",
                            "email": "luis@example.org",
                        },
                    ],
                },
            ],
        }

        audited = audit_submission(submission)
        self.assertEqual(audited["publicationId"], 102)
        self.assertTrue(audited["missingKeywords"])
        self.assertFalse(audited["isComplete"])
        self.assertEqual(audited["incompleteAuthorCount"], 1)

        ana, luis = audited["authors"]
        self.assertEqual(ana["missingFields"], ["Apellido", "Institución", "ORCID"])
        self.assertFalse(ana["isComplete"])
        self.assertTrue(luis["isComplete"])
        self.assertEqual(luis["missingFields"], [])

        report = build_audit_report([submission], "ojs_sample")
        self.assertEqual(report["summary"]["totalArticles"], 1)
        self.assertEqual(report["summary"]["incompleteArticles"], 1)
        self.assertEqual(report["summary"]["fieldCounts"]["missing_orcid"], 1)
        self.assertEqual(report["summary"]["fieldCounts"]["missing_affiliation"], 1)
        self.assertEqual(report["summary"]["fieldCounts"]["missing_family_name"], 1)
        self.assertEqual(report["summary"]["fieldCounts"]["missing_keywords"], 1)
        self.assertEqual(len(report["authorIssues"]), 1)
        self.assertEqual(report["authorIssues"][0]["authorName"], "Ana")


class MockOJSServerTests(unittest.TestCase):
    """Tests OJSClient pagination, Bearer auth, and publication detail fallback."""

    def test_client_fetches_paginated_submissions_and_publication_fallback(self) -> None:
        captured_headers: list[str | None] = []

        class MockHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                captured_headers.append(self.headers.get("Authorization"))
                parsed = urlparse(self.path)
                qs = parse_qs(parsed.query)

                if parsed.path == "/index.php/ojs_sample/api/v1/submissions":
                    offset = int(qs.get("offset", ["0"])[0])
                    payload = (
                        {"itemsMax": 2, "items": [{"id": 10}]}
                        if offset == 0
                        else {"itemsMax": 2, "items": [{"id": 11}]}
                    )
                elif parsed.path == "/index.php/ojs_sample/api/v1/submissions/10":
                    # Simulates detail where publication omits `keywords`, triggering fallback.
                    payload = {
                        "id": 10,
                        "currentPublicationId": 200,
                        "stageId": 1,
                        "status": 1,
                        "publications": [{"id": 200, "title": {"es": "Artículo 10"}}],
                    }
                elif parsed.path == "/index.php/ojs_sample/api/v1/submissions/10/publications/200":
                    payload = {
                        "id": 200,
                        "locale": "es",
                        "title": {"es": "Artículo 10"},
                        "keywords": {"es": ["Revista"]},
                        "authors": [
                            {
                                "id": 5,
                                "givenName": {"es": "Carla"},
                                "familyName": {"es": "Gómez"},
                                "affiliations": [{"name": {"es": "UCR"}}],
                                "orcid": "",
                                "email": "",
                            }
                        ],
                    }
                elif parsed.path == "/index.php/ojs_sample/api/v1/submissions/11":
                    payload = {
                        "id": 11,
                        "currentPublicationId": 201,
                        "stageId": 4,
                        "status": 3,
                        "publications": [
                            {
                                "id": 201,
                                "locale": "es",
                                "title": {"es": "Artículo 11"},
                                "keywords": {"es": ["Ciencia"]},
                                "authors": [
                                    {
                                        "id": 6,
                                        "givenName": {"es": "Mario"},
                                        "familyName": {"es": "Ruiz"},
                                        "affiliations": [{"name": {"es": "CSIC"}}],
                                        "orcid": "https://orcid.org/0000-0001-2345-6789",
                                        "email": "mario@example.org",
                                    }
                                ],
                            }
                        ],
                    }
                else:
                    self.send_response(HTTPStatus.NOT_FOUND)
                    self.end_headers()
                    return

                body = json.dumps(payload).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            config = OJSConfig(
                base_url=f"http://127.0.0.1:{port}",
                journal_path="ojs_sample",
                api_token="secret-token",
            )
            report = OJSClient(config).fetch_audit_report()
        finally:
            server.shutdown()
            server.server_close()

        self.assertTrue(all(h == "Bearer secret-token" for h in captured_headers))
        self.assertEqual(report["summary"]["totalArticles"], 2)
        self.assertEqual(report["summary"]["completeArticles"], 1)
        self.assertEqual(report["summary"]["incompleteArticles"], 1)
        self.assertEqual(report["summary"]["fieldCounts"]["missing_orcid"], 1)
        self.assertEqual(report["summary"]["fieldCounts"]["missing_email"], 1)


class DashboardServerTests(unittest.TestCase):
    """Tests HTTP dashboard static assets and health endpoint."""

    def test_serves_index_and_health(self) -> None:
        server = create_server(host="127.0.0.1", port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read().decode("utf-8")), {"status": "ok"})
            with urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                html = resp.read().decode("utf-8")
                self.assertIn("Auditoría de Metadatos", html)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
