#!/usr/bin/env python3
"""Render a .tex file as an HTML review page (pandoc + MathJax).

usage: build.py paper.tex outdir
Every paragraph shows its source line in the margin; tracked-change marks
(\\added, \\deleted, \\replaced, \\highlight, \\comment) become <ins>, <del>,
highlights and comment cards.
"""
import datetime
from html import escape as html_escape
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import marks as M

HERE = pathlib.Path(__file__).resolve().parent
EQ_ENVS = ("equation", "align", "gather", "multline")


def build(tex_path, out_dir):
    tex_path, out_dir = pathlib.Path(tex_path).resolve(), pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    src = tex_path.read_text()
    mtime_ms = int(tex_path.stat().st_mtime * 1000)
    fname = tex_path.name
    lines = src.split("\n")
    warnings = []

    # ---- 1. paragraph line markers -------------------------------------
    SECT = re.compile(r"^\\((sub)*section|paragraph|subparagraph)\*?\{")
    STARTERS = ("\\citep", "\\cite", "\\textbf", "\\emph", "\\textit", "\\added", "\\deleted",
                "\\replaced", "\\highlight", "\\ref", "\\eqref")
    out, in_doc, in_bib, marker_lines = [], False, False, []
    heads = []   # (line, offset of the heading's opening brace in src)
    # a run-in heading, "\paragraph{Title} Text...": the paragraph starts on the heading's
    # line, right after its closing brace. line -> column where that paragraph's source starts
    runin, head_cut, runin_end = {}, {}, {}
    line_start, pos = [], 0
    for x in lines:
        line_start.append(pos)
        pos += len(x) + 1
    for i, ln in enumerate(lines):
        n, s = i + 1, ln.lstrip()
        if s.startswith("\\begin{document}"):
            in_doc = True
        if s.startswith("\\begin{thebibliography}"):
            in_bib = True
        if s.startswith("\\end{thebibliography}"):
            in_bib = False
        prev = lines[i - 1].strip() if i else ""
        trig = (prev == "" or SECT.match(prev) or prev.startswith(("\\begin{abstract}", "\\end{", "\\label{")))
        if (n - 1) in runin:
            trig = False   # this line continues the run-in paragraph, which already has its marker
        hm = SECT.match(s) if in_doc and not in_bib else None
        if hm:
            # headings get a marker inside their braces, so they can be edited like paragraphs
            ind = len(ln) - len(s)
            brace = line_start[i] + ind + hm.end() - 1
            heads.append((n, brace))
            close = M.read_group(src, brace)
            col = None
            if close and close <= line_start[i] + len(ln):
                c = close - line_start[i]
                lab = re.match(r"(?:\s*\\label\{[^}]*\})*\s*", ln[c:])
                rest = ln[c + lab.end():]
                if rest and not rest.startswith("%"):
                    col = c + lab.end()
                    runin[n] = col
                    head_cut[n] = c
            if col is not None:
                ln = ln[:col] + "⟦L%d@%d⟧" % (n, col) + ln[col:]
            ln = ln[:ind + hm.end()] + "⟦L%d⟧" % n + ln[ind + hm.end():]
        elif in_doc and s.startswith("\\caption{"):
            ln = ln.replace("\\caption{", "\\caption{⟦L%d⟧" % n, 1)
            marker_lines.append(n)
        elif in_doc and not in_bib and trig and s and not s.startswith("%"):
            if s.startswith("\\noindent"):
                ln = ln.replace("\\noindent", "\\noindent ⟦L%d⟧" % n, 1)
                marker_lines.append(n)
            elif not s.startswith("\\") or s.startswith(STARTERS):
                ln = ln[:len(ln) - len(s)] + "⟦L%d⟧" % n + s
                marker_lines.append(n)
        out.append(ln)
    t = "\n".join(out)

    STOP = ("\\begin{", "\\end{", "\\section", "\\subsection", "\\paragraph", "\\subparagraph", "\\label{", "\\caption", "\\clearpage",
            "\\appendix", "\\bibitem", "\\includegraphics", "\\centering")
    mset, marker_end = set(marker_lines), {}
    for n in marker_lines:
        e = n
        while e < len(lines):
            nxt = lines[e].strip()
            if nxt == "" or (e + 1) in mset or nxt.startswith(STOP):
                break
            e += 1
        marker_end[n] = e
    for n, brace in heads:
        close = M.read_group(src, brace)
        marker_end[n] = src.count("\n", 0, close) + 1 if close else n
    for n in runin:
        e = n
        while e < len(lines):
            nxt = lines[e].strip()
            if nxt == "" or (e + 1) in mset or nxt.startswith(STOP):
                break
            e += 1
        runin_end[n] = e

    # the title lives in the preamble: give it a marker too, so it can be edited
    tm = re.search(r"^[ \t]*\\title\{", src, re.M)
    if tm:
        close = M.read_group(src, tm.end() - 1)
        if close:
            tl = src.count("\n", 0, tm.start()) + 1
            marker_end[tl] = src.count("\n", 0, close) + 1
            t = t.replace("\\title{", "\\title{⟦L%d⟧" % tl, 1)

    # ---- 2. tracked-change marks ---------------------------------------
    mk_orig = M.find_marks(src)
    mk_info = []
    for k, mk in enumerate(mk_orig):
        mk_info.append({"k": k, "kind": mk["kind"], "id": mk["id"], "comment": mk["comment"],
                        "text": M.mark_text(src, mk), "line": src.count("\n", 0, mk["start"]) + 1})
    authors = {m.group(2): m.group(1) or m.group(2) for m in
               re.finditer(r"\\definechangesauthor(?:\[name=\{?([^\]}]*)\}?[^\]]*\])?\{([^}]+)\}", src)}

    def render_marks(s, top):
        found = M.find_marks(s) if top else M.find_marks(s, start=0)
        if top and len(found) != len(mk_info):
            warnings.append("mark count differs after line markers (%d vs %d)" % (len(found), len(mk_info)))
        for k in range(len(found) - 1, -1, -1):
            mk = found[k]
            a = [render_marks(s[x:y], False) for x, y in mk["args"]]
            kk = str(k) if top else "x"
            kind = mk["kind"]
            if kind == "added":
                r = "⟦MA:%s⟧%s⟦/MA⟧" % (kk, a[0])
            elif kind == "deleted":
                r = "⟦MD:%s⟧%s⟦/MD⟧" % (kk, a[0])
            elif kind == "replaced":
                r = "⟦MD:%s⟧%s⟦/MD⟧⟦MA:%s⟧%s⟦/MA⟧" % (kk, a[1], kk, a[0])
            elif kind == "highlight":
                r = "⟦MH:%s⟧%s⟦/MH⟧" % (kk, a[0])
            else:
                r = "⟦MC:%s⟧" % kk
            s = s[:mk["start"]] + r + s[mk["end"]:]
        return s

    t = render_marks(t, True)
    # the fallback block and the changes package mean nothing to pandoc
    t = re.sub(r"^% (?:korrektur|tedit): track-changes fallback[\s\S]*?\\providecommand\\definechangesauthor[^\n]*\n", "", t, flags=re.M)
    t = re.sub(r"^\\definechangesauthor.*$", "", t, flags=re.M)
    t = re.sub(r"^\\usepackage(\[[^\]]*\])?\{changes\}.*$", "", t, flags=re.M)

    # ---- 3. small cleanups ---------------------------------------------
    t = re.sub(r"^\\IfFileExists.*$", "", t, flags=re.M)
    t = re.sub(r"^\\newcommand\{\\ci\}.*$", "", t, flags=re.M)
    t = re.sub(r"\\ci\{\}|\\ci(?![A-Za-z])", "⟦CI⟧", t)
    t = t.replace("\\footnotesize", "")

    # figures: convert PDFs to SVG, copy bitmaps
    gp = re.search(r"\\graphicspath\{((?:\{[^}]*\})+)\}", src)
    gdirs = [""] + (re.findall(r"\{([^}]*)\}", gp.group(1)) if gp else [])
    figdir = out_dir / "figs"
    figdir.mkdir(exist_ok=True)

    def fig(m):
        name = m.group(2)
        for d in gdirs:
            for ext in ("", ".pdf", ".png", ".jpg", ".jpeg", ".svg"):
                p = tex_path.parent / d / (name + ext)
                if p.is_file():
                    flat = re.sub(r"[^A-Za-z0-9_.-]", "_", str(pathlib.Path(d) / name).strip("/"))
                    flat = re.sub(r"\.(pdf|png|jpe?g|svg)$", "", flat)
                    if p.suffix.lower() == ".pdf":
                        dst = figdir / (flat + ".svg")
                        if not dst.exists() or dst.stat().st_mtime < p.stat().st_mtime:
                            try:
                                subprocess.run(["pdftocairo", "-svg", str(p), str(dst)], check=True, capture_output=True)
                            except Exception as e:
                                warnings.append("could not convert %s: %s" % (p.name, e))
                    else:
                        dst = figdir / (flat + p.suffix.lower())
                        if not dst.exists() or dst.stat().st_mtime < p.stat().st_mtime:
                            shutil.copy2(p, dst)
                    return "\\includegraphics{figs/%s}" % dst.name
        warnings.append("figure not found: " + name)
        return m.group(0)
    t = re.sub(r"\\includegraphics(\[[^\]]*\])?\{([^}]+)\}", fig, t)

    # ---- 4. section numbering, appendix letters ------------------------
    bs = t.index("\\begin{document}") if "\\begin{document}" in t else 0
    head, body = t[:bs], t[bs:]
    app_pos = body.find("\\appendix")
    st = {"sec": 0, "sub": 0, "app": False}
    num, secmap = {}, {}

    def number_sections(m):
        level, star, title = m.group(1), m.group(2), m.group(3)
        if star:
            return m.group(0)
        if m.start() > app_pos >= 0 and not st["app"]:
            st["app"], st["sec"] = True, 0
        if level == "":
            st["sec"], st["sub"] = st["sec"] + 1, 0
            n = chr(64 + st["sec"]) if st["app"] else str(st["sec"])
        else:
            st["sub"] += 1
            n = (chr(64 + st["sec"]) if st["app"] else str(st["sec"])) + "." + str(st["sub"])
        lab = m.group(4)
        if lab:
            num[lab] = n
            secmap[lab] = n
        return "\\%ssection*{⟦S%s⟧%s}\\label{sec-%s}" % (level, n, title, n)
    body = re.sub(r"\\((?:sub)?)section(\*?)\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}(?:\s*\\label\{([^}]+)\})?",
                  number_sections, body)
    t = head + body
    sec_labels = set(re.findall(r"\\label\{(sec-[^}]+)\}", t))

    # ---- 5. equations, floats, theorems --------------------------------
    cnt = {}

    def bump(k):
        cnt[k] = cnt.get(k, 0) + 1
        return cnt[k]

    def eq_env(m):
        env, b = m.group(1), m.group(3)
        if m.group(2):  # starred: unnumbered
            return "\\[" + re.sub(r"\\label\{[^}]+\}", "", b).strip() + "\\]" if env == "equation" else m.group(0)
        if env == "equation":
            n = bump("eq")
            lab = re.search(r"\\label\{([^}]+)\}", b)
            b = re.sub(r"\\label\{[^}]+\}", "", b).strip()
            if lab:
                num[lab.group(1)] = "%d" % n
                return "\\hypertarget{%s}{}\\[%s\\tag{%d}\\]" % (lab.group(1), b, n)
            return "\\[%s\\tag{%d}\\]" % (b, n)
        # align and friends: number labelled rows only
        targets = []

        def row(mm):
            n = bump("eq")
            num[mm.group(1)] = "%d" % n
            targets.append(mm.group(1))
            return "\\tag{%d}" % n
        b = re.sub(r"\\label\{([^}]+)\}", row, b)
        e2 = "gathered" if env == "gather" else "aligned"
        return "".join("\\hypertarget{%s}{}" % x for x in targets) + "\\[\\begin{%s}%s\\end{%s}\\]" % (e2, b, e2)
    t = re.sub(r"\\begin\{(%s)(\*?)\}(.*?)\\end\{\1\*?\}" % "|".join(EQ_ENVS), eq_env, t, flags=re.S)

    def float_env(m):
        env, b = m.group(1), m.group(3)
        word = "Figure" if env == "figure" else "Table"
        n = bump(env)
        lm = re.search(r"\\label\{([^}]+)\}", b)
        if lm:
            num[lm.group(1)] = "%d" % n
        b = b.replace("\\caption{", "\\caption{\\textbf{%s %d.} " % (word, n), 1)
        return "\\begin{%s}%s\\end{%s}" % (env, b, env)
    t = re.sub(r"\\begin\{(figure|table)(\*?)\}(.*?)\\end\{\1\*?\}", float_env, t, flags=re.S)

    thms = {}
    for m in re.finditer(r"\\newtheorem\{(\w+)\}(?:\[(\w+)\])?\{([^}]*)\}", src):
        thms[m.group(1)] = (m.group(3), m.group(2) or m.group(1))
    if thms:
        def thm_env(m):
            env, opt, b = m.group(1), m.group(2), m.group(3).strip()
            title, ctr = thms[env]
            n = bump("thm:" + ctr)
            lm = re.match(r"\\label\{([^}]+)\}\s*", b)
            tgt = ""
            if lm:
                num[lm.group(1)] = "%d" % n
                tgt = "\\hypertarget{%s}{}" % lm.group(1)
                b = b[lm.end():]
            o = " (%s)" % opt[1:-1] if opt else ""
            return "\\noindent%s\\textbf{%s %d%s.} \\emph{%s}\n\n" % (tgt, title, n, o, b)
        t = re.sub(r"\\begin\{(%s)\}(\[[^\]]*\])?(.*?)\\end\{\1\}" % "|".join(thms), thm_env, t, flags=re.S)

    # any other label (after \paragraph, in a list, ...) refers to the current section, as in LaTeX
    cur = None
    for m in re.finditer(r"\\label\{([^}]+)\}", t):
        lab = m.group(1)
        if lab.startswith("sec-"):
            cur = lab[4:]
        elif lab not in num and cur:
            num[lab], secmap[lab] = cur, cur

    def ref(m):
        cmd, lab = m.group(1), m.group(2)
        n = num.get(lab)
        if n is None:
            warnings.append("unresolved reference: " + lab)
            return "⟦R:%s|%s⟧\\textbf{??}⟦/R⟧" % (cmd, lab)
        txt = "(%s)" % n if cmd == "eqref" else n
        tgt = "sec-" + n if lab in secmap else lab
        return "⟦R:%s|%s⟧\\hyperref[%s]{%s}⟦/R⟧" % (cmd, lab, tgt, txt)
    t = re.sub(r"\\(eqref|ref|autoref|cref|Cref)\{([^}]+)\}", ref, t)

    missing_app = []

    def app_ref(m):
        code = m.group(2)
        lab = "sec-" + code
        if lab not in sec_labels:
            missing_app.append(code)
            return m.group(0)
        return "%s~\\hyperref[%s]{%s}" % (m.group(1), lab, code)
    t = re.sub(r"(Appendix|Appendices)~([A-Z](?:\.\d+)?)(?![\w.]*\})", app_ref, t)
    if missing_app:
        warnings.append("appendix references with no such appendix: " + ", ".join(missing_app))

    # ---- 6. citations and bibliography ---------------------------------
    nat = re.search(r"\\usepackage\[([^\]]*)\]\{natbib\}", src)
    sup = bool(nat and "super" in nat.group(1))
    keys = re.findall(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", t)
    idx = {k: i + 1 for i, k in enumerate(keys)}
    unknown = []

    def cite(m):
        ks = [k.strip() for k in m.group(2).split(",")]
        for k in ks:
            if k not in idx:
                unknown.append(k)
        ns = sorted({idx[k] for k in ks if k in idx})
        byn = {idx[k]: k for k in ks if k in idx}
        parts, i = [], 0
        while i < len(ns):
            j = i
            while j + 1 < len(ns) and ns[j + 1] == ns[j] + 1:
                j += 1
            if j - i >= 2:
                parts.append("\\hyperref[ref-%s]{%d}--\\hyperref[ref-%s]{%d}" % (byn[ns[i]], ns[i], byn[ns[j]], ns[j]))
            else:
                parts += ["\\hyperref[ref-%s]{%d}" % (byn[n], n) for n in ns[i:j + 1]]
            i = j + 1
        if not parts:
            parts = ["?"]
        if sup:
            return "⟦C:%s:%s⟧\\textsuperscript{%s}" % (m.group(1), ",".join(ks), ",".join(parts))
        return "%s⟦CB:%s:%s⟧[%s]⟦/CB⟧" % (m.group(0)[:len(m.group(0)) - len(m.group(0).lstrip())],
                                          m.group(1), ",".join(ks), ",".join(parts))
    t = re.sub(r"\s*\\(cite[pt]?|citealp)\*?(?:\[[^\]]*\]){0,2}\{([^}]+)\}", cite, t)
    if unknown:
        warnings.append("unknown citation keys: " + ", ".join(sorted(set(unknown))))

    def bib_env(m):
        items = re.split(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", m.group(1))[1:]
        rows = ["\\item \\hypertarget{ref-%s}{}%s" % (items[k], items[k + 1].strip()) for k in range(0, len(items), 2)]
        return "\\section*{References}\n\\begin{enumerate}\n" + "\n".join(rows) + "\n\\end{enumerate}"
    t = re.sub(r"\\begin\{thebibliography\}\{[^}]*\}(.*?)\\end\{thebibliography\}", bib_env, t, flags=re.S)
    t = t.replace("\\small\n", "\n")

    pre = out_dir / "_pre.tex"
    pre.write_text(t)

    # ---- 7. pandoc ------------------------------------------------------
    saved = datetime.datetime.fromtimestamp(mtime_ms / 1000)
    html_path = out_dir / "index.html"
    raw_path = out_dir / "_pandoc.html"   # pandoc writes here; index.html is replaced in one step at the end
    r = subprocess.run([
        "pandoc", str(pre), "-f", "latex", "-t", "html5", "--standalone", "--mathjax", "--shift-heading-level-by=1",
        "--template", str(HERE / "template.html"),
        "--metadata", "pagetitle=" + fname,
        "--variable", "saved=" + saved.strftime("%-d %b %Y, %H:%M:%S"),
        "-o", str(raw_path)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("pandoc failed: " + r.stderr[-2000:])
    pre.unlink()

    # ---- 8. post-process markers ---------------------------------------
    h = raw_path.read_text()
    def ln_button(m):
        n, col = int(m.group(1)), m.group(2)
        if col:   # the paragraph after a run-in heading: its source starts at this column
            extra, end = ' data-col="%s"' % col, runin_end[n]
        else:     # a run-in heading's own source ends at its closing brace
            extra, end = (' data-cut="%d"' % head_cut[n] if n in head_cut else ""), marker_end[n]
        return ('<button class="ln" contenteditable="false" data-line="%d" data-end="%d"%s title="Line %d of %s">%d</button>'
                % (n, end, extra, n, fname, n))
    h = re.sub(r"⟦L(\d+)(?:@(\d+))?⟧", ln_button, h)
    h = h.replace('class="uri">', 'class="uri" contenteditable="false">')   # \url{...} is locked in the text
    h = h.replace("⟦CI⟧", '<span class="ph" contenteditable="false" title="\\ci placeholder">[95% CI]</span>')
    h = re.sub(r"⟦C:([^:⟧]+):([^⟧]+)⟧<sup>", r'<sup class="cite" contenteditable="false" data-src="\\\1{\2}">', h)
    h = re.sub(r"⟦CB:([^:⟧]+):([^⟧]+)⟧", r'<span class="cite" contenteditable="false" data-src="\\\1{\2}">', h)
    h = h.replace("⟦/CB⟧", "</span>")
    h = re.sub(r"⟦R:(\w+)\|([^⟧]*)⟧", lambda m: '<span class="xref" contenteditable="false" data-src="\\%s{%s}">' % (m.group(1), html_escape(m.group(2))), h)
    h = h.replace("⟦/R⟧", "</span>")
    h = re.sub(r'<span class="math (inline|display)">', r'<span class="math \1" contenteditable="false">', h)
    h = re.sub(r"<strong>((?:Figure|Table|%s) \d+(?: \([^)]*\))?\.)</strong>" % "|".join(re.escape(v[0]) for v in thms.values()) if thms else
               r"<strong>((?:Figure|Table) \d+\.)</strong>", r'<strong class="fignum" contenteditable="false">\1</strong>', h)
    h = re.sub(r"⟦MA:(\w+)⟧", r'<ins class="tc" data-k="\1" contenteditable="false">', h).replace("⟦/MA⟧", "</ins>")
    h = re.sub(r"⟦MD:(\w+)⟧", r'<del class="tc" data-k="\1" contenteditable="false">', h).replace("⟦/MD⟧", "</del>")
    h = re.sub(r"⟦MH:(\w+)⟧", r'<mark class="tc" data-k="\1" contenteditable="false">', h).replace("⟦/MH⟧", "</mark>")
    h = re.sub(r"⟦MC:(\w+)⟧", r'<span class="tc cm" data-k="\1" contenteditable="false" title="Comment"></span>', h)
    payload = json.dumps({"built": mtime_ms, "file": fname, "path": str(tex_path), "lines": lines, "marks": mk_info,
                          "authors": authors}).replace("</", "<\\/")
    h = h.replace("<!--APPJS-->", "<script>\n" + (HERE / "app.js").read_text().replace("</", "<\\/") + "</script>")
    h = h.replace("<!--TEXSRC-->", '<script type="application/json" id="texsrc">' + payload + "</script>")
    h = re.sub(r'<li><div id="(ref-[^"]+)">\s*</div>\s*', r'<li id="\1">', h)
    h = re.sub(r"⟦S([^⟧]+)⟧", r'<span class="secnum">\1</span>', h)
    left = re.findall(r"⟦[^⟧]{0,12}", re.sub(r'<script type="application/json".*?</script>', "", h, flags=re.S))
    if left:
        warnings.append("leftover markers: " + " ".join(left[:8]))
    tmp_path = out_dir / "_index.tmp"
    tmp_path.write_text(h)
    os.replace(tmp_path, html_path)   # a page being loaded never sees a half-written file
    return {"built": mtime_ms, "warnings": warnings, "marks": len(mk_info), "labels": len(num)}


if __name__ == "__main__":
    info = build(sys.argv[1], sys.argv[2])
    for w in info["warnings"]:
        print("warning:", w)
    print("built %s: %d marks, %d labels" % (sys.argv[1], info["marks"], info["labels"]))
