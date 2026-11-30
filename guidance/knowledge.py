"""Document ingestion and lightweight TF-IDF retrieval for call-time grounding."""

import math
import re

from .models import KnowledgeDocument

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf"}
TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def extract_text(upload):
    extension = "." + upload.name.rsplit(".", 1)[-1].lower() if "." in upload.name else ""
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError("Upload a TXT, Markdown or PDF document.")
    if upload.size > MAX_UPLOAD_BYTES:
        raise ValueError("Document must be 5 MB or smaller.")
    if extension == ".pdf":
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError

        try:
            text = "\n".join(page.extract_text() or "" for page in PdfReader(upload).pages)
        except PyPdfError as exc:
            raise ValueError("Upload a readable, unlocked PDF.") from exc
    else:
        text = upload.read().decode("utf-8-sig")
    text = text.strip()
    if not text:
        raise ValueError("The uploaded document contains no readable text.")
    return text


def _chunks(document):
    for section in re.split(r"\n\s*\n", document.content):
        section = section.strip()
        while section:
            yield document.title, section[:1200]
            section = section[1000:]


def retrieve(query, owner_id, limit=3):
    query_terms = {term.casefold() for term in TOKEN_RE.findall(query)}
    if not query_terms:
        return []

    documents = KnowledgeDocument.objects.filter(owner_id=owner_id).only("title", "content")
    chunks = [item for document in documents for item in _chunks(document)]
    if not chunks:
        return []

    tokenized = [{term.casefold() for term in TOKEN_RE.findall(text)} for _, text in chunks]
    document_frequency = {
        term: sum(term in terms for terms in tokenized)
        for term in query_terms
    }
    ranked = []
    for (title, text), terms in zip(chunks, tokenized):
        score = sum(math.log(1 + len(chunks) / (1 + document_frequency[term])) for term in query_terms if term in terms)
        if score:
            ranked.append((score, title, text))
    ranked.sort(key=lambda result: result[0], reverse=True)
    return [{"title": title, "text": text} for _, title, text in ranked[:limit]]
