"""Vaultの画像添付を検証し、画像のバイト列を変えずにやり取りする。"""

import base64
from http.client import HTTPSConnection, HTTPException
from io import BytesIO
import re
from time import monotonic
from urllib.parse import urlsplit
from xml.etree import ElementTree

from mcp.types import ImageContent
from PIL import Image
from pydantic import BaseModel, ConfigDict


MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 25_000_000
FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP", ".gif": "GIF"}
EXTENSIONS = frozenset(FORMATS) | {".svg"}
SVG_NS = "{http://www.w3.org/2000/svg}"
SVG_ELEMENTS = set("""
    svg g title desc defs marker style line rect circle ellipse polyline polygon path text tspan
    linearGradient radialGradient stop clipPath
""".split())
SVG_ATTRIBUTES = set("""
    id class role aria-labelledby viewBox preserveAspectRatio width height x y dx dy x1 x2 y1 y2
    cx cy r rx ry d points transform fill fill-opacity fill-rule stroke stroke-width stroke-linecap
    stroke-opacity stroke-linejoin stroke-dasharray stroke-dashoffset opacity font-family font-size
    font-weight font-style text-anchor dominant-baseline style marker-start marker-mid marker-end
    refX refY markerWidth markerHeight orient markerUnits offset stop-color stop-opacity clip-path
    gradientUnits gradientTransform
""".split())


class Upload(BaseModel):
    """ChatGPTのopenai/fileParamsで渡される一時ファイル。"""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    download_url: str
    file_id: str
    mime_type: str = ""
    file_name: str = ""


def download(file):
    # 接続先は固定し、署名付きURLをログやエラーに含めない。リダイレクトもしない。
    try:
        url = urlsplit(file.download_url)
        if (not file.file_id or url.scheme != "https" or not url.path.startswith("/")
                or url.netloc.lower() not in {"files.oaiusercontent.com", "files.oaiusercontent.com:443"}
                or url.fragment):
            raise ValueError
        client = HTTPSConnection("files.oaiusercontent.com", timeout=10)
        try:
            deadline = monotonic() + 20
            client.request("GET", url.path + ("?" + url.query if url.query else ""))
            with client.getresponse() as response:
                if response.status != 200:
                    raise ValueError
                if response.length is not None and response.length > MAX_BYTES:
                    raise OverflowError
                data = bytearray()
                while chunk := response.read1(65536):
                    if monotonic() > deadline:
                        raise TimeoutError
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        raise OverflowError
                return bytes(data)
        finally:
            client.close()
    except OverflowError:
        raise ValueError("画像は8MiB以下にしてください") from None
    except (HTTPException, OSError, ValueError):
        raise ValueError("ChatGPTの一時ファイルを取得できません。画像を添付し直すかBase64で指定してください") from None


def source(file, data_base64):
    if (file is not None) == bool(data_base64):
        raise ValueError("添付したfileまたはdata_base64の片方だけを指定してください")
    if file is not None:
        return download(file)
    if len(data_base64) > 4 * ((MAX_BYTES + 2) // 3):
        raise ValueError("画像は8MiB以下にしてください")
    try:
        return base64.b64decode(data_base64, validate=True)
    except ValueError:
        raise ValueError("画像のBase64が不正です。先頭にdata:を付けずに指定してください") from None


def check_svg(raw):
    # 図表に使う静的な要素と属性だけを許可。スクリプト、外部参照、DTDや処理命令は扱わない。
    if len(raw) > 512 * 1024:
        raise ValueError("SVGは512KiB以下にしてください")
    try:
        text = raw.decode("utf-8-sig")
        if "<!" in text or "<?" in text or "\0" in text:
            raise ValueError
        root = ElementTree.fromstring(text)
        if root.tag != SVG_NS + "svg":
            raise ValueError
        for node in root.iter():
            if node.tag.removeprefix(SVG_NS) not in SVG_ELEMENTS or not node.tag.startswith(SVG_NS):
                raise ValueError
            if not SVG_ATTRIBUTES.issuperset(node.attrib):
                raise ValueError
            values = list(node.attrib.values())
            if node.tag == SVG_NS + "style":
                if len(node):
                    raise ValueError
                values.append(node.text or "")
            for value in values:
                local = re.sub(r"url\(#[\w.-]+\)", "", value, flags=re.I)
                if re.search(r"[@\\]|/\*|url\s*\(|image[-\w]*\s*\(|https?:|data:|javascript:", local, re.I):
                    raise ValueError
    except (ElementTree.ParseError, ValueError):
        raise ValueError("SVGは外部参照やスクリプトを含まない対応形式の静的な図表に限ります") from None


def validate(raw, suffix):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("画像は1バイト以上8MiB以下にしてください")
    if suffix == ".svg":
        check_svg(raw)
        return "image/svg+xml"
    fmt = FORMATS[suffix]
    try:
        with Image.open(BytesIO(raw), formats=[fmt]) as image:
            image.verify()
        # verifyだけでは画素データの途中で切れた画像を見つけられない。
        with Image.open(BytesIO(raw), formats=[fmt]) as image:
            total = 0
            for frame in range(101):
                try:
                    image.seek(frame)
                except EOFError:
                    break
                total += image.width * image.height
                if frame == 100 or total > MAX_PIXELS:
                    raise OverflowError
                image.load()
    except (Image.DecompressionBombError, OverflowError):
        raise ValueError("画像は100フレーム以下、合計2500万画素以下にしてください") from None
    except (OSError, SyntaxError, ValueError, EOFError):
        raise ValueError("画像が壊れているか、形式が拡張子と一致しません") from None
    return "image/" + fmt.lower()


def read(vault, path):
    target = vault.path(path, extensions=EXTENSIONS)
    if not target.is_file():
        raise ValueError("画像がありません。filesで画像のパスを確認してください")
    with target.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    mime = validate(raw, target.suffix.lower())
    return ImageContent(type="image", mimeType=mime, data=base64.b64encode(raw).decode("ascii"))


def create(vault, path, file, data_base64):
    target = vault.path(path, extensions=EXTENSIONS)
    relative = target.relative_to(vault.root)
    if (relative.parts[0] != "Attachments" or len(relative.parts) < 2
            or relative.parts[1].casefold() == "health"):
        raise ValueError("保存先はAttachments/配下です。healthは自動生成用です")
    if any(re.search(r'[\x00-\x1f\[\]#|^*?"<>]|[. ]$', part) for part in relative.parts):
        raise ValueError("Obsidianの埋め込みと端末間同期に使えるファイル名を指定してください")
    if not target.parent.is_dir():
        raise ValueError("保存先には既存のフォルダを指定してください")
    if target.exists():
        raise ValueError("同名ファイルがあります。別名を指定してください")
    raw = source(file, data_base64)
    mime = validate(raw, target.suffix.lower())
    with vault.writing(path, extensions=EXTENSIONS) as destination:
        vault.publish(destination, raw)
    name = relative.as_posix()
    return {"path": name, "mime_type": mime, "bytes": len(raw), "embed": f"![[{name}]]"}
