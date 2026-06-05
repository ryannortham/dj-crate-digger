import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

# Define the HTML template with modern dark terminal-inspired card layout
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Crate Digger Investigation Report</title>
    <link
        href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&display=swap"
        rel="stylesheet"
    >
    <style>
        body {{
            background-color: #121212;
            color: #e0e0e0;
            font-family: 'IBM Plex Mono', monospace;
            margin: 0;
            padding: 20px;
            line-height: 1.4;
        }}
        h1 {{
            color: #ffffff;
            font-weight: 600;
            text-transform: uppercase;
            border-bottom: 2px solid #333;
            padding-bottom: 10px;
        }}
        .card {{
            background-color: #1e1e1e;
            border: 1px solid #333;
            margin-bottom: 20px;
            padding: 15px;
        }}
        .card-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid #333;
            padding-bottom: 10px;
            margin-bottom: 10px;
        }}
        .card-title {{ font-weight: 600; color: #fff; }}
        .card-body {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 10px;
        }}
        .card-field {{ font-size: 0.9em; }}
        .card-field-label {{
            color: #b3b3b3;
            text-transform: uppercase;
            font-size: 0.8em;
            margin-right: 5px;
        }}
        .card-footer {{
            margin-top: 10px;
            padding-top: 10px;
            border-top: 1px solid #333;
            font-size: 0.9em;
            color: #ccc;
        }}
        a {{ 
            color: #1db954; 
            text-decoration: none; 
            border: 1px solid #1db954;
            padding: 2px 6px;
            text-transform: uppercase;
            font-size: 0.7em;
        }}
        a:hover {{ background-color: #1db954; color: #121212; }}
    </style>
</head>
<body>
    <h1>Investigation Report - {timestamp}</h1>
    <div id="report-container">
        {cards}
    </div>
</body>
</html>
"""

def get_tidal_link(row: dict[str, Any]) -> tuple[str, str]:
    url = row.get("tidal_url")
    if url:
        return url, "Tidal"

    # Fallback to search
    query = f"{row.get('artist', '')} {row.get('title', '')}"
    search_url = f"https://listen.tidal.com/search?q={quote(query)}"
    return search_url, "Search"


def get_album_art(row: dict[str, Any]) -> str:
    image_url = row.get("album_art_url")
    if not image_url:
        return ""
    return (
        f'<img src="{image_url}" alt="Album Art" width="50" height="50" '
        'style="margin-right: 15px;">'
    )


def format_search_links(value: str) -> str:
    from crate_digger.normalise import ARTIST_SPLIT_RE
    if not value:
        return ""
    
    parts = []
    last_end = 0
    
    # Replace each matched artist component with a link, but keep the joiners (like ' ft. ')
    for match in ARTIST_SPLIT_RE.finditer(value):
        start, end = match.span()
        
        # The actual artist text before the joiner
        artist_text = value[last_end:start].strip()
        if artist_text:
            link = (
                f'<a href="https://listen.tidal.com/search/artists?q={quote(artist_text)}" '
                f'target="_blank" style="border: none; padding: 0; text-transform: none; '
                f'font-size: 1em;">{artist_text}</a>'
            )
            parts.append(link)
            
        # The joiner text
        joiner_text = match.group(0)
        parts.append(joiner_text)
        
        last_end = end
        
    # The last artist text after the final joiner
    final_artist_text = value[last_end:].strip()
    if final_artist_text:
        link = (
            f'<a href="https://listen.tidal.com/search/artists?q={quote(final_artist_text)}" '
            f'target="_blank" style="border: none; padding: 0; text-transform: none; '
            f'font-size: 1em;">{final_artist_text}</a>'
        )
        parts.append(link)
        
    return "".join(parts)


def format_multiline_selectors(value: Any) -> str:
    if not value:
        return ""
    # Value is usually a semicolon separated string
    selectors = [s.strip() for s in str(value).split(";") if s.strip()]
    linked_selectors = [format_search_links(s) for s in selectors]
    return "<br>".join(linked_selectors)


def format_multiline(value: Any) -> str:
    if not value:
        return ""
    # Convert string representation of list/multiline to HTML breaks
    text = str(value)
    return text.replace("; ", "<br>").replace("\n", "<br>")


def format_tracklists(value: Any) -> str:
    if not value or not isinstance(value, list):
        return ""

    links = []
    for item in value:
        links.append(f'<a href="{item["url"]}" target="_blank">{item["title"]}</a>')
    return "<br>".join(links)


def generate_report(
    rows: list[dict[str, Any]], output_dir: Path = Path(".local/reports")
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = output_dir / f"investigation_{timestamp}.html"

    cards = ""
    for row in rows:
        tidal_url, tidal_text = get_tidal_link(row)
        album_art = get_album_art(row)
        
        artist_raw = str(row.get('artist', ''))
        artist_linked = format_search_links(artist_raw)
        
        title_raw = str(row.get('title', ''))
        from crate_digger.candidates import extract_title_credits
        title_linked = title_raw
        for credit_artist, _ in extract_title_credits(title_raw):
            link = (
                f'<a href="https://listen.tidal.com/search/artists?q={quote(credit_artist)}" '
                f'target="_blank" style="border: none; padding: 0; text-transform: none; '
                f'font-size: 1em;">{credit_artist}</a>'
            )
            title_linked = title_linked.replace(credit_artist, link)
            
        title = f"#{row.get('rank', '')}: {artist_linked} - {title_linked}"
        
        reason = ""
        if row.get("reason"):
            reason = f'<span class="card-field-label">Reason:</span><br> {row["reason"]}'
        cards += f"""
            <div class="card">
                <div class="card-header" style="justify-content: flex-start;">
                    {album_art}
                    <span class="card-title" style="flex-grow: 1;">{title}</span>
                    <a href="{tidal_url}" target="_blank">{tidal_text}</a>
                </div>
                <div class="card-body">
                    <div class="card-field">
                        <span class="card-field-label">Score:</span>{row.get('score', '')}
                    </div>
                    <div class="card-field">
                        <span class="card-field-label">Sets:</span>{row.get('sets', '')}
                    </div>
                    <div class="card-field">
                        <span class="card-field-label">Affinity:</span>{row.get('affinity', '')}
                    </div>
                </div>
                <div class="card-footer">
                    <div style="display: flex; gap: 20px;">
                        <div>
                            <span class="card-field-label">Tracklists:</span><br>
                            {format_tracklists(row.get('tracklists', ''))}
                        </div>
                        <div>
                            <span class="card-field-label">Selectors:</span><br>
                            {format_multiline_selectors(row.get('selectors', ''))}
                        </div>
                    </div>
                    <br>
                    {reason}
                </div>
            </div>
        """

    html_content = HTML_TEMPLATE.format(timestamp=timestamp, cards=cards)
    report_path.write_text(html_content, encoding="utf-8")
    return report_path


def open_report(report_path: Path) -> None:
    webbrowser.open(f"file://{report_path.absolute()}")
