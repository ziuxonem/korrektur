<p align="center"><img src="pics/icon.png" width="128" height="128" alt="Korrektur icon: “TeX” with a red deletion bar and a green insertion bar"></p>

<h1 align="center">Korrektur</h1>

<p align="center"><em>Korrektur</em> is German for “correction” and for the proofreading pass on a manuscript, red pen in hand.</p>

<table align="center">
<tr>
<td align="center"><img src="pics/desktop.webp" width="600" alt="A paper open in Korrektur on the Mac: tracked changes in red and green, the accept/reject menu open on one of them, and comment cards below the paragraphs"><br><sub><b>On the Mac</b> · click a change to accept or reject it</sub></td>
<td align="center"><img src="pics/phone.webp" width="200" alt="The same paper on an iPhone: a numbered equation, a tracked change in the results and a figure"><br><sub><b>On the iPhone</b> · same paper, served by the Mac</sub></td>
</tr>
</table>
<p align="center"><sub>The paper in the pictures is <a href="examples/demo.tex"><code>examples/demo.tex</code></a>, made up for trying Korrektur.</sub></p>

Read, edit and comment on a LaTeX paper as a rendered page, with tracked changes written into the `.tex` itself. The marks are the commands of the LaTeX [`changes`](https://ctan.org/pkg/changes) package, so the file compiles with or without that package. Everything runs on your Mac. The iPhone, iPad or another computer on your network can use the same pages, while the files and the building stay on the Mac.

## Features

### The Mac app
- **Start page like VS Code's:** a folder tree on the left (click to expand, double-click to make a folder the top, ↑ for its parent) and recent papers and folders on the right. Click a `.tex` to open it in the same window; the house icon in the paper's toolbar (or File › Start Page, ⇧⌘H) goes back.
- **Open With → Korrektur** in Finder, or dropping a `.tex` on the icon, opens it in the window showing the start page, or in a new window.
- **No title bar** and no red/yellow/green buttons: drag a window by the empty part of the toolbar (double-click it to zoom); ⌘W closes, ⌘M minimises, ⌃⌘F is full screen.
- **One local server** for all papers (port 8765). Quitting the app stops it, unless the background server is on (below).
- Closing a window with unsaved changes asks whether to save them first. If you don't, they are kept and come back the next time you open that file.

| Menu | |
| --- | --- |
| File › New Window ⌘N, Open… ⌘O, Open Folder… ⇧⌘O, Open Recent, Start Page ⇧⌘H | |
| File › Save to .tex ⌘S | write the unsaved changes into the file |
| File › Share on Local Network | serve the pages to your other devices too |
| File › Show Link for Other Devices… ⇧⌘K | QR code and link for iPhone, iPad or another computer |
| File › Keep Running in the Background | the server keeps running after you quit the app and starts at login |
| File › Keep Mac Awake While Sharing (on Power) | on by default; the display still turns off |
| File › Open .tex in Editor ⌘E, Show .tex in Finder ⇧⌘R | |
| File › Show Server Log ⌥⌘L | build warnings and errors |
| View › Reload ⌘R, Zoom ⌘+ ⌘− ⌘0 | |

### Reading and editing

| Toolbar | |
| --- | --- |
| **Read / Edit** | Edit makes every paragraph, heading and caption editable. Enter or clicking away keeps an edit, Shift+Enter starts a new paragraph (Return on iPhone/iPad, where tapping outside keeps the edit), Esc undoes it. A new paragraph is written as a blank line, not tracked; the text around it is. |
| **Markup / Final / Original** | Show changes; show the text with all changes accepted; or with all changes rejected. |
| **Track changes** | On: edits are written as marks. Off: edits are written as plain text. |
| **Author** | Initials (and name) put into new marks, e.g. `[id=KN]`. |
| **N unsaved changes** | List of what will be written; *Accept all* / *Reject all*. |
| **Save to .tex** (⌘S) | Writes everything into the `.tex`. Nothing touches the file before this. |

- **Comment:** select text and click *+ Comment*, or use *Comment on paragraph* in the paragraph menu (the ⋯ button at the top right of the paragraph you point at or tap).
- **Accept / reject:** in Read mode, click a change in the text. Comments have *Resolve*.
- **Change a saved insertion:** in Edit mode, green text (`\added`, the new part of `\replaced`) can be typed into. The new wording replaces the old inside the same mark, so `\replaced{0.52}{0.51}` edited to 0.53 becomes `\replaced{0.53}{0.51}`. Erasing all of it is the same as Reject. Red (deleted) text stays locked, and so does green text that contains a displayed equation or another change.
- **Formulas:** in Edit mode, click a formula to edit its LaTeX in a small box with a live preview (displayed equations show their whole source, with the `\label` and environment). Enter keeps an inline formula, ⌘Enter a displayed one, Esc cancels. Typing `$…$` in the text turns it into a formula. Formula edits are written as they are, not tracked (the `changes` package cannot mark inside maths); new formulas typed in text are part of the tracked insertion.
- **Edit LaTeX source** (paragraph menu ⋯): change the paragraph's LaTeX directly, e.g. to add maths or a citation. Written as you type it, not tracked.
- **Citations and references:** hover a citation number or a link to a figure, table, equation, proposition or section to see it in a small preview. On a phone the first tap shows the preview and *Go to …* jumps there.
- **Figures:** click a figure (or its expand button) to open it full screen. Zoom with the wheel, a trackpad pinch, two fingers on a phone, the − / + buttons or the + − 0 keys; drag to move; double-click to zoom in; Esc to close.
- Edits that are not saved yet survive a reload (kept in the browser).
- The page rebuilds whenever the `.tex` changes on disk, so you can keep your own editor open. If you have unsaved edits it asks before reloading.
- Every save keeps the previous `.tex` in `~/Library/Caches/Korrektur/<name>-<hash>/backups/` (last 30).

### Other devices on the same network
Turn on **File › Share on Local Network**, then scan the QR code in **Show Link for Other Devices…** with the iPhone/iPad camera (or open the link on another computer). The device lands on a home page with your recent papers and a folder browser, and opens, edits, comments and saves exactly as on the Mac. The files and all building stay on the Mac; the device only shows the page.

- The link carries a secret key (`?k=…`); the device stores it as a cookie on its first visit. Without it the server answers *not allowed*. **New Link** makes a new key and the old link stops working.
- **Home-screen icon:** in Safari on the iPhone/iPad, Share › *Add to Home Screen*. Korrektur then opens full screen from its own icon, already signed in.
- Only `.tex` files inside your home folder can be browsed and opened. To limit it to one folder: `python3 server/korrektur.py service set --root ~/papers`.
- While sharing, Korrektur keeps the Mac from sleeping when it is on power (`caffeinate -s`; the display still turns off). On battery, or with the lid closed, the Mac sleeps and devices can't reach it until it wakes.
- If macOS asks whether Python may accept incoming connections, allow it.
- Plain `http` on your home network: fine at home, not on a public Wi-Fi. From elsewhere, use a VPN such as Tailscale; the same link works through it.

### Without the app open: the background server
**File › Keep Running in the Background** installs the server as a launchd agent (`~/Library/LaunchAgents/local.korrektur.server.plist`). It starts when you log in, restarts itself if it stops, and keeps serving your papers after you quit Korrektur, so the iPhone works whenever the Mac is awake and you are logged in. The app then uses that server instead of starting its own. Turning the item off removes the agent. macOS shows a "background item added" notification the first time; leave it allowed. If macOS asks whether *python3* may open Desktop, Documents or Downloads (when you browse them from the phone), allow it on the Mac.

The same from Terminal:

```sh
K=/Applications/Korrektur.app/Contents/Resources/server/korrektur.py
python3 $K service install      # run in the background, start at login
python3 $K service status       # running? links for other devices
python3 $K service set --lan on --keep-awake on   # also --root DIR, --new-key
python3 $K service restart
python3 $K service log          # ~/Library/Logs/Korrektur.log
python3 $K service uninstall
```

Settings (sharing, folder, keep awake, port) are in `~/Library/Application Support/Korrektur/settings.json`, shared by the app and the background server.

### Try it

Open `examples/demo.tex`: a short made-up paper with tracked changes from two reviewers, comments, maths, a figure and a table.

### From the command line, without the app

```sh
python3 server/korrektur.py paper.tex          # this Mac only
python3 server/korrektur.py paper.tex --lan    # also other devices; prints the link
```

It opens the paper in your browser and keeps running (Ctrl+C stops it). `http://127.0.0.1:8765/` lists recent papers. `KORREKTUR_VERBOSE=1` logs requests to `~/Library/Caches/Korrektur/requests.log`.

## The syntax in the `.tex`

```latex
Prevalence was \replaced[id=KN]{0.52}{0.51} in 2020,
\deleted[id=KN]{roughly }as reported\added[id=KN]{ by WHO}.
\highlight[id=KN,comment={Cite the original study here?}]{The rate $\alpha=10$} is assumed.
\comment[id=KN]{Check units.}
```

On the first tracked save Korrektur adds a short fallback block (starting `% korrektur: track-changes fallback`) and `\definechangesauthor[name={…}]{KN}` just before `\begin{document}`. So the file compiles three ways:

| Preamble | PDF shows |
| --- | --- |
| nothing added | the edited text, no markup (the fallback block) |
| `\usepackage{changes}` above the fallback block | coloured changes and margin comments |
| `\usepackage[final]{changes}` | the edited text, no markup |

`changes` needs `todonotes` and `truncate` (TinyTeX: `tlmgr install changes todonotes truncate`).

Rules Korrektur keeps so the file always compiles: a mark never crosses a blank line, an environment or a `{ }` group (a deletion across `\emph{…}` becomes two marks); maths, citations, references and `\url`s are changed whole; marks are not nested (accept or reject an existing change before editing over it).

## Limits

- Edits work at word level; a changed word is replaced whole (`\replaced{0.52}{0.51}`).
- Maths, citations, references and `\url`s are locked in the text; use *Edit LaTeX source*.
- A paragraph whose words cannot be matched to its source is marked and can only be changed with *Edit LaTeX source*. One known case: punctuation right after a closing brace, as in `\emph{this}.`
- Rendering is pandoc's: numbering follows simple rules (sections, appendix letters, equations, figures, tables, `\newtheorem` environments). Custom numbering such as `\thetable` per section is not reproduced.
- `\comment` clashes with the `comment`/`verbatim` packages' `comment` environment; the fallback block overrides it.
- MathJax comes from a CDN, so the pages need the internet.

## Download

Get the latest `Korrektur-<version>.zip` from [Releases](https://github.com/ziuxonem/korrektur/releases), unzip it and move `Korrektur.app` to Applications. Korrektur isn't notarized by Apple, so macOS blocks the first launch. To allow it, open System Settings → Privacy & Security and click **Open Anyway**. Or run `xattr -dr com.apple.quarantine /Applications/Korrektur.app` once.

## Requirements

- macOS 13 or later
- Python 3, pandoc and Poppler (for `pdftocairo`, which turns PDF figures into images): `brew install python pandoc poppler`
- A TeX installation only if you compile the papers yourself (Korrektur renders them with pandoc)
- To build: Xcode command line tools (Swift 6 toolchain)

## Build

```sh
./build.sh
```

This runs the tests, builds Korrektur, installs it to `/Applications` (quitting the running copy first) and launches it. No app bundle is left in the project folder. If the background server is on, it restarts on the new files.

The build uses a shared Swift module cache at `~/may/app/swift-module-cache`, which is created if missing. Edit `build.sh` to put it somewhere else.

To make a release build, run `scripts/release.sh`. It builds one universal app for Apple silicon and Intel, signs it ad hoc and zips it to `.build/dist/Korrektur-<version>.zip`. The version comes from `Resources/Info.plist`.

`scripts/readme_pics.sh` retakes the README pictures from `examples/demo.tex` (offscreen, with `scripts/screenshot.swift`; needs `brew install webp`).

`scripts/icons.sh` redraws the icon (`scripts/make_icon.swift`) in every size: `Resources/AppIcon.icns`, `pics/icon.png` and the iPhone/iPad home-screen icons in `server/icons/`.

Tests: `python3 server/test_marks.py`.

Korrektur used to be called TEdit. On its first launch it takes over TEdit's settings, recent papers, access key (so linked phones stay signed in), `.tex` backups, unsaved edits and background server. Papers that already carry the `% tedit: track-changes fallback` block keep it.

## Files

| File | |
| --- | --- |
| `server/korrektur.py` | command line and local server: serves the pages, saves, watches the `.tex`; `service …` manages the background server |
| `server/build.py` | `.tex` → pandoc → `index.html` (marks, numbering, citations, figures) |
| `server/marks.py` | parsing marks, accept/reject, turning page edits into marks |
| `server/app.js`, `server/template.html` | the paper page |
| `server/home.html` | the start page (explorer, recent papers and folders) |
| `server/icons/` | home-screen icons for iPhone/iPad |
| `server/test_marks.py` | tests |
| `Sources/Korrektur/` | the Mac app: windows, menus, starting the server or using the background one |
| `Resources/` | `Info.plist` and the app icon |
| `scripts/` | `bundle.sh` (assembles the app), `release.sh`, `icons.sh`, `make_icon.swift`, `readme_pics.sh`, `screenshot.swift` |
| `examples/` | a made-up paper with tracked changes and comments, to try Korrektur on |

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md). You may use, change and share Korrektur for any non-commercial purpose. Commercial use is not permitted.
