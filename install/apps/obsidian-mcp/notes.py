"""Markdownの構造を行番号付きで読む。Obsidian本体やプラグインは実行しない。"""

from collections import defaultdict
from pathlib import PurePosixPath
import posixpath
import re
from urllib.parse import unquote

import yaml


YAML_LOADER = getattr(yaml, "CBaseLoader", yaml.BaseLoader)
HEADER = re.compile(r"\A---[ \t]*\n(.*?)^---[ \t]*(?:\n|\Z)", re.M | re.S)
FENCE = re.compile(r"^ {0,3}([~]{3,}|[\x60]{3,})")
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$")
TAG = re.compile(r"(?<![\w/\\])#([\w/-]+)")
LINK = re.compile(r"(?<!\\)\[\[([^\[\]\n]+)\]\]|(?<!\\)\[[^\]\n]*\]\((<[^>\n]+>|[^()\s]+)(?:\s+\"[^\"]*\")?\)")


def frontmatter(text):
    match = HEADER.match(text)
    if not match and re.match(r"^---[ \t]*(?:\n|$)", text):
        raise ValueError("プロパティの閉じ区切りを確認してください")
    return match


def fields(text):
    header = frontmatter(text)
    if not header:
        return {}
    # 日付や yes/no を変換せず、ノートの文字列または文字列の配列として返す。
    try:
        data = yaml.load(header[1], Loader=YAML_LOADER) or {}
    except (yaml.YAMLError, RecursionError, ValueError):
        raise ValueError("プロパティのYAMLを確認してください") from None
    if not isinstance(data, dict):
        raise ValueError("プロパティはキーと値で記述してください")
    result = {}
    for key, value in data.items():
        if isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            result[key] = value
    return result


def body_lines(text):
    header = frontmatter(text)
    start = header.end() if header else 0
    fence = None
    for number, line in enumerate(text[start:].split("\n"), 1 + text.count("\n", 0, start)):
        if fence:
            stripped = line.strip()
            if stripped.startswith(fence) and not stripped.strip(fence[0]):
                fence = None
        elif match := FENCE.match(line):
            fence = match[1]
        else:
            yield number, line


def outline(text):
    headings = []
    stack = []
    for number, line in body_lines(text):
        if match := HEADING.match(line):
            level = len(match[1])
            while stack and stack[-1]["level"] >= level:
                stack.pop()["end_line"] = number - 1
            item = {"heading": re.sub(r"[ \t]+#+$", "", match[2]), "level": level,
                    "line": number, "end_line": None}
            headings.append(item)
            stack.append(item)
    last = line_count(text)
    for item in stack:
        item["end_line"] = last
    return headings


def line_count(text):
    return max(1, text.count("\n") + int(not text.endswith("\n")))


def section(text, heading):
    matches = [h for h in outline(text) if h["heading"] == heading]
    if len(matches) != 1:
        raise ValueError("見出しが一意に決まりません。outlineで行番号を確認してください")
    return matches[0]


def after_line(text, line):
    # 検索と同じくLFだけで数え、本文中のUnicode区切り文字を改行として扱わない。
    start = 0
    for _ in range(line):
        end = text.find("\n", start)
        if end == -1:
            return len(text)
        start = end + 1
    return start


def bounds(text, heading=None, start_line=None, end_line=None):
    if heading is not None:
        if start_line is not None or end_line is not None:
            raise ValueError("見出しと行範囲は同時に指定できません")
        item = section(text, heading)
        return item["line"], item["end_line"]
    first = start_line if start_line is not None else 1
    last = end_line if end_line is not None else line_count(text)
    if not 1 <= first <= last <= line_count(text):
        raise ValueError("行範囲は1行目から最終行までの範囲で指定してください")
    return first, last


def insert(text, content, *, before, heading, inline):
    if not content.strip():
        raise ValueError("追記する内容を指定してください")
    if heading is not None:
        item = section(text, heading)
        line = item["line"] if before else item["end_line"]
        index = after_line(text, line)
    elif before:
        header = frontmatter(text)
        index = header.end() if header else 0
    else:
        index = len(text)
    left, right = text[:index], text[index:]
    if inline and index and left.endswith("\n") and not before:
        left, right = left[:-1], "\n" + right
    if not inline:
        if left and not left.endswith("\n") and not content.startswith("\n"):
            left += "\n"
        if (right or text.endswith("\n")) and not content.endswith("\n"):
            content += "\n"
    return left + content + right


def replace_unique(text, changes):
    if not 1 <= len(changes) <= 20:
        raise ValueError("置換は1〜20件で指定してください")
    spans = []
    for old, new in changes:
        pos = text.find(old)
        if not old.strip() or pos < 0 or text.find(old, pos + 1) != -1:
            raise ValueError("置換元が一意に決まりません。前後の行を含めてください")
        if not new.strip():
            raise ValueError("置換後の文字列が空です")
        spans.append((pos, pos + len(old), new))
    cursor, parts = 0, []
    for start, end, replacement in sorted(spans):
        if start < cursor:
            raise ValueError("置換範囲が重複しています")
        parts.extend((text[cursor:start], replacement))
        cursor = end
    return "".join(parts) + text[cursor:]


def tags(text, props):
    raw = props.get("tags", [])
    if isinstance(raw, str):
        raw = re.split(r"[,\s]+", raw)
    names = {name.lstrip("#") for name in raw if name}
    for _, line in body_lines(text):
        if "#" in line:
            plain = LINK.sub("", re.sub(r"\x60[^\x60]*\x60", "", line))
            names.update(t for t in TAG.findall(plain) if not t.isdecimal())
    return sorted(names)


class Links:
    """同名の候補が複数あるときに、別のノートへのリンクを推測しない。"""

    def __init__(self, paths, attachments=()):
        self.attachments = attachments
        self.paths = set(paths)
        self.by_name = defaultdict(list)
        for path in paths:
            self.by_name[PurePosixPath(path).name].append(path)

    def resolve(self, source, target, wiki):
        if not target:
            return source
        if not target.lower().endswith(".md") and PurePosixPath(target).suffix.lower() not in self.attachments:
            target += ".md"
        local = posixpath.normpath(posixpath.join(posixpath.dirname(source), target))
        exact = target.lstrip("/")
        for candidate in ([exact, local] if wiki else [local, exact]):
            if candidate in self.paths:
                return candidate
        if wiki and "/" not in target and len(self.by_name[target]) == 1:
            return self.by_name[target][0]
        return None

    def outgoing(self, path, text):
        for number, line in body_lines(text):
            if "[" not in line:
                continue
            for match in LINK.finditer(re.sub(r"\x60[^\x60]*\x60", "", line)):
                wiki = match[1] is not None
                raw = match[1].split("|")[0].rstrip("\\") if wiki else match[2].strip("<>")
                if re.match(r"^[a-zA-Z][\w+.-]*:|^//", raw):
                    continue
                target = unquote(raw.split("#")[0].strip())
                yield {"target": raw, "path": self.resolve(path, target, wiki), "line": number}
