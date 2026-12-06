"""Third-party notices: what ReDrawable ships besides its own code, and under which licence.

Two halves. PARTS is written by hand: fonts, icons, the word list, the tablet programs, what the
installers add. The Python packages are read from the *.dist-info folders of whatever runtime is
bundled, so the list always matches the build (run at build time for THIRD-PARTY-NOTICES.md, and by
the app itself for Settings > About > Licences).

    python notices.py --site <site-packages> [--site ...] [--package windows|appimage|flatpak] --out FILE
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# (title, licence, where it is in the package, note, source)
PARTS = [
    ("IBM Plex Sans, IBM Plex Mono", "SIL Open Font License 1.1", "pc/web/fonts/IBMPlex*.woff2",
     "Copyright IBM Corp. Unmodified font files. Licence text: pc/web/fonts/OFL-IBM-Plex.txt.",
     "https://github.com/IBM/plex"),
    ("EB Garamond", "SIL Open Font License 1.1", "pc/web/fonts/EBGaramond-Latin.woff2; a subset inside the tablet-screen programs",
     "Copyright The EB Garamond Project Authors. The tablet-screen programs hold a subset with only the letters "
     "of the app's name (tablet/companion/name_font.h). Licence text: pc/web/fonts/OFL-EB-Garamond.txt.",
     "https://github.com/octaviopardo/EBGaramond12"),
    ("Libre Franklin", "SIL Open Font License 1.1", "pc/web/fonts/LibreFranklin-*.woff2",
     "Copyright The Libre Franklin Project Authors. Licence text: pc/web/fonts/OFL-Libre-Franklin.txt.",
     "https://github.com/impallari/Libre-Franklin"),
    ("Work Sans", "SIL Open Font License 1.1", "pc/web/fonts/WorkSans-*.woff2",
     "Copyright The Work Sans Project Authors. Licence text: pc/web/fonts/OFL-Work-Sans.txt.",
     "https://github.com/weiweihuanghuang/Work-Sans"),
    ("\"Small Duck\" icon", "SVG Repo License", "pc/web/app.js (the sample picture on Panel & gestures)",
     "From SVG Repo's \"SVG Vector\" collection; the page names no author. Used as downloaded.",
     "https://www.svgrepo.com/svg/117055/small-duck"),
    ("\"Rotate\" icon", "CC Attribution License (as stated on its SVG Repo page)",
     "tablet-screen programs (the rotate button of the Hybrid keyboard)",
     "By Dazzle UI, from the \"Dazzle Line Icons\" collection. Redrawn as arcs and lines in "
     "tablet/companion/companion_qml.cpp.",
     "https://www.svgrepo.com/svg/533709/rotate"),
    ("English word list for swipe typing", "SCOWL licence (words); Creative Commons Attribution 3.0 Unported (word counts)",
     "pc/swipe/words-en.txt",
     "Words from SCOWL (Spell Checker Oriented Word Lists) by Kevin Atkinson. Counts from the Google Books Ngram "
     "Viewer English 1-grams (version 20200217), as summed by hackerb9/gwordlist; reduced to the words in SCOWL. "
     "Licence texts: pc/swipe/SCOWL-LICENSE.txt and pc/swipe/NGRAM-LICENSE.txt.",
     "http://wordlist.aspell.net/ and https://github.com/hackerb9/gwordlist"),
    ("GNU C Library (glibc), inside the pen helper", "LGPL 2.1 or later",
     "tablet/rmpp-pen, tablet/rmpp-pen-armv7",
     "The pen helper is linked statically with glibc from reMarkable's SDK toolchain. Its own source, "
     "tablet/rmpp-pen.c, is in the repository under the MIT licence, so it can be rebuilt against another "
     "version of the library with any C compiler for the tablet's CPU, for example "
     "\"$CC -O2 -static rmpp-pen.c -o rmpp-pen\" with reMarkable's SDK.",
     "https://sourceware.org/glibc/"),
    ("Qt 6", "LGPL 3.0", "not in the package",
     "The tablet-screen programs (tablet/companion/rmpp-companion*) use the Qt libraries that are already "
     "on the tablet. No Qt code is shipped.",
     "https://www.qt.io/"),
    ("quill takeover script (pattern)", "MIT", "tablet/companion/run.sh",
     "The way run.sh stops and restores the tablet's own app, and its wake-lock handling, follow "
     "scripts/takeover.sh from quill by Maxime Rivest.",
     "https://github.com/MaximeRivest/quill"),
]

PACKAGE_PARTS = {
    "windows": [
        ("Python", "Python Software Foundation License Version 2", "runtime/python",
         "The embeddable CPython distribution for Windows, unmodified apart from the renamed copy of pythonw.exe "
         "(ReDrawable.exe, with the app's icon). Its LICENSE.txt is in that folder.",
         "https://www.python.org/"),
        ("Microsoft Edge WebView2 Runtime bootstrapper", "Microsoft software licence terms",
         "the installer only (MicrosoftEdgeWebView2Setup.exe)",
         "Run by the installer only when the PC has no WebView2 Runtime. It downloads the runtime from Microsoft.",
         "https://developer.microsoft.com/microsoft-edge/webview2/"),
    ],
    "appimage": [
        ("Ubuntu 22.04 packages: Python, GTK 3, WebKitGTK 4.1, GStreamer, glibc and what they need",
         "Each under its own licence (mostly LGPL 2.1 or later, GPL-compatible, PSF)", "usr/, lib/, runtime/",
         "Unmodified Ubuntu packages, except one change: in libwebkit2gtk-4.1.so.0 the built-in path "
         "\"/usr/lib/x86_64-linux-gnu/webkit2gtk-4.1\" is rewritten to \"usr//lib/x86_64-linux-gnu/webkit2gtk-4.1\" "
         "so WebKit finds its helper programs inside the AppImage (linux/appimage/AppImageBuilder.yml, after_bundle). "
         "Sources and licence files: https://packages.ubuntu.com/jammy/ (each package's copyright file), or "
         "\"apt-get source <package>\" on Ubuntu 22.04.",
         "https://packages.ubuntu.com/jammy/"),
    ],
    "flatpak": [
        ("GNOME Platform runtime 48", "Each part under its own licence", "not in the package",
         "The Flatpak uses the org.gnome.Platform runtime that Flatpak installs beside it.",
         "https://gitlab.gnome.org/GNOME/gnome-build-meta"),
    ],
}


def _meta(dist_info):
    """Name, version, licence and home page from a *.dist-info/METADATA file."""
    out = {"Name": "", "Version": "", "License": "", "License-Expression": "", "Home-page": "", "classifiers": [], "urls": []}
    try:
        with open(os.path.join(dist_info, "METADATA"), encoding="utf-8", errors="replace") as f:
            for line in f:
                if not line.strip():
                    break  # the headers end at the first empty line
                key, _, val = line.partition(":")
                val = val.strip()
                if key in ("Name", "Version", "License", "License-Expression", "Home-page") and not out[key]:
                    out[key] = val
                elif key == "Classifier" and val.startswith("License ::"):
                    out["classifiers"].append(val.split("::")[-1].strip())
                elif key == "Project-URL":
                    out["urls"].append(val.split(",", 1)[-1].strip())
    except OSError:
        return None
    lic = out["License-Expression"] or (out["License"] if len(out["License"]) < 60 else "") or ", ".join(out["classifiers"])
    return {"name": out["Name"], "version": out["Version"], "licence": lic or "see its licence file",
            "url": out["Home-page"] or (out["urls"][0] if out["urls"] else f"https://pypi.org/project/{out['Name']}/")}


def _licence_files(dist_info):
    found = []
    for base, _, names in os.walk(dist_info):
        for n in sorted(names):
            if n.upper().split(".")[0] in ("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS") or n.upper().startswith(("LICENSE", "COPYING")):
                found.append(os.path.join(base, n))
    return found


SKIP = {"pip", "setuptools", "wheel"}  # build tools: not shipped (and not part of the app when run from source)


def packages(sites):
    """The Python packages in these site-packages folders: [{name, version, licence, url, texts}]."""
    seen = {}
    for site in sites:
        try:
            names = sorted(os.listdir(site))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".dist-info"):
                continue
            m = _meta(os.path.join(site, n))
            if not m or not m["name"] or m["name"].lower() in SKIP or m["name"].lower() in seen:
                continue
            m["texts"] = _licence_files(os.path.join(site, n))
            seen[m["name"].lower()] = m
    return [seen[k] for k in sorted(seen)]


def app_packages(roots=("paramiko", "pywebview", "winrt-Windows.UI.Input.Inking", "winrt-Windows.Foundation.Numerics")):
    """The packages this app needs in the Python it runs on: the roots and everything they require
    (not whatever else happens to be installed on a developer's machine)."""
    import re
    from importlib import metadata
    seen, todo = {}, [r.lower() for r in roots]
    while todo:
        name = todo.pop()
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in seen or key in SKIP:
            continue
        try:
            d = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        path = str(getattr(d, "_path", ""))
        m = _meta(path) if path else None
        if not m:
            continue
        m["texts"] = _licence_files(path)
        seen[key] = m
        for req in d.requires or []:
            if "extra ==" in req:
                continue  # optional extras are not installed for the app
            marker = req.partition(";")[2].strip()
            if marker:
                try:
                    from packaging.markers import Marker
                    if not Marker(marker).evaluate():
                        continue
                except Exception:
                    pass  # can't tell: list it if it is installed
            todo.append(re.split(r"[\s<>=!~;\[(]", req.strip(), maxsplit=1)[0])
    return [seen[k] for k in sorted(seen)]


def build(sites=None, package="", full=True):
    """The notices as Markdown. full: with every Python package's own licence text appended."""
    pk = app_packages() if sites is None else packages(sites)
    out = ["# Third-party notices", "",
           "ReDrawable itself is under the MIT licence (see LICENSE). It ships with, or was built from, the "
           "following work by others. Nothing here changes the licence of ReDrawable's own code.", ""]
    out += ["## Fonts, pictures, data and tablet programs", ""]
    for title, lic, where, note, src in PARTS + PACKAGE_PARTS.get(package, []):
        out += [f"### {title}", "", f"- Licence: {lic}", f"- In the package: {where}", f"- Source: {src}", "", note, ""]
    out += ["## Python packages", ""]
    if pk:
        out += ["| Package | Version | Licence | Home |", "|---|---|---|---|"]
        out += [f"| {p['name']} | {p['version']} | {p['licence']} | {p['url']} |" for p in pk]
        out += ["", "paramiko is under the LGPL 2.1. It is shipped unmodified as plain Python files in the runtime's "
                    "site-packages folder, where it can be replaced by another version.", ""]
    else:
        out += ["Installed by pip from pc/requirements.txt (paramiko, LGPL 2.1; pywebview, BSD 3-Clause; and what "
                "they need). Each package's licence is in its own folder in site-packages.", ""]
    if full:
        for p in pk:
            for path in p["texts"]:
                try:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        text = f.read().strip()
                except OSError:
                    continue
                out += [f"### {p['name']} {p['version']}: {os.path.basename(path)}", "", "```", text, "```", ""]
    return "\n".join(out).rstrip() + "\n"


def summary():
    """[name, licence] for Settings > About > Licences: the short list above the full text."""
    short = lambda lic: lic.replace("SIL Open Font License 1.1", "OFL 1.1").split(" (as stated")[0]
    rows = [[p["name"], p["licence"]] for p in app_packages()]
    rows.sort(key=lambda r: (r[0].lower() not in ("paramiko", "pywebview"), r[0].lower()))
    return rows + [[title, short(lic)] for title, lic, where, _, _ in PARTS if where != "not in the package"]


def licence_text():
    for path in (os.path.join(ROOT, "LICENSE"), os.path.join(HERE, "LICENSE")):
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            pass
    return "MIT License. The LICENSE file is missing from this copy; see https://github.com/AmazingBodilyFluids/ReDrawable"


def shipped_notices():
    """THIRD-PARTY-NOTICES.md as the package's build wrote it, or the same made now from this runtime."""
    for path in (os.path.join(ROOT, "THIRD-PARTY-NOTICES.md"), os.path.join(HERE, "THIRD-PARTY-NOTICES.md")):
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            pass
    return build()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site", action="append", help="a site-packages folder to list (repeatable); default: this Python's")
    ap.add_argument("--package", choices=sorted(PACKAGE_PARTS), default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    text = build(a.site, a.package)
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    n = len(packages(a.site) if a.site else app_packages())
    print(f"{a.out}: {len(text)} characters, {n} Python packages")
    if a.site and not n:
        sys.exit("no Python packages found in " + ", ".join(a.site))


if __name__ == "__main__":
    main()
