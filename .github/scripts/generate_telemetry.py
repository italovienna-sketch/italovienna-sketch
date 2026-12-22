"""Generates a custom cyber-industrial GitHub telemetry SVG dashboard using real GitHub API data."""
import datetime
import json
import os
import urllib.request

USERNAME = os.environ.get("GITHUB_USER", "italovienna-sketch")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUT_DIR = os.environ.get("OUT_DIR", "dist")
os.makedirs(OUT_DIR, exist_ok=True)


def gh_get(url: str):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "italo-telemetry-bot",
            **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}),
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main():
    user = gh_get(f"https://api.github.com/users/{USERNAME}")
    repos = gh_get(f"https://api.github.com/users/{USERNAME}/repos?per_page=100&type=owner")

    pub_repos = [r for r in repos if not r.get("private") and not r.get("fork")]
    total_stars = sum(r.get("stargazers_count", 0) for r in pub_repos)
    followers = user.get("followers", 0)
    public_repo_count = user.get("public_repos", len(pub_repos))

    # Aggregate language bytes across public non-profile repos
    lang_bytes = {}
    for r in pub_repos:
        if r.get("name") in (USERNAME, f"{USERNAME}.github.io"):
            continue
        langs_url = r.get("languages_url")
        if not langs_url:
            continue
        try:
            langs = gh_get(langs_url)
            for k, v in langs.items():
                lang_bytes[k] = lang_bytes.get(k, 0) + v
        except Exception:
            pass

    # Fallback if repos are mostly HTML/static
    if not lang_bytes:
        for r in pub_repos:
            lang = r.get("language")
            if lang:
                lang_bytes[lang] = lang_bytes.get(lang, 0) + 1

    sorted_langs = sorted(lang_bytes.items(), key=lambda x: x[1], reverse=True)[:5]
    total_bytes = sum(v for _, v in sorted_langs) or 1

    lang_colors = {
        "Python": "#00d4ff",
        "TypeScript": "#38bdf8",
        "JavaScript": "#fbbf24",
        "HTML": "#f97316",
        "CSS": "#818cf8",
        "C#": "#34d399",
        "C++": "#60a5fa",
        "Shell": "#4ade80",
        "PowerShell": "#0284c7",
        "Luau": "#2dd4bf",
    }

    now_brt = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-3)))
    stamp = now_brt.strftime("%d/%m/%Y %H:%M BRT")

    # Build animated language bar SVG rows
    bars_svg = []
    bar_x = 38
    bar_w_max = 824
    y0 = 212
    for idx, (lang, val) in enumerate(sorted_langs):
        pct = (val / total_bytes) * 100.0
        fill_w = max(8, int((val / total_bytes) * bar_w_max))
        col = lang_colors.get(lang, "#00d4ff")
        y = y0 + idx * 28
        bars_svg.append(f'''
    <text x="{bar_x}" y="{y}" fill="#e2e8f0" font-family="'Courier New', Consolas, monospace" font-size="11.5" font-weight="700">{lang}</text>
    <text x="862" y="{y}" text-anchor="end" fill="{col}" font-family="'Courier New', Consolas, monospace" font-size="11.5" font-weight="700">{pct:.1f}%</text>
    <rect x="{bar_x}" y="{y + 6}" width="{bar_w_max}" height="8" rx="4" fill="#132238"/>
    <rect x="{bar_x}" y="{y + 6}" width="0" height="8" rx="4" fill="{col}">
      <animate attributeName="width" from="0" to="{fill_w}" dur="1.1s" begin="{idx * 0.12:.2f}s" fill="freeze"/>
    </rect>''')

    # Count total commits across public repos (fallback gracefully if API rate-limits)
    total_commits = 0
    total_kb = 0
    for r in pub_repos:
        total_kb += int(r.get("size", 0))
        try:
            # Query commits per repo using per_page=1 + Link header count fallback via contributors
            contribs = gh_get(f"https://api.github.com/repos/{USERNAME}/{r['name']}/contributors?per_page=10&anon=0")
            if isinstance(contribs, list):
                total_commits += sum(c.get("contributions", 0) for c in contribs)
        except Exception:
            pass

    total_mb = total_kb / 1024.0
    kpis = [
        ("REPOS PÚBLICOS", str(public_repo_count), "#00d4ff"),
        ("COMMITS PÚBLICOS", str(total_commits) if total_commits > 0 else "LIVE", "#34d399"),
        ("LINGUAGENS", str(len(lang_bytes)), "#38bdf8"),
        ("CÓDIGO / ASSETS", f"{total_mb:.1f} MB", "#fbbf24"),
    ]
    kpis_svg = []
    for i, (label, val, col) in enumerate(kpis):
        kx = 38 + i * 211
        kpis_svg.append(f'''
    <g transform="translate({kx}, 76)">
      <rect width="191" height="82" rx="7" fill="#0d1729" stroke="#1e3a5f" stroke-width="1"/>
      <rect x="0" y="0" width="191" height="3" rx="2" fill="{col}" opacity="0.85"/>
      <text x="16" y="29" fill="#94a3b8" font-family="'Courier New', Consolas, monospace" font-size="10.5" font-weight="700" letter-spacing="0.8">{label}</text>
      <text x="16" y="63" fill="#f8fafc" font-family="'Segoe UI', Roboto, Arial, sans-serif" font-size="28" font-weight="700">{val}</text>
      <circle cx="171" cy="24" r="4" fill="{col}">
        <animate attributeName="opacity" values="1;0.35;1" dur="{1.5 + i * 0.25:.2f}s" repeatCount="indefinite"/>
      </circle>
    </g>''')

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 370" width="900" height="370">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#080f1a"/>
      <stop offset="100%" stop-color="#0c182b"/>
    </linearGradient>
    <linearGradient id="beam" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#00d4ff" stop-opacity="0"/>
      <stop offset="50%" stop-color="#00d4ff" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="#34d399" stop-opacity="0"/>
    </linearGradient>
    <clipPath id="clip"><rect x="1" y="1" width="898" height="368" rx="8"/></clipPath>
  </defs>

  <rect x="1" y="1" width="898" height="368" rx="8" fill="url(#bg)" stroke="#1e3a5f" stroke-width="1.2"/>
  <g clip-path="url(#clip)">
    <rect x="-260" y="0" width="260" height="2.5" fill="url(#beam)">
      <animate attributeName="x" from="-260" to="920" dur="4.6s" repeatCount="indefinite"/>
    </rect>
  </g>

  <path d="M 14 28 L 14 14 L 28 14" fill="none" stroke="#00d4ff" stroke-width="2"/>
  <path d="M 872 14 L 886 14 L 886 28" fill="none" stroke="#00d4ff" stroke-width="2"/>
  <path d="M 14 342 L 14 356 L 28 356" fill="none" stroke="#00d4ff" stroke-width="2"/>
  <path d="M 872 356 L 886 356 L 886 342" fill="none" stroke="#00d4ff" stroke-width="2"/>

  <circle cx="44" cy="41" r="5" fill="#34d399">
    <animate attributeName="opacity" values="1;0.3;1" dur="1.4s" repeatCount="indefinite"/>
  </circle>
  <text x="58" y="45" fill="#00d4ff" font-family="'Courier New', Consolas, monospace" font-size="13" font-weight="700" letter-spacing="1.2">TELEMETRIA_GITHUB // DADOS REAIS VIA GITHUB ACTIONS</text>
  <text x="862" y="45" text-anchor="end" fill="#64748b" font-family="'Courier New', Consolas, monospace" font-size="10.5">SYNC: {stamp}</text>

  {''.join(kpis_svg)}

  <line x1="38" y1="178" x2="862" y2="178" stroke="#1e3a5f" stroke-width="1"/>
  <text x="38" y="196" fill="#38bdf8" font-family="'Courier New', Consolas, monospace" font-size="11" font-weight="700" letter-spacing="1">// LINGUAGENS_DOS_REPOS_PUBLICOS</text>
  {''.join(bars_svg)}
</svg>'''

    out_path = os.path.join(OUT_DIR, "telemetry-dashboard.svg")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"Generated {out_path} ({len(svg)} bytes)")


if __name__ == "__main__":
    main()
