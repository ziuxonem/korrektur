"""Tests for marks.py and build.py.  Run: python3 server/test_marks.py"""
import unittest

import marks as M


def W(*ws):
    return [["w", w] for w in ws]


def A(kind):
    return [["a", kind]]


def edit(src, before, after, **kw):
    return M.apply_replacements(src, M.text_edit(src, before, after, **kw))


class Parse(unittest.TestCase):
    S = r"""\begin{document}
Was \replaced[id=KN]{0.52}{0.51} in 2020, \deleted[id=KN]{roughly }as reported\added{ by WHO}.
% \added{not this one, it is commented}
\highlight[id=KN,comment={Cite {this}, please}]{The rate $\alpha=10$} is 50\%.\comment[id=KN]{Check units.}
\end{document}"""

    def test_find(self):
        ms = M.find_marks(self.S)
        self.assertEqual([m["kind"] for m in ms], ["replaced", "deleted", "added", "highlight", "comment"])
        self.assertEqual(ms[3]["comment"], "Cite {this}, please")
        self.assertEqual(ms[3]["id"], "KN")
        self.assertEqual(M.mark_text(self.S, ms[0]), r"\replaced[id=KN]{0.52}{0.51}")

    def test_resolve(self):
        ms = M.find_marks(self.S)
        self.assertEqual(M.resolution(self.S, ms[0], "accept"), "0.52")
        self.assertEqual(M.resolution(self.S, ms[0], "reject"), "0.51")
        self.assertEqual(M.resolution(self.S, ms[1], "accept"), "")
        self.assertEqual(M.resolution(self.S, ms[1], "reject"), "roughly ")
        self.assertEqual(M.resolution(self.S, ms[3], "accept"), r"The rate $\alpha=10$")

    def test_accept_all(self):
        s = self.S
        reps = [(m["start"], m["end"], M.resolution(s, m, "accept")) for m in M.find_marks(s)]
        out = M.apply_replacements(s, reps)
        self.assertIn("Was 0.52 in 2020, as reported by WHO.", out)
        self.assertIn(r"The rate $\alpha=10$ is 50\%.", out)
        self.assertEqual(len(M.find_marks(out)), 0)  # the commented-out mark is not a mark
        self.assertIn(r"% \added{not this one", out)


class Locate(unittest.TestCase):
    def test_spellings(self):
        src = r"At ages 15--49, ``prevalence'' was 12.9\%\ci{} (see \citep{a,b}) and $x^2$~rose."
        toks = W("At", "ages", "15–49,", "“prevalence”", "was", "12.9%") + A("ph") + W("(see") + A("cite") + W(")", "and") + A("math") + W("rose.")
        sp = M.locate(src, toks)
        self.assertIsNotNone(sp)
        self.assertEqual(src[sp[2][0]:sp[2][1]], "15--49,")
        self.assertEqual(src[sp[8][0]:sp[8][1]], r"\citep{a,b}")
        self.assertEqual(src[sp[11][0]:sp[11][1]], "$x^2$")

    def test_formatting_and_comments(self):
        src = "We \\emph{really} mean it % aside\nhere.\\label{x}"
        sp = M.locate(src, W("We", "really", "mean", "it", "here."))
        self.assertEqual(src[sp[4][0]:sp[4][1]], "here.")

    def test_colour_commands(self):
        # \textcolor{red} etc.: the colour argument is not on the page
        src = "We exclude \\textcolor{red}{[to recount]} respondents, \\colorbox[rgb]{1,1,0}{all} {\\color{blue} of} them"
        sp = M.locate(src, W("We", "exclude", "[to", "recount]", "respondents,", "all", "of", "them"))
        self.assertIsNotNone(sp)
        self.assertEqual(src[sp[2][0]:sp[3][1]], "[to recount]")

    def test_display_math(self):
        src = "so that\n\\begin{equation}\n\\label{eq:a}\nx = y\n\\end{equation}\nwhere $x$ is"
        sp = M.locate(src, W("so", "that") + A("math") + W("where") + A("math") + W("is"))
        self.assertTrue(src[sp[2][0]:sp[2][1]].startswith("\\begin{equation}"))


class TextEdit(unittest.TestCase):
    src = "Prevalence was 0.51 in 2020, roughly as reported."
    before = W("Prevalence", "was", "0.51", "in", "2020,", "roughly", "as", "reported.")

    def test_replace(self):
        after = W("Prevalence", "was", "0.52", "in", "2020,", "roughly", "as", "reported.")
        self.assertEqual(edit(self.src, self.before, after, author="KN"),
                         r"Prevalence was \replaced[id=KN]{0.52}{0.51} in 2020, roughly as reported.")

    def test_delete_and_insert(self):
        after = W("Prevalence", "was", "0.51", "in", "2020,", "as", "reported", "by", "WHO.")
        out = edit(self.src, self.before, after)
        self.assertEqual(out, r"Prevalence was 0.51 in 2020, \deleted{roughly }as \replaced{reported by WHO.}{reported.}")

    def test_insert_only(self):
        after = W("Prevalence", "was", "0.51", "in", "2020,", "roughly", "as", "officially", "reported.")
        self.assertEqual(edit(self.src, self.before, after),
                         r"Prevalence was 0.51 in 2020, roughly as\added{ officially} reported.")

    def test_insert_at_start(self):
        after = W("Overall,") + self.before
        self.assertEqual(edit(self.src, self.before, after), r"\added{Overall, }Prevalence was 0.51 in 2020, roughly as reported.")

    def test_untracked(self):
        after = W("Prevalence", "was", "0.52", "in", "2020,", "as", "reported.")
        self.assertEqual(edit(self.src, self.before, after, track=False), "Prevalence was 0.52 in 2020, as reported.")

    def test_escape(self):
        after = self.before[:2] + W("50%", "&", "a_b") + self.before[3:]
        self.assertIn(r"\replaced{50\% \& a\_b}{0.51}", edit(self.src, self.before, after))

    def test_across_emph(self):
        src = r"one \emph{two three} four five"
        before = W("one", "two", "three", "four", "five")
        after = W("one", "two", "five")
        self.assertEqual(edit(src, before, after), r"one \emph{two\deleted{ three}} \deleted{four }five")

    def test_delete_math_ok_but_mark_refused(self):
        src = r"a $x$ b \added{c} d"
        before = W("a") + A("math") + W("b") + A("mark") + W("d")
        self.assertEqual(edit(src, before, W("a", "b") + A("mark") + W("d")), r"a \deleted{$x$ }b \added{c} d")
        with self.assertRaises(M.PlaceError):
            M.text_edit(src, before, W("a") + A("math") + W("b", "d"))

    def test_not_found(self):
        with self.assertRaises(M.PlaceError):
            M.text_edit("abc", W("xyz"), W("xy"))


class ColourEdit(unittest.TestCase):
    def test_edit_after_textcolor(self):
        src = "We exclude \\textcolor{red}{[to recount]} never-married respondents."
        out = edit(src, W("We", "exclude", "[to", "recount]", "never-married", "respondents."),
                   W("We", "exclude", "[to", "recount]", "unmarried", "respondents."), author="KN")
        self.assertEqual(out, "We exclude \\textcolor{red}{[to recount]} \\replaced[id=KN]{unmarried}{never-married} respondents.")


class NumbersAndLinks(unittest.TestCase):
    def test_braced_commas(self):
        src = "with 10{,}392{,}509 records."
        self.assertEqual(edit(src, W("with", "10,392,509", "records."), W("with", "10,400,000", "records."), author="KN"),
                         "with \\replaced[id=KN]{10,400,000}{10{,}392{,}509} records.")

    def test_url_locked(self):
        u = ["a", "url", "https://github.com/a/b"]
        src = "code is available at \\url{https://github.com/a/b}."
        out = edit(src, W("code", "is", "available", "at") + [u] + W("."),
                   W("code", "is", "freely", "available", "at") + [u] + W("."), author="KN")
        self.assertEqual(out, "code is\\added[id=KN]{ freely} available at \\url{https://github.com/a/b}.")

    def test_href_text(self):
        self.assertIsNotNone(M.locate("see \\href{https://x.org}{the site} now", W("see", "the", "site", "now")))


class RunInHeading(unittest.TestCase):
    """\\paragraph{Title} Text...: the paragraph starts on the heading's line."""
    TEX = ("\\documentclass{article}\n\\begin{document}\n\\section{Methods}\n\n"
           "\\paragraph{Study design} We used the women's files of nationally\n"
           "representative surveys.\n\n\\paragraph{Own line}\nText on its own line.\n\\end{document}\n")

    def test_blocks(self):
        import re, shutil, tempfile, pathlib
        import build as B
        if not shutil.which("pandoc"):
            self.skipTest("pandoc not installed")
        d = pathlib.Path(tempfile.mkdtemp())
        try:
            (d / "t.tex").write_text(self.TEX)
            B.build(d / "t.tex", d / "out")
            h = (d / "out" / "index.html").read_text()
        finally:
            shutil.rmtree(d)
        lines = self.TEX.split("\n")
        btn = {}
        for m in re.finditer(r'<button class="ln"[^>]*>', h):
            a = dict(re.findall(r'data-(\w+)="(\d+)"', m.group(0)))
            n, col = int(a["line"]), int(a.get("col", 0))
            cut = int(a["cut"]) if "cut" in a else None
            btn[(n, col > 0)] = "\n".join(lines[n - 1:int(a["end"])])[col:cut]
        self.assertEqual(btn[(5, False)], "\\paragraph{Study design}")
        self.assertEqual(btn[(5, True)], "We used the women's files of nationally\nrepresentative surveys.")
        self.assertNotIn((6, False), btn)            # no second marker inside the run-in paragraph
        self.assertEqual(btn[(8, False)], "\\paragraph{Own line}")
        self.assertEqual(btn[(9, False)], "Text on its own line.")
        # the run-in marker sits at the start of its paragraph, so the page has no text without a source
        self.assertRegex(h, r'<p><button class="ln"[^>]*data-col="\d+"[^>]*>5</button>\s*We used')


class ParagraphBreak(unittest.TestCase):
    src = "One two three four."
    before = W("One", "two", "three", "four.")

    def test_split_tracked(self):
        after = W("One", "two") + [["p"]] + W("three", "four.")
        self.assertEqual(edit(self.src, self.before, after), "One two\n\n three four.")

    def test_new_paragraph_with_text(self):
        after = self.before + [["p"]] + W("New", "one.")
        self.assertEqual(edit(self.src, self.before, after, author="KN"), "One two three four.\n\n\\added[id=KN]{New one.}")

    def test_text_both_sides(self):
        after = W("One", "two", "and") + [["p"]] + W("so", "three", "four.")
        self.assertEqual(edit(self.src, self.before, after), "One two\\added{ and}\n\n\\added{so} three four.")

    def test_untracked(self):
        after = W("One", "two", "and") + [["p"]] + W("so", "three", "four.")
        self.assertEqual(edit(self.src, self.before, after, track=False), "One two and\n\nso three four.")

    def test_replace_with_break(self):
        after = W("One", "TWO") + [["p"]] + W("Three", "four.")
        self.assertEqual(edit(self.src, self.before, after), "One \\deleted{two three}\\added{TWO}\n\n\\added{Three} four.")


class Maths(unittest.TestCase):
    src = "so that\n\\begin{equation}\n\\label{eq:a}\nx = y\n\\end{equation}\nwhere $\\alpha=10$ holds."
    toks = W("so", "that") + A("math") + W("where") + A("math") + W("holds.")

    def test_source(self):
        s, e, pre, body, suf = M.math_source(self.src, self.toks, 2)
        self.assertEqual((pre, body.strip(), suf), ("\\begin{equation}", "\\label{eq:a}\nx = y", "\\end{equation}"))
        self.assertEqual(M.math_source(self.src, self.toks, 4)[3], "\\alpha=10")

    def test_edit_inline_and_display(self):
        out = M.apply_replacements(self.src, [M.math_edit(self.src, self.toks, 4, "\\alpha=12")])
        self.assertIn("where $\\alpha=12$ holds.", out)
        out = M.apply_replacements(self.src, [M.math_edit(self.src, self.toks, 2, "\\label{eq:a}\nx = 2y")])
        self.assertIn("\\begin{equation}\n\\label{eq:a}\nx = 2y\n\\end{equation}", out)

    def test_refused(self):
        with self.assertRaises(M.PlaceError):
            M.math_edit(self.src, self.toks, 4, "\\frac{1}{2")
        with self.assertRaises(M.PlaceError):
            M.math_edit(self.src, self.toks, 3, "x")

    def test_typed_formula(self):
        src = "The rate is assumed."
        before = W("The", "rate", "is", "assumed.")
        after = W("The", "rate", "(") + [["a", "math", "r_t", "new"]] + W(")", "is", "assumed.")
        self.assertEqual(edit(src, before, after), "The rate\\added{ ($r_t$)} is assumed.")


class Comments(unittest.TestCase):
    src = "The rate $\\alpha=10$ is assumed."
    toks = W("The", "rate") + A("math") + W("is", "assumed.")

    def test_highlight(self):
        out = M.apply_replacements(self.src, M.comment_edit(self.src, self.toks, [1, 3], "Cite this, {really}", "KN"))
        self.assertEqual(out, r"The \highlight[id=KN,comment={Cite this, \{really\}}]{rate $\alpha=10$} is assumed.")
        mk = M.find_marks("\\begin{document}" + out)[0]
        self.assertEqual(mk["comment"], r"Cite this, \{really\}")

    def test_block_comment(self):
        out = M.apply_replacements(self.src, M.comment_edit(self.src, self.toks, None, "Check.", "KN"))
        self.assertEqual(out, self.src + r" \comment[id=KN]{Check.}")


class MarkEdit(unittest.TestCase):
    S = "\\begin{document}\nWas \\replaced[id=KN]{0.52}{0.51} in 2020\\added{ by WHO}, \\deleted{roughly }so.\n\\end{document}"

    def edit(self, k, new):
        mk = M.find_marks(self.S)[k]
        return M.apply_replacements(self.S, [M.mark_edit(self.S, mk, new)])

    def test_replaced_keeps_old(self):
        self.assertIn(r"\replaced[id=KN]{0.53}{0.51}", self.edit(0, "0.53"))

    def test_added(self):
        self.assertIn(r"2020\added{ by the WHO \citep{w}},", self.edit(1, r" by the WHO \citep{w}"))

    def test_empty(self):
        self.assertIn(r"Was \deleted[id=KN]{0.51} in", self.edit(0, ""))
        self.assertIn("in 2020, ", self.edit(1, ""))

    def test_refused(self):
        with self.assertRaises(M.PlaceError):
            self.edit(2, "x")
        with self.assertRaises(M.PlaceError):
            self.edit(1, "a { b")


class Shim(unittest.TestCase):
    def test_shim_once(self):
        s = "\\documentclass{article}\n\\begin{document}\nx\n\\end{document}\n"
        s1 = M.ensure_shim(s, "KN", "K. Author")
        self.assertIn(M.SHIM_TAG, s1)
        self.assertIn("\\definechangesauthor[name={K. Author}]{KN}", s1)
        self.assertEqual(M.ensure_shim(s1, "KN", "K. Author"), s1)
        self.assertLess(s1.index(M.SHIM_TAG), s1.index("\\begin{document}"))

    def test_old_name_shim_kept(self):
        # a paper saved by the app under its earlier name (TEdit) already has the block
        s = M.ensure_shim("\\documentclass{article}\n\\begin{document}\nx\n\\end{document}\n", "KN")
        old = s.replace(M.SHIM_TAG, M.OLD_SHIM_TAGS[0])
        self.assertEqual(M.ensure_shim(old, "KN"), old)


if __name__ == "__main__":
    unittest.main()
