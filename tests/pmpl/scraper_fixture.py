"""Run the Cafind scraper with a real browser and a local Google Maps response."""
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path.cwd()))
from scripts import scraper

workdir = Path(os.environ["CAFIND_PMPL_WORKDIR"])
scraper.USER_DATA_DIR = workdir / "browser-profile"
scraper.CHROME_DATA_DIR = workdir / "browser-profile-chrome"
scraper.DIAGNOSTICS_DIR = workdir / "scraper-diagnostics"

PLACE = "https://www.google.com/maps/place/Kafe+PMPL+Fixture/@-7.9801,112.6301,17z"
SEARCH = f'<div role="feed"><a href="{PLACE}">Kafe PMPL Fixture</a></div>'
DETAIL = """
<h1 class="DUwDvf">Kafe PMPL Fixture</h1>
<div class="F7nice">4.5 (1)</div>
<div data-item-id="address"><span class="Io6YTe">Malang PMPL</span></div>
<div class="DkEaL">Kafe</div>
<div role="dialog" aria-label="Ulasan">
  <div data-review-id="pmpl-review"><span class="d4r55">Penguji PMPL</span>
    <span aria-label="5 bintang"></span><span class="rsqaWe">2 hari lalu</span>
    <span class="wiI7pd">Kopi enak dan wifi cepat.</span></div>
</div>
"""
real_launch = scraper.launch_browser


async def launch_with_fixture(*args, **kwargs):
    context = await real_launch(*args, **kwargs)

    async def answer(route):
        path = urlsplit(route.request.url).path
        if path.startswith(("/maps/search/", "/maps/place/")):
            await route.fulfill(content_type="text/html; charset=utf-8",
                                body=SEARCH if path.startswith("/maps/search/") else DETAIL)
        else:
            await route.abort()

    await context.route("**/*", answer)
    return context


if __name__ == "__main__":
    scraper.launch_browser = launch_with_fixture
    scraper.main()

