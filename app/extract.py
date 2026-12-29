import io
import re
import zipfile
from xml.etree import ElementTree as ET

MAX_CHARS = 120_000

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml",
    ".xml", ".html", ".htm", ".log", ".ini", ".conf", ".toml", ".sql",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".kt", ".go", ".rs", ".c", ".h",
    ".cpp", ".hpp", ".cs", ".php", ".rb", ".swift", ".sh", ".bat", ".ps1", ".vue", ".css", ".scss",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}
MAX_UPLOAD_BYTES = 30 * 1024 * 1024


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return data.decode("latin-1", errors="ignore")


def _pdf_to_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise ValueError("服务器缺少 pypdf，无法解析 PDF") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise ValueError("PDF 已加密，无法提取文本") from exc
        parts = []
        for i, page in enumerate(reader.pages):
            if i >= 300:
                parts.append("\n[...PDF 页数过多，已截断]")
                break
            try:
                parts.append(page.extract_text() or "")
            except Exception:
                parts.append("")
        return "\n".join(parts)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("PDF 文件损坏或格式不支持，无法解析") from exc


def _docx_to_text(data: bytes) -> str:
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            xml = zf.read("word/document.xml")
        root = ET.fromstring(xml)
    except Exception as exc:
        raise ValueError("Word 文件损坏或格式不支持（仅支持 .docx）") from exc
    lines = []
    for p in root.iter(ns + "p"):
        texts = [t.text or "" for t in p.iter(ns + "t")]
        lines.append("".join(texts))
    return "\n".join(lines)


def _html_to_text(data: bytes) -> str:
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(_decode(data), "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        return soup.get_text("\n", strip=True)
    except Exception:
        return _decode(data)


def extract_text(filename: str, data: bytes) -> str:
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("文件超过 30MB 限制")
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if ext in IMAGE_EXTS:
        raise ValueError("暂不支持图片文件，请上传文本、代码、PDF、Word(.docx) 或 CSV 等文件")
    if ext == ".pdf":
        text = _pdf_to_text(data)
    elif ext == ".docx":
        text = _docx_to_text(data)
    elif ext in (".html", ".htm"):
        text = _html_to_text(data)
    elif ext in TEXT_EXTS or ext == "":
        text = _decode(data)
        # 二进制文件（含大量控制字符）直接拒绝
        sample = text[:4000]
        if sample and sum(1 for ch in sample if ord(ch) < 9 or 13 < ord(ch) < 32) > len(sample) * 0.1:
            raise ValueError("无法识别的二进制文件，请上传文本类文件")
    else:
        text = _decode(data)
        sample = text[:4000]
        if sum(1 for ch in sample if ord(ch) < 9 or 13 < ord(ch) < 32) > max(1, len(sample)) * 0.1:
            raise ValueError(f"暂不支持 .{ext.lstrip('.')} 格式的文件")
    text = re.sub(r"\r\n?", "\n", text).strip()
    if not text:
        raise ValueError("未能从文件中提取到文本内容")
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n[...内容过长，已截断]"
    return text
