"""Split TypeScript or JavaScript into tokens. Enough to find comments, strings and calls."""

import re
from dataclasses import dataclass

WORD = re.compile(r"[A-Za-z_$][\w$]*")
NUMBER = re.compile(r"\d[\w.]*")
SPACE = re.compile(r"\s+")
REGEX = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/[a-z]*")
PUNCTUATION = re.compile(r"=>|===|!==|==|!=|\?\?|\?\.|&&|\|\||\.\.\.|.", re.S)
STRING = {
    "'": re.compile(r"'(?:\\.|[^'\\\n])*'", re.S),
    '"': re.compile(r'"(?:\\.|[^"\\\n])*"', re.S),
}
BEFORE_REGEX = {"return", "typeof", "case", "in", "of", "do", "else", "void", "throw", "await"}
CLOSERS = {")": "(", "]": "[", "}": "{"}


@dataclass(frozen=True)
class Token:
    kind: str  # word, number, string, template, regex, comment or punctuation
    text: str
    line: int


def tokenize(code: str) -> list[Token]:
    tokens: list[Token] = []
    last: Token | None = None  # last token that is not a comment
    at, line = 0, 1
    while at < len(code):
        if space := SPACE.match(code, at):
            line += space[0].count("\n")
            at = space.end()
            continue
        kind, end = scan(code, at, last)
        token = Token(kind, code[at:end], line)
        tokens.append(token)
        if kind != "comment":
            last = token
        line += token.text.count("\n")
        at = end
    return tokens


def scan(code: str, at: int, last: Token | None) -> tuple[str, int]:
    char = code[at]
    if code.startswith("/*", at):
        end = code.find("*/", at + 2)
        return "comment", len(code) if end < 0 else end + 2
    # In JSX text, "https://..." is not a comment.
    if code.startswith("//", at) and code[at - 1 : at] != ":":
        end = code.find("\n", at)
        return "comment", len(code) if end < 0 else end
    if char == "`":
        return "template", template_end(code, at)
    # An apostrophe in JSX text has no pair on its line, so it stays punctuation.
    if char in STRING and (string := STRING[char].match(code, at)):
        return "string", string.end()
    if char == "/" and starts_regex(last) and (regex := REGEX.match(code, at)):
        return "regex", regex.end()
    for kind, pattern in (("word", WORD), ("number", NUMBER)):
        if found := pattern.match(code, at):
            return kind, found.end()
    found = PUNCTUATION.match(code, at)
    assert found
    return "punctuation", found.end()


def starts_regex(last: Token | None) -> bool:
    if last is None:
        return True
    if last.kind == "punctuation":
        return last.text not in {")", "]", "}", "<"}
    return last.text in BEFORE_REGEX


def template_end(code: str, at: int) -> int:
    at += 1
    depth = 0
    while at < len(code):
        if code[at] == "\\":
            at += 2
        elif depth and code[at] == "`":
            at = template_end(code, at)
        elif code.startswith("${", at):
            depth += 1
            at += 2
        elif depth and code[at] in "{}":
            depth += 1 if code[at] == "{" else -1
            at += 1
        elif code[at] == "`":
            return at + 1
        else:
            at += 1
    return at


def pair_up(tokens: list[Token]) -> dict[int, int]:
    """Map each opening bracket to the index of its closing one."""
    pairs = {}
    open_at: list[int] = []
    for index, token in enumerate(tokens):
        if token.kind != "punctuation":
            continue
        if token.text in CLOSERS.values():
            open_at.append(index)
        elif opener := CLOSERS.get(token.text):
            # Skip openers without a pair, which JSX text can leave behind.
            depth = next(
                (d for d, o in enumerate(reversed(open_at)) if tokens[o].text == opener), None
            )
            if depth is not None:
                del open_at[len(open_at) - depth :]
                pairs[open_at.pop()] = index
    return pairs
