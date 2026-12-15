from pathlib import Path

from factory.broker import Catalog

FIXTURES = Path(__file__).with_name("fixtures")
DOCS_KIND = "versioned-docs"
DOCS_KEY = "factory-handbook@1"


def p1_catalog() -> Catalog:
    return Catalog(entries={(DOCS_KIND, DOCS_KEY): FIXTURES / "factory-handbook.md"})
