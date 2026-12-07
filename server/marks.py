"""Tracked-change marks in a .tex file: parse them, resolve them, and turn
edits made on the rendered page into new marks.

The marks are the commands of the LaTeX `changes` package:

    \\added[id=KN]{new}            \\deleted[id=KN]{old}
    \\replaced[id=KN]{new}{old}     \\highlight[id=KN,comment={...}]{text}
    \\comment[id=KN]{...}

A small fallback block (SHIM) before \\begin{document} defines them when the
package is not loaded, so a normal compile shows the edited text with no markup.
"""
import difflib
import re

KINDS = ("added", "deleted", "replaced", "highlight", "comment")
NARGS = {"added": 1, "deleted": 1, "replaced": 2, "highlight": 1, "comment": 1}
MARK_RE = re.compile(r"\\(added|deleted|replaced|highlight|comment)(?![A-Za-z@])")

SHIM_TAG = "% korrektur: track-changes fallback"
OLD_SHIM_TAGS = ("% tedit: track-changes fallback",)   # written by the app under its earlier name
SHIM = r"""% korrektur: track-changes fallback. Without \usepackage{changes} the marks below show the
% edited text with no markup; load the changes package (above this block) to see them.
\makeatletter\AtBeginDocument{\@ifpackageloaded{changes}{}{%
  \DeclareDocumentCommand\added{O{}+m}{#2}%
  \DeclareDocumentCommand\deleted{O{}+m}{}%
  \DeclareDocumentCommand\replaced{O{}+m+m}{#2}%
  \DeclareDocumentCommand\highlight{O{}+m}{#2}%
  \DeclareDocumentCommand\comment{O{}+m}{}}}\makeatother
\providecommand\definechangesauthor[2][]{}
"""


# ---------------------------------------------------------------- scanning
def skip_comment(s, i):
    j = s.find("\n", i)
    return len(s) if j < 0 else j + 1


def read_group(s, i, op="{", cl="}"):
    """s[i] == op; return the index just past the matching cl, or None."""
    depth, k, n = 0, i, len(s)
    while k < n:
        c = s[k]
        if c == "\\":
            k += 2
            continue
        if c == "%":
            k = skip_comment(s, k)
            continue
        if c == "{" or c == op:
            depth += 1
        elif c == "}" or c == cl:
            depth -= 1
            if depth == 0:
                return k + 1
        k += 1
    return None


def read_opt(s, i):
    """s[i] == '['; return index past the matching ']' (braces protect), or None."""
    depth, k, n = 0, i + 1, len(s)
    while k < n:
        c = s[k]
        if c == "\\":
            k += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c == "]" and depth == 0:
            return k + 1
        k += 1
    return None


def parse_opts(o):
    """'id=KN,comment={a, b}' -> {'id': 'KN', 'comment': 'a, b'}"""
    out, depth, cur = {}, 0, ""
    parts = []
    for c in o:
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        if c == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += c
    parts.append(cur)
    for p in parts:
        if "=" in p:
            k, v = p.split("=", 1)
            v = v.strip()
            if v.startswith("{") and v.endswith("}"):
                v = v[1:-1]
            out[k.strip()] = v
        elif p.strip():
            out[p.strip()] = ""
    return out


def parse_mark(s, i):
    m = MARK_RE.match(s, i)
    if not m:
        return None
    kind, j = m.group(1), m.end()
    while j < len(s) and s[j] in " \t":
        j += 1
    opts = ""
    if j < len(s) and s[j] == "[":
        e = read_opt(s, j)
        if e is None:
            return None
        opts, j = s[j + 1:e - 1], e
    args = []
    for _ in range(NARGS[kind]):
        while j < len(s) and s[j] in " \t\n":
            j += 1
        if j >= len(s) or s[j] != "{":
            return None
        e = read_group(s, j)
        if e is None:
            return None
        args.append((j + 1, e - 1))
        j = e
    o = parse_opts(opts)
    return {"kind": kind, "start": i, "end": j, "opts": opts, "id": o.get("id", ""),
            "comment": o.get("comment", ""), "args": args}


def body_start(s):
    m = re.search(r"^[ \t]*\\begin\{document\}", s, re.M)
    return m.end() if m else 0


def title_range(s):
    """(start, end) of the argument of \\title{...} in the preamble, or None."""
    m = re.search(r"^[ \t]*\\title\{", s, re.M)
    b = body_start(s)
    if not m or (b and m.start() > b):
        return None
    e = read_group(s, m.end() - 1)
    return (m.end(), e - 1) if e else None


def _scan(s, i, n, out):
    while i < n:
        c = s[i]
        if c == "%":
            i = skip_comment(s, i)
            continue
        if c == "\\":
            mk = parse_mark(s, i)
            if mk and mk["end"] <= n:
                out.append(mk)
                i = mk["end"]
                continue
            i += 2
            continue
        i += 1


def find_marks(s, start=None):
    """All marks in the title and after \\begin{document}, outside % comments,
    in file order. Marks nested inside another mark are not listed separately."""
    out = []
    if start is None:
        tr = title_range(s)
        if tr:
            _scan(s, tr[0], tr[1], out)
        _scan(s, body_start(s), len(s), out)
    else:
        _scan(s, start, len(s), out)
    return out


def mark_text(s, mk):
    return s[mk["start"]:mk["end"]]


def resolution(s, mk, action):
    """Text that replaces a mark when it is accepted, rejected or resolved."""
    a = [s[x:y] for x, y in mk["args"]]
    k, acc = mk["kind"], action == "accept"
    if k == "added":
        return a[0] if acc else ""
    if k == "deleted":
        return "" if acc else a[0]
    if k == "replaced":
        return a[0] if acc else a[1]
    if k == "highlight":
        return a[0]
    return ""  # comment


def balanced(t):
    """True if the braces in LaTeX text t balance (escaped braces do not count)."""
    d, i = 0, 0
    while i < len(t):
        c = t[i]
        if c == "\\":
            i += 2
            continue
        if c == "{":
            d += 1
        elif c == "}":
            d -= 1
            if d < 0:
                return False
        i += 1
    return d == 0


def mark_edit(s, mk, new):
    """Replacement (start, end, text) that puts `new` (LaTeX) as the inserted text of
    an \\added or \\replaced mark. Empty text rejects an \\added and turns a
    \\replaced into \\deleted{old}."""
    if mk["kind"] not in ("added", "replaced"):
        raise PlaceError("only inserted text can be edited")
    if not balanced(new):
        raise PlaceError("the new text has unbalanced braces")
    if new.strip() == "":
        if mk["kind"] == "added":
            return (mk["start"], mk["end"], "")
        o = mk["opts"]
        old = s[mk["args"][1][0]:mk["args"][1][1]]
        return (mk["start"], mk["end"], "\\deleted%s{%s}" % ("[" + o + "]" if o else "", old))
    a, b = mk["args"][0]
    return (a, b, new)


# ---------------------------------------------------------------- escaping
_ESC = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "%": r"\%", "&": r"\&", "#": r"\#",
        "_": r"\_", "$": r"\$", "^": r"\^{}", "~": r"\textasciitilde{}", "–": "--", "—": "---",
        "\u00a0": "~"}


def tex_escape(t):
    return "".join(_ESC.get(c, c) for c in t)


def opts_for(author, comment=None):
    parts = []
    if author:
        parts.append("id=" + author)
    if comment is not None:
        parts.append("comment={" + tex_escape(comment) + "}")
    return "[" + ",".join(parts) + "]" if parts else ""


# ---------------------------------------------------------------- matching tokens to source
# Tokens come from the rendered page: ["w", "word"] for a word, ["a", kind] for an
# atom (maths, citation, reference, placeholder, footnote, existing mark); an
# optional third element is the atom's text, used only to tell atoms apart.
_BAL = r"\{(?:[^{}]|\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\})*\}"
_MARKPAT = r"\\(?:added|deleted|replaced|highlight|comment)(?![A-Za-z@])[ \t]*(?:\[(?:[^\[\]{}]|" + _BAL + r")*\])?(?:\s*" + _BAL + r"){1,2}"
ATOM = {
    "math": r"(?:\$\$(?:[^$\\]|\\[\s\S])+\$\$|\$(?:[^$\\]|\\[\s\S])+\$|\\\((?:[\s\S]*?)\\\)|\\\[(?:[\s\S]*?)\\\]"
            r"|\\begin\{(?P<E%d>equation|align|gather|multline|eqnarray|displaymath|math)\*?\}[\s\S]*?\\end\{(?P=E%d)\*?\})",
    "cite": r"\\(?:cite|citep|citet|citealp|citealt|citeauthor|citeyear|nocite)\*?(?:\[[^\]]*\]){0,2}\{[^}]*\}",
    "ref": r"(?:\\(?:eq|auto|c|C|page|name)?ref\{[^}]*\}|\\hyperref\[[^\]]*\]" + _BAL + ")",
    "ph": r"\\ci(?:\{\})?(?![A-Za-z])",
    "url": r"\\url\{[^}]*\}",
    "fn": r"\\footnote(?:\[[^\]]*\])?" + _BAL,
    "mark": _MARKPAT,
}
_GAP_CMDS = r"emph|textbf|textit|textsc|textrm|textsf|texttt|textup|textmd|underline|mbox|text|noindent|centering|small|footnotesize|par"
GAP = (r"(?:\s|~|[{}]|\\(?:" + _GAP_CMDS + r")(?![A-Za-z])\s*|\\label\{[^}]*\}|\\hypertarget\{[^}]*\}"
       r"|\\href\{[^}]*\}|\\(?:textcolor|colorbox|color)(?:\[[^\]]*\])?\{[^}]*\}|\\fcolorbox(?:\[[^\]]*\])?\{[^}]*\}\{[^}]*\}|\\(?:hspace|vspace)\*?\{[^}]*\}|\\\\(?:\[[^\]]*\])?|\\newline\b|\\[,;:! /@]|\\caption(?:\[[^\]]*\])?\{|%[^\n]*(?:\n|$))*")

_CH = {"–": "(?:–|--|\\\\textendash(?:\\{\\})?)", "—": "(?:—|---|\\\\textemdash(?:\\{\\})?)",
       "“": "(?:“|``|\\\\textquotedblleft(?:\\{\\})?)", "”": "(?:”|''|\\\\textquotedblright(?:\\{\\})?)",
       "‘": "(?:‘|`)", "’": "(?:’|')", "…": "(?:…|\\\\ldots(?:\\{\\})?|\\\\dots(?:\\{\\})?|\\.\\.\\.)",
       "%": r"\\%", "&": r"\\&", "_": r"\\_", "#": r"\\#", "$": r"\\\$", "{": r"\\\{", "}": r"\\\}",
       "-": "-(?!-)", "'": "'", "`": "`",
       ",": r"(?:\{,\}|,)"}   # 10{,}392{,}509


def word_pat(w):
    out = []
    for c in w:
        if c in _CH:
            out.append(_CH[c])
        elif ord(c) > 127 and c.isalpha():
            # accented letter typed as \'e, \"{o}, {\'e} or directly
            out.append("(?:" + re.escape(c) + r"|\{?\\[^A-Za-z\s]\{?[A-Za-z]\}?\}?|\{?\\[a-zA-Z]+\{?[A-Za-z]?\}?\}?)")
        else:
            out.append(re.escape(c))
    return "".join(out)


def token_pat(t, k):
    if t[0] == "w":
        return "(" + word_pat(t[1]) + ")"
    p = ATOM.get(t[1])
    if p is None:
        raise ValueError("unknown atom kind " + t[1])
    if t[1] == "math":
        p = p % (k, k)
    return "(" + p + ")"


def locate(src, tokens):
    """Source spans [(start, end), ...] of each token, or None if the tokens
    cannot be found in order in src."""
    if not tokens:
        return []
    pat = GAP.join(token_pat(t, k) for k, t in enumerate(tokens))
    m = re.search(pat, src)
    if not m:
        return None
    n = len(tokens)
    spans = []
    gi = 1
    for k in range(n):
        spans.append(m.span(gi))
        gi += 1
        if tokens[k][0] == "a" and tokens[k][1] == "math":
            gi += 1  # the named environment group inside the math pattern
    return spans


# ---------------------------------------------------------------- edits -> replacements
class PlaceError(Exception):
    pass


def _has_brace(g):
    return bool(re.search(r"(?<!\\)[{}]", g))


def _segments(src, spans, i1, i2):
    """Split token range [i1, i2) where the gap between neighbours contains a
    brace, so each segment sits inside one brace group."""
    segs, cur = [], [i1]
    for k in range(i1 + 1, i2):
        if _has_brace(src[spans[k - 1][1]:spans[k][0]]):
            segs.append(cur)
            cur = [k]
        else:
            cur.append(k)
    segs.append(cur)
    return [(s[0], s[-1] + 1) for s in segs]


def _words(tokens):
    if any(t[0] != "w" for t in tokens):
        raise PlaceError("maths, citations and references can only be added with Edit LaTeX")
    return tex_escape(" ".join(t[1] for t in tokens))


_NOSPACE_AFTER = ("(", "[", "{", "\u201c", "\u2018")
_NOSPACE_BEFORE = (")", "]", "}", ",", ".", ";", ":", "!", "?", "\u201d", "\u2019")


def _join(items):
    """Join words and new formulas with spaces, but not inside brackets or before punctuation."""
    out = ""
    for x in items:
        if out and not out.endswith(_NOSPACE_AFTER) and not x.startswith(_NOSPACE_BEFORE):
            out += " "
        out += x
    return out


def _pieces(tokens):
    """New text split at paragraph breaks (["p"] tokens): a list of LaTeX strings.
    Words are escaped; formulas typed as $...$ (["a", "math", tex, "new"]) are written as $tex$."""
    out = [[]]
    for t in tokens:
        if t[0] == "p":
            out.append([])
        elif t[0] == "w":
            out[-1].append(tex_escape(t[1]))
        elif t[0] == "a" and t[1] == "math" and len(t) > 3 and t[3] == "new":
            out[-1].append("$" + t[2] + "$")
        else:
            raise PlaceError("citations and references can only be added with Edit LaTeX source")
    return [_join(p) for p in out]


# ---------------------------------------------------------------- formulas
def split_math(raw):
    """(prefix, body, suffix) of a formula's source: $..$, $$..$$, \\(..\\), \\[..\\] or an environment."""
    m = re.match(r"(\\begin\{([A-Za-z]+\*?)\})(.*)(\\end\{\2\})\Z", raw, re.S)
    if m:
        return m.group(1), m.group(3), m.group(4)
    for a, b in (("$$", "$$"), ("\\[", "\\]"), ("\\(", "\\)"), ("$", "$")):
        if raw.startswith(a) and raw.endswith(b) and len(raw) >= len(a) + len(b):
            return a, raw[len(a):len(raw) - len(b)], b
    raise PlaceError("not a formula")


def math_source(src, tokens, k):
    """The LaTeX of the k-th token (a formula) of a block: (start, end, prefix, body, suffix)."""
    spans = locate(src, tokens)
    if spans is None:
        raise PlaceError("could not find this paragraph's words in the .tex")
    if not (0 <= k < len(tokens)) or tokens[k][:2] != ["a", "math"]:
        raise PlaceError("that is not a formula")
    s, e = spans[k]
    pre, body, suf = split_math(src[s:e])
    return s, e, pre, body, suf


def math_edit(src, tokens, k, new):
    """Replacement that puts `new` as the body of the k-th formula, keeping its
    delimiters or environment and the whitespace around the body."""
    s, e, pre, body, suf = math_source(src, tokens, k)
    if not balanced(new):
        raise PlaceError("the formula has unbalanced braces")
    if not new.strip():
        raise PlaceError("the formula is empty; delete it with Edit LaTeX source")
    lead = body[:len(body) - len(body.lstrip())]
    trail = body[len(body.rstrip()):]
    return (s, e, pre + lead + new.strip() + trail + suf)


def _insertion(pieces, wrap, lead=" ", trail=""):
    """Inserted text with paragraph breaks: the text is marked, the breaks are plain
    blank lines (the changes package cannot mark a paragraph break)."""
    parts = []
    for n, p in enumerate(pieces):
        txt = (lead if n == 0 else "") + p + (trail if n == len(pieces) - 1 else "")
        parts.append(wrap(txt) if p else "")
    return "\n\n".join(parts)


def text_edit(src, before, after, author="", track=True):
    """Replacements [(start, end, text)] in src that turn `before` into `after`."""
    spans = locate(src, before)
    if spans is None:
        raise PlaceError("could not find this paragraph's words in the .tex")
    keys = lambda ts: [":".join(str(x) for x in t) for t in ts]
    sm = difflib.SequenceMatcher(None, keys(before), keys(after), autojunk=False)
    out = []
    o = opts_for(author)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        if any(before[k][:2] == ["a", "mark"] for k in range(i1, i2)):
            raise PlaceError("accept or reject the existing change here before editing it")
        pieces = _pieces(after[j1:j2]) if j2 > j1 else [""]
        new = pieces[0] if len(pieces) == 1 else None
        wrap = (lambda t: "\\added%s{%s}" % (o, t)) if track else (lambda t: t)
        if op == "insert":
            if i1 > 0:
                pos, txt = spans[i1 - 1][1], _insertion(pieces, wrap, " ", "")
            else:
                pos, txt = spans[0][0], _insertion(pieces, wrap, "", " ")
            out.append((pos, pos, txt))
            continue
        if track and any(before[k][:2] == ["a", "math"] and
                         re.match(r"\\begin|\\\[|\$\$", src[spans[k][0]:spans[k][1]]) for k in range(i1, i2)):
            raise PlaceError("a displayed equation cannot go inside a tracked deletion; "
                             "turn Track changes off for this, or use Edit LaTeX source")
        segs = _segments(src, spans, i1, i2)
        for n, (a, b) in enumerate(segs):
            s, e = spans[a][0], spans[b - 1][1]
            if op == "replace" and n == 0:
                old = src[s:e]
                if new is not None:
                    out.append((s, e, ("\\replaced%s{%s}{%s}" % (o, new, old)) if track else new))
                else:   # the new text has paragraph breaks: delete the old, insert the pieces
                    out.append((s, e, (("\\deleted%s{%s}" % (o, old)) if track else "") + _insertion(pieces, wrap, "", "")))
                continue
            # deletion: take one neighbouring run of spaces along
            nxt = src[e:spans[b][0]] if b < len(spans) else ""
            prv = src[spans[a - 1][1]:s] if a > 0 else ""
            if re.fullmatch(r"[ \t]+", nxt):
                e += len(nxt)
            elif re.fullmatch(r"[ \t]+", prv):
                s -= len(prv)
            old = src[s:e]
            out.append((s, e, ("\\deleted%s{%s}" % (o, old)) if track else ""))
    return out


def comment_edit(src, tokens, rng, text, author=""):
    spans = locate(src, tokens)
    if spans is None:
        raise PlaceError("could not find this paragraph's words in the .tex")
    if not rng:
        pos = spans[-1][1] if spans else len(src.rstrip())
        return [(pos, pos, " \\comment%s{%s}" % (opts_for(author), tex_escape(text)))]
    i, j = rng
    if not (0 <= i < j <= len(tokens)):
        raise PlaceError("bad selection")
    if any(tokens[k][:2] == ["a", "mark"] for k in range(i, j)):
        raise PlaceError("the selection overlaps an existing change")
    if len(_segments(src, spans, i, j)) > 1:
        raise PlaceError("the selection crosses formatting; select less text")
    s, e = spans[i][0], spans[j - 1][1]
    return [(s, e, "\\highlight%s{%s}" % (opts_for(author, text), src[s:e]))]


# ---------------------------------------------------------------- whole-file operations
def ensure_shim(s, author=None, name=None):
    """Add the fallback block (and an author definition) before \\begin{document}."""
    m = re.search(r"^[ \t]*\\begin\{document\}", s, re.M)
    if not m:
        return s
    add = ""
    if SHIM_TAG not in s and not any(t in s for t in OLD_SHIM_TAGS):
        add += SHIM
    if author and not re.search(r"\\definechangesauthor(\[[^\]]*\])?\{" + re.escape(author) + r"\}", s):
        add += "\\definechangesauthor%s{%s}\n" % ("[name={" + tex_escape(name) + "}]" if name else "", author)
    if not add:
        return s
    pre = s[:m.start()]
    if pre and not pre.endswith("\n"):
        add = "\n" + add
    return pre + add + s[m.start():]


def apply_replacements(s, reps):
    """Apply [(start, end, text)] (non-overlapping) to s, last first."""
    for a, b, t in sorted(reps, key=lambda r: (r[0], r[1]), reverse=True):
        # a removed mark/word between two spaces leaves one space
        if t == "" and a > 0 and b < len(s) and s[a - 1] == " " and s[b] == " ":
            b += 1
        s = s[:a] + t + s[b:]
    return s


def overlaps(r, taken):
    a, b = r[0], r[1]
    for x, y in taken:
        if a < y and x < b:
            return True
        if a == b and x < a < y:
            return True
        if x == y and a < x < b:
            return True
    return False
