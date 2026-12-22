#!/usr/bin/env python3
"""Faithful local GitHub Profile README preview & Playwright visual QA harness."""

from __future__ import annotations

import functools
import http.server
import json
import mimetypes
import re
import socketserver
import threading
import time
from pathlib import Path

import markdown
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"
OUT_DIR = ROOT / "artifacts" / "github-qa"

REQUIRED_URLS = [
    "https://italovienna-sketch.github.io",
    "https://www.linkedin.com/in/italo-viana-29924b376/",
    "https://www.youtube.com/@MecanikaLab",
    "mailto:italovienna@gmail.com",
    "https://github.com/italovienna-sketch/eta-scada-demo",
    "https://visionsafe-ai-demo.netlify.app/",
    "https://github.com/italovienna-sketch/visionsafe-ai",
    "https://maintenance-360-demo.netlify.app/",
    "https://github.com/italovienna-sketch/maintenance-intelligence-360",
    "https://mecanica-lab-3d.netlify.app/",
    "https://github.com/italovienna-sketch/mecanica-lab",
    "https://github.com/italovienna-sketch/italo-ai-toolkit",
    "https://italovienna-sketch.github.io/arcade/",
]

BANNED_PATTERNS = [
    (r"`//", "ASCII // header"),
    (r"\s//\s", "spaced // noise"),
    (r">>>", "ASCII >>> noise"),
    (r"===", "ASCII === noise"),
    (r"shields\.io", "shields.io badge"),
    (r"skillicons\.dev", "skillicons wall"),
    (r"boombox", "obsolete boombox reference"),
    (r"telemetry-dashboard", "obsolete telemetry SVG"),
    (r"github-snake", "obsolete snake SVG"),
    (r"spotify-vinilo", "leaked spotify setup block"),
]

ASSET_SIZE_LIMITS = {
    "assets/hero-doom-dark.webp": 2_000_000,
    "assets/hero-doom-light.webp": 2_000_000,
    "assets/arcade-strip-green.webp": 1_500_000,
    "assets/banner-title-dark.svg": 8_000,
    "assets/banner-title-light.svg": 8_000,
}

# Explicit MIME types so animated WebP and SVGs load reliably
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("image/png", ".png")


def build_preview_html() -> str:
    md_text = README_PATH.read_text(encoding="utf-8")
    body_html = markdown.markdown(md_text, extensions=["extra", "sane_lists"])

    return f"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <base href="/" />
  <title>italovienna-sketch · Preview GitHub README</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg-canvas: #ffffff;
      --border-default: #d0d7de;
      --border-muted: #d8dee4;
      --fg-default: #1f2328;
      --fg-muted: #656d76;
      --fg-accent: #0969da;
      --code-bg: rgba(175, 184, 193, 0.22);
      --header-bg: #f6f8fa;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg-canvas: #0d1117;
        --border-default: #30363d;
        --border-muted: #21262d;
        --fg-default: #e6edf3;
        --fg-muted: #8b949e;
        --fg-accent: #2f81f7;
        --code-bg: rgba(110, 118, 129, 0.36);
        --header-bg: #010409;
      }}
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      background: var(--bg-canvas);
      color: var(--fg-default);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans", Inter, Helvetica, Arial, sans-serif;
      -webkit-font-smoothing: antialiased;
    }}
    .gh-wrap {{
      max-width: 960px;
      margin: 0 auto;
      padding: 24px 32px 48px;
    }}
    .gh-card {{
      border: 1px solid var(--border-default);
      border-radius: 6px;
      background: var(--bg-canvas);
      overflow: hidden;
    }}
    .gh-card-header {{
      padding: 12px 16px;
      border-bottom: 1px solid var(--border-muted);
      background: var(--bg-canvas);
      font-size: 12px;
      font-family: ui-monospace, SFMono-Regular, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace;
      color: var(--fg-muted);
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .markdown-body {{
      padding: 28px 32px 32px;
      font-size: 16px;
      line-height: 1.55;
      word-wrap: break-word;
      overflow-wrap: anywhere;
    }}
    .markdown-body > *:first-child {{ margin-top: 0 !important; }}
    .markdown-body > *:last-child {{ margin-bottom: 0 !important; }}
    .markdown-body p,
    .markdown-body ul {{
      margin-top: 0;
      margin-bottom: 16px;
    }}
    .markdown-body h2 {{
      margin-top: 28px;
      margin-bottom: 16px;
      padding-bottom: 0.3em;
      font-size: 1.5em;
      font-weight: 600;
      line-height: 1.25;
      border-bottom: 1px solid var(--border-muted);
    }}
    .markdown-body a {{
      color: var(--fg-accent);
      text-decoration: none;
    }}
    .markdown-body a:hover {{
      text-decoration: underline;
    }}
    .markdown-body ul {{
      padding-left: 1.5em;
    }}
    .markdown-body li {{
      margin-bottom: 12px;
    }}
    .markdown-body li:last-child {{
      margin-bottom: 0;
    }}
    .markdown-body code {{
      padding: 0.16em 0.42em;
      font-size: 82%;
      font-family: ui-monospace, SFMono-Regular, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace;
      background-color: var(--code-bg);
      border-radius: 6px;
      white-space: normal;
      overflow-wrap: anywhere;
    }}
    .markdown-body picture {{
      display: block;
      margin: 0;
    }}
    .markdown-body img {{
      max-width: 100%;
      height: auto;
      display: block;
    }}
    @media (max-width: 767px) {{
      .gh-wrap {{
        padding: 12px 12px 32px;
      }}
      .markdown-body {{
        padding: 16px;
        font-size: 15px;
      }}
      .markdown-body h2 {{
        font-size: 1.3em;
        margin-top: 22px;
      }}
      .markdown-body ul {{
        padding-left: 1.25em;
      }}
    }}
  </style>
</head>
<body>
  <main class="gh-wrap">
    <section class="gh-card">
      <div class="gh-card-header">
        <span>italovienna-sketch / README.md</span>
      </div>
      <article class="markdown-body">
        {body_html}
      </article>
    </section>
  </main>
</body>
</html>
"""


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return


class ReusableTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True


def start_server(preview_file: Path) -> tuple[ReusableTCPServer, int]:
    handler = functools.partial(QuietHandler, directory=str(ROOT))
    server = ReusableTCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def run_static_checks() -> dict:
    md_text = README_PATH.read_text(encoding="utf-8")
    banned_hits = []
    for pattern, label in BANNED_PATTERNS:
        if re.search(pattern, md_text, flags=re.IGNORECASE):
            banned_hits.append(label)

    missing_urls = [u for u in REQUIRED_URLS if u not in md_text]

    sizes = {}
    oversized = []
    for rel, limit in ASSET_SIZE_LIMITS.items():
        p = ROOT / rel
        if not p.exists():
            sizes[rel] = {"exists": False, "bytes": 0, "limit": limit}
            oversized.append(f"MISSING: {rel}")
        else:
            b = p.stat().st_size
            sizes[rel] = {"exists": True, "bytes": b, "kb": round(b / 1024, 1), "limit": limit}
            if b > limit:
                oversized.append(f"{rel} ({b} > {limit})")

    return {
        "readme_lines": len(md_text.splitlines()),
        "banned_hits": banned_hits,
        "missing_urls_in_md": missing_urls,
        "asset_sizes": sizes,
        "oversized_assets": oversized,
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    preview_path = OUT_DIR / "preview.html"
    preview_path.write_text(build_preview_html(), encoding="utf-8")

    static_checks = run_static_checks()
    server, port = start_server(preview_path)
    url = f"http://127.0.0.1:{port}/artifacts/github-qa/preview.html"

    viewports = [
        ("01-desktop-dark-1280.png", 1280, 900, "dark"),
        ("02-desktop-light-1280.png", 1280, 900, "light"),
        ("03-mobile-dark-390.png", 390, 844, "dark"),
        ("04-mobile-light-390.png", 390, 844, "light"),
    ]

    captures = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for filename, vw, vh, scheme in viewports:
                context = browser.new_context(
                    viewport={"width": vw, "height": vh},
                    color_scheme=scheme,
                    device_scale_factor=2,
                )
                page = context.new_page()
                console_errors = []
                page.on("pageerror", lambda err: console_errors.append(str(err)))
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

                page.goto(url, wait_until="networkidle")
                page.evaluate("() => document.fonts.ready")
                # Wait briefly so CSS keyframe pulse/datum and animated WebP render cleanly
                time.sleep(0.9)

                metrics = page.evaluate("""() => {
                    const doc = document.documentElement;
                    const body = document.body;
                    const scrollWidth = Math.max(doc.scrollWidth, body.scrollWidth);
                    const innerWidth = window.innerWidth;
                    const article = document.querySelector('.markdown-body');
                    const overflows = [];
                    if (article) {
                        for (const el of article.querySelectorAll('*')) {
                            const r = el.getBoundingClientRect();
                            if (r.right > innerWidth + 0.5) {
                                overflows.push({
                                    tag: el.tagName,
                                    text: (el.textContent || '').trim().slice(0, 40),
                                    right: Math.round(r.right * 10) / 10,
                                    innerWidth
                                });
                            }
                        }
                    }
                    const imgs = Array.from(document.querySelectorAll('img')).map(img => ({
                        srcAttr: img.getAttribute('src'),
                        currentSrc: img.currentSrc.split('/').pop(),
                        complete: img.complete,
                        naturalWidth: img.naturalWidth,
                        naturalHeight: img.naturalHeight,
                        renderedWidth: Math.round(img.getBoundingClientRect().width * 10) / 10,
                        renderedHeight: Math.round(img.getBoundingClientRect().height * 10) / 10,
                    }));
                    const links = Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href'));
                    return {
                        scrollWidth,
                        innerWidth,
                        hasHorizontalOverflow: scrollWidth > innerWidth,
                        elementOverflows: overflows,
                        imgs,
                        linksCount: links.length,
                        links,
                        bodyBg: getComputedStyle(body).backgroundColor,
                    };
                }""")

                out_img = OUT_DIR / filename
                page.screenshot(path=str(out_img), full_page=True)
                context.close()

                missing_rendered = [u for u in REQUIRED_URLS if u not in metrics["links"]]
                expected_hero = f"hero-doom-{scheme}.webp"
                expected_title = f"banner-title-{scheme}.svg"
                loaded_names = [im["currentSrc"] for im in metrics["imgs"]]

                entry = {
                    "file": filename,
                    "viewport": f"{vw}x{vh}",
                    "scheme": scheme,
                    "scrollWidth": metrics["scrollWidth"],
                    "innerWidth": metrics["innerWidth"],
                    "hasHorizontalOverflow": metrics["hasHorizontalOverflow"],
                    "elementOverflows": metrics["elementOverflows"],
                    "allImagesLoaded": all(im["complete"] and im["naturalWidth"] > 0 for im in metrics["imgs"]),
                    "heroMatchedScheme": expected_hero in loaded_names,
                    "titleMatchedScheme": expected_title in loaded_names,
                    "arcadeLoaded": "arcade-strip-green.webp" in loaded_names,
                    "loadedImages": metrics["imgs"],
                    "missingRenderedUrls": missing_rendered,
                    "consoleErrors": console_errors,
                    "bodyBg": metrics["bodyBg"],
                }
                captures.append(entry)
                print(
                    f"[QA] {filename}: scrollW={entry['scrollWidth']}/{entry['innerWidth']}, "
                    f"overflow={entry['hasHorizontalOverflow']}, imgsOK={entry['allImagesLoaded']}, "
                    f"hero={expected_hero in loaded_names}, title={expected_title in loaded_names}, "
                    f"arcade={entry['arcadeLoaded']}, errs={len(console_errors)}"
                )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()

    report = {"staticChecks": static_checks, "captures": captures}
    report_path = OUT_DIR / "qa-report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    # Summary assertions
    ok = (
        not static_checks["banned_hits"]
        and not static_checks["missing_urls_in_md"]
        and not static_checks["oversized_assets"]
        and all(
            (not c["hasHorizontalOverflow"])
            and (not c["elementOverflows"])
            and c["allImagesLoaded"]
            and c["heroMatchedScheme"]
            and c["titleMatchedScheme"]
            and c["arcadeLoaded"]
            and (not c["missingRenderedUrls"])
            and (not c["consoleErrors"])
            for c in captures
        )
    )
    print(f"[QA] Static checks: lines={static_checks['readme_lines']}, banned={static_checks['banned_hits']}, missing={static_checks['missing_urls_in_md']}, oversized={static_checks['oversized_assets']}")
    print(f"[QA] OVERALL: {'PASS' if ok else 'FAIL'} -> {report_path}")
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
