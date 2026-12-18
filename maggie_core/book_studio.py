import html
import json
import re
import shutil
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path


def book_directory(output_dir):
    root = Path(output_dir) / "books"
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def _book_path(output_dir, filename):
    root = book_directory(output_dir)
    path = (root / filename).resolve()
    if path.parent != root or path.suffix.lower() != ".md":
        raise ValueError("Book files must be Markdown files inside the books workspace.")
    if not path.is_file():
        raise FileNotFoundError(f"Book not found: {path.name}")
    return path


def create_book(output_dir, title, author="", language="eng", isbn13=""):
    title = title.strip()[:120] or "Untitled Book"
    root = book_directory(output_dir)
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", title).strip("-").lower()[:48] or "book"
    path = root / f"{slug}-{uuid.uuid4().hex[:6]}.md"
    path.write_text(
        f"# {title}\n\n## Synopsis\n\nWrite a short summary here.\n\n"
        "## Chapter 1\n\nDraft begins here.\n",
        encoding="utf-8",
    )
    metadata = {
        "title": title,
        "author": author.strip()[:120] or "Author Name",
        "language": language.strip().lower() or "eng",
        "isbn13": isbn13.strip(),
        "publisher": "",
        "rights": "",
        "identifier": "urn:uuid:" + str(uuid.uuid4()),
    }
    if metadata["isbn13"] and not valid_isbn13(metadata["isbn13"]):
        path.unlink(missing_ok=True)
        raise ValueError("ISBN-13 checksum is invalid.")
    if not re.fullmatch(r"[a-z]{3}", metadata["language"]):
        path.unlink(missing_ok=True)
        raise ValueError("Language must be an ISO 639-2 three-letter code, such as eng or fra.")
    path.with_suffix(".meta.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path


def valid_isbn13(value):
    isbn = re.sub(r"[-\s]", "", value)
    if not re.fullmatch(r"97[89]\d{10}", isbn):
        return False
    checksum = sum(int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(isbn[:12]))
    return (10 - checksum % 10) % 10 == int(isbn[-1])


def validate_book(output_dir, filename):
    path = _book_path(output_dir, filename)
    metadata_path = path.with_suffix(".meta.json")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
    content = path.read_text(encoding="utf-8")
    warnings = []
    isbn = metadata.get("isbn13", "")
    if isbn and not valid_isbn13(isbn):
        warnings.append("ISBN-13 checksum is invalid.")
    if not metadata.get("author") or metadata.get("author") == "Author Name":
        warnings.append("Replace the placeholder author name.")
    if not re.fullmatch(r"[a-z]{3}", metadata.get("language", "")):
        warnings.append("Language must be an ISO 639-2 three-letter code, such as eng or fra.")
    if re.search(r"!\[\s*\]\(", content):
        warnings.append("Every image needs meaningful alternative text for accessibility.")
    headings = [len(match.group(1)) for match in re.finditer(r"^(#{1,6})\s+", content, re.M)]
    if headings and headings[0] != 1:
        warnings.append("Use one top-level heading for the book title.")
    if any(current > previous + 1 for previous, current in zip(headings, headings[1:])):
        warnings.append("Heading levels skip a level; check navigable structure.")
    return warnings


def _metadata(path):
    metadata_path = path.with_suffix(".meta.json")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
    metadata.setdefault("title", path.stem)
    metadata.setdefault("author", "Author Name")
    metadata.setdefault("language", "eng")
    metadata.setdefault("isbn13", "")
    metadata.setdefault("publisher", "")
    metadata.setdefault("rights", "")
    metadata.setdefault(
        "identifier",
        "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, str(path.resolve()))),
    )
    return metadata


def _onix_metadata(path, metadata):
    import xml.etree.ElementTree as ET

    if not valid_isbn13(metadata["isbn13"]):
        raise ValueError("ONIX export requires a valid ISBN-13 supplied by the publisher.")
    root = ET.Element("ONIXMessage", {"release": "3.0"})
    header = ET.SubElement(root, "Header")
    sender = ET.SubElement(header, "Sender")
    ET.SubElement(sender, "SenderName").text = metadata["publisher"] or metadata["author"]
    ET.SubElement(header, "SentDateTime").text = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    product = ET.SubElement(root, "Product")
    ET.SubElement(product, "RecordReference").text = path.stem
    ET.SubElement(product, "NotificationType").text = "03"
    identifier = ET.SubElement(product, "ProductIdentifier")
    ET.SubElement(identifier, "ProductIDType").text = "15"
    ET.SubElement(identifier, "IDValue").text = re.sub(r"[-\s]", "", metadata["isbn13"])
    descriptive = ET.SubElement(product, "DescriptiveDetail")
    ET.SubElement(descriptive, "ProductComposition").text = "00"
    ET.SubElement(descriptive, "ProductForm").text = "DG"
    title_detail = ET.SubElement(descriptive, "TitleDetail")
    ET.SubElement(title_detail, "TitleType").text = "01"
    title_element = ET.SubElement(title_detail, "TitleElement")
    ET.SubElement(title_element, "TitleElementLevel").text = "01"
    ET.SubElement(title_element, "TitleText").text = metadata["title"]
    contributor = ET.SubElement(descriptive, "Contributor")
    ET.SubElement(contributor, "SequenceNumber").text = "1"
    ET.SubElement(contributor, "ContributorRole").text = "A01"
    ET.SubElement(contributor, "PersonName").text = metadata["author"]
    language = ET.SubElement(descriptive, "Language")
    ET.SubElement(language, "LanguageRole").text = "01"
    ET.SubElement(language, "LanguageCode").text = metadata["language"]
    if metadata["publisher"]:
        publishing = ET.SubElement(product, "PublishingDetail")
        publisher = ET.SubElement(publishing, "Publisher")
        ET.SubElement(publisher, "PublishingRole").text = "01"
        ET.SubElement(publisher, "PublisherName").text = metadata["publisher"]
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _save_revision(path):
    versions = path.parent / ".versions" / path.stem
    versions.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    revision = versions / f"{stamp}.md"
    shutil.copyfile(path, revision)
    return revision


def edit_book(output_dir, filename, instruction, generate):
    path = _book_path(output_dir, filename)
    content = path.read_text(encoding="utf-8")
    if len(content) > 40_000:
        raise ValueError("Book draft exceeds the 40 KB editing limit.")
    if not instruction.strip() or len(instruction) > 2000:
        raise ValueError("Provide an editing instruction of at most 2000 characters.")
    messages = [
        {
            "role": "system",
            "content": (
                "You are a careful book editor. Follow the author's instruction, "
                "preserve meaning and voice, and return only the revised Markdown."
            ),
        },
        {
            "role": "user",
            "content": f"Editing request:\n{instruction}\n\nCurrent manuscript:\n{content}",
        },
    ]
    revised = generate(messages)
    if not isinstance(revised, str) or not revised.strip():
        raise RuntimeError("The selected model did not return a revised manuscript.")
    _save_revision(path)
    path.write_text(revised, encoding="utf-8")
    return path


def proofread_book(output_dir, filename, generate):
    path = _book_path(output_dir, filename)
    content = path.read_text(encoding="utf-8")
    if len(content) > 40_000:
        raise ValueError("Book draft exceeds the 40 KB proofreading limit.")
    messages = [
        {
            "role": "system",
            "content": (
                "Proofread the supplied manuscript. Return concise, actionable "
                "suggestions grouped by spelling, grammar, consistency, and clarity. "
                "Do not rewrite or claim fact-checking you did not perform."
            ),
        },
        {"role": "user", "content": content},
    ]
    report = generate(messages)
    if not isinstance(report, str) or not report.strip():
        raise RuntimeError("The selected model did not return proofreading notes.")
    report_path = path.with_name(path.stem + ".proofread.md")
    report_path.write_text(report, encoding="utf-8")
    return report_path


def publish_book(output_dir, filename, format_name="html"):
    path = _book_path(output_dir, filename)
    metadata = _metadata(path)
    if format_name == "html":
        body = html.escape(path.read_text(encoding="utf-8"))
        destination = path.with_suffix(".html")
        destination.write_text(
            f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(metadata["title"])}</title>
<style>body{{max-width:760px;margin:4rem auto;padding:0 1.2rem;background:#08090b;
color:#e5e4e2;font:18px/1.7 Georgia,serif}}article{{white-space:pre-wrap}}
h1{{color:#d6b45a}}</style><article>{body}</article></html>""",
            encoding="utf-8",
        )
        return destination
    if format_name == "onix":
        destination = path.with_suffix(".onix.xml")
        destination.write_bytes(_onix_metadata(path, metadata))
        return destination
    if format_name not in ("epub", "pdf"):
        raise ValueError("Supported publishing formats are HTML, EPUB, and PDF.")
    pandoc = shutil.which("pandoc")
    if not pandoc:
        raise RuntimeError("Install Pandoc to export EPUB or PDF.")
    destination = path.with_suffix("." + format_name)
    command = [pandoc, str(path), "--output", str(destination)]
    if format_name == "epub":
        language_map = {
            "eng": "en", "fra": "fr", "deu": "de", "spa": "es",
            "ita": "it", "por": "pt", "jpn": "ja", "zho": "zh",
            "ara": "ar", "rus": "ru",
        }
        language = metadata["language"]
        if not re.fullmatch(r"[a-z]{3}", language):
            raise ValueError("EPUB export requires an ISO 639-2 language code.")
        command.extend(["--to=epub3", "--metadata", "title=" + metadata["title"],
                        "--metadata", "author=" + metadata["author"],
                        "--metadata", "lang=" + language_map.get(language, language),
                        "--metadata", "identifier=" + metadata["identifier"],
                        "--metadata", "accessibilityFeature=structuralNavigation"])
        if metadata["isbn13"]:
            if not valid_isbn13(metadata["isbn13"]):
                raise ValueError("ISBN-13 checksum is invalid.")
            command.extend(["--metadata", "identifier=urn:isbn:" + re.sub(r"[-\s]", "", metadata["isbn13"])])
    else:
        command.extend(["--pdf-engine=xelatex", "-V", "papersize=a5paper", "-V", "geometry:margin=20mm"])
    subprocess.run(command, check=True, timeout=120)
    if format_name == "epub":
        epubcheck = shutil.which("epubcheck")
        if epubcheck:
            subprocess.run([epubcheck, str(destination)], check=True, timeout=120)
    return destination
