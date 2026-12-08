"""Throwaway backend for the browser test: its own database, Qdrant collection, storage and
secrets on :8010, so neither the running API nor dev data is touched. Run from the repo root."""

import asyncio
import os
import secrets
import shutil
import subprocess
from pathlib import Path

import asyncpg
from docx import Document
from pptx import Presentation
from pptx.util import Inches
from qdrant_client import QdrantClient
from sqlalchemy.engine import make_url

from doc_intel.core.config import get_settings

DB, COLLECTION, PORT = "doc_intel_e2e", "doc_chunks_e2e", "8010"
TMP = Path(__file__).parent / ".tmp"


def database_url(url: str, database: str, driver: str = "postgresql+asyncpg") -> str:
    """`url` pointed at `database`, also when the original names it in the query string."""
    out = make_url(url).set(drivername=driver, database=database)
    out = out.difference_update_query(["database", "dbname"])
    if out.database != database:
        raise SystemExit("refusing to continue: not the throwaway database")
    return out.render_as_string(hide_password=False)


async def fresh_database(url: str) -> None:
    admin = await asyncpg.connect(database_url(url, "postgres", "postgresql"))
    await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    await admin.execute(f"CREATE DATABASE {DB}")
    await admin.close()


def fixtures() -> None:
    doc = Document()
    doc.add_paragraph().add_run("PROJECT NOTES").bold = True
    doc.add_paragraph("The project is the Falcon Depot Upgrade.")
    doc.add_paragraph("The project owner is Priya Nair.")
    doc.add_paragraph().add_run("MONEY").bold = True
    doc.add_paragraph("The approved budget is AED 4.2m.")
    doc.save(TMP / "falcon_notes.docx")
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    for i, line in enumerate(
        ["Project: {{project_name}}", "Owner: {{project_owner}}", "Budget: {{approved_budget}}"]
    ):
        box = slide.shapes.add_textbox(Inches(1), Inches(1 + i), Inches(8), Inches(0.8))
        box.text_frame.text = line
    deck.save(TMP / "status_template.pptx")
    (TMP / "broken.pdf").write_bytes(b"this is not a pdf")


def main() -> None:
    settings = get_settings()
    shutil.rmtree(TMP, ignore_errors=True)
    (TMP / "templates").mkdir(parents=True)
    fixtures()
    asyncio.run(fresh_database(settings.database_url))
    key = settings.qdrant_api_key
    QdrantClient(
        url=settings.qdrant_url, api_key=key.get_secret_value() if key else None
    ).delete_collection(COLLECTION)
    env = os.environ | {
        "DATABASE_URL": database_url(settings.database_url, DB),
        "QDRANT_COLLECTION": COLLECTION,
        "STORAGE_ROOT": str(TMP / "storage"),
        "TEMPLATES_DIR": str(TMP / "templates"),
        "PIPE_SHARED_SECRET": os.environ["E2E_TOKEN"],
        "SIGNING_SECRET": secrets.token_hex(32),
        "PUBLIC_BASE_URL": f"http://127.0.0.1:{PORT}",
    }
    subprocess.run([".venv/bin/alembic", "upgrade", "head"], env=env, check=True)
    os.execve(  # noqa: S606 (replaces this process, so Playwright stops the server itself)
        ".venv/bin/uvicorn",
        ["uvicorn", "doc_intel.main:app", "--host", "127.0.0.1", "--port", PORT],
        env,
    )


main()
