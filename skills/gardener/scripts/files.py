#!/usr/bin/env python3
"""List the files of a TypeScript or JavaScript project to read next, with hints.

A hint is a line that looks like a weed. Most weeds have no hint, so the files are
meant to be read whole. This only reads files and runs nothing from the project.
"""

import argparse
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import partial
from pathlib import Path

from lexer import Token, pair_up, tokenize

KINDS = {
    "comment-repeats": "a comment made of the words of the code below it",
    "comment-history": "a comment that tells how the code changed",
    "comment-excuse": "a comment that justifies a workaround",
    "comment-dead-code": "code left inside a comment",
    "comment-banner": "a divider",
    "test-no-check": "a test without an assertion",
    "test-same-value": "an assertion that compares a value with itself",
    "test-echo": "a test that expects what its own mock returns",
    "test-recomputed": "an expected value computed by code of the project",
    "test-constant": "a constant compared with its own literal",
    "test-weak": "a test whose assertions accept almost anything",
    "test-calls-only": "a test that only checks calls to mocks",
    "code-tautology": "a condition that is always the same",
    "code-hidden-error": "a catch that hides the error",
    "code-cast": "a cast that turns the type check off",
    "code-timer": "a timer of zero, often a patch for an ordering problem",
    "code-duplicate": "a function with a near copy in another file",
}

SOURCE = re.compile(r"\.[cm]?[jt]sx?$")
SKIPPED = re.compile(
    r"(^|/)(node_modules|vendor|dist|build|out|coverage|\.next)/"
    r"|\.d\.[cm]?ts$|\.min\.js$|\.gen\.|(^|/)(__)?generated(__)?/|\.generated\."
)
TEST = re.compile(r"(^|/)(tests?|__tests__|e2e)/|\.\w*(test|spec|e2e)\.[cm]?[jt]sx?$")
# Components that a generator copies into each project on purpose.
UI_KIT = re.compile(r"(^|/)(components/ui|ai-elements)/")
GENERATED = re.compile(r"@generated|auto-?generated|do not edit", re.I)
MAX_BYTES = 1_000_000
MAX_HINTS = 12


@dataclass(frozen=True)
class Candidate:
    kind: str
    path: str
    line: int
    excerpt: str
    # Names from other files that a test uses. One of them may do the checking.
    uses: frozenset[str] = frozenset()


class Source:
    """One file, with its tokens. `code` leaves the comments out."""

    def __init__(self, path: str, text: str):
        self.path = path
        self.is_test = bool(TEST.search(path))
        self.lines = text.splitlines()
        self.tokens = tokenize(text)
        self.code = [token for token in self.tokens if token.kind != "comment"]
        self.pairs = pair_up(self.code)

    def text(self, start: int, end: int) -> str:
        return " ".join(token.text for token in self.code[start:end])

    def line(self, number: int) -> str:
        return self.lines[number - 1].strip()

    def is_at(self, index: int, *texts: str) -> bool:
        found = self.code[index : index + len(texts)]
        return [token.text for token in found] == list(texts)


# Comments

DIRECTIVE = re.compile(
    r"eslint|prettier|biome|oxlint|@ts-|tslint|istanbul|c8 |v8 |webpack|@vite|copyright|licen[sc]e"
    r"|<reference|#region|#endregion|@generated|@jsx|sourceMappingURL|https?://",
    re.I,
)
HISTORY = re.compile(
    r"\b(used to (be|have|live)|refactored|now (uses?|returns?|calls?|handled)"
    r"|instead of the old|(new|old) (implementation|approach|behaviou?r|version))\b",
    re.I,
)
EXCUSE = re.compile(
    r"\b(work-?around|hack(y|ish)?|quick fix|band-?aid|not ideal|good enough|fixme"
    r"|temporary (fix|solution|patch|measure))\b",
    re.I,
)
DEAD_CODE = re.compile(
    r"^(const|let|var) [\w${\[][^=]*= ?\S|^import .* from ['\"]|^(return|export)\b.*[;({]$"
    r"|^(if|for|while) \(.*[;{)]$|^await [\w$.]+\(|^[\w$.]+\((?!.*\) \w).*\);$|^[\w$.\[\]]+ = .*;$"
    r"|^</?[A-Za-z][^>]*>$"
)
BANNER = re.compile(r"^[\W_]{6,}$|^[-=*#~─]{3,}.*[-=*#~─]{3,}$")
FILLER = """
a an the this that these those it its to of for in on at by with from into and or if is are be we
our all any each new then when so as get set create initialize init handle check make use using
first now just function method class component hook helper returns return variable constant type
interface value values calculate compute define declare call loop iterate store perform process
import export
""".split()


def words(text: str) -> list[str]:
    split = re.sub(r"([a-z\d])([A-Z])", r"\1 \2", text)
    return [stem(word) for word in re.findall(r"[a-z]{2,}|\d+", split.lower())]


def stem(word: str) -> str:
    for ending in ("ing", "ies", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


FILLER_STEMS = {stem(word) for word in FILLER}


def comment_text(raw: str) -> str:
    lines = raw.removeprefix("/*").removesuffix("*/").splitlines()
    clean = [re.sub(r"^\s*(//+|\*+)?\s?", "", line).strip() for line in lines]
    return " ".join(line for line in clean if line)


def find_comments(source: Source) -> Iterator[Candidate]:
    index = 0
    while index < len(source.tokens):
        if source.tokens[index].kind != "comment":
            index += 1
            continue
        block = [source.tokens[index]]
        same_line = [
            t for t in source.tokens[max(0, index - 40) : index] if t.line == block[0].line
        ]
        while index + 1 < len(source.tokens) and continues(block[-1], source.tokens[index + 1]):
            index += 1
            block.append(source.tokens[index])
        index += 1
        text = " ".join(filter(None, (comment_text(token.text) for token in block)))
        if not text or DIRECTIVE.search(text):
            continue
        if kind := comment_kind(block, text, same_line, source.tokens[index : index + 40]):
            yield Candidate(kind, source.path, block[0].line, text)


def continues(above: Token, below: Token) -> bool:
    is_line = above.text.startswith("//") and below.text.startswith("//")
    return below.kind == "comment" and is_line and below.line == above.line + 1


def comment_kind(
    block: list[Token], text: str, same_line: list[Token], after: list[Token]
) -> str | None:
    if any(BANNER.search(comment_text(token.text)) for token in block):
        return "comment-banner"
    if DEAD_CODE.search(comment_text(block[0].text)):
        return "comment-dead-code"
    if EXCUSE.search(text):
        return "comment-excuse"
    if HISTORY.search(text):
        return "comment-history"
    is_public_doc = block[0].text.startswith("/**") and after[:1] and after[0].text == "export"
    if not is_public_doc and repeats(text, same_line or lines_below(block, after)):
        return "comment-repeats"
    return None


def lines_below(block: list[Token], after: list[Token]) -> list[Token]:
    end = block[-1].line + block[-1].text.count("\n")
    return [token for token in after if end < token.line <= end + 2]


def repeats(text: str, code: list[Token]) -> bool:
    said = [word for word in words(text) if word not in FILLER_STEMS]
    if not code or not said or len(said) > 8:
        return False
    known = set(words(" ".join(token.text for token in code)))
    return all(word in known for word in said)


# Tests

WEAK = {"toBeDefined", "toBeTruthy", "toBeInstanceOf", "toBeInTheDocument", "toThrow", "toBeNull"}
WEAK |= {"toBeUndefined", "toBeTypeOf"}
CALLS = re.compile(
    r"^toHaveBeen(Nth|Last)?Called|^toHaveBeenCalled|^toHaveLastReturned|^toHaveReturned"
)
CHECK = re.compile(r"^(expect|assert|verify|should|check)|Assert")
# These describe a value inside an assertion and check nothing alone.
VALUE_MATCHER = re.compile(
    r"^(any|anything|closeTo|(object|array|string)\w+|assertions|hasAssertions)$"
)
# What the methods of node:assert and chai mean in terms of the matchers above.
ASSERT_METHODS = {
    "ok": "toBeTruthy",
    "exists": "toBeDefined",
    "equal": "toBe",
    "strictEqual": "toBe",
    "deepEqual": "toEqual",
    "deepStrictEqual": "toEqual",
}
MOCK_MAKER = {"fn", "mock", "mockImplementation", "mockImplementationOnce"}
NOT_A_TEST = {
    "describe",
    "step",
    "use",
    "extend",
    "beforeEach",
    "beforeAll",
    "afterEach",
    "afterAll",
}
CONSTANT_WORDS = {"true", "false", "null", "undefined"}
MOCK_RETURN = re.compile(r"^mock(Return|Resolved|Rejected)Value(Once)?$")
TRIVIAL = {"", "true", "false", "null", "undefined", "{ }", "[ ]", "0", "1", "''", '""'}


@dataclass(frozen=True)
class Assertion:
    line: int
    actual: tuple[int, int]
    expected: tuple[int, int]
    matcher: str
    is_negated: bool


def find_test_weeds(source: Source) -> Iterator[Candidate]:
    imported = local_imports(source)
    helpers = checking_helpers(source)
    mocks = mock_values(source)
    tests = list(test_blocks(source))
    shared = {i for i in mocks if not any(start < i < end for _, start, end in tests)}
    for name, start, end in tests:
        returned = {value for i, value in mocks.items() if i in shared or start < i < end}
        line = source.code[start].line
        checks = list(assertions(source, start, end))
        kind = whole_test_kind(checks)
        if kind and not has_other_checks(source, start + 1, end, helpers):
            used = {token.text for token in source.code[start:end]} & imported
            yield Candidate(kind, source.path, line, name, frozenset(used))
        for check in checks:
            if kind := assertion_kind(source, check, returned, imported):
                yield Candidate(kind, source.path, check.line, source.line(check.line))


def has_other_checks(source: Source, start: int, end: int, helpers: set[str]) -> bool:
    """True for checks that `assertions` does not read, such as assert.equal or a helper."""
    for index in range(start, end):
        name = source.code[index].text
        if name == "expect":
            # expect.poll, expect.element and similar
            is_method = source.is_at(index + 1, ".") and index + 3 in source.pairs
            if is_method and not VALUE_MATCHER.search(source.code[index + 2].text):
                return True
            continue
        if is_known_assert(source, index):
            continue
        # chai and should.js can check with a property, as in expect(x).to.be.false
        if source.is_at(index, "to", ".") or source.is_at(index, "should", "."):
            return True
        is_used = any(source.is_at(index + 1, mark) for mark in ("(", ".", "<"))
        if name in helpers or (CHECK.search(name) and is_used):
            return True
    return False


def checking_helpers(source: Source) -> set[str]:
    """Functions of this file that check something, directly or through another one."""
    bodies = {}
    for index in range(len(source.code)):
        if span := function_span(source, index):
            bodies[source.code[index + 1].text] = {t.text for t in source.code[slice(*span)]}
    found = {name for name, words in bodies.items() if any(CHECK.search(word) for word in words)}
    while more := {name for name, words in bodies.items() if words & found} - found:
        found |= more
    return found


def test_blocks(source: Source) -> Iterator[tuple[str, int, int]]:
    for index, token in enumerate(source.code):
        if token.text not in {"it", "test"} or source.is_at(index - 1, "."):
            continue
        at = index + 1
        while source.is_at(at, "."):
            if source.code[at + 1 : at + 2] and source.code[at + 1].text in NOT_A_TEST:
                break
            at += 2
            if source.is_at(at, "(") and source.code[at - 1].text in {
                "each",
                "for",
                "skipIf",
                "runIf",
            }:
                at = source.pairs.get(at, at) + 1
        name = source.code[at + 1] if at + 1 < len(source.code) else None
        if (
            source.is_at(at, "(")
            and at in source.pairs
            and name
            and name.kind in {"string", "template"}
        ):
            is_pending = source.pairs[at] <= at + 3
            if not is_pending:
                yield name.text, index, source.pairs[at]


def assertions(source: Source, start: int, end: int) -> Iterator[Assertion]:
    for index in range(start, end):
        if is_known_assert(source, index):
            method = source.code[index + 2].text
            actual, expected = two_arguments(source, index + 3)
            matcher = ASSERT_METHODS[method]
            yield Assertion(source.code[index].line, actual, expected, matcher, False)
        if not source.is_at(index, "expect", "(") or index + 1 not in source.pairs:
            continue
        close = source.pairs[index + 1]
        at, is_negated = close + 1, False
        while source.is_at(at, ".") and not source.is_at(at + 2, "("):
            is_negated |= source.is_at(at + 1, "not")
            at += 2
        if source.is_at(at, ".") and at + 2 in source.pairs:
            expected = (at + 3, source.pairs[at + 2])
            matcher = source.code[at + 1].text
            yield Assertion(
                source.code[index].line, (index + 2, close), expected, matcher, is_negated
            )


def is_known_assert(source: Source, index: int) -> bool:
    return (
        source.is_at(index, "assert", ".")
        and index + 3 in source.pairs
        and source.code[index + 2].text in ASSERT_METHODS
    )


def two_arguments(source: Source, opening: int) -> tuple[tuple[int, int], tuple[int, int]]:
    close = source.pairs[opening]
    commas = []
    at = opening + 1
    while at < close:
        if source.is_at(at, ","):
            commas.append(at)
        at = source.pairs.get(at, at) + 1
    first, second = [*commas, close, close][:2]
    return (opening + 1, first), (min(first + 1, close), second)


def whole_test_kind(checks: list[Assertion]) -> str | None:
    if not checks:
        return "test-no-check"
    if all(CALLS.search(check.matcher) for check in checks):
        return "test-calls-only"
    if all(is_weak(check) for check in checks):
        return "test-weak"
    return None


def is_weak(check: Assertion) -> bool:
    if check.matcher == "toThrow":
        return check.is_negated
    if check.matcher in {"toBeNull", "toBeUndefined"}:
        return check.is_negated
    return check.matcher in WEAK and not check.is_negated


def assertion_kind(
    source: Source, check: Assertion, returned: set[str], imported: set[str]
) -> str | None:
    actual, expected = source.text(*check.actual), source.text(*check.expected)
    if expected in TRIVIAL or check.is_negated or CALLS.search(check.matcher):
        return None
    if actual == expected:
        # Two calls compared with toBe check that the result is cached.
        is_identity = check.matcher == "toBe" and actual.endswith(")")
        return None if is_identity else "test-same-value"
    if expected in returned:
        return "test-echo"
    tokens = source.code[slice(*check.expected)]
    is_literal = len(tokens) == 1 and tokens[0].kind in {"string", "number"}
    is_equality = check.matcher in {"toBe", "toEqual", "toStrictEqual"}
    if is_literal and is_equality and actual in imported and actual.isupper():
        return "test-constant"
    if any(is_computed(source, index, imported) for index in range(*check.expected)):
        return "test-recomputed"
    return None


def is_computed(source: Source, index: int, imported: set[str]) -> bool:
    """A call to code of the project whose arguments are more than fixed values."""
    if source.code[index].text not in imported or index + 1 not in source.pairs:
        return False
    if not source.is_at(index + 1, "(") or source.is_at(index - 1, "new"):
        return False
    arguments = source.code[index + 2 : source.pairs[index + 1]]
    return any(token.kind == "word" and token.text not in CONSTANT_WORDS for token in arguments)


def mock_values(source: Source) -> dict[int, str]:
    """What each mock returns, by the place where it is set."""
    found = {}
    for index, token in enumerate(source.code):
        if index + 1 not in source.pairs:
            continue
        end = source.pairs[index + 1]
        if MOCK_RETURN.search(token.text):
            found[index] = source.text(index + 2, end)
        elif token.text in MOCK_MAKER:
            arrow = next((i for i in range(index + 2, end) if source.is_at(i, "=>")), None)
            if arrow and not source.is_at(arrow + 1, "{"):
                found[index] = source.text(arrow + 1, end)
    return found


def local_imports(source: Source) -> set[str]:
    """Names imported from files of the project, not from packages."""
    names: set[str] = set()
    index = 0
    while index < len(source.code):
        is_import = source.code[index].text == "import"
        if is_import and not source.is_at(index + 1, "(") and not source.is_at(index + 1, "."):
            end = index + 1
            while end < len(source.code) and source.code[end].kind != "string":
                end += 1
            if end < len(source.code) and re.match(r"['\"](\.|@/|~/|#)", source.code[end].text):
                names |= {t.text for t in source.code[index + 1 : end] if t.kind == "word"}
            index = end
        index += 1
    return names - {"from", "as", "type"}


# Code

LOGGERS = {"console", "logger", "log"}
DEFAULTS = {"", "null", "undefined", "false", "[ ]", "{ }", "''", '""', "0"}


def find_code_weeds(source: Source) -> Iterator[Candidate]:
    code = source.code
    for index, token in enumerate(code):
        if source.is_test:
            return
        if token.text == "catch":
            if hidden_error(source, index):
                yield Candidate(
                    "code-hidden-error", source.path, token.line, catch_excerpt(source, index)
                )
        elif is_tautology(source, index):
            yield Candidate("code-tautology", source.path, token.line, source.line(token.line))
        elif source.is_at(index, "as", "unknown", "as") or (
            token.text == "as"
            and code[index + 1 : index + 2]
            and code[index + 1].text in {"any", "never"}
        ):
            if not source.is_at(index - 2, "as", "unknown"):
                yield Candidate("code-cast", source.path, token.line, source.line(token.line))
        elif token.text == "setTimeout" and index + 1 in source.pairs:
            close = source.pairs[index + 1]
            if source.is_at(close - 2, ",", "0") or source.is_at(close - 3, ",", "0", ","):
                yield Candidate(
                    "code-timer", source.path, token.line, source.text(index, close + 1)[:160]
                )


def is_tautology(source: Source, index: int) -> bool:
    if source.is_at(index, "||", "true", ")") or source.is_at(index, "&&", "false", ")"):
        opening = next((o for o, close in source.pairs.items() if close == index + 2), 0)
        return source.code[opening - 1].text in {"if", "while"}
    if source.is_at(index, "?", "true", ":", "true") or source.is_at(
        index, "?", "false", ":", "false"
    ):
        return True
    # `x !== x` is left out: it is a known way to ask for NaN.
    if source.code[index].text not in {"===", "=="}:
        return False
    left, right = index, index + 1
    while left > 0 and is_name(source, left - 1):
        left -= 1
    while right < len(source.code) and is_name(source, right):
        right += 1
    is_simple = not any(source.is_at(right, mark) for mark in ("(", "[", "<"))
    return is_simple and left < index and source.text(left, index) == source.text(index + 1, right)


def is_name(source: Source, index: int) -> bool:
    token = source.code[index]
    return token.kind in {"word", "number", "string"} or token.text in {".", "?."}


def catch_body(source: Source, index: int) -> tuple[int, int] | None:
    at = index + 1
    if source.is_at(index - 1, "."):  # promise.catch(() => ...)
        if at not in source.pairs:
            return None
        arrow = next((i for i in range(at, source.pairs[at]) if source.is_at(i, "=>")), None)
        if arrow is None:
            return None
        if arrow + 1 in source.pairs and source.is_at(arrow + 1, "{"):
            return arrow + 2, source.pairs[arrow + 1]
        return arrow + 1, source.pairs[at]
    if source.is_at(at, "("):
        at = source.pairs.get(at, at) + 1
    return (at + 1, source.pairs[at]) if source.is_at(at, "{") and at in source.pairs else None


def hidden_error(source: Source, index: int) -> bool:
    body = catch_body(source, index)
    if body is None:
        return False
    text = source.text(*body).removesuffix(" ;").removesuffix(";")
    if text.removeprefix("return").strip() in DEFAULTS | {"( { } )", "( [ ] )"}:
        return True
    # Only a log: one statement that is a call to a logger.
    start, end = body
    is_log = source.code[start].text in LOGGERS and source.is_at(start + 1, ".")
    return is_log and source.pairs.get(start + 3, end) >= end - 2


def catch_excerpt(source: Source, index: int) -> str:
    body = catch_body(source, index)
    assert body
    return source.text(index, body[1] + 1)[:160]


@dataclass(frozen=True)
class Function:
    name: str
    path: str
    line: int
    body: tuple[str, ...]


def find_functions(source: Source) -> Iterator[Function]:
    if source.is_test or UI_KIT.search(source.path):
        return
    inside_until = 0
    for index, token in enumerate(source.code):
        # A function inside another one is a detail of it.
        if index < inside_until:
            continue
        inside_until = source.pairs.get(index, 0)
        span = function_span(source, index)
        if span and span[1] - span[0] >= 25:
            body = tuple(token.text for token in source.code[slice(*span)])
            yield Function(source.code[index + 1].text, source.path, token.line, body)


def find_duplicates(functions: list[Function]) -> Iterator[Candidate]:
    by_name: dict[str, list[Function]] = defaultdict(list)
    for function in functions:
        by_name[function.name].append(function)
    for name, same in by_name.items():
        groups: list[list[Function]] = []
        for function in same:
            group = next((g for g in groups if is_near(g[0].body, function.body)), None)
            if group is None:
                groups.append([function])
            elif function.path not in {other.path for other in group}:
                group.append(function)
        for first, *others in groups:
            if others:
                where = ", ".join(f"{other.path}:{other.line}" for other in others)
                yield Candidate(
                    "code-duplicate", first.path, first.line, f"{name} is also in {where}"
                )


def function_span(source: Source, index: int) -> tuple[int, int] | None:
    """Where the body is in `function name() {}` or `const name = () => {}`."""
    named = source.code[index + 1 : index + 2]
    if not named or named[0].kind != "word":
        return None
    is_arrow = source.is_at(index, "const") and source.is_at(index + 2, "=")
    if is_arrow:
        at = index + 3 + source.is_at(index + 3, "async")
    elif source.is_at(index, "function"):
        at = index + 2
    else:
        return None
    if source.is_at(at, "<"):
        at = next((i for i in range(at, at + 40) if source.is_at(i, "(")), at)
    if not source.is_at(at, "(") or at not in source.pairs:
        return None
    at = source.pairs[at] + 1
    if not source.is_at(at, ":") and not source.is_at(at, "=>" if is_arrow else "{"):
        return None
    for opening in range(at, min(at + 60, len(source.code))):
        if not source.is_at(opening, "{") or opening not in source.pairs:
            continue
        before = source.code[opening - 1].text
        # Skip an object in the return type.
        if before == "=>" if is_arrow else before not in {":", "|", "&", "<", ",", "=>"}:
            return opening, source.pairs[opening]
    return None


def is_near(one: tuple[str, ...], two: tuple[str, ...]) -> bool:
    if one == two:
        return True
    if min(len(one), len(two)) / max(len(one), len(two)) < 0.7 or len(one) > 500:
        return False
    match = SequenceMatcher(None, one, two, autojunk=False)
    return match.quick_ratio() >= 0.8 and match.ratio() >= 0.8


# Command


def git_files(root: Path, *command: str) -> list[str] | None:
    # These settings could make git run a program named by the project.
    git = ["git", "-c", "core.fsmonitor=false", "-C", str(root), *command, "-z"]
    result = subprocess.run(git, capture_output=True, text=True)
    return result.stdout.split("\0") if result.returncode == 0 else None


def list_files(root: Path) -> list[str]:
    paths = git_files(root, "ls-files", "--cached", "--others", "--exclude-standard")
    if paths is None:
        paths = [str(path.relative_to(root)) for path in root.rglob("*")]
    return sorted({path for path in paths if SOURCE.search(path) and not SKIPPED.search(path)})


def changed_files(root: Path, since: str) -> set[str] | None:
    changed = git_files(root, "diff", "--no-ext-diff", "--name-only", "--relative", since)
    new = git_files(root, "ls-files", "--others", "--exclude-standard")
    return None if changed is None or new is None else {*changed, *new}


@dataclass(frozen=True)
class Scanned:
    lines: int
    found: list[Candidate]
    functions: list[Function]
    helpers: set[str]  # functions that check something with expect


def scan_file(root: Path, path: str) -> Scanned | None:
    """None for a file that is not read: too big, minified or generated."""
    file = root / path
    if not file.is_file() or file.is_symlink() or file.stat().st_size > MAX_BYTES:
        return None
    text = file.read_text(errors="replace")
    is_minified = len(text) > 200 * (text.count("\n") + 1)
    if is_minified or GENERATED.search(text[:500]):
        return None
    source = Source(path, text)
    found = [*find_comments(source), *find_code_weeds(source)]
    if source.is_test:
        found += find_test_weeds(source)
    uses_expect = any(token.text == "expect" for token in source.code)
    helpers = checking_helpers(source) if uses_expect else set()
    return Scanned(len(source.lines), found, list(find_functions(source)), helpers)


@dataclass(frozen=True)
class File:
    path: str
    lines: int
    hints: list[Candidate]


def scan(root: Path, paths: list[str]) -> list[File]:
    """The files that can be read, those with more kinds of hints for their size first."""
    with ProcessPoolExecutor() as pool:
        results = pool.map(partial(scan_file, root), paths, chunksize=50)
        scanned = {path: result for path, result in zip(paths, results) if result}
    helpers = {name for one in scanned.values() for name in one.helpers}
    hints: dict[str, list[Candidate]] = defaultdict(list)
    functions = [function for one in scanned.values() for function in one.functions]
    for copy in find_duplicates(functions):
        hints[copy.path].append(copy)
    for path, one in scanned.items():
        hints[path] += [hint for hint in one.found if not hint.uses & helpers]
    files = [File(path, one.lines, hints[path]) for path, one in scanned.items()]
    return sorted(files, key=lambda file: (-weight(file), file.path))


def weight(file: File) -> float:
    kinds = {hint.kind for hint in file.hints} - {"comment-banner"}
    # Divided by the size, or a few huge files would take the whole batch.
    return len(kinds) / (file.lines + 100)


def batch(files: list[File], max_lines: int) -> list[File]:
    """The first files that fit in `max_lines`, and always at least one."""
    taken: list[File] = []
    lines = 0
    for file in files:
        lines += file.lines
        if taken and lines > max_lines:
            break
        taken.append(file)
    return taken


def show(file: File) -> None:
    print(f"\n{file.path} ({file.lines} lines)")
    hints = sorted(file.hints, key=lambda hint: hint.line)
    for hint in hints[:MAX_HINTS]:
        print(f"  {hint.line}: {hint.kind}: {hint.excerpt[:200]}")
    if len(hints) > MAX_HINTS:
        print(f"  and {len(hints) - MAX_HINTS} more")


def main() -> int:
    parser = argparse.ArgumentParser(description="List the files to read next, with hints.")
    parser.add_argument("path", type=Path, help="project or folder")
    parser.add_argument("--since", help="only files changed since this commit or branch")
    parser.add_argument("--skip", type=int, default=0, help="how many files were already read")
    parser.add_argument("--lines", type=int, default=4000, help="how much to read (default 4000)")
    options = parser.parse_args()
    if not options.path.is_dir():
        print(f"error: {options.path} is not a folder", file=sys.stderr)
        return 2
    paths = list_files(options.path)
    # The whole folder is read even with --since, to find copies of a changed function.
    files = scan(options.path, paths)
    unread = set(paths) - {file.path for file in files}
    if options.since:
        changed = changed_files(options.path, options.since)
        if changed is None:
            print(f"error: git does not know {options.since}", file=sys.stderr)
            return 2
        files = [file for file in files if file.path in changed]
        unread &= changed
    waiting = files[max(options.skip, 0) :]
    now = batch(waiting, options.lines)
    print(f"{len(files)} files. Read these {len(now)} whole, {len(waiting) - len(now)} are left.")
    if len(waiting) > len(now):
        print(f"To continue later: --skip {max(options.skip, 0) + len(now)}")
    if unread:
        print(f"{len(unread)} files are too big, minified or generated, and are not listed.")
    for file in now:
        show(file)
    kinds = {hint.kind for file in now for hint in file.hints}
    if kinds:
        print("\nHints:")
    for kind in KINDS:
        if kind in kinds:
            print(f"  {kind}: {KINDS[kind]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
