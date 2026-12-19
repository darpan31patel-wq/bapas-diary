"""Keeps the Studio's photo packs up to date (Darpan, 25 Oct 2026: 'perfect go live').

    python tools/studio_packs.py site [--days 7] [--dates 2026-12-25,...] [--months 2023-10,...]

site is a copy of the studio branch. Makes a day pack (tools/dashboard_pack.py) for today and the next days that
don't have one yet, plus any dates asked for, drops day packs more than 3 days old (unless asked for by date, which
stay 14 days after they were asked), and writes site/packs/index.json listing what the Studio can open. Read only for the daily picture.
A day the morning run makes a special picture on (Every Diwali, Every Annakut, a day in BAPS history) also gets a
special pack (tools/special_pack.py) in site/packs/special/<date>/, kept as long as its day pack (Darpan, 6 Nov 2026);
packs/special/checked.json remembers the days already looked at, so a day with no special picture isn't looked at again.
The next 3 big special days up to 90 days ahead (Every festival days, big days in BAPS history, his own chosen days)
have their special packs made early and kept until the day has passed (Darpan, 9 Nov 2026).
A month poster's pack (Darpan, 13 Nov 2026: 'choose any month of any year in the Studio and make its poster') is made
for every month asked for with --months, and for this month and the next one on every run: see month_packs.
Today's day pack is made again once the morning run has made today's picture (website project, 1 December 2026: the
Studio showed a guess made five days before): each year starts on the photo the run used and real.jpg is the run's own
picture from the 'today' release, the one that goes out at 2pm. studio.yml starts this as soon as daily.yml finishes."""
import argparse, datetime, hashlib, io, json, os, re, shutil, subprocess, sys, urllib.error, urllib.request
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELEASE = f"https://github.com/{os.environ.get('GITHUB_REPOSITORY') or 'darpan31patel-wq/bapas-diary'}/releases/download/today/"
DIARY = '1P79txhqK5keX5j1HUje__RVki9YmSqaj'   # the Drive folder Bapa's Diary, where the 2pm send takes everything from


def sent_caption(today):
    """The words that go under Darpan's 2pm caption today, exactly as they are written to Drive (Darpan, 14 Nov 2026:
    'the full 2pm caption ... exactly as written to Drive' in the day pack's whatsapp field): '<d MMMM yyyy> caption.txt'
    in Bapa's Diary when Drive can be read, else the morning run's caption.txt on the 'today' release, which is the
    file the Google script copies there word for word. Returns (words, where from); ('', ...) on a day with no words;
    None when the morning run hasn't made today's picture yet or nothing can be read, so the pack is left as it is."""
    tidy = lambda t: t.replace('\r\n', '\n').strip()
    if os.environ.get('ARCHIVE'):   # rclone is set up
        r = subprocess.run(['rclone', 'cat', f'gdrive:{today.day} {today:%B %Y} caption.txt', '--drive-root-folder-id', DIARY],
                           capture_output=True)
        if r.returncode == 0 and r.stdout.strip():
            return tidy(r.stdout.decode('utf-8')), 'drive'
    def get(name):
        try:
            return urllib.request.urlopen(RELEASE + name, timeout=60).read().decode('utf-8')
        except urllib.error.HTTPError as e:
            return '' if e.code == 404 else None
        except Exception:
            return None
    if (get('date.txt') or '').strip() != str(today):
        return None
    text = get('caption.txt')
    return None if text is None else (tidy(text), 'morning run')


def run_mark(today):
    """A short mark of the morning run's picks for today (archive/shown.json, as tools/dashboard_pack.py marks a pack),
    or None while the run hasn't made today's picture yet (the 'today' release still holds another day)."""
    try:
        run = json.load(open(os.path.join(HERE, 'archive', 'shown.json'))).get(str(today))
    except (OSError, ValueError):
        return None
    if not isinstance(run, dict) or not run:
        return None
    try:
        if urllib.request.urlopen(RELEASE + 'date.txt', timeout=60).read().decode().strip() != str(today):
            return None
    except Exception:
        return None
    return hashlib.sha1(json.dumps(run, sort_keys=True).encode()).hexdigest()[:12]


def needs_run(pack_file, mark):
    """True when today's pack isn't yet the morning run's: never matched to it, matched to an earlier run, or its
    real.jpg is still drawn here rather than the picture that went out."""
    if not mark:
        return False
    try:
        got = json.load(open(pack_file)).get('run') or {}
    except (OSError, ValueError):
        return True
    return got.get('mark') != mark or got.get('real') != 'morning run'


def real_from_release(out):
    """real.jpg = the morning run's own picture (bapas-diary.jpg on the 'today' release), 2400 wide as before."""
    from PIL import Image
    try:
        data = urllib.request.urlopen(RELEASE + 'bapas-diary.jpg', timeout=120).read()
        im = Image.open(io.BytesIO(data)).convert('RGB')
        im.resize((2400, round(2400 * im.height / im.width)), Image.LANCZOS).save(os.path.join(out, 'real.jpg'), quality=85)
        return True
    except Exception as e:
        print('  the morning run\'s picture could not be read:', e)
        return False


def match_run(days_dir, today, mark):
    """Makes today's day pack again now the morning run has made the picture, in a folder of its own so the pack
    already there stays if anything fails, then puts the run's own picture in as real.jpg."""
    print('making', today, 'again from the morning run\'s picture', flush=True)
    work = os.path.join(days_dir, '.run')
    shutil.rmtree(work, ignore_errors=True)
    r = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'dashboard_pack.py'), str(today), work])
    new = os.path.join(work, str(today))
    if r.returncode or not os.path.exists(os.path.join(new, 'pack.json')):
        print('  could not make it again: today\'s pack stays as it was')
        shutil.rmtree(work, ignore_errors=True)
        return
    pack = json.load(open(os.path.join(new, 'pack.json'), encoding='utf-8'))
    run = pack.setdefault('run', dict(mark=mark, matched=[], not_found=[]))
    run['real'] = 'morning run' if real_from_release(new) else 'drawn here'
    run['at'] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='minutes')
    json.dump(pack, open(os.path.join(new, 'pack.json'), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    shutil.rmtree(os.path.join(days_dir, str(today)), ignore_errors=True)
    shutil.move(new, os.path.join(days_dir, str(today)))
    shutil.rmtree(work, ignore_errors=True)
    print(f'  years starting on the run\'s photo: {len(run["matched"])}; not found: {run["not_found"] or "none"}; real.jpg: {run["real"]}')


def month_packs(packs, asked, today):
    """packs/month/<YYYY-MM>/ for each month asked for, and for this month and the next: the month's photos are picked
    by tools/poster_photos.py and packed by tools/dashboard_month_pack.py, as January 2010, January 2012 and February
    2024 were. packs/month/status.json tells the Studio how each month went: 'made', 'none' (no photos are listed for
    it, a month still to come for one) or 'failed' (the pack made before, if any, is kept). A month asked for is made
    again; this month and the next only when the day lists hold a different number of photos than its pack was made
    from. A month made here goes 60 days after it was last asked for or made; the months put there by hand stay."""
    mdir = os.path.join(packs, 'month')
    status_file = os.path.join(mdir, 'status.json')
    status = json.load(open(status_file)) if os.path.exists(status_file) else {}
    tool = lambda name, *args, **kw: subprocess.run([sys.executable, os.path.join(HERE, 'tools', name), *args], **kw)
    nxt = (today.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
    now = [f'{today:%Y-%m}', f'{nxt:%Y-%m}']
    want = []
    for m in [m.strip() for m in asked.split(',') if m.strip()] + now:
        if not re.fullmatch(r'(19|20)\d\d-(0[1-9]|1[0-2])', m):
            print('not a month (YYYY-MM):', m)
        elif m not in want:
            want.append(m)
    for m in want:
        was_asked = m in asked
        pack = os.path.join(mdir, m, 'pack.json')
        try:
            listed = int(tool('poster_photos.py', '--month', m, '--count', capture_output=True, text=True).stdout.strip() or 0)
            if not was_asked and os.path.exists(pack) and json.load(open(pack)).get('listed') == listed:
                continue
            at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='minutes')
            st = dict(status.get(m) or {}, at=at, listed=listed)
            if was_asked:
                st['asked'] = str(today)
            status[m] = st
            if not listed:
                print('no photos are listed for', m)
                st['state'] = 'none'
                continue
            print('making the month', m, f'({listed} photos listed)', flush=True)
            st['state'] = 'failed'
            work = os.path.join(HERE, 'preview', 'poster', m)
            shutil.rmtree(work, ignore_errors=True)
            new = os.path.join(mdir, '.new')
            shutil.rmtree(new, ignore_errors=True)
            if tool('poster_photos.py', '--month', m).returncode == 0 and tool('dashboard_month_pack.py', HERE, m, new).returncode == 0:
                made = json.load(open(os.path.join(new, m, 'pack.json')))
                made.update(listed=listed, made=at)
                json.dump(made, open(os.path.join(new, m, 'pack.json'), 'w'), indent=1, ensure_ascii=False)
                shutil.rmtree(os.path.join(mdir, m), ignore_errors=True)
                shutil.move(os.path.join(new, m), os.path.join(mdir, m))
                st['state'] = 'made'
            else:
                print('  could not make the month', m)
            shutil.rmtree(new, ignore_errors=True)
            shutil.rmtree(work, ignore_errors=True)
            shutil.rmtree(os.path.join(HERE, '.cache', 'month'), ignore_errors=True)
        except Exception as e:   # a month never stops the day packs being saved
            print('  could not make the month', m, e)
    for m in list(status):
        last = max(status[m].get('asked', ''), status[m].get('at', '')[:10])
        if m not in now and last and (today - datetime.date.fromisoformat(last)).days > 60:
            shutil.rmtree(os.path.join(mdir, m), ignore_errors=True)
            status.pop(m)
    json.dump(status, open(status_file, 'w'), indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('site')
    ap.add_argument('--days', type=int, default=7)
    ap.add_argument('--dates', default='')
    ap.add_argument('--months', default='')
    ap.add_argument('--ahead', type=int, default=90, help='look this many days ahead for big special days')
    ap.add_argument('--next', type=int, default=3, help='keep the special packs of this many coming big special days ready')
    ap.add_argument('--no-months', action='store_true', help='leave the month posters for the next full run')
    a = ap.parse_args()
    packs = os.path.join(a.site, 'packs')
    days_dir = os.path.join(packs, 'day')
    os.makedirs(days_dir, exist_ok=True)
    os.makedirs(os.path.join(packs, 'month'), exist_ok=True)
    keep_file = os.path.join(packs, 'asked.json')
    asked = json.load(open(keep_file)) if os.path.exists(keep_file) else {}
    today = datetime.datetime.now(ZoneInfo('Europe/London')).date()
    want = [today + datetime.timedelta(days=i) for i in range(a.days)]
    for d in filter(None, a.dates.split(',')):
        d = datetime.date.fromisoformat(d.strip())
        want.append(d); asked[str(d)] = str(today)
    mark = run_mark(today)
    print('the morning run has made today\'s picture' if mark else 'the morning run hasn\'t made today\'s picture yet')
    for d in want:
        made = os.path.join(days_dir, str(d), 'pack.json')
        # a pack made before every photo of the year was kept (28 Oct 2026), or before each photo carried its album's
        # first and last day (6 Nov 2026), is made again
        if d == today and os.path.exists(made) and str(d) not in a.dates and needs_run(made, mark):
            match_run(days_dir, today, mark)
            continue
        if os.path.exists(made) and str(d) not in a.dates and json.load(open(made)).get('albums'):
            continue
        print('making', d, flush=True)
        r = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'dashboard_pack.py'), str(d), days_dir])
        if r.returncode:
            print('  could not make', d)
            shutil.rmtree(os.path.join(days_dir, str(d)), ignore_errors=True)
        elif d == today and mark:   # made here for the first time today, after the run: its photo first already, real.jpg the run's
            p = json.load(open(made, encoding='utf-8'))
            if p.get('run') and real_from_release(os.path.dirname(made)):
                p['run']['real'] = 'morning run'
                json.dump(p, open(made, 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    # packs made before the picks sheet and the small photos (13 Nov 2026) gain them from the photos they already
    # hold: nothing is picked again, so a day Darpan has worked on stays as it is
    plain = [os.path.join(days_dir, n) for n in sorted(os.listdir(days_dir)) if os.path.exists(os.path.join(days_dir, n, 'pack.json'))
             and 'picks' not in json.load(open(os.path.join(days_dir, n, 'pack.json')))]
    if plain:
        subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'dashboard_pack.py'), '--lighten'] + plain)
    # today's pack carries the words that really go out at 2pm, not the guess made when the pack was made days before
    made = os.path.join(days_dir, str(today), 'pack.json')
    words = sent_caption(today) if os.path.exists(made) else None
    if words:
        pack = json.load(open(made, encoding='utf-8'))
        if (pack.get('whatsapp'), pack.get('whatsapp_from')) != words:
            pack['whatsapp'], pack['whatsapp_from'] = words
            json.dump(pack, open(made, 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
        print(f'today\'s 2pm caption words ({words[1]}):', repr(words[0]))
    else:
        print('today\'s 2pm caption words could not be read: the day pack keeps the words it has')
    specials_dir = os.path.join(packs, 'special')
    os.makedirs(specials_dir, exist_ok=True)
    checked_file = os.path.join(specials_dir, 'checked.json')
    checked = json.load(open(checked_file)) if os.path.exists(checked_file) else {}
    # Darpan, 9 Nov 2026 ('the Studio's Special picture list always holds the next 2 or 3'): the next NEXT big special
    # days (an Every <festival> day, a flagged big day in BAPS history, a day he chose himself) up to AHEAD days on
    # get their packs now, and keep them until their day has passed. Every day has a special picture since 13 Nov 2026,
    # so only these big days are looked for ahead; the others get theirs when they come within the next days, as before.
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'special_pack.py'), '--big', str(today), str(a.ahead)],
                           capture_output=True, text=True, timeout=600)
        big = [datetime.date.fromisoformat(l[4:].strip()) for l in r.stdout.splitlines() if re.fullmatch(r'BIG \d{4}-\d\d-\d\d', l.strip())]
    except Exception as e:
        print('  the big special days ahead could not be listed:', e)
        big = []
    print('big special days ahead:', ', '.join(map(str, big[:a.next])) or 'none found')
    for d in want + [d for d in big[:a.next] if d not in want]:   # the special picture's pack, on the days the morning run makes one
        # today's is made again every morning, so the Studio shows the special picture that is going out (Darpan, 14 Nov 2026)
        if str(d) not in a.dates and d != today and (checked.get(str(d)) == 'none' or os.path.exists(os.path.join(specials_dir, str(d), 'pack.json'))):
            continue
        print('looking for a special picture on', d, flush=True)
        shutil.rmtree(os.path.join(specials_dir, str(d)), ignore_errors=True)
        r = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'special_pack.py'), str(d), specials_dir])
        if r.returncode == 2:
            checked[str(d)] = 'none'
        elif r.returncode:
            print('  could not make the special pack for', d)
            shutil.rmtree(os.path.join(specials_dir, str(d)), ignore_errors=True)
            checked.pop(str(d), None)   # tried again on the next run
        else:
            checked[str(d)] = 'made'
    for folder in (days_dir, specials_dir):   # old packs go, so the branch stays small
        for name in os.listdir(folder):
            try:
                d = datetime.date.fromisoformat(name)
            except ValueError:
                continue
            old = (today - d).days > 3
            if name in asked:   # a day asked for by date stays 14 days after it was asked (was 60: by 24 Nov 2026 the studio
                # branch held 2.4 GB, over GitHub's 2 GB a push, so the packs stopped saving)
                old = old and (today - datetime.date.fromisoformat(asked[name])).days > 14
            if old:
                shutil.rmtree(os.path.join(folder, name))
    for name in list(asked):
        if not os.path.exists(os.path.join(days_dir, name)) and not os.path.exists(os.path.join(specials_dir, name)) \
                and (today - datetime.date.fromisoformat(asked[name])).days > 60:
            asked.pop(name)
    checked = {k: v for k, v in checked.items() if (today - datetime.date.fromisoformat(k)).days <= 3 or k in asked}
    json.dump(checked, open(checked_file, 'w'), indent=1)
    json.dump(asked, open(keep_file, 'w'), indent=1)
    if not a.no_months:
        month_packs(packs, a.months, today)
    idx = dict(days=sorted(n for n in os.listdir(days_dir) if os.path.exists(os.path.join(days_dir, n, 'pack.json'))),
               specials=sorted(n for n in os.listdir(specials_dir) if os.path.exists(os.path.join(specials_dir, n, 'pack.json'))),
               months=sorted(n for n in os.listdir(os.path.join(packs, 'month')) if os.path.exists(os.path.join(packs, 'month', n, 'pack.json'))),
               updated=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='minutes'))
    json.dump(idx, open(os.path.join(packs, 'index.json'), 'w'), indent=1)
    print(idx)


if __name__ == '__main__':
    main()
