"""Offline checks for contributor documentation links and command references."""

import html
import json
import os
import re
import runpy
import subprocess
import tempfile
import unicodedata
import unittest
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
validate_link = runpy.run_path(str(ROOT / "scripts/validate-adrs.py"))["validate_link"]
PRODUCT_DOCS = {"PROJECT_SPEC.md", "FEATURES.md", "MANIFESTO.md"}
TOP_LEVEL_DOCS = PRODUCT_DOCS | {
    "README.md", "CONTRIBUTING.md", "SUPPORT.md", "SECURITY.md",
    "THIRD_PARTY.md", "ROADMAP.md", "AGENTS.md",
}
# The ADR validator owns historical ADRs. Evidence and acceptance records describe fixed revisions.
EXCLUDED = ("docs/adr/", "docs/development/evidence/", "docs/development/acceptance/")
# These code spans name optional, generated, or historical inputs outside the source tree.
NON_SOURCE_PATHS = {
    "docs/development/appliance-operations.md": {
        "storage/app/private/releases/FOLDER", "storage/app/private/backups",
    },
    "docs/development/firmware-catalog.md": {"storage/firmware-private/tmp/livewire-tmp"},
    "docs/development/mvp.md": {"VM261110-import.md", "storage/logs/laravel.log"},
    "docs/development/releases.md": {"release-notes.md"},
    "docs/migration/legacy-script-catalog.md": {
        "tests/test_easy_miner_session_notify.py", "tests/test_map_vnish_s21_sticker_hashrate.py",
    },
}
CONTACTS = ".github/ISSUE_TEMPLATE/config.yml"
REPOSITORY_URL = re.compile(r"/(?i:RandomDevelopment/asic-testbench)/(blob|tree)/main(?:/(.*))?")
LINE_CITATION = re.compile(r"L([1-9][0-9]{0,8})(?:-L([1-9][0-9]{0,8}))?")
DESTINATION = r"<(?P<angle>[^<>\n]+)>|(?P<path>(?:\\.|[^\s()\\]|\([^\s()]*\))+)"
LINK_TITLE = r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\))"""
LINK_OPEN = r"(?<!\\)(?:\\\\)*!?\["
LINK_TEXT = r"(?:\\.|[^\[\]\\]|\[[^\[\]]*\])*"
REFERENCE_LABEL = r"(?:\\.|[^\[\]\\])"
REFERENCE_LINK = re.compile(LINK_OPEN + r"(" + LINK_TEXT + r")\]\[(" + REFERENCE_LABEL + r"*)\]")
LINK_DEFINITION = re.compile(
    r" {0,3}\[(?!\^)(?P<label>" + REFERENCE_LABEL + r"+)\]:\s*(?:" + DESTINATION + r")"
    r"(?:\s+" + LINK_TITLE + r")?[ \t]*(?:\n|$)",
)
CODE_SPAN = re.compile(
    r"(?:(?<!\\)(?:\\\\)*(?:\\`|\\\\)|(?<![\\`]))(?P<ticks>`+)(?!`)"
    r"(?P<code>[\s\S]*?)(?<!`)(?P=ticks)(?!`)",
)
PROSE_LINK = re.compile(
    LINK_OPEN + r"(?P<link_text>" + LINK_TEXT + r")\]\(\s*(?:" + DESTINATION + r")(?:\s+" + LINK_TITLE + r")?\s*\)"
    r"""|</?(?P<tag>[a-z][\w:-]*)(?P<attributes>\s(?:[^<>"']|"[^"]*"|'[^']*')*)?/?>"""
    r"""|<(?P<autolink>https?://[^<>\s]+)>|(?<![\w/])(?P<bare_url>https?://github\.com/[^\s<>"')\]|]+)|"""
    + CODE_SPAN.pattern,
    re.M | re.I,
)
HTML_ATTRIBUTE = re.compile(r"""\s+([^\s="'<>/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>]+)))?""")
LIST_MARKER = re.compile(r"^ *(?:[-+*]|(?P<ordinal>[0-9]{1,9})(?P<delimiter>[.)])) {1,4}(?=\S)")
QUOTE_MARKER = re.compile(r"^( *)> ?")
FENCE = re.compile(r"^ {0,3}([`]{3,}|~{3,})(.*)$")
ATX = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+(.*)|$)")
SETEXT = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
THEMATIC_BREAK = re.compile(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:_[ \t]*){3,}|(?:-[ \t]*){3,})$")
SHELL_FENCES = {"", "bash", "sh", "shell", "zsh", "console", "shell-session"}
PATH = re.compile(r"(?<![\w./:@%$-])(?:\./)?[.\w-]+(?:/[.\w-]+)*/?")
ROOT_PATH = re.compile(r"(?:compose(?:\.[\w-]+)*\.ya?ml|Dockerfile(?:\.[\w-]+)?|[\w.-]+\.md)")
CI_COMMAND = re.compile(r"""(?<![\w./-])(?:\./)?scripts/ci/run\.sh[ \t]+['"]?([\w][\w-]*)""")
COMMAND_OPTIONS = r"(?:--?[\w-]*(?:=[^\s]+)?[ \t]+)*"
COMMAND_WORD = r"""['"]?([\w][\w:-]*)['"]?"""
PACKAGE_COMMAND = re.compile(
    r"(?<![\w./-])(composer|npm)[ \t]+" + COMMAND_OPTIONS + COMMAND_WORD
    + r"(?:[ \t]+" + COMMAND_OPTIONS + COMMAND_WORD + r")?"
)
CI_CASE = re.compile(r"^  ([a-z][a-z-]*(?:\|[a-z][a-z-]*)*)\)", re.M)
# Composer also exposes built-in commands as direct invocations.
COMPOSER_BUILTINS = set("""
    about archive audit browse bump check-platform-reqs clear-cache clearcache completion
    config create-project depends diagnose dump-autoload dumpautoload exec fund global help
    home info init install licenses list outdated prohibits reinstall remove require search
    self-update selfupdate show status suggests update upgrade validate why why-not
""".split())


def blank(match):
    return re.sub(r"[^\n]", " ", match[0])


def quote_content(line, lists_by_quote, *, fence_quote_depth=0, fence_indent=None):
    depth = 0
    opened = False
    while marker := QUOTE_MARKER.match(line):
        indent = len(marker[1])
        # The fence's content column applies while its enclosing quote still matches.
        if not opened and fence_indent is not None and depth == fence_quote_depth and indent >= fence_indent:
            break
        items = lists_by_quote[depth]
        # Each list's indentation is relative to the quote in which it started.
        while indent < items[-1][0]:
            items.pop()
            del lists_by_quote[depth + 1:]
        if indent >= items[-1][0] + 4:
            break
        depth += 1
        if depth == len(lists_by_quote):
            lists_by_quote.append([(0, None)])
            opened = True
        line = line[marker.end():]
    del lists_by_quote[depth + 1:]
    return line, depth, opened


def markdown_lines(text, *, include_comments=False):
    # GitHub exposes issue-template comments as instructions in the issue editor.
    if include_comments:
        text = re.sub(r"<!--([\s\S]*?)-->", r"    \1   ", text)
    else:
        text = re.sub(r"<!--[\s\S]*?-->", blank, text)
    fence = None
    fence_indent = None
    fence_quote_depth = 0
    fence_language = ""
    lists_by_quote = [[(0, None)]]
    previous_quote_depth = 0
    paragraph = False
    for number, line in enumerate(text.splitlines(), 1):
        line, quote_depth, opened_quote = quote_content(
            line.expandtabs(4), lists_by_quote, fence_quote_depth=fence_quote_depth,
            fence_indent=fence_indent if fence else None,
        )
        left_quote = quote_depth < previous_quote_depth
        previous_quote_depth = quote_depth
        list_items = lists_by_quote[quote_depth]
        if fence and (quote_depth < fence_quote_depth or (fence_indent is not None and opened_quote)):
            fence = None
        if not fence and opened_quote:
            paragraph = False
        if not line.strip():
            paragraph = False
            yield number, "", fence_language if fence else None, True
            continue
        indent = len(line) - len(line.lstrip(" "))
        item = LIST_MARKER.match(line)
        ordered_sibling = False
        while indent < list_items[-1][0]:
            _, delimiter = list_items.pop()
            parent_indent = list_items[-1][0]
            if item and delimiter and parent_indent <= indent < parent_indent + 4 and delimiter == item["delimiter"]:
                ordered_sibling = True
        content_indent = list_items[-1][0]
        if fence and fence_indent is not None and indent < fence_indent:
            fence = None
        content = line[content_indent:]
        if fence:
            marker = FENCE.match(content)
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = None
                yield number, "", None, True
            else:
                yield number, content, fence_language, True
            continue
        if THEMATIC_BREAK.fullmatch(content) and not (paragraph and SETEXT.fullmatch(content)):
            paragraph = False
            yield number, "", None, True
            continue
        if item and indent < content_indent + 4 and (
            not paragraph or left_quote or not item["ordinal"] or int(item["ordinal"]) == 1 or ordered_sibling
        ):
            content_indent = item.end()
            list_items.append((content_indent, item["delimiter"]))
            content = line[content_indent:]
            paragraph = False
        if marker := FENCE.match(content):
            fence = marker[1]
            # A quote inside a list can contain a fence at its own column zero.
            in_list = any(len(items) > 1 for items in lists_by_quote)
            fence_indent = content_indent if in_list else None
            fence_quote_depth = quote_depth
            fence_language = next(iter(marker[2].lower().split()), "")
            paragraph = False
            yield number, "", None, True
        elif content.startswith("    ") and not paragraph:
            yield number, "", None, True
        else:
            heading = ATX.match(content)
            yield number, content, None, not paragraph or heading is not None
            paragraph = not (heading or SETEXT.fullmatch(content))


def heading_anchors(text):
    anchors = set()
    paragraph = []
    for _, line, language, block_start in markdown_lines(text):
        if block_start:
            paragraph.clear()
        heading = ATX.match(line) if language is None else None
        if heading:
            title = re.sub(r"(?:^|[ \t]+)#+[ \t]*$", "", heading[1] or "")
        elif language is None and paragraph and SETEXT.fullmatch(line):
            title = " ".join(paragraph)
        else:
            if language is not None or not line.strip() or re.match(r"^(?: {4}|[-*+] |\d+\. |\|)", line):
                paragraph.clear()
            else:
                paragraph.append(line.strip())
            continue
        paragraph.clear()
        title = re.sub(r"!?\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])", r"\1", title)
        title = re.sub(r"<[^>]*>", "", title)
        title = re.sub(r"(?<!\w)(_{1,3})(\S.*?)\1(?!\w)", r"\2", title)
        title = CODE_SPAN.sub(lambda match: match[2], title)
        title = html.unescape(title).strip().lower()
        base = "".join(
            "-" if char == " " else char
            for char in title
            if char in " _-" or unicodedata.category(char)[0] in "LMN"
        )
        candidate = base
        suffix = 0
        while candidate in anchors:
            suffix += 1
            candidate = f"{base}-{suffix}"
        anchors.add(candidate)
    return anchors


def markdown_blocks(lines):
    first = 1
    block = []
    for number, line, language, block_start in lines:
        if block_start and block:
            yield first, "\n".join(block)
            first = number
            block = []
        block.append(line if language is None else "")
    if block:
        yield first, "\n".join(block)


def markdown_references(lines, code_spans):
    defined = set()
    references = []
    for first, block in markdown_blocks(lines):
        offset = 0
        while definition := LINK_DEFINITION.match(block, offset):
            defined.add(" ".join(definition["label"].split()).casefold())
            yield first + block.count("\n", 0, offset), definition["angle"] or definition["path"], None
            offset = definition.end()
        first += block.count("\n", 0, offset)
        source = block[offset:]
        # A link or tag consumes its literal title or attributes before they can start another match.
        for match in PROSE_LINK.finditer(source):
            number = first + source.count("\n", 0, match.start())
            if match["ticks"]:
                if "\n" not in match["code"]:
                    code_spans.append((number, match["code"]))
                continue
            if match["link_text"]:
                for span in CODE_SPAN.finditer(match["link_text"]):
                    if "\n" not in span["code"]:
                        line = number + match["link_text"].count("\n", 0, span.start())
                        code_spans.append((line, span["code"]))
            if match["tag"]:
                tag = match["tag"].lower()
                for attribute, double, single, bare in HTML_ATTRIBUTE.findall(match["attributes"] or ""):
                    if (tag, attribute.lower()) in {("a", "href"), ("img", "src")}:
                        yield number, double or single or bare, None
                continue
            target = match["angle"] or match["path"] or match["autolink"] or match["bare_url"].rstrip(".,")
            yield number, target, None
        prose = PROSE_LINK.sub(blank, source)
        for match in REFERENCE_LINK.finditer(prose):
            number = first + source.count("\n", 0, match.start())
            group = 2 if match[2] else 1
            references.append((number, source[match.start(group):match.end(group)]))
    for number, label in references:
        if " ".join(label.split()).casefold() not in defined:
            yield number, None, label


def command_errors(code, known_paths, roots, scripts, ci_tasks):
    for match in PATH.finditer(code):
        token = match[0].rstrip(".")
        path = token.removeprefix("./").rstrip("/")
        root, slash, _ = path.partition("/")
        # Globs and interpolated arguments do not name a single repository path.
        if code[match.end():match.end() + 1] in ("*", "$", "<", "{", "?"):
            continue
        if token.startswith("./") or (slash and root in roots) or ROOT_PATH.fullmatch(path):
            if path not in known_paths:
                yield f"missing repository path: {token}"

    for action in CI_COMMAND.findall(code):
        if action not in ci_tasks:
            yield f"unknown CI subcommand: {action}"
    for tool, action, argument in PACKAGE_COMMAND.findall(code):
        if tool == "composer":
            script = argument if action in ("run", "run-script") else action
            if script and action not in COMPOSER_BUILTINS and script not in scripts[tool]:
                yield f"unknown composer script: {script}"
        elif action in ("run", "run-script", "start", "stop", "restart", "test"):
            script = argument if action in ("run", "run-script") else action
            if script and script not in scripts[tool]:
                yield f"unknown npm script: {script}"


def documentation_errors(root, tracked):
    # The CI image includes the product guides and docs, but only part of the source tree.
    markdown_only = tracked is None
    if markdown_only:
        tracked = {p.relative_to(root).as_posix() for p in root.rglob("*.md") if p.is_file()}
    documents = sorted(
        name for name in tracked
        if name.endswith(".md") and (name in TOP_LEVEL_DOCS or name.startswith(("docs/", ".github/")))
        and not name.startswith(EXCLUDED)
        and (not markdown_only or name in PRODUCT_DOCS or name.startswith("docs/"))
    )
    directories = {parent.as_posix() for name in tracked for parent in Path(name).parents}
    paths = tracked | directories
    roots = {name for name in directories if "/" not in name}
    scripts = {
        tool: json.loads((root / manifest).read_text(encoding="utf-8")).get("scripts", {})
        for tool, manifest in (("composer", "composer.json"), ("npm", "package.json"))
    }
    ci_cases = (root / "scripts/ci/run.sh").read_text(encoding="utf-8").split('case "$task" in', 1)[1].split("\nesac", 1)[0]
    ci_tasks = {task for group in CI_CASE.findall(ci_cases) for task in group.split("|")}
    errors = []
    anchors = {}

    def check_link(name, number, target, contact=False):
        target = html.unescape(re.sub(r"\\([^\w\s])", r"\1", target))
        url = urlsplit(target)
        if markdown_only and (url.scheme or url.netloc or (url.path and not unquote(url.path).endswith(".md"))):
            return
        location = f"{name}:{number}"
        local_target = target
        repo = None
        if url.scheme or url.netloc:
            repo = REPOSITORY_URL.fullmatch(url.path) if url.hostname == "github.com" else None
            if not repo:
                return
            path = unquote(repo[2] or "").rstrip("/")
            if repo[1] == "tree" and not contact:
                if (path or ".") not in directories or not (root / path).is_dir():
                    errors.append(f"{location}: untracked directory: {target}")
                return
            local_target = "/" + quote(path)
        link_errors = []
        destination = validate_link(local_target, root / name, root, link_errors, tracked=tracked)
        if link_errors:
            reason = link_errors[0].removeprefix(f"{root / name}: ").removesuffix(f": {local_target}")
            errors.append(f"{location}: {reason}: {target}")
        if destination is not None and url.fragment:
            fragment = unquote(url.fragment)
            if repo and repo[1] == "blob" and (citation := LINE_CITATION.fullmatch(fragment)):
                first = int(citation[1])
                last = int(citation[2] or citation[1])
                with (root / destination).open("rb") as source:
                    line_count = sum(1 for _ in source)
                if not first <= last <= line_count:
                    errors.append(f"{location}: missing source lines: {target}")
                return
            if destination not in anchors:
                anchors[destination] = (
                    heading_anchors((root / destination).read_text(encoding="utf-8"))
                    if destination.suffix.lower() == ".md" else set()
                )
            if fragment not in anchors[destination]:
                errors.append(f"{location}: missing heading anchor: {target}")

    for name in documents:
        lines = list(markdown_lines(
            (root / name).read_text(encoding="utf-8"),
            include_comments=name.startswith(".github/ISSUE_TEMPLATE/"),
        ))
        known_paths = paths | NON_SOURCE_PATHS.get(name, set())
        code_spans = []
        for number, target, missing_label in markdown_references(lines, code_spans):
            if missing_label is None:
                check_link(name, number, target)
            else:
                errors.append(f"{name}:{number}: missing link reference definition: {missing_label}")
        if markdown_only:
            continue
        for number, line, language, _ in lines:
            if language in SHELL_FENCES and not line.lstrip().startswith("#"):
                code_spans.append((number, line))
        for number, span in code_spans:
            errors.extend(
                f"{name}:{number}: {error}"
                for error in command_errors(span, known_paths, roots, scripts, ci_tasks)
            )

    if CONTACTS in tracked:
        for number, line in enumerate((root / CONTACTS).read_text(encoding="utf-8").splitlines(), 1):
            contact = re.match(r"""^\s*(?:-\s+)?url:\s*["']?([^\s"']+)""", line)
            if contact:
                check_link(CONTACTS, number, contact[1], contact=True)
    return errors


class TestRepositoryDocumentation(unittest.TestCase):
    def test_tracked_documentation_references(self):
        tracked = None
        if os.environ.get("CI") != "true" or (ROOT / ".git").exists():
            files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
            tracked = set(os.fsdecode(files).split("\0")) - {""}
        errors = documentation_errors(ROOT, tracked)
        self.assertFalse(errors, "\n" + "\n".join(errors))


class TestDocumentationReferences(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.tracked = set()
        self.write("composer.json", '{"scripts": {"check:docs": "example"}}')
        self.write("package.json", '{"scripts": {"check:docs": "example"}}')
        self.write("scripts/ci/run.sh", "case \"$task\" in\n  fast|full)\n    ;;\n  database) expected=30;;\n  *) usage;;\nesac\n")

    def write(self, name, contents, tracked=True):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
        if tracked:
            self.tracked.add(name)

    def assert_error(self, contents, reason, target, name="docs/example.md"):
        self.write(name, contents)
        errors = documentation_errors(self.root, self.tracked)
        self.assertEqual(1, len(errors), errors)
        self.assertIn(f"{name}:", errors[0])
        self.assertIn(reason, errors[0])
        self.assertIn(target, errors[0])

    def test_relative_link_requires_a_tracked_file(self):
        self.write("docs/untracked.md", "# Exists on disk", tracked=False)
        self.assert_error("[Untracked][target]\n\n[target]: untracked.md", "untracked link target", "untracked.md")
        self.write("docs/guide.md", "# Guide")
        for text in (
            "[Guide](guide.md;missing)",
            "A paragraph\n    [Guide](missing.md)",
            "`\n\n[Guide](missing.md)\n\n`",
            "- An unmatched `\n- [Guide](missing.md) followed by `",
            "1. An unmatched `\n2. [Guide](missing.md) followed by `",
            "1. An unmatched `\n 2. [Guide](missing.md) followed by `",
            "1. Item\n   ~~~markdown\n   Literal example\n\n[Guide](missing.md)",
            "> ~~~markdown\n> Literal example\n[Guide](missing.md)",
            '[Guide](guide.md "A literal `")\n[Broken](missing.md) `',
            "Text `\n# [Guide](missing.md) `",
            "Text `\n> [Guide](missing.md) `",
            "> 1. First `\n>  2. [Guide](missing.md) `",
            "1. Start\n   >    A\n   > >    B `\n2. [Link](missing.md) `",
            "> 1. A `\n2. [Guide](missing.md) `",
            "> > 1. A `\n> 2. [Guide](missing.md) `",
            "1. Item\n   ~~~text\n    > literal\n   [Literal](ignored.md)\n   ~~~\n2. [Guide](missing.md)",
            "1. Item\n   ~~~text\n   fenced\n>    [Guide](missing.md)",
            "- Outer\n  > - Inner\n  >   ~~~text\n>   > [Guide](missing.md)",
            "- Outer\n  > - Inner\n  >   ~~~text\n>   [Guide](missing.md)",
            "> - Outer\n>   > - Inner\n>   >   ~~~text\n> >   > [Guide](missing.md)",
            "1. Item\n   > ~~~text\n> [Guide](missing.md)",
            "1. Item\n   > ~~~\n> [Guide](missing.md)",
            "1. Item\n   > ~~~text\n   [Guide](missing.md)",
            r"\`\```x\``[X](missing.txt)`",
        ):
            with self.subTest(text=text):
                self.assert_error(text, "untracked link target", "missing")
        self.write("docs/folder/readme.md", "# Folder")
        self.assert_error("[Folder](folder/)", "local link target is a directory", "folder/")

    def test_markdown_titles_and_escaped_links_are_literal(self):
        self.write("docs/guide.md", "# Guide")
        for text in (
            '[Guide](guide.md "[Example](missing.md)")',
            '[Guide](guide.md "Example: `missing.md`")',
            '[Guide][setup]\n\n[setup]: guide.md "[Example](missing.md)"',
            r"\[Example](missing.md)",
            "10. Item\n    ~~~markdown\n    [Guide](missing.md)\n    ~~~",
            "Paragraph\n***\n    [Example](missing.md)",
            "Example `\n2. [Example](missing.md)\n`",
            "Example `first line\n[Example](missing.md)\nlast line`",
            "- Parent\n>   1. Intro `\n>     2. [Example](missing.md) `",
            "> 1. A `\n continued [Example](missing.md) `",
            "1. Item\n   ~~~text\n    > literal\n   [Example](missing.md)\n   ~~~",
            "> 1. Item\n>    ~~~text\n>     > ~~~\n>    [Example](missing.md)\n>    ~~~",
            "- Outer\n  > - Inner\n  >   ~~~text\n  >   > [Example](missing.md)\n  >   ~~~",
            "1. Item\n   > ~~~text\n   > > ~~~\n   > [Example](missing.txt)\n   > ~~~",
            "1. Item\n   > ~~~\n   > > ~~~\n   > [Example](missing.txt)\n   > ~~~",
        ):
            with self.subTest(text=text):
                self.write("docs/example.md", text)
                self.assertEqual([], documentation_errors(self.root, self.tracked))

    def test_explicit_markdown_reference_requires_a_definition(self):
        self.assert_error("[Guide][setup]", "missing link reference definition", "setup")
        self.write("docs/guide.md", "# Guide")
        self.assert_error(
            "10. See [Guide][setup].\n    [setup]: guide.md",
            "missing link reference definition", "setup",
        )

    def test_reference_on_an_indented_list_continuation_requires_a_definition(self):
        for text in (
            "10. See this\n    [Guide][missing]",
            "10. Outer\n    - Inner\n    [Guide][missing]",
            "1. Outer\n   10. Middle\n       10. Inner\n       [Guide][missing]",
        ):
            with self.subTest(text=text):
                self.assert_error(text, "missing link reference definition", "missing")

    def test_reference_label_preserves_inline_code(self):
        self.write("docs/guide.md", "# Guide")
        self.assert_error(
            "[Guide][Use `foo`]\n\n[Use `bar`]: guide.md",
            "missing link reference definition", "Use `foo`",
        )

    def test_html_attributes_are_literal_except_link_targets(self):
        for literal in (
            '<span title="[A][B]">Label</span>',
            '<span title="[Guide](missing.md)">Label</span>',
            "<a title='href=\"missing.md\"'>Guide</a>",
        ):
            with self.subTest(html=literal):
                self.write("docs/example.md", literal)
                self.assertEqual([], documentation_errors(self.root, self.tracked))
        for html_link, target in (
            ('<a href="missing.md">Guide</a>', "missing.md"),
            ('<a title="a > b" href="missing.md">Guide</a>', "missing.md"),
            ('<img src="missing.png">', "missing.png"),
        ):
            with self.subTest(html=html_link):
                self.assert_error(html_link, "untracked link target", target)

    def test_issue_template_editor_comment_links_require_tracked_files(self):
        self.assert_error(
            "<!--\n[Fixture guide](../../docs/missing.md)\n-->",
            "untracked link target", "../../docs/missing.md", ".github/ISSUE_TEMPLATE/compatibility_request.md",
        )

    def test_fragment_requires_a_github_heading(self):
        self.assert_error(
            "# Real heading\n\n~~~markdown\n# Fake heading\n~~~\n\n[Fake](#fake-heading)",
            "missing heading anchor", "#fake-heading",
        )

    def test_product_guides_check_links_in_checkout_and_partial_ci_image(self):
        self.write("FEATURES.md", "# Available features")
        self.write("PROJECT_SPEC.md", "[Gone](docs/gone.md)\n[Section](FEATURES.md#missing)")
        for tracked in (self.tracked, None):
            with self.subTest(checkout=tracked is not None):
                errors = documentation_errors(self.root, tracked)
                self.assertEqual(2, len(errors), errors)
                self.assertIn("docs/gone.md", errors[0])
                self.assertIn("missing heading anchor: FEATURES.md#missing", errors[1])

    def test_github_blob_requires_a_tracked_file(self):
        url = "https://github.com/RandomDevelopment/asic-testbench/blob/main/docs/missing.md"
        self.assert_error(f"<{url}>", "untracked link target", url)

    def test_github_blob_line_citations_require_existing_lines(self):
        url = "https://github.com/RandomDevelopment/asic-testbench/blob/main/scripts/ci/run.sh"
        self.write("docs/example.md", f"[Task]({url}#L2-L3)")
        self.assertEqual([], documentation_errors(self.root, self.tracked))
        self.assert_error(f"[Task]({url}#L99)", "missing source lines", "#L99")

    def test_github_tree_requires_a_tracked_directory(self):
        url = "https://github.com/RandomDevelopment/asic-testbench/tree/main/docs/missing"
        self.assert_error(f"[Folder]({url})", "untracked directory", url)

    def test_inline_code_requires_a_repository_path(self):
        self.assert_error("Run `python3 scripts/missing.py`.", "missing repository path", "scripts/missing.py")
        self.write("docs/example.md", r"Write a literal \` here." + "\nRun `scripts/missing.py`.")
        self.assertEqual(
            ["docs/example.md:2: missing repository path: scripts/missing.py"],
            documentation_errors(self.root, self.tracked),
        )
        for text in (
            r"Run \\`scripts/missing.py`.",
            r"Run `scripts/missing.py\`.",
            r"Run \``scripts/missing.py` followed by ``example``.",
            r"Run \\\``scripts/missing.py` followed by ``example``.",
            r"Run \\``scripts/missing.py``.",
        ):
            with self.subTest(text=text):
                self.assert_error(text, "missing repository path", "scripts/missing.py")
        self.write("docs/guide.md", "# Guide")
        self.assert_error("[`scripts/missing.py`](guide.md)", "missing repository path", "scripts/missing.py")

    def test_fenced_command_requires_a_repository_path(self):
        self.assert_error(
            "~~~sh\ndocker compose -f compose.missing.yaml config\n~~~",
            "missing repository path", "compose.missing.yaml",
        )

    def test_composer_script_requires_a_manifest_entry(self):
        for command in ("composer run-script --no-interaction absent:script", "composer absent:script"):
            with self.subTest(command=command):
                self.assert_error(f"`{command}`", "unknown composer script", "absent:script")

    def test_npm_script_requires_a_manifest_entry(self):
        self.assert_error("```sh\nnpm --silent run absent:script\n```", "unknown npm script", "absent:script")

    def test_ci_subcommand_requires_a_runner_case(self):
        self.assert_error("`./scripts/ci/run.sh absent-task`", "unknown CI subcommand", "absent-task")
        self.assert_error(
            "10. Run this\n    ~~~sh\n    ./scripts/ci/run.sh absent-task\n    ~~~",
            "unknown CI subcommand", "absent-task",
        )
        self.assert_error(
            "1. Set up\n 2. ~~~sh\n    ./scripts/ci/run.sh absent-task\n    ~~~",
            "unknown CI subcommand", "absent-task",
        )
        self.assert_error(
            "10. Example\n    ~~~bash\n    > output\n    ./scripts/ci/run.sh absent-task\n    ~~~",
            "unknown CI subcommand", "absent-task",
        )
        self.assert_error(
            "1. Item\n   > ~~~\n   > > ~~~\n   > ./scripts/ci/run.sh absent-task\n   > ~~~",
            "unknown CI subcommand", "absent-task",
        )

    def test_issue_template_contact_requires_a_tracked_file(self):
        self.assert_error(
            'contact_links:\n  - name: Help\n    url: "https://github.com/RandomDevelopment/asic-testbench/blob/main/MISSING.md"\n',
            "untracked link target", "MISSING.md", ".github/ISSUE_TEMPLATE/config.yml",
        )

    def test_existing_references_pass(self):
        self.write("docs/heading (guide).md", "## Caffè & `CLI`\n## Caffè & `CLI`\n\nNext steps\n----------\n")
        self.write("docs/list-heading.md", "- First\n- Second\n  ------\n")
        self.write("compose.dev.yaml", "services: {}")
        self.write(CONTACTS, 'contact_links:\n  - name: Help\n    url: "https://github.com/example/project/discussions"\n')
        self.write("docs/example.md", r"""[Duplicate heading](<heading (guide).md#caff%C3%A8--cli-1> "Title")
[Setext heading][GUIDE   label]
[Guide label][]
[Setext heading][Use `guide`]
[List heading](list-heading.md#second)
[Source folder](https://github.com/RandomDevelopment/asic-testbench/tree/main/scripts/ci)

[guide label]: heading%20%28guide%29.md#next-steps
[Use `guide`]: heading%20%28guide%29.md#next-steps

Paragraph
> [quoted guide]: heading%20%28guide%29.md#next-steps

[Quote definition][quoted guide]

10. See [Guide][numbered].

    [numbered]: heading%20%28guide%29.md#next-steps

Literal syntax: \[Guide][escaped], `[Guide][inline]`, and a [single bracket label].

    [Guide][indented]

10. Code in a list

        [Guide][indented-in-list]

~~~markdown
This fence ends the list.
~~~

    [Guide][indented-after-fence]

`composer install`, `composer check:docs`, and `composer run-script --list`.

~~~bash
npm run check:docs
./scripts/ci/run.sh fast
./scripts/ci/run.sh database --shard 1/30
docker compose -f compose.dev.yaml config
~~~

~~~markdown
[Example markup](missing.md)
[Guide][fenced]
~~~
""")
        self.assertEqual([], documentation_errors(self.root, self.tracked))


if __name__ == "__main__":
    unittest.main(verbosity=2)
