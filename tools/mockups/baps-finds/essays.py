"""Real test of find 3 (Ask the diary "From an essay") on the LIVE bapas-diary.com Search page. In this browser only:
the page's own search-ask.js is swapped for the new one (ask-new.js) and /data/essay-moments.json is served from this
branch. Nothing on the website changes; the daily 2pm picture is never touched. Usage: essays.py OUTDIR"""
import sys, time, json
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
OLD, NEW = (HERE / 'ask-old.js').read_text(), (HERE / 'ask-new.js').read_text()
EM = (HERE / 'essay-moments.json').read_text()
QS = [('houston-2004', 'When was Bapa in Houston in 2004?'), ('tithal-1999', 'When was Bapa in Tithal in 1999?'),
      ('6-jan-1986', 'Where was Bapa on 6 January 1986?'), ('1977', 'Where did Bapa go in 1977?'),
      ('mumbai-1978', 'When was Bapa in Mumbai in 1978?'), ('none-london-2010', 'When was Bapa in London in 2010?')]
log = []
with sync_playwright() as p:
    b = p.chromium.launch()
    for tag, vp in (('computer', dict(width=1280, height=900)), ('phone', dict(width=390, height=844))):
        pg = b.new_page(viewport=vp, device_scale_factor=2, service_workers='block')
        swapped = {}
        def page_route(route):
            r = route.fetch(); t = r.text()
            swapped['ok'] = OLD in t
            route.fulfill(response=r, body=t.replace(OLD, NEW) if OLD in t else t)
        pg.route('**/search/', page_route)
        pg.route('**/data/essay-moments.json', lambda r: r.fulfill(status=200, content_type='application/json', body=EM))
        pg.goto('https://bapas-diary.com/search/', wait_until='networkidle'); time.sleep(4)
        log.append(f'{tag}: new code swapped in: {swapped.get("ok")}')
        for key, q in QS:
            if tag == 'phone' and key not in ('houston-2004', 'mumbai-1978'): continue
            pg.fill('#q', q); pg.press('#q', 'Enter'); time.sleep(7)
            n = pg.evaluate("() => document.querySelectorAll('#answer .ask-essay').length")
            a = pg.evaluate("() => (document.querySelector('#answer .ask-a') || {}).textContent || ''")
            h = pg.evaluate("() => [...document.querySelectorAll('#answer .ask-essay .w')].map(e => e.textContent)")
            log.append(f'{tag} {q} -> {n} essay box(es) {h}; answer: {a[:120]}')
            el = pg.query_selector('#answer .ask-essay')
            if el:
                el.scroll_into_view_if_needed(); time.sleep(1)
                pg.evaluate("() => { const r = document.querySelector('#answer .ask-essay').getBoundingClientRect(); scrollBy(0, r.top - innerHeight * .45); }"); time.sleep(1)
            pg.screenshot(path=str(OUT / f'essay-{key}-{tag}.jpg'), type='jpeg', quality=80)
    b.close()
(OUT / 'essays-log.txt').write_text('\n'.join(log)); print('\n'.join(log))
