#!/usr/bin/env python3
"""Bapa's Diary: one darshan of Bapa from every year on today's date, hung like ivory polaroids on cords.

    python make.py                     today's date in London
    python make.py --date 2026-10-12   any date (only the day and month matter)

Writes out/bapas-diary.png and .jpg (2796 x 1290, iPhone landscape), out/date.txt and out/summary.txt.
"""
import argparse, collections, concurrent.futures, datetime, difflib, glob, hashlib, json, math, os, random, re, shutil, sqlite3, subprocess, threading, time, traceback, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_URL = 'https://darshan-screensaver.pages.dev/memories/{mmdd}.json'
LISTS = os.path.join(HERE, 'archive', 'memories')   # our own copy of those day lists (lists.yml)
SCALE = 2600 / 1290   # the picture is drawn this many times bigger than its 2796 x 1290 layout, so it stays sharp when
                      # people hold the phone upright and zoom until the height fills the screen (Darpan, 20 Oct 2026)
W, H = round(2796 * SCALE), round(1290 * SCALE)
px = lambda v: v * SCALE   # a length in layout pixels, in the picture's own pixels
import style   # noqa: E402  every colour, the two fonts and the footer line (idea 2, 17 Nov 2026)
MAROON_OUT = style.MAROON_EDGE
GOLD, GOLD_SOFT = style.GOLD, style.GOLD_SOFT
FOOTER = style.FOOTER
GLOW = .5           # soft lamp light behind the title (0 = none)
JALI = .13          # faint carved lattice at the edges (0 = none)


font = style.font



# ---------------------------------------------------------------- photos

def day_list(mmdd):
    """The screensaver's photo list for this calendar day: our own copy in archive/memories first, so the picture
    no longer needs the screensaver site to be up (Darpan, 22 Oct 2026); the site only if the copy is missing."""
    path = os.path.join(LISTS, mmdd + '.json')
    if os.path.exists(path):
        return json.load(open(path, encoding='utf-8'))
    try:
        return json.loads(fetch(DATA_URL.format(mmdd=mmdd)))
    except Exception as e:
        print('  no screensaver list for', mmdd, e, '(carrying on with the vicharan pages)')
        return []


def fetch(url, tries=3, timeout=25):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (bapas-diary)'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            err = e
            time.sleep(2 * (i + 1))
    raise err


def vicharan_items(path, mmdd, place, per_caption=2):
    """archive/vicharan/MM-DD.txt: '#year album prefix|place|date' lines (date only for a nearby day of the same trip),
    then 'ids|caption' lines (lower case caption = 'Swamishri ...')."""
    out, y, when = [], None, None
    lines = [l.rstrip('\n') for l in open(path, encoding='utf-8')]
    for k, line in enumerate(lines):
        if line.startswith('# ') or not line.strip():
            continue
        if line.startswith('#'):
            head, _, rest = line[1:].partition('|')
            where, _, when = rest.partition('|')
            when, _, tag = when.partition('|')                            # '||news', '||newstitle': a baps.org News gallery (tools/build_db.py)
            parts = head.split(' ')
            y, album, prefix = int(parts[0]), parts[1], (parts[2] if len(parts) > 2 else '')
            place.setdefault(y, where)
            continue
        ids, c = line.split('|', 1)
        if c.endswith('...') and k + 1 < len(lines) and '|' in lines[k + 1] and not lines[k + 1].startswith('#'):
            nxt = lines[k + 1].split('|', 1)[1]                           # 'sanctifies water...' + 'Swamishri with the holy relics' carry on as one sentence
            whole = re.sub(rf'^{NAME}\s+', '', nxt)
            c = nxt if whole.lower().startswith(c[:-3].rstrip().lower()) else c[:-3].rstrip() + ' ' + whole   # the next line may already be the whole sentence (tools/build_db.py carried_on)
        if c[:1].islower():
            c = 'Swamishri ' + c
        for i in ids.split(',')[:per_caption]:
            out.append({**({'news': tag} if tag else {}), 'y': y, 'd': when or f'{y}-{mmdd}', 'p': where or place.get(y, ''), 'c': c,   # the album's own place (2017 has Paris and London albums)
                        'i': f'https://www.baps.org/Data/Sites/1/Media/GalleryImages/{album}/WebImages/{prefix}{i}' + ('' if re.search(r'\.jpe?g$', i, re.I) else '.jpg')})   # 'x.jpeg' keeps its own ending
    return out


def album_towns(items):
    """A travel day lists both towns ('Mumbai, Gondal'); an album whose captions name just one of them is from that
    town (Darpan, 22 Oct 2026: 'On the way to darshan at Yogi Smruti Mandir' in Gondal showed MUMBAI)."""
    albums = collections.defaultdict(list)
    for x in items:
        if '/GalleryImages/' in x.get('i', ''):
            albums[x['i'].split('/WebImages/')[0]].append(x)
    towns = collections.defaultdict(set)   # every town given for that year by either photo list
    for x in items:
        towns[x['y']] |= {t.strip() for t in (x.get('p') or '').split(',') if t.strip()}
    for xs in albums.values():
        said = ' '.join(x.get('c') or '' for x in xs)
        named = [t for t in towns[xs[0]['y']] if len(towns[xs[0]['y']]) > 1 and re.search(rf'\b{re.escape(t)}\b', said, re.I)]
        if len(named) == 1 and is_town(named[0]):   # never a country ('Vavli, India' in a caption made an Ahmedabad card INDIA)
            for x in xs:
                if place(x).lower() != named[0].lower():
                    x['p'] = named[0]


# Darpan, 25 Oct 2026: the photos come from his own downloaded archive in Google Drive ("Bapa's Archive", drive.yml), not
# baps.org, which is only asked for anything the archive doesn't have. daily.yml sets ARCHIVE to the rclone remote and
# puts the archive's database (it knows each photo's file in Drive) at ARCHIVE_DB; without them it is baps.org as before.
ARCHIVE = os.environ.get('ARCHIVE', '')
ARCHIVE_DB = os.environ.get('ARCHIVE_DB', os.path.join(HERE, 'bapas.db'))
WORK_SIZE = 1200   # the photos are judged at baps.org's web size (1200 px from 2014), so the picks come out as before
SHOW_SIZE = 3000   # the chosen ones are drawn from the archive's full size original, kept to this so memory holds


def baps_key(u):
    """('2776', 'p1010081f.jpg') for a baps.org photo address, None for others."""
    m = re.search(r'photos\.bapas-diary\.com/s/([^/?#]+)/([^?#]+)', u or '')   # a photo he picked in the Studio: the archive's own album and file
    if m:
        return m.group(1), urllib.parse.unquote(m.group(2)).lower()
    if '/GalleryImages/' not in u or '/WebImages/' not in u:
        return None
    a, f = u.split('/GalleryImages/', 1)[1].split('/WebImages/', 1)
    return a, urllib.parse.unquote(f).lower()


def from_archive(items, cache):
    """Every baps.org photo of the day the archive has, copied from Drive in one go: a working copy at web size in the
    cache (as baps.org's own would be), and x['full'] the original, for the cards that get chosen."""
    if not ARCHIVE or not shutil.which('rclone') or not (os.path.exists(ARCHIVE_DB) or any(x.get('rel') for x in items)):
        print('  no archive to hand, the photos come from baps.org')
        return
    keys = {x['i']: baps_key(x['i']) for x in items}
    albums = sorted({k[0] for k in keys.values() if k})
    db = sqlite3.connect(ARCHIVE_DB)
    where = {}
    for i in range(0, len(albums), 500):
        part = albums[i:i + 500]
        try:
            for a, f, rel in db.execute(f'SELECT album, file, local_path FROM photos WHERE local_path IS NOT NULL AND album IN ({",".join("?" * len(part))})', part):
                where[(a, urllib.parse.unquote(f).lower())] = rel
        except sqlite3.Error:
            break   # no database to hand: only the photos that know their own file
    db.close()
    want = {x['i']: where[keys[x['i']]] for x in items if keys[x['i']] in where}
    want.update({x['i']: x['rel'] for x in items if x.get('rel')})   # an old website photo knows its own file in the archive (day_extras)
    if not want:
        return
    full = os.path.join(cache, 'archive')
    os.makedirs(full, exist_ok=True)
    listed = os.path.join(cache, 'archive-files.txt')
    open(listed, 'w', encoding='utf-8').write(''.join(f'{rel}\n' for rel in sorted(set(want.values()))))
    t = time.time()
    for wait in (60, 120, 240, None):   # Google sometimes says 'too many requests' for a minute or two (25 Oct 2026): wait and ask again
        try:
            if subprocess.run(['rclone', 'copy', ARCHIVE, full, '--files-from-raw', listed, '--transfers', '8', '--checkers', '8',
                               '--retries', '3', '--low-level-retries', '10', '--stats', '0'], timeout=20 * 60).returncode == 0:
                break
        except Exception as e:
            print('  the archive could not be read:', e)
        if wait:
            print(f'  Drive said no, asking again in {wait}s', flush=True)
            time.sleep(wait)
    got = 0
    for x in items:
        rel = want.get(x['i'])
        src = rel and os.path.join(full, rel)
        if not src or not os.path.exists(src) or os.path.getsize(src) < 2000:
            continue
        path = os.path.join(cache, hashlib.sha1(x['i'].encode()).hexdigest() + '.jpg')
        try:
            im = Image.open(src)
            if max(im.size) <= WORK_SIZE and not im.getexif().get(0x0112):   # baps.org's web copy is what the archive kept
                shutil.copyfile(src, path)
            else:   # a full size original: turned the way the photographer held the camera, made web size to be judged
                im = ImageOps.exif_transpose(im).convert('RGB')
                im.thumbnail((WORK_SIZE, WORK_SIZE), Image.LANCZOS)
                im.save(path, quality=93)
                x['full'] = src
        except Exception as e:
            print('  archive photo would not open', rel, e)
            continue
        got += 1
        x['arch'] = True
    print(f'  {got} of {len(items)} photos from the archive in Drive ({time.time() - t:.0f}s), the rest from baps.org', flush=True)
    # the website project, 10 Nov 2026: the News photo files are still being copied into the photo store, so only a News
    # photo whose file is already there may be chosen; the others wait (only when the archive answered at all)
    if got:
        wait = [x for x in items if x.get('news') and not x.get('arch')]
        for x in wait:
            x['skip'] = True
        if wait:
            print(f'  {len(wait)} News photos have no file in the archive yet and are left out today')


def full_size(photos):
    """The chosen photos drawn from the archive's original instead of the web size copy they were judged on, so the
    cards (close darshans above all) are sharp; his face box grows with it."""
    for x in photos:
        if not x.get('full'):
            continue
        try:
            big = ImageOps.exif_transpose(Image.open(x['full'])).convert('RGB')
        except Exception as e:
            print('  original would not open, keeping the web size', x['full'], e)
            continue
        big.thumbnail((SHOW_SIZE, SHOW_SIZE), Image.LANCZOS)
        k = big.width / x['im'].width
        if big.width <= x['im'].width or abs(big.height / k - x['im'].height) > 3:   # not bigger, or not the same shape
            continue
        x['im'], x['face'] = big, x['face'] and tuple(v * k for v in x['face'])


def download_all(items, cache):
    os.makedirs(cache, exist_ok=True)
    from_archive(items, cache)

    def one(x, timeout=25, quiet=True):
        path = os.path.join(cache, hashlib.sha1(x['i'].encode()).hexdigest() + '.jpg')
        if x.get('skip'):
            return
        if not os.path.exists(path):
            try:
                data = fetch(x['i'], tries=2, timeout=timeout)
            except Exception as e:
                if not quiet:
                    print('  could not download', x['i'], e)
                return
            if len(data) < 2000:
                return
            open(path, 'wb').write(data)
        x['path'] = path

    with concurrent.futures.ThreadPoolExecutor(4) as pool:   # baps.org gets slow when asked for too much at once
        list(pool.map(one, items))
    have_years = {x['y'] for x in items if 'path' in x}
    missed = sorted((x for x in items if 'path' not in x), key=lambda x: x['y'] in have_years)   # empty years first
    if missed:   # give the slow ones a second, gentler go (unless baps.org is plainly down)
        print(f'  {len(missed)} photos were slow, trying {min(len(missed), 40)} of them again', flush=True)
        time.sleep(20)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda x: one(x, timeout=60, quiet=False), missed[:40]))


MODELS = os.path.join(HERE, 'models')
DETECT = cv2.FaceDetectorYN.create(os.path.join(MODELS, 'face_detection_yunet_2023mar.onnx'), '', (320, 320), .6, .3, 5000)
RECOGNISE = cv2.FaceRecognizerSF.create(os.path.join(MODELS, 'face_recognition_sface_2021dec.onnx'), '')
BAPA = {k: np.array(v) for k, v in json.load(open(os.path.join(MODELS, 'bapa-faces.json'))).items()}
PSM_UNTIL = '2016-08-13'   # Pramukh Swami Maharaj before this date, Mahant Swami Maharaj after
SAME_PERSON = .5           # cosine similarity; strangers and murtis score below .35
FACE_LOCK = threading.Lock()   # the face models can only look at one photo at a time


def bapa_face(im, when, need=SAME_PERSON):
    """Bapa's face in the photo as ((x, y, w, h), similarity), or (None, 0) when he can't be recognised."""
    small = im.copy(); small.thumbnail((1280, 1280))
    k = im.width / small.width
    bgr = cv2.cvtColor(np.array(small), cv2.COLOR_RGB2BGR)
    ref = BAPA['psm' if when < PSM_UNTIL else 'msm']
    best, best_sim = None, 0
    with FACE_LOCK:
        DETECT.setInputSize((bgr.shape[1], bgr.shape[0]))
        faces = DETECT.detect(bgr)[1]
        for f in faces if faces is not None else []:
            e = RECOGNISE.feature(RECOGNISE.alignCrop(bgr, f))[0]
            sim = float(ref @ (e / np.linalg.norm(e)))
            if sim > best_sim:
                best, best_sim = tuple(float(v) * k for v in f[:4]), sim
                LAST_FRONT[0] = front_view(f)
    return (best, best_sim) if best_sim >= need else (None, best_sim)


def guru_face(im):
    """The biggest face in the photo, standing in as recognised (SAME_PERSON), for a darshan of an earlier guru;
    similarity -1 for a later photo: Mahant Swami Maharaj as he is now anywhere in it, or Bapa as its main face."""
    small = im.copy(); small.thumbnail((1280, 1280))
    k = im.width / small.width
    bgr = cv2.cvtColor(np.array(small), cv2.COLOR_RGB2BGR)
    with FACE_LOCK:
        DETECT.setInputSize((bgr.shape[1], bgr.shape[0]))
        faces = DETECT.detect(bgr)[1]
        if faces is None or not len(faces):
            return None, 0
        f = max(faces, key=lambda f: f[2] * f[3])
        for g in faces:   # a later photo in the post (an anniversary darshan, a sadhu telling the story), not that day's:
            e = RECOGNISE.feature(RECOGNISE.alignCrop(bgr, g))[0]
            e = e / np.linalg.norm(e)   # Mahant Swami Maharaj as he is now anywhere in it, or Bapa as its main face
            if float(BAPA['msm'] @ e) >= SAME_PERSON or (g is f and float(BAPA['psm'] @ e) >= SAME_PERSON):
                return None, -1
    LAST_FRONT[0] = front_view(f)
    return tuple(float(v) * k for v in f[:4]), SAME_PERSON


GURU_COLOUR = .44   # an earlier guru's photo is black and white or faded colour; more vivid than this is a modern one


def colour(im):
    """How colourful the photo is, 0 (black and white) to 1, the mean HSV saturation."""
    small = im.copy(); small.thumbnail((200, 200))
    return float(np.asarray(small.convert('HSV'))[..., 1].mean()) / 255


LAST_FRONT = [1.0]   # how face-on the face bapa_face last recognised was (1 looking at the camera, 0 a profile)


def front_view(f):
    """0 to 1 from the detector's landmarks: the eyes are far apart on a face seen from the front and
    close together on a profile, and the nose sits between them when he looks at the camera."""
    x, y, w, h, rx, ry, lx, ly, nx, ny = [float(v) for v in f[:10]]
    eyes = abs(lx - rx) / max(w, 1)                                 # about .45 face on, under .2 side on
    centred = 1 - min(1, abs(nx - (lx + rx) / 2) / max(abs(lx - rx) / 2, 1))
    return max(0, min(1, (eyes - .18) / .25)) * (.5 + .5 * centred)


DOING = re.compile(r'arti|puja|pujan|bless|greet|shower|lights?\b|sanctif|plays?|walk|pradakshina|parikrama|reads?|offer|appl|'
                   r'address|discourse|mala|meets?|inaugurat|pratishtha|ritual|perform|bows|thal|sprinkl|writ|garland|honou?r|'
                   r'welcom|darshan|meditat|pray|arriv|visit|abhishek|lamp|tilak', re.I)
JUST_A_FACE = re.compile(r'divine|jovial|\bmood\b|^\s*(HH|Param Pujya)?\s*(Pramukh|Mahant) Swami( Maharaj)?\s*$', re.I)
# a one-off moment worth keeping as a wide shot even if Bapa comes out small in it (Darpan, 18 Oct 2026: "if it's special keep it")
SPECIAL = re.compile(r'pratishtha|inaugurat|annakut|diwali|new year|janm|jayanti|diksha|abhishek|bhumi|foundation|shilanyas|'
                     r'mahotsav|celebrat|festival|procession|rath|yagna|mahapuja|chopda|rangoli|dandiya|\braas\b|\bras\b|'
                     r'instrument|surando|drum|president|prime minister|governor|congress|minister|mayor|ambassador|'
                     r'pilgrim|on foot|airport|farewell|departs|flag|cake|balloon|boat|horse|elephant|tractor|'
                     r'cricket|football|plant|tree|cow|children|balaks?\b|kids?\b', re.I)
RARE_DAYS = 120       # a caption word seen on fewer days of the year than this marks a special moment (Darpan, 20 Oct 2026: something you don't see normally)
WORD_DAYS = {}        # word -> number of days of the year (archive/vicharan) whose captions use it, built on first use
CAPTION_STOP = {'the', 'a', 'an', 'of', 'to', 'and', 'in', 'on', 'at', 'with', 'by', 'for', 'his', 'her', 'their', 'all', 'during', 'from', 'as',
                'is', 'are', 'was', 'were', 'this', 'that', 'into', 'onto', 'over', 'under', 'after', 'before', 'while', 'he', 'him', 'its', 'it',
                'hh', 'param', 'pujya', 'pramukh', 'mahant', 'swami', 'swamishri', 'maharaj', 'bapa', 'shri', 'be', 'upon', 'new', 'day'}


def caption_words(c):
    return [w.strip("'-") for w in re.findall(r"[a-z][a-z\-']+", (c or '').lower()) if w.strip("'-") and w.strip("'-") not in CAPTION_STOP]


def word_days():
    if not WORD_DAYS:
        days = {}
        for f in sorted(glob.glob(os.path.join(HERE, 'archive', 'vicharan', '*.txt'))):
            d = os.path.basename(f)[:5]
            news = False
            for line in open(f, encoding='utf-8'):
                if line.startswith('#'):
                    news = line.rstrip('\n').endswith(('|news', '|newstitle'))   # the News galleries do not change how rare a word is:
                    continue                                                      # a day with no News photo picks exactly as before
                if news or '|' not in line:
                    continue
                for w in set(caption_words(line.rstrip('\n').split('|', 1)[1])):
                    days.setdefault(w, set()).add(d)
        WORD_DAYS.update({w: len(v) for w, v in days.items()} or {'': 0})
    return WORD_DAYS


def rare_caption(c):
    """True when the caption has a word that turns up on few days of the year ('expounds', 'dandiya', 'Jitatmanand'),
    so it tells of something not seen most days; 'Meditates in his daily puja' is all everyday words."""
    ws = caption_words(c)
    return bool(ws) and min(word_days().get(w, 0) for w in ws) < RARE_DAYS


def is_special(c):
    """A special moment: a festival, pratishtha, visitor (SPECIAL) or rare words, and never an everyday line."""
    c = re.sub(r'\s+', ' ', c or '').strip()
    return bool(c) and (western(c) or not EVERYDAY.search(c) and not JUST_A_FACE.search(c) and bool(SPECIAL.search(c) or rare_caption(c)))


PICK = 'activity'      # 'special': every year a close darshan unless it has a special action shot (Darpan, 20 Oct 2026: 'this is perfect'); 'share': CLOSE_SHARE of the years are close ups
                      # 'activity' (Darpan, 19 Nov 2026: 'too many close ups'): every year with a really nice action shot shows it, special moments first; a close darshan only when the year has none
ACTION_KEEP = .72     # an action shot must keep at least this much of the photo inside the frame, or what Bapa does gets cut off
NICE_MIN = 2.0        # the action score a photo needs before it beats a close darshan
ACT_MIN, ACT_MIN_SIZE = 1.3, .09   # 'activity': the lower action score and face size (share of the photo's height) a plain activity photo needs
CLOSE_SHARE = .6      # about this share of the years are close darshans of Bapa's face (Darpan, 18 Oct 2026: 16 of 27)
RECENT_DAYS = 7       # a photo shown in the last week is not shown again: the old albums cover several days, so
                      # neighbouring dates list the same photos (18 and 19 October share 2003, 2005, 2006 and 2007)
SIDE_FRONT, SIDE_LOSS = .3, 2.5   # a face less front on than this (front_view) is a side profile, and loses up to this much as an action shot
REPEAT_LOSS = 6       # what a photo shown in the last week (or another frame of that moment) loses: it only comes back when the year has nothing else
SHOWN_FILE = os.path.join(HERE, 'archive', 'shown.json')   # which photo each year showed on each day (written after every run)
CLOSE_MIN_FACE = 64   # pixels: a face smaller than this can't be blown up into a close darshan
SHARP_MIN, BRIGHT_MIN = 40, 70   # a face blurrier (Laplacian variance at 160px) or darker (mean luminance) than this can't be a close darshan (Darpan, 20 Oct 2026: 2009 was a dark blurry video still)


def face_quality(im, face):
    """(sharpness, brightness) of the face: how crisp it is at a fixed 160px size, and how light."""
    if not face:
        return 0, 0
    fx, fy, fw, fh = [int(v) for v in face]
    crop = im.crop((max(0, fx), max(0, fy), min(im.width, fx + fw), min(im.height, fy + fh))).convert('L')
    if crop.width < 8 or crop.height < 8:
        return 0, 0
    crop = crop.resize((160, round(160 * crop.height / crop.width)), Image.LANCZOS)
    g = np.asarray(crop, np.float32)
    lap = cv2.Laplacian(g, cv2.CV_32F)
    return float(lap.var()), float(g.mean())


BAPA_WORDS = re.compile(r"\b(HH|H\.H\.|Param Pujya|P\.P\.|Pramukh|Mahant|Swami|Swamishri|Maharaj|Bapa|his|the|a|an|of|to|and|in|on|at|with|by|for|all)\b", re.I)
STANDARD = re.compile(r"divine|jovial|\bmood\b|morning puja|\bpuja\b|bless\w* (all|the assembly|everyone|devotees)\s*$|"
                      r"^\W*bless\w*\W*$|greet\w* (all|everyone|devotees)|folded hands|shikshapatri|satsang diksha|"
                      r"darshan of (the )?(shrine|murtis?|thakorji)|tapni mala|\bmala\b|\bdarshan\s*$|engaged in|"
                      r"listens|seated|in thought|smil|^\W*\w+ (performs|performing|does) (the )?(arti|aarti)\W*$", re.I)


def unique_caption(c):
    """True when the caption tells of something that happened that day (a visitor, a ceremony, balaks
    dressed as sadhus, playing the drum) rather than an everyday line (divine mood, morning puja,
    blesses all, greets all with folded hands, reads the Shikshapatri)."""
    c = re.sub(r"\s+", " ", c or "").strip()
    if not c or STANDARD.search(c):
        return False
    rest = re.findall(r"[A-Za-z][A-Za-z.]+", BAPA_WORDS.sub(" ", c))
    return len(rest) >= 2


STOP = {'the', 'a', 'an', 'of', 'to', 'and', 'in', 'on', 'at', 'with', 'by', 'for', 'his', 'all', 'bapa', 'during'}


def album(u):
    """The baps.org album a photo comes from ('.../GalleryImages/2776/WebImages/P1010081f.jpg' -> '2776'), None for others."""
    m = re.search(r'/GalleryImages/(\d+)/', u or '')
    return m and m.group(1)


def caption_key(c):
    """Rough word stems of a caption, so 'Greets all with folded hands' and 'Greeting all with folded hands' match."""
    words = re.findall(r"[a-z]+", c.lower())
    return {w[:5] for w in words if w not in STOP}


GURU_NAMES = {'yogij', 'shast', 'mahar', 'pramu', 'mahan', 'swami', 'jhina', 'jina', 'bhaga', 'shant', 'vinub', 'young'}


def pick_key(x):
    """caption_key, but on an earlier guru's card the names don't count: 'Yogiji Maharaj leaves the UK' does not
    repeat 'Yogiji Maharaj joins Shastriji Maharaj'."""
    k = caption_key(caption(x))
    return k - GURU_NAMES if x.get('guru') else k


COMMON_VERBS = {'bless', 'perfo', 'readi', 'reads', 'greet', 'engag', 'engro', 'has', 'visit', 'arriv', 'disco',
                'medit', 'turns', 'plays', 'appli', 'offer', 'durin', 'start', 'daily', 'morni', 'eveni'}


def same_caption(a, b):
    """Near repeats count too: 'Reads the Shikshapatri' inside 'Reads the Shikshapatri and Satsang Diksha',
    'In a divine mood' inside 'In a divine, jovial mood', 'Blesses all' beside 'Blesses the assembly'."""
    if not (a and b):
        return False
    if 'mood' in a and 'mood' in b:   # 'In a divine mood', 'In a happy mood', 'In a jovial mood' are one caption (Darpan, 20 Oct 2026)
        return True
    j = len(a & b) / len(a | b)
    small, big = sorted((a, b), key=len)
    shared_things = (a & b) - COMMON_VERBS     # 'tilak' in 'applies a tilak at start of daily puja' and '... on his forehead'
    return (j >= .7 or (small <= big and (len(small) >= 2 or j >= .5))
            or (len(a & b) >= 2 and shared_things and j >= .3))


PICKS = json.load(open(os.path.join(HERE, 'archive', 'picks.json'))) if os.path.exists(os.path.join(HERE, 'archive', 'picks.json')) else {}
ALL = []        # every photo the last pick looked at: (year, face match, recognised, caption, url)
WORKINGS = []   # what the last pick looked at: per year its best few photos, scores and the one chosen


def second_choices():
    """Each year's next best photo after the chosen one, still never repeating a caption."""
    out, used = [], []
    for w in WORKINGS:
        if w['pick'] is None:
            continue
        pk = pick_key(w['pick'])
        rest = [x for _, x, st in w['rows'] if x is not w['pick'] and st != 'repeats an earlier caption']
        good = [x for x in rest if not same_caption(pick_key(x), pk)
                and not any(same_caption(pick_key(x), u) for u in used)]
        x = (good or rest or [w['pick']])[0]
        out.append(x); used.append(pick_key(x))
        w['second'] = x
    return out


def workings_sheet(day):
    """A tall sheet: one row per year, its top photos left to right with their scores and captions."""
    tw, th, pad, lab = 330, 250, 24, 260
    rows = [w for w in WORKINGS if w['rows']]
    cols = max(len(w['rows']) for w in rows)
    Wd, Hd = lab + cols * (tw + pad) + pad, 150 + len(rows) * (th + 144)
    img = Image.new('RGB', (Wd, Hd), (40, 10, 18)); d = ImageDraw.Draw(img)
    d.text((Wd / 2, 70), f'{day.day} {day:%B}: how each year was chosen', font=garamond(64), fill=GOLD, anchor='mm')
    cf, sf, yf = garamond(22, 500), arimo_bold(18), garamond(54, 600)
    for r, w in enumerate(rows):
        y0 = 150 + r * (th + 144)
        d.text((pad, y0 + 20), str(w['year']), font=yf, fill=GOLD, anchor='la')
        d.text((pad, y0 + 92), w['mode'].upper(), font=sf, fill=style.FOOTER_GOLD, anchor='la')
        for c, (score, x, status) in enumerate(w['rows']):
            x0 = lab + c * (tw + pad)
            img.paste(crop_to(x['im'], x['face'], tw, th, x.get('crop', 'frame')), (x0, y0))
            tag = 'CHOSEN' if status == 'chosen' else ('2ND CHOICE' if x is w.get('second') else status.upper())
            colour = GOLD if status == 'chosen' else (CAPTION_IVORY if tag == '2ND CHOICE' else (190, 150, 140))
            if status == 'chosen' or tag == '2ND CHOICE':
                d.rectangle((x0 - 4, y0 - 4, x0 + tw + 3, y0 + th + 3), outline=colour, width=4)
            face = f'Bapa {x["sim"]:.2f} front {x.get("front", 0):.1f}' if x['face'] else 'Bapa not found'
            how = f'shown {x.get("crop", "")}, frame keeps {round(100 * x.get("keep", 1))}%' + ('  SPECIAL' if x.get('special') else '') + ('  nice action' if x.get('nice') else '')
            d.text((x0, y0 + th + 10), f'{tag}  score {score:.2f}  {face}'.strip(), font=sf, fill=colour, anchor='la')
            d.text((x0, y0 + th + 34), how, font=sf, fill=colour, anchor='la')
            for i, line in enumerate(wrap(d, caption(x) or '(no caption)', cf, tw, 2)):
                d.text((x0, y0 + th + 60 + i * 26), line, font=cf, fill=CAPTION_GOLD, anchor='la')
    return img


def frame_keep(im, face, fa):
    """How much of the photo (0 to 1) a frame of aspect fa (width / height) keeps when it fills the frame
    around Bapa: a 3:2 photo in a tall 0.69 frame keeps 0.46, so whatever Bapa is doing beside him gets cut off."""
    iw, ih = im.size
    return min(1, (ih * fa) / iw) if iw / ih > fa else min(1, (iw / fa) / ih)


def shown():
    """archive/shown.json: {'YYYY-MM-DD': {'2003': {'i': photo url, 'c': caption}, ...}} for the pictures already made
    (the first days stored the url alone)."""
    try:
        return {d: v for d, v in json.load(open(SHOWN_FILE)).items() if isinstance(v, dict)}
    except (OSError, ValueError):
        return {}


def fingerprint(x):
    """A small sketch of the photo itself (64 hex digits), so the same photo is known again when its address changes
    (the channel's photo links change every time they are read) or baps.org lists it twice."""
    if 'fp' not in x:
        try:
            g = Image.open(x['path']).convert('L').resize((17, 16), Image.LANCZOS)
            p = list(g.getdata())
            x['fp'] = '%064x' % sum(1 << i for i in range(256) if p[i // 16 * 17 + i % 16] > p[i // 16 * 17 + i % 16 + 1])
        except Exception:
            x['fp'] = None
    return x['fp']


def same_photo(a, b):
    return bool(a and b) and bin(int(a, 16) ^ int(b, 16)).count('1') <= 20   # of 256: the same photo again, not just a similar one


def remember(day, photos):
    """Record today's picks in archive/shown.json (the last two months), so the next days pick other photos."""
    s = shown()
    s[str(day)] = {str(x['y']): {'i': x['i'], 'c': caption(x), 'f': fingerprint(x)} for x in photos}
    s = {d: v for d, v in sorted(s.items()) if abs((day - datetime.date.fromisoformat(d)).days) <= 60}
    s['_how'] = 'The photo each year showed on each day. A photo shown in the last RECENT_DAYS days is not picked again (make.py).'
    json.dump(s, open(SHOWN_FILE, 'w'), indent=1)


STORY_BOOST = 60   # a photo of the moment the channel remembers for that year: ahead of every other photo, behind only Darpan's own pin (100)


TAKEN = {}   # (album, file) -> (the photo's own day, album first day, album last day) from the archive database


def taken_days(items):
    """Each baps.org photo's own day from the archive database (bapas.db): its 'date' when baps.org gives the photo one
    (its file name or a one day page), else only the first and last day of the album it is filed under. Nothing when
    the database isn't to hand (then a photo's listed day is all there is to go by)."""
    keys = {k for k in (baps_key(x.get('i') or '') for x in items) if k} - set(TAKEN)
    albums = sorted({a for a, f in keys})
    if albums and os.path.exists(ARCHIVE_DB):
        try:
            db = sqlite3.connect(ARCHIVE_DB)
            for i in range(0, len(albums), 500):
                part = albums[i:i + 500]
                for a, f, d, lo, hi in db.execute(f'SELECT album, file, date, date_from, date_to FROM photos WHERE album IN ({",".join("?" * len(part))})', part):
                    TAKEN[(a, urllib.parse.unquote(f or '').lower())] = (d and d[:10], lo and lo[:10], hi and hi[:10])
            db.close()
        except Exception as e:
            print('  photo days not read:', e)
    for k in keys:
        TAKEN.setdefault(k, None)


def on_the_day(x, day):
    """True when the photo was taken on that year's own date (Darpan, 6 Nov 2026: 'choose a photo taken on the exact
    date and at that day's place first'); False for a photo from a nearby day, or one only filed under an album that
    covers a range of days ('1 to 9 November 2004'), whose own day nobody knows."""
    try:
        want = str(day.replace(year=x['y']))
    except ValueError:   # 29 February in a year without one
        return False
    got = TAKEN.get(baps_key(x.get('i') or '') or ('', ''))
    if got:
        own, lo, hi = got
        if own:
            return own == want
        if lo and hi and lo != hi:
            return False
    return str(x.get('d') or '')[:10] == want


def pick_one_per_year(items, seed, unique=False, aspect=.69, day=None):
    """Per year, a photo where Bapa is recognised, chosen by Darpan's rule (18 Oct 2026): a photo is either a
    really nice action shot or a close up of Bapa. An action shot only counts when what he is doing stays in
    the frame (the frame keeps >= ACTION_KEEP of the photo), he is not tiny, and the caption says he is doing
    something; a special one-off moment (pratishtha, festival, visitor) is kept even if the frame would cut
    it, and is then shown whole. Otherwise the year is a close darshan: a tight crop on his head and
    shoulders, which needs the face to be big enough to enlarge. His head is never cut. Years with a really
    nice action shot take it (close ups still get a turn every third year when the year has a good one),
    the rest are close ups, so a plain day gives darshan rather than a half-cut action.
    No two years share the same caption: when a year's best photo repeats an earlier year's caption its next
    best photo with a different caption is used. Years where he can't be recognised in any photo are left out,
    unless that would leave fewer than five; then they're kept and shown whole so he isn't cropped out.
    aspect is the frame's width / height (0.69 for the tall live cards, 1.33 for wide ones)."""
    rnd = random.Random(seed)
    if day:
        taken_days(items)
    cands, stories = {}, {}
    for e in (tg_events(f'{day:%m-%d}') if day else []):   # the channel's story for each year of this day
        if not e.get('channel') and not e.get('guru'):
            stories.setdefault(int(e['date'][:4]), []).append(e)
    for y, v in (day_info(day).items() if day else []):   # and the moment the old BAPS website's day report tells for that year (Darpan, 16 Nov 2026)
        line = day_line(v)
        for t in (v.get('pl') or []) if line else []:
            stories.setdefault(y, []).append({'date': f'{y}-{day:%m-%d}', 'place': t, 'line': line})
    for x in items:
        if 'path' not in x:
            continue
        try:
            im = Image.open(x['path']).convert('RGB')
        except Exception:
            continue
        if x.get('guru'):   # an earlier guru: the face check only knows Bapa, so the biggest face is the one shown
            face, sim = guru_face(im)
            sat = colour(im)
            print(f'  guru photo {x["y"]} colour {sat:.2f} {"Bapa" if sim < 0 else "face" if face else "no face"} {x["i"][-40:]}')
            if sim < 0 or sat > GURU_COLOUR:   # Bapa himself, or a vivid modern photo (a later sadhu telling the story)
                continue
        else:
            if JUNK.search(x.get('c') or ''):   # 'To view the complete blessings, please click here': a link, not a photo of the day
                continue
            face, sim = bapa_face(im, x.get('d', str(x['y'])), TG_SAME_PERSON if x.get('tg') else SAME_PERSON)
        front = LAST_FRONT[0] if face else 0
        x = dict(x, im=im, face=face, sim=sim, front=round(front, 2))
        r = face[3] / im.height if face else 0
        c = x.get('c') or ''
        keep = frame_keep(im, face, aspect)
        special = is_special(c)
        subject = bapa_is_subject(c)
        doing = bool(DOING.search(c)) and not JUST_A_FACE.search(c)
        sharp, bright = face_quality(im, face)
        close_ok = bool(face) and face[3] >= CLOSE_MIN_FACE and front >= .35 and sharp >= SHARP_MIN and bright >= BRIGHT_MIN
        x['sharp'], x['bright'] = round(sharp), round(bright)
        jitter = rnd.uniform(0, .04) + (1.2 if unique and face and unique_caption(c) else 0) + x.get('boost', 0)
        # a close darshan wants his face turned to the camera: a profile or a bowed head loses most of a point
        s_close = (1 + min(r, .35) + sim + (.2 if JUST_A_FACE.search(c) else 0) + .9 * (front - .6) if face else -5) + jitter
        s_close -= (.6 if face and not subject else 0) + (1.5 if face and not close_ok else 0) + (.4 if caption(x) == DARSHAN else 0)   # a photo with a real caption wins a close call
        s_doing = (1 + sim + .6 * max(0, 1 - abs(r - .18) / .15) + (.4 if doing else 0) + (.3 if special else 0)
                   - (.5 if r < .1 else 0) - (.6 if not subject else 0)             # Bapa small in the frame, or not the subject
                   - (0 if keep >= ACTION_KEEP else (.3 if special else 1.5))       # what he is doing would be cut off
                   if face else -5) + jitter
        if face:   # a soft or dark face loses a little even as an action shot, so a crisp bright photo of the same moment wins
            s_close -= .5 * max(0, 1 - sharp / (2 * SHARP_MIN)) + .5 * max(0, 1 - bright / (1.5 * BRIGHT_MIN))
            s_doing -= .5 * max(0, 1 - sharp / (2 * SHARP_MIN)) + .5 * max(0, 1 - bright / (1.5 * BRIGHT_MIN))
            # Darpan, 22 Oct 2026 (2010 showed Bapa side on at Sharad Purnima): a side profile always loses to a photo
            # where he faces the camera, and is never a nice action shot
            s_doing -= SIDE_LOSS * max(0, SIDE_FRONT - front) / SIDE_FRONT
        x['guest'] = bool(GUEST.search(caption(x)) and not western(x.get('c')))
        if PICK == 'special' and x['guest']:   # Darpan (20 Oct 2026): not the honouring and meeting guests ones; 24 Oct: unless a western guest
            s_close -= 2.5; s_doing -= 2.5
        # a really nice action shot: he is doing something, he is the subject, not small, nothing cut off (or a special
        # moment), and it scores well; anything less and the year is better served by a close darshan
        nice = bool(face) and front >= SIDE_FRONT and doing and subject and r >= .13 and (keep >= ACTION_KEEP or special) and s_doing - jitter >= NICE_MIN
        if PICK == 'activity' and not nice:   # Darpan, 19 Nov 2026 ('too many close ups'): a clear photo of Bapa doing something
            # counts too, even if it scores a little lower or has to be shown whole so nothing is cut; only a tiny Bapa or a side profile stays out
            nice = bool(face) and front >= SIDE_FRONT and doing and subject and r >= ACT_MIN_SIZE and s_doing - jitter >= ACT_MIN
        x.update(keep=round(keep, 2), special=special, nice=nice, close_ok=close_ok,
                 why=f'doing={int(doing)} subject={int(subject)} size={r:.2f} front={front:.2f} keep={keep:.2f} act={s_doing - jitter:.2f}')
        ALL.append((x['y'], round(sim, 2), bool(face), caption(x), x['i']))
        lst = cands.setdefault(x['y'], [])
        lst.append((s_close, s_doing, x))
        if len(lst) > 16:   # keep memory down: only the best few of each kind stay
            pinned = [v for v in lst if (w := PICKS.get(seed, {}).get(str(x['y']))) and isinstance(w, str) and w.lower() in (v[2].get('c') or '').lower()]
            pinned += [v for v in lst if any(tells(v[2], e, RARE_DAYS) for e in stories.get(x['y'], []))]   # and so does a photo of the channel's story
            first = lambda v: 20 if day and v[2]['face'] and on_the_day(v[2], day) else 0   # photos of Bapa from the date itself stay first (6 Nov 2026)
            keep_ids = {id(v) for v in sorted(lst, key=lambda v: -v[0] - first(v))[:8] + sorted(lst, key=lambda v: -v[1] - first(v))[:8] + pinned}   # Darpan's pin always stays
            lst[:] = [v for v in lst if id(v) in keep_ids]
    if day:   # Darpan, 6 Nov 2026: a photo of Bapa taken on the exact date first; a photo from a nearby day or from an album
        # filed under a range of nearby dates only when that year has no photo of Bapa from the date itself. The channel's
        # story photos, his own pins and festival special pictures are left as they were.
        for y, lst in cands.items():
            if any(v[2]['face'] and not v[2].get('tg') and on_the_day(v[2], day) for v in lst):
                pin = PICKS.get(seed, {}).get(str(y))
                keep = [v for v in lst if v[2].get('tg') or on_the_day(v[2], day)
                        or (isinstance(pin, str) and pin.lower() in (v[2].get('c') or '').lower())
                        or any(tells(v[2], e, RARE_DAYS) for e in stories.get(y, []))]
                if len(keep) < len(lst):
                    print(f'  {y}: {len(lst) - len(keep)} photos from nearby days or a date range album set aside, the year has photos of Bapa from the day itself')
                lst[:] = keep
    years = sorted(cands)
    if sum(1 for y in years if any(v[2]['face'] for v in cands[y])) >= 5:
        years = [y for y in years if any(v[2]['face'] or v[2].get('tg') for v in cands[y])]   # a channel year stays even unrecognised (flagged)
    # a caption that turns up in other years too ('reads the Shikshapatri' most mornings) loses a little,
    # so a year's one-off moment ('reads the Sahajanand Sudha') wins when the photos are otherwise close
    keys = {y: [pick_key(v[2]) for v in cands[y]] for y in cands}
    for y in cands:
        for j, v in enumerate(cands[y]):
            k = keys[y][j]
            others = sum(1 for oy in cands if oy != y and any(same_caption(k, ok) for ok in keys[oy]))
            if others:   # capped: with 25 years on a day 'blesses the assembly' would otherwise lose several points
                cands[y][j] = (v[0] - min(.5, .25 * others), v[1] - min(.5, .25 * others), v[2])
    if day:   # a photo shown in the last week loses heavily and stops counting as a nice action shot, its caption loses 1.5
        # (another moment of that year wins when there is one), so neighbouring dates that list the same album show different photos of Bapa
        recent, recent_keys, recent_albums, recent_fps = {}, {}, {}, {}   # url -> how many days ago it was shown; album -> captions shown from it
        for d, ys in shown().items():
            ago = (day - datetime.date.fromisoformat(d)).days
            if 0 < ago <= RECENT_DAYS:
                for y, u in ys.items():
                    u, c, fp = (u['i'], u.get('c', ''), u.get('f')) if isinstance(u, dict) else (u, '', None)
                    recent[u] = min(ago, recent.get(u, ago))
                    if fp:
                        recent_fps.setdefault(int(y), []).append(fp)
                    recent_keys.setdefault(int(y), []).append(caption_key(c) if c else None)
                    if album(u):
                        recent_albums.setdefault(album(u), []).append(caption_key(c) if c else None)
        for y in cands:   # the captions that year showed in the last week (from the record, or from today's own listing of that photo)
            seen = [k for k in recent_keys.get(y, []) if k]
            seen += [keys[y][j] for j, v in enumerate(cands[y]) if v[2]['i'] in recent]
            for j, v in enumerate(cands[y]):
                al = album(v[2]['i'])
                # Darpan, 22 Oct 2026: 2004 showed the same question-answer session a second apart on 21 and 22 October,
                # and 2003 the very photo from 18 October (the old fading penalty had worn off). So a photo shown in the
                # last week, or another frame of the same moment (same album, same caption), is out for the week
                # whenever the year has anything else; another photo from an album shown this week loses a little.
                same_moment = (v[2]['i'] in recent or any(k and same_caption(keys[y][j], k) for k in recent_albums.get(al, []))
                               or any(same_photo(fingerprint(v[2]), f) for f in recent_fps.get(y, [])))
                loss = REPEAT_LOSS + (RECENT_DAYS + 1 - recent.get(v[2]['i'], RECENT_DAYS)) / RECENT_DAYS / 2 if same_moment else (1.5 if any(same_caption(keys[y][j], k) for k in seen) else 0)
                loss += .5 if al in recent_albums and not same_moment else 0
                if loss:   # (the same caption again, 'plays dandiya' two days running, Darpan 20 Oct 2026: another moment wins)
                    cands[y][j] = (v[0] - loss, v[1] - loss, v[2])
                    if same_moment or (PICK != 'activity' and v[1] - loss < NICE_MIN):   # and it no longer jumps the queue as a nice action shot ('activity': a caption seen this week only ranks it lower)
                        v[2]['nice'] = False
    if day:   # Darpan, 31 Oct 2026: when Today in BAPS History tells of that year's day (2020: the Nenpur murti pratishtha),
        # a photo of that very moment is the year's card, shown as the moment (not a close crop), ahead of everyday photos
        for y, es in stories.items():
            for j, v in enumerate(cands.get(y, [])):
                if v[2]['face'] and not v[2].get('tg') and any(tells(v[2], e, RARE_DAYS) for e in es):
                    cands[y][j] = (v[0] + STORY_BOOST, v[1] + STORY_BOOST, v[2])
                    v[2].update(nice=True, special=True)
    for y, want in PICKS.get(seed, {}).items():   # Darpan's own choice for a year wins outright
        for j, v in enumerate(cands.get(int(y), [])):
            if want.lower() in (v[2].get('c') or '').lower():
                cands[int(y)][j] = (v[0] + 100, v[1] + 100, v[2])
    # Darpan, 16 Nov 2026 ('meeting people photos still show up'): losing points was not enough, a meeting or honouring
    # photo still won a year whose other photos had been shown that week. Now it is out whenever the year has any
    # other photo of Bapa; only his own pin or the channel's story of that year (over 50 points) keeps one. A year whose
    # every photo is a meeting keeps its best one (no year is dropped) and the run says so.
    for y in years:
        meet = [v for v in cands[y] if v[2].get('guest') and max(v[0], v[1]) <= 50]
        rest = [v for v in cands[y] if not any(v is m for m in meet)]
        if meet and rest and (any(v[2]['face'] for v in rest) or not any(v[2]['face'] for v in meet)):
            cands[y] = rest
        elif meet:
            print(f"  {y}: only meeting people photos ('{caption(meet[0][2])}'), the best one stays so the year is not lost")

    def with_crop(v, k):
        """The photo as it would be shown in that mode: 'close' tight on the head, 'frame' filling the frame,
        'whole' the entire photo (a special wide moment, or no face found)."""
        x = v[2]
        if not x['face']:
            return dict(x, crop='whole')
        if k == 0:
            return dict(x, crop='close' if x['close_ok'] else 'frame')
        return dict(x, crop='frame' if x['keep'] >= ACTION_KEEP else 'whole')

    # which years are close darshans: every third year when it has a good close up, then more until about a third
    # of the years are close ups (Darpan, 18 Oct 2026: he wanted 4 or 5 more faces on a 27 year day), spread out
    has_nice = {y: any(v[2]['nice'] for v in cands[y]) for y in years}
    has_close = {y: any(v[2]['close_ok'] for v in cands[y]) for y in years}
    modes = {y: 1 if has_nice[y] and not (i % 3 == 1 and has_close[y]) else (0 if has_close[y] else 1) for i, y in enumerate(years)}
    if PICK == 'special':   # a close darshan every year, except a year with a really nice action shot of a special moment
        has_special = {y: any(v[2]['nice'] and v[2]['special'] for v in cands[y]) for y in years}
        modes = {y: 1 if has_special[y] else (0 if has_close[y] else 1) for y in years}
    if PICK == 'activity':   # an action shot every year that has a really nice one; a close darshan only when it has none
        modes = {y: 1 if has_nice[y] else (0 if has_close[y] else 1) for y in years}
    target = len(years) - sum(1 for y in years if modes[y] == 1) if PICK in ('special', 'activity') else round(len(years) * CLOSE_SHARE)
    best_close = {y: max(v[0] for v in cands[y]) for y in years}
    while sum(1 for y in years if modes[y] == 0) < target:
        spare = [y for y in years if modes[y] == 1 and has_close[y]]
        if not spare:
            break
        def lonely(y):   # prefer a year whose neighbours are action shots, so the faces are spread out
            i = years.index(y)
            return sum(1 for j in (i - 1, i + 1) if 0 <= j < len(years) and modes[years[j]] == 0)
        modes[min(spare, key=lambda y: (lonely(y), -best_close[y]))] = 0
    for y in years:   # why a close darshan year has no action shot (the run's log)
        if modes[y] == 0:
            for v in sorted(cands[y], key=lambda v: -v[1])[:6]:
                print(f'    {y} {"face" if v[2]["face"] else "no face"} {v[2].get("why", "")} {"" if on_the_day(v[2], day) else "OTHER DAY "}{caption(v[2])[:70]}' if day else '')
    print(f'  {sum(1 for y in years if modes[y] == 1)} years doing something, {sum(1 for y in years if modes[y] == 0)} close darshans')
    picked, used = [], []
    pinned_keys = {y: pick_key(v[2]) for y in years for v in cands[y] if max(v[0], v[1]) > 50}   # a pinned moment isn't taken by another year first
    WORKINGS.clear()
    for i, y in enumerate(years):
        k = modes[y]
        ranked = sorted(cands[y], key=lambda v: -v[k])
        if any(v[2]['face'] for v in ranked):   # photos where Bapa is recognised always come before ones where he isn't
            ranked = [v for v in ranked if v[2]['face']]
            if k == 1:   # only really nice action shots count as action; the rest of the year's photos follow as close ups
                ranked = [v for v in ranked if v[2]['nice']] + [v for v in sorted(ranked, key=lambda v: -v[0]) if not v[2]['nice']]
                if PICK == 'activity':   # a special moment first, then the other nice action shots, then everything else as close ups
                    ranked = ([v for v in ranked if v[2]['nice'] and v[2]['special']] + [v for v in ranked if v[2]['nice'] and not v[2]['special']]
                              + [v for v in sorted(ranked, key=lambda v: -v[0]) if not v[2]['nice']])
                if PICK == 'special':   # the special moment first, then everything else as close ups
                    ranked = [v for v in ranked if v[2]['nice'] and v[2]['special']] + [v for v in sorted(ranked, key=lambda v: -v[0]) if not (v[2]['nice'] and v[2]['special'])]
        ranked = [v for v in cands[y] if v[k] > 50] + [v for v in ranked if v[k] <= 50]   # Darpan's pin first, even where his face isn't recognised
        w = dict(year=y, mode='close darshan' if k == 0 else 'doing something', rows=[], pick=None)
        for v in ranked:
            mode = 0 if (k == 0 or not v[2]['nice'] or (PICK == 'special' and not v[2]['special'])) else 1
            x = with_crop(v, mode)
            key = pick_key(x)
            if w['pick'] is None and (v[k] > 50 or not any(same_caption(key, u) for u in used + [pk for py, pk in pinned_keys.items() if py != y])):   # a pin shows even if its caption repeats
                picked.append(x); used.append(key); w['pick'] = x
                w['rows'].append((v[mode], x, 'chosen'))
            elif len(w['rows']) < 5:
                w['rows'].append((v[mode], x, 'repeats an earlier caption' if w['pick'] is None else ''))
        if w['pick'] is None and ranked:   # every caption of the year repeats another year's: the year still shows, with its
            v = ranked[0]                  # best photo (Darpan: as many years as possible, always)
            mode = 0 if (k == 0 or not v[2]['nice'] or (PICK == 'special' and not v[2]['special'])) else 1
            x = with_crop(v, mode)
            picked.append(x); used.append(pick_key(x)); w['pick'] = x
            w['rows'][0] = (v[mode], x, 'chosen (all its captions repeat)')
        WORKINGS.append(w)
    if len(picked) < 5:   # too few left once repeats are skipped: fall back to the plain best per year
        picked = [with_crop(sorted(cands[y], key=lambda v: -v[1])[0], 1) for y in years]
    return picked


FILL_KEEP = .85   # an action shot that can't simply fill its frame is zoomed in until only this much of it is left across and down, so what Bapa does stays in


def trim_bars(im, face):
    """The photo without the flat black bars a video still or a channel's frame leaves round it, and his face moved to match."""
    g = np.asarray(im.convert('L').resize((max(1, im.width // 4), max(1, im.height // 4))), dtype=float)
    def bar(a):
        n = 0
        for r in a:
            if r.mean() > 30 or r.std() > 14:
                break
            n += 1
        return n * 4
    t, b, l, r = bar(g), bar(g[::-1]), bar(g.T), bar(g.T[::-1])
    if t + b > im.height * .5 or l + r > im.width * .5 or not (t or b or l or r):
        return im, face
    return im.crop((l, t, im.width - r, im.height - b)), (face and (face[0] - l, face[1] - t, face[2], face[3]))


def any_face(im):
    """The biggest face anyone has in the photo, to keep in view when Bapa himself wasn't recognised."""
    small = im.copy(); small.thumbnail((1280, 1280))
    k = im.width / small.width
    bgr = cv2.cvtColor(np.array(small), cv2.COLOR_RGB2BGR)
    with FACE_LOCK:
        DETECT.setInputSize((bgr.shape[1], bgr.shape[0]))
        faces = DETECT.detect(bgr)[1]
    if faces is None or not len(faces):
        return None
    f = max(faces, key=lambda f: f[2] * f[3])
    return tuple(float(v) * k for v in f[:4]) if f[3] >= small.height * .06 else None


def fill(im, face, w, h, at=.38, keep=FILL_KEEP, action=True):
    """The photo zoomed in to fill a w:h frame (Darpan, 24 Oct 2026: no blurred bands of dead space), but never so far
    that it loses more than 1 - keep across or down, or any of his head (turban included); whatever gap is left
    is filled with the photo's own colours, softened. An action shot keeps everything below his head it can (his
    hands and what he holds are lower in the photo), a close portrait only needs his head."""
    iw, ih = im.size
    cw, ch = (ih * w / h, ih) if iw / ih > w / h else (iw, iw * h / w)   # the window that fills the frame
    if cw < keep * iw:
        cw = keep * iw; ch = cw * h / w
    if ch < keep * ih:
        ch = keep * ih; cw = ch * w / h
    if face:
        fx, fy, fw, fh = face
        head = (fx - .6 * fw, fy - .9 * fh, fx + 1.6 * fw, fy + 1.4 * fh) if action else (fx - .35 * fw, fy - .6 * fh, fx + 1.35 * fw, fy + 1.15 * fh)
        grow = max(1, (head[2] - head[0]) / cw / .96, (head[3] - head[1]) / ch / .96)
        cw, ch = cw * grow, ch * grow
        x0, y0 = fx + fw / 2 - cw / 2, (head[1] - ch * .06) if action else (fy + fh / 2 - ch * at)
        y0 = max(y0, head[3] - ch); y0 = min(y0, head[1])
        y0 = max(y0, head[1] - ch * .14)
        x0 = max(x0, head[2] - cw); x0 = min(x0, head[0])
    else:
        x0, y0 = (iw - cw) / 2, (ih - ch) * .3   # no face: cut more from the foot than the top, where heads are
    x0 = min(max(0, x0), iw - cw) if cw <= iw else (iw - cw) / 2
    y0 = min(max(0, y0), ih - ch) if ch <= ih else (ih - ch) / 2
    k = w / cw
    out = im.resize((w, h), Image.LANCZOS).filter(ImageFilter.GaussianBlur(14))
    out = Image.blend(out, Image.new('RGB', (w, h), MAROON_OUT), .3)
    sx, sy, ex, ey = max(0, x0), max(0, y0), min(iw, x0 + cw), min(ih, y0 + ch)
    part = im.crop((round(sx), round(sy), round(ex), round(ey))).resize((max(1, round((ex - sx) * k)), max(1, round((ey - sy) * k))), Image.LANCZOS)
    out.paste(part, (round((sx - x0) * k), round((sy - y0) * k)))
    return out


def crop_to(im, face, w, h, mode='frame', at=.38):
    """A w:h window on the photo. 'frame': fills the frame around Bapa (face `at` of the way down).
    'close': a tight darshan, his head and shoulders filling the frame. 'whole', or no recognised face:
    the photo zoomed in as far as it can go without losing what he is doing (fill). His whole head stays in view in every mode."""
    if mode == 'all':   # every bit of the photo (a pinned fireworks sky, which trim_bars would take for black bars), the gaps in its own softened colours
        return fill(im, face, w, h, at, keep=1)
    im, face = trim_bars(im, face)
    iw, ih = im.size
    if not face or mode == 'whole':
        return fill(im, face or any_face(im), w, h, at)
    fx, fy, fw, fh = face
    cw, ch = (ih * w / h, ih) if iw / ih > w / h else (iw, iw * h / w)
    if mode == 'close':   # the face about 30% of the window's height, never bigger than the photo allows
        ch = min(ch, fh / (.38 if w > h else .30)); cw = min(cw, ch * w / h); ch = cw * h / w   # a wide frame is cropped tighter
    head = (fx - .35 * fw, fy - .5 * fh, fx + 1.35 * fw, fy + 1.4 * fh)    # top of the head (the detector's box starts at the brow) down to the chin and neck
    if head[3] - head[1] > ch * .98 or head[2] - head[0] > cw * .98:   # a wide window on a close portrait: zoom out only as far as his head needs
        return fill(im, face, w, h, at, keep=0, action=False)
    x0, y0 = fx + fw / 2 - cw / 2, fy + fh / 2 - ch * ((.42 if h >= w else .36) if mode == 'close' else at)   # less dead space above his head in a wide frame
    y0 = max(y0, head[3] - ch); y0 = min(y0, head[1])                        # never slice through the head
    y0 = max(y0, head[1] - ch * (.07 if mode == 'close' else .14))            # and not much dead space above it (Darpan, 18 Oct 2026)
    x0 = min(max(0, x0), iw - cw); y0 = min(max(0, y0), ih - ch)
    return im.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.LANCZOS)


# ---------------------------------------------------------------- drawing

def diamond(dr, cx, cy, r, fill):
    dr.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=fill)


IVORY_TOP, IVORY_BOTTOM, IVORY_EDGE = style.IVORY_TOP, style.IVORY_BOTTOM, style.IVORY_EDGE
YEAR_C2, PLACE_C2 = style.MAROON, style.PLACE
garamond = lambda s, w=700: font(f'eb-garamond-latin-{w}-normal', s)
arimo_bold = lambda s: font('arimo-latin-700-normal', s)


def any_font(family, weight, size):
    """A Studio design's font: serif (EB Garamond) or sans (Arimo) at the nearest weight there is. A weight not kept in
    fonts/ is fetched once from the same font files the website uses; if that fails, the nearest one kept."""
    name = 'arimo' if family == 'sans' else 'eb-garamond'
    have = (400, 700) if name == 'arimo' else (400, 500, 600, 700, 800)
    w = min(have, key=lambda v: abs(v - int(weight or 400)))
    for v in sorted(have, key=lambda v: abs(v - w)):
        f = os.path.join(HERE, 'fonts', f'{name}-latin-{v}-normal.woff2')
        if not os.path.exists(f):
            try:
                data = fetch(f'https://cdn.jsdelivr.net/npm/@fontsource/{name}@5.0.0/files/{name}-latin-{v}-normal.woff2', tries=2, timeout=20)
                if len(data) > 5000:
                    open(f, 'wb').write(data)
            except Exception:
                continue
        if os.path.exists(f):
            return ImageFont.truetype(f, max(8, round(size)))
    return garamond(size, 700 if int(weight or 400) >= 650 else 500)


def gold_text(img, xy, text, f, shadow=True, top=style.GOLD_TOP, bottom=style.GOLD_BOTTOM):
    """Text filled with a soft top to bottom gold gradient, over a faint dark shadow."""
    x, y = round(xy[0]), round(xy[1])
    box = [round(v) for v in ImageDraw.Draw(img).textbbox((x, y), text, font=f)]
    e = round(px(20))
    w, h = box[2] - box[0] + 2 * e, box[3] - box[1] + 2 * e
    mask = Image.new('L', (w, h), 0); ImageDraw.Draw(mask).text((x - box[0] + e, y - box[1] + e), text, font=f, fill=255)
    if shadow:
        sh = Image.new('RGBA', (w, h), (0, 0, 0, 0)); sh.putalpha(mask.point(lambda v: v * 170 // 255))
        sh = sh.filter(ImageFilter.GaussianBlur(px(7))); img.paste(sh, (box[0] - e, box[1] - e + round(px(4))), sh)
    grad = Image.new('RGB', (w, h)); gd = ImageDraw.Draw(grad)
    for j in range(h):
        t = min(1, max(0, (j - e) / max(1, h - 2 * e)))
        gd.line((0, j, w, j), fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    img.paste(grad, (box[0] - e, box[1] - e), mask)


def spaced(dr, text, f, track):
    return sum(dr.textlength(ch, font=f) for ch in text) + track * (len(text) - 1)


def draw_spaced(dr, x, y, text, f, track, fill):
    for ch in text:
        dr.text((x, y), ch, font=f, fill=fill); x += dr.textlength(ch, font=f) + track


def thin_rule(dr, y, x0, x1, fade_to_left):
    for xp in range(int(x0), int(x1)):
        t = (xp - x0) / (x1 - x0); a = t if fade_to_left else 1 - t
        dr.line((xp, y, xp, y + 1), fill=tuple(round(m + (g - m) * a) for m, g in zip(MAROON_OUT, GOLD_SOFT)))


TITLE_RULES = False   # the thin gold lines either side of the title and the footer (Darpan, 19 Oct 2026: take them away)


def header(img, title, subtitle, compact=False, sub_y=None):
    """Big bold gold title, then a smaller spaced capital line between two thin gold rules.
    compact: the same, a little smaller, fitting above cards that start at y=156."""
    dr = ImageDraw.Draw(img)
    tf = garamond(px(98 if compact else 118))
    tw = dr.textlength(title, font=tf)
    gold_text(img, ((W - tw) / 2, px(-2 if compact else 4)), title, tf)
    sf, track = garamond(px(32 if compact else 40), 600), px(9)
    sub = subtitle.upper()
    sw = spaced(dr, sub, sf, track)
    sy = px(sub_y or (114 if compact else 142))
    draw_spaced(dr, (W - sw) / 2, sy, sub, sf, track, style.CREAM)
    mid = sy + px(24)
    if TITLE_RULES:
        thin_rule(dr, mid, (W - sw) / 2 - 50 - 330, (W - sw) / 2 - 50, True)
        thin_rule(dr, mid, (W + sw) / 2 + 50, (W + sw) / 2 + 50 + 330, False)


def header_one(img, title, subtitle):
    """'18 October in Bapa\u2019s Diary' as one gold title, a thin gold rule either side running through the middle of the letters."""
    dr = ImageDraw.Draw(img)
    tf = garamond(px(84))
    text = f'{title} {subtitle}'
    while dr.textlength(text, font=tf) > W - px(500) and tf.size > px(56):   # 'Pramukh Swami Maharaj Jayanti, 17 December ...'
        tf = garamond(tf.size - 2)
    tw = dr.textlength(text, font=tf)
    top = px(30)
    gold_text(img, ((W - tw) / 2, top), text, tf)
    box = dr.textbbox(((W - tw) / 2, top), 'OB', font=tf)                   # capitals: the rule sits at their middle
    mid = (box[1] + box[3]) / 2
    if TITLE_RULES:
        pad, rule = 44, 300
        thin_rule(dr, mid, (W - tw) / 2 - pad - rule, (W - tw) / 2 - pad, True)
        thin_rule(dr, mid, (W + tw) / 2 + pad, (W + tw) / 2 + pad + rule, False)
    diamond(dr, (W - tw) / 2 - px(40), mid, px(7), GOLD); diamond(dr, (W + tw) / 2 + px(40), mid, px(7), GOLD)   # Darpan, 19 Oct 2026


def header_line(img, title, subtitle):
    """One line across the top: the title in the middle, 'IN BAPA'S DIARY' to its left and the footer line to its
    right, each between the title and a short gold rule, so the photos get the height instead of a footer."""
    dr = ImageDraw.Draw(img)
    tf, sf, ff = garamond(92), garamond(34, 600), garamond(34, 500)
    track, rule, pad = 7, 120, 48
    sub = subtitle.upper()
    tw, sw, fw = dr.textlength(title, font=tf), spaced(dr, sub, sf, track), dr.textlength(FOOTER, font=ff)
    base = 120
    gold_text(img, ((W - tw) / 2, base - 92 * .95 + 8), title, tf)
    mid = base - 12
    sx = (W - tw) / 2 - pad - sw                                           # subtitle ends a pad before the title
    draw_spaced(dr, sx, base - sf.getmetrics()[0] - 1, sub, sf, track, style.CREAM)
    thin_rule(dr, mid, sx - pad - rule, sx - pad, True)
    diamond(dr, sx - pad - rule - 14, mid + 1, 5, GOLD)
    fx = (W + tw) / 2 + pad                                                # footer starts a pad after the title
    dr.text((fx, base), FOOTER, font=ff, fill=style.FOOTER_GOLD, anchor='ls')
    thin_rule(dr, mid, fx + fw + pad, fx + fw + pad + rule, False)
    diamond(dr, fx + fw + pad + rule + 14, mid + 1, 5, GOLD)


def footer(img, small=False, history=None, cal=None):
    """cal: the BAPS calendar's (line, tomorrow) for the day (Darpan, 24 Oct 2026, mockups 1, 6 and 10): the line sits
    before the project's name, tomorrow's festival goes in the bottom right corner."""
    line, tomorrow = cal or ('', '')
    name = f'{line}   ·   {FOOTER}' if line else FOOTER
    if history:   # 'On this day in 1959  Yogiji Maharaj sets off ...' along the bottom, the project's name small at the right
        return history_footer(img, history, name)
    dr = ImageDraw.Draw(img)
    f = garamond(px(26 if small else 40), 500)
    w = dr.textlength(name, font=f)
    y = H - px(42 if small else 88)
    dr.text(((W - w) / 2, y), name, font=f, fill=style.FOOTER_GOLD)
    if tomorrow:
        dr.text((W - px(30), H - px(15)), f'Tomorrow: {tomorrow}', font=garamond(px(24), 500), fill=style.FOOTER_GOLD, anchor='rs')
    box = dr.textbbox(((W - w) / 2, y), 'Dp', font=f)                      # the rules run through the middle of the letters
    mid = (box[1] + box[3]) / 2 - f.size * .06
    if TITLE_RULES:
        thin_rule(dr, mid, (W - w) / 2 - 40 - 220, (W - w) / 2 - 40, True)
        thin_rule(dr, mid, (W + w) / 2 + 40, (W + w) / 2 + 40 + 220, False)
    diamond(dr, (W - w) / 2 - px(28), mid + px(1), px(5), GOLD); diamond(dr, (W + w) / 2 + px(28), mid + px(1), px(5), GOLD)


def history_footer(img, ev, name=FOOTER):
    """One gold line along the bottom from the Today in BAPS History channel (Darpan, 19 Oct 2026, idea 1)."""
    dr = ImageDraw.Draw(img)
    lead, text = f'On this day in {ev["date"][:4]}', ev['line']
    lf, tf, ff = garamond(px(30), 700), garamond(px(30), 500), garamond(px(24), 500)
    fw = dr.textlength(name, font=ff)
    room = W - 2 * (fw + px(90))                                           # the line stays clear of the name at the right
    while dr.textlength(lead + '   ' + text, font=tf) > room and tf.size > px(22):
        lf, tf = garamond(lf.size - 1, 700), garamond(tf.size - 1, 500)
    lw, tw = dr.textlength(lead + '   ', font=lf), dr.textlength(text, font=tf)
    x, y = (W - lw - tw) / 2, H - px(15)
    dr.text((x, y), lead, font=lf, fill=GOLD, anchor='ls')
    dr.text((x + lw, y), text, font=tf, fill=CAPTION_GOLD, anchor='ls')
    mid = y - tf.size * .33
    diamond(dr, x - px(26), mid, px(5), GOLD); diamond(dr, x + lw + tw + px(26), mid, px(5), GOLD)
    dr.text((W - px(30), y), name, font=ff, fill=style.FOOTER_GOLD, anchor='rs')


def background():
    small = Image.new('RGB', (64, 64)); pix = small.load()
    inner, outer = style.MAROON_GLOW, style.MAROON_OUT
    for j in range(64):
        for i in range(64):
            d = min(1, (((i - 32) / 32 / .85) ** 2 + ((j - 64 * .45) / 32 / .95) ** 2) ** .5)
            pix[i, j] = tuple(round(a + (b - a) * d) for a, b in zip(inner, outer))
    img = small.resize((W, H), Image.BICUBIC)
    noise = Image.effect_noise((round(W / 2 / SCALE), round(H / 2 / SCALE)), 10).resize((W, H)).convert('L')     # faint paper grain, stops banding
    img = Image.composite(Image.new('RGB', (W, H), (0, 0, 0)), img, noise.point(lambda v: max(0, v - 118) // 3))
    m = Image.new('L', (78, 36), 0); p = m.load()
    for j in range(36):
        for i in range(78):
            dd = (((i - 38.5) / 39) ** 2 + ((j - 17.5) / 18) ** 2) ** .5
            p[i, j] = int(140 * max(0, dd - .7) / .6)
    img.paste(Image.new('RGB', (W, H), (0, 0, 0)), (0, 0), m.resize((W, H), Image.BICUBIC))
    return jali_edge(warm_glow(img))


def warm_glow(img):
    """Soft lamp light from above the title, and a fainter warmth along the bottom."""
    sw, sh = W // 8, H // 8
    yy, xx = np.mgrid[0:sh, 0:sw]
    top = np.clip(1 - np.hypot((xx - sw / 2) / (sw * .42), (yy - sh * .06) / (sh * .42)), 0, 1) ** 1.6
    bottom = np.clip(1 - np.hypot((xx - sw / 2) / (sw * .55), (yy - sh * 1.02) / (sh * .30)), 0, 1) ** 1.6 * .45
    light = np.array(style.LAMP) * np.clip(top + bottom, 0, 1)[..., None] * GLOW
    return ImageChops.add(img, Image.fromarray(light.astype('uint8')).resize((W, H), Image.BICUBIC))


def jali_edge(img, R=54):
    """The four petal lattice of a carved mandir jali (overlapping circles), faint and only near the edges."""
    k, R = 2, round(px(R))
    m = Image.new('L', (W * k, H * k), 0); d = ImageDraw.Draw(m)
    for cy in range(-R, H + R, R):
        for cx in range(-R, W + R, R):
            d.ellipse(((cx - R) * k, (cy - R) * k, (cx + R) * k, (cy + R) * k), outline=255, width=max(1, round(px(3))))
    xs = np.minimum(np.arange(W), W - 1 - np.arange(W)); ys = np.minimum(np.arange(H), H - 1 - np.arange(H))
    fade = np.clip(1 - np.minimum(xs[None, :], ys[:, None]) / px(190), 0, 1) ** 1.3          # gone before the photos
    mask = ImageChops.multiply(m.resize((W, H), Image.LANCZOS), Image.fromarray((fade * 255 * JALI).astype('uint8')))
    img.paste(Image.new('RGB', (W, H), style.JALI_COLOUR), (0, 0), mask)
    return img


NAME = r"(?:(?:H\.?\s?H\.?|Param Pujya|P\.?\s?P\.?)\s+)?(?:Pramukh Swami(?: Maharaj)?|Mahant Swami(?: Maharaj)?|Swamishri|Bapa)"


OTHERS = r"(?:(?:Pujya|Sadguru|Shri|Param Pujya)\s+)*[A-Z][\w\-]*(?:\s+[A-Z][\w\-]*)*(?:\s+Swami)?|(?i:(?:Senior\s+)?(?:swamis|sadhus|devotees|bhaktas|children|youths|kishores|students|volunteers|karyakars|sadhaks)(?:,? (?:and|parshads|sadhaks|swamis|devotees|bhaktas)+)*)(?:\s+from\s+[\w ,]+?)?|An?\s+\w+(?:\s+from\s+[\w ,]+?)?"
ABOUT_BAPA = [   # captions about someone else and Bapa, turned round so they say what Bapa does
    (rf"^({OTHERS}) (?:honou?rs?|garlands?) Swamishri(?: with (?:a|an) ([\w ,\-]+))?$", lambda m: f"Receives {('a ' + m.group(2)) if m.group(2) else 'a garland'} from {lower_group(m.group(1))}"),
    (rf"^({OTHERS}) (?:greets?|welcomes?) Swamishri.*$", lambda m: f"Greets {lower_group(m.group(1))}"),
    (rf"^({OTHERS}) (?:presents?|offers?) (?:a |an )?[\w ,\-]*?(?:and|to) hono?u?rs? Swamishri.*$", lambda m: f"Honoured by {lower_group(m.group(1))}"),
    (rf"^({OTHERS}) hono?u?rs? Swamishri.*$", lambda m: f"Honoured by {lower_group(m.group(1))}"),
    (rf"^({OTHERS}) sings? (thal|kirtans?|dhun|bhajans?)$", lambda m: f"Listens to {lower_group(m.group(1))} sing {m.group(2)}"),
    (rf"^({OTHERS}) (?:offers?|presents?) (?:a |an )?prayers? (?:to|before) Swamishri$", lambda m: f"Listens to a prayer from {lower_group(m.group(1))}"),
    (rf"^({OTHERS}) (?:prays?) before Swamishri$", lambda m: f"Listens to a prayer from {m.group(1)}"),
    (rf"^({OTHERS}) (?:doing|engrossed in|in) (?:the )?(?:unique )?(?:darshan of Swamishri|Swamishri's (?:puja )?darshan|Swamishri's puja)$", lambda m: f"Gives darshan to {lower_group(m.group(1))}"),
    (rf"^({OTHERS}) recites? (.+?) (?:before|in) Swamishri(?:'s [\w ]+)?$", lambda m: f"Listens to {lower_group(m.group(1))} recite {m.group(2)}"),
    (rf"^({OTHERS}) sings? (.+?) (?:before|in) Swamishri(?:'s [\w ]+)?$", lambda m: f"Listens to {lower_group(m.group(1))} sing {m.group(2)}"),
    (rf"^({OTHERS}) (plays?|sings?|swings?) (.+?) with Swamishri$", lambda m: f"{re.sub('s$', '', m.group(2)).capitalize()}s {m.group(3)} with {m.group(1)}"),
    (rf"^({OTHERS}) (?:performs?|presents?|recites?|sings?) (.+?) (?:before|in) Swamishri(?:'s [\w ]+)?$", lambda m: f"Watches {lower_group(m.group(1))} perform {m.group(2)}"),
]


def lower_group(g):
    """'Swamis' or 'A devotee' read in lower case mid sentence; names ('Pujya Kothari Swami') stay as they are."""
    return g[0].lower() + g[1:] if re.match(r'(?i)(senior |an? )?(swamis|sadhus|devotees|bhaktas|children|youths|kishores|students|volunteers|karyakars|sadhaks|devotee|bhakta|youth|child|swami|sadhak)\b', g) else g


def about_bapa(c):
    """'Pujya Kothari Swami plays dandiya with Swamishri' becomes 'Plays dandiya with Pujya Kothari Swami'."""
    for pat, fix in ABOUT_BAPA:
        m = re.match(pat, c)
        if m:
            return fix(m)
    return c


def bapa_is_subject(c):
    """False when the caption is about someone else ('Swamis sing kirtans in Swamishri's puja')."""
    c = about_bapa(re.sub(r'\s+', ' ', c or '').strip())
    return not re.search(r"\bSwamishri\b|Bapa\b", c) or bool(re.match(rf'^{NAME}', c)) or c[:1].islower()


def shorter_versions(text):
    """Ever shorter readings of a caption, cut at a natural break: 'Inaugurates DVD of Mystic India movie including ...'
    gives 'Inaugurates DVD of Mystic India movie', then 'Inaugurates DVD'."""
    t = re.sub(r'\s*\([^)]*\)', '', text)
    cuts = sorted({m.start() for m in re.finditer(
        r",| - | in the | in | at | during | for | including | titled | about | to be | after | before | on his | as | while | from | by | of the | of | "
        r"with | on the | on | to the | to | and | that | who | which | where | via | through | along | near | under | inside | outside | towards | into | '", t)}, reverse=True)
    out = [t] if t != text else []
    for i in cuts:
        cand = t[:i].rstrip(" ,;:-")
        nxt = t[i:].lstrip(" ,;:-").split(' ', 1)[0].lower()
        if (nxt == 'of' and re.search(r'\b(the|a|an|his|her)\s+\S+$', cand, re.I)) or (nxt == 'by' and re.search(r'ed$', cand)):
            continue   # 'Reads prasangs from the life' (of Gunatitanand Swami), 'a bowl sanctified' (by Bhagwan): not a whole sentence (Darpan, 28 Oct 2026)
        quotes = len(re.findall(r"(?<![A-Za-z])'|'(?![A-Za-z])", cand))
        doubles = len(re.findall(r'"', cand)) + len(re.findall('[\u201c\u201d]', cand))
        if len(cand.split()) >= 2 and quotes % 2 == 0 and doubles % 2 == 0 and cand.split()[-1].lower() not in SHORT_END and cand not in out:
            out.append(cand)
    return out


SHORT_END = {'the', 'a', 'an', 'of', 'and', 'to', 'with', 'his', 'her', 'their', 'on', 'in', 'at', 'for', 'by', 'from', 'that', 'two', 'new',
             'who', 'which', 'where', 'via', 'as', 'while', 'during', 'before', 'after', 'is', 'are', 'was', 'other', 'various', 'some'}
MONTH = r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?'
JUNK = re.compile(r'click here|to view|please|https?:|read more|watch (the )?video|\bvideo\b.*\bhere\b', re.I)
SHORT_WORDS = [   # a few long phrases said shorter in the website's own words, so a caption fits without trailing off
    (r'\bvideo conference\b', 'video'), (r'\bBAPS Shri Swaminarayan Mandir(s?)\b', r'mandir\1'), (r'\bShri Swaminarayan Mandir\b', 'mandir'),
    (r'\bmurti-pratishtha (?:ceremony|rituals?)\b', 'murti-pratishtha'),
]


def tidy(c):
    """Small clean ups of the website's caption: the date (it is always this day), 'the the', Mr and Mrs."""
    # Darpan, 28 Oct 2026 ('Chopda Puja28 October 2008 - Bapa blesses the bhaktas': why does it keep happening?): the
    # website's captions carry album headings, dates, file names, links and loose marks; none of it goes on a card
    full = rf'\d{{1,2}}(?:st|nd|rd|th)?(?: {MONTH})?,? (?:to|-|\u2013) \d{{1,2}}(?:st|nd|rd|th)? {MONTH},? \d{{4}}|\d{{1,2}}(?:st|nd|rd|th)? {MONTH},? \d{{4}}|{MONTH},? \d{{4}}'
    c = re.sub(r'\.?[a-z]?\d+-\d+[a-z]*\.jpe?g\b|\s*(?-i:For more \w+|See gallery here).*$', '', c, flags=re.I)        # '...flower of Thakorji138-17af.jpg'
    c = re.sub(r"\s*\(?['\"]?(?:https?://|www\.)[^\s'\")]+['\"]?\)?|\s*\((?:https?://)?[\w.-]+\.\w+/[^)\s]*\)", '', c)   # 'New Delhi www.akshardham.com', '(instagram.com/baps)'
    head = re.match(rf'^\s*[A-Za-z]*\s*(?:{full}|\d{{1,2}} (?:to|-|\u2013) \d{{1,2}} {MONTH})\s*(?:,\s*[A-Za-z]+(?:-\d+)?)?\s*,?\s*', c)    # 'Amdavad15 September to 1 October 2008Divine Moods -'
    if head:
        c = c[head.end():] if re.search(r'[a-z]', c[head.end():]) else ''
    c = re.sub(rf'(?<=[a-z])\s*(?:{full})\s*[-\u2013\u2014:]\s*', ': ', c)   # 'Chopda Puja28 October 2008 - Bapa blesses the bhaktas'
    c = re.sub(rf'\s*\((?:{full})\)(?=\w)', ': ', c)                                              # '...Swaminarayan (3 April 2004)Bhagwan...'
    c = re.sub(rf'\s*\((?:{full})\)|,\s*(?:{full})\s*(?=,|$)', '', c)                           # a date as an aside; 'on 21 June 1970' in a sentence stays
    c = re.sub(r'(?:,|(?<=\bUK)|(?<=\bUSA)|(?<=\bIndia))\s*(?:19|20)\d\d\s*$', '', c)                                                  # 'In Varkheda, 1982'
    c = re.sub(r',\s*(?:19|20)\d\d\s*,', ',', c)                                                 # 'during a home-visit, 1976, Mohadi'
    c = re.sub(r'^\s*(?:[A-Za-z]\)|[-\u2013\u2014.,;:\u2026]+|\.\.\.)\s*', '', c)                              # 'c) Bhagwan...', '. pujan of...', '... performs arti'
    c = re.sub(r'\s*(?:\.\.\.+|\u2026)\s*(?=["\'\u2019\u201d]?\s*$)|\s*(?:\.\.\.+|\u2026)\s*(?=["\'\u2019\u201d])', '', c)   # a trailing '...'
    c = re.sub(r'\s*(?:\.\.\.+|\u2026)\s*', ', ', c)                                          # '... in dhyan, ...' in the middle
    c = re.sub(r'[\[\]|]', '', c)                                                              # '[At the time of your passing away,]'
    while c.count('(') > c.count(')'):
        c = c[:c.rfind('(')]                                                                   # 'To mark the Hindu New Year (Kartik sud 1'
    for q in ('"', '\u201c'):
        if c.count(q) % 2 if q == '"' else c.count('\u201c') != c.count('\u201d'):
            c = c.replace('\u201c', '').replace('\u201d', '') if q != '"' else c.replace('"', '')   # 'Greets bhaktas with "Jai Swaminarayan'
    c = re.sub(r'(?:\s*[-\u2013\u2014,;:]\s*)+$', '', c)                                       # 'Divine Moods -'
    c = re.sub(rf'[\s,]*(?:on |dated )?\b\d{{1,2}}(?:st|nd|rd|th)? {MONTH}(?: \d{{4}})?\s*$', '', c)   # 'Doing mala, 18 Oct 2016'
    c = re.sub(rf'[\s,]*(?:on |dated )?\b{MONTH} \d{{1,2}}(?:st|nd|rd|th)?(?:,? \d{{4}})?\s*$', '', c)   # 'on October 18, 2016'
    c = re.sub(r'\b(the|a|an|of|to|in|on|and|for|at|with|by|from|his|is|was) \1\b', r'\1', c, flags=re.I)
    c = re.sub(r'\b(Swami|Maharaj|Swamishri) \1\b', r'\1', c)                                  # 'Aksharvatsal Swami Swami addresses the assembly'
    c = re.sub(r'\s+\S*\bf\.jpe?g\b', '', c, flags=re.I)                                         # 'during his morning pooja orlandojune29005-f.jpg'
    c = re.sub(r'\s+\.\.?(?=\s|$)|(?<=\w)\.\.+$', '', c)                                           # 'prays to the deities ..', 'speech of a child .', 'pass..'
    c = re.sub(r'^(?:(?:and|then|thereafter|finally),?\s+)+(?=[a-z])', '', c, flags=re.I)          # 'then blesses the assembly'
    c = re.sub(r'^((?:Swamishri|Bapa)\s+)(?:(?:and )?(?:then|thereafter|finally),?\s+)+(?=[a-z]+s\b)', r'\1', c)   # 'Swamishri then performs the murti pratishtha'
    c = re.sub(r'\b(?:Mr|Mrs|Ms|Dr)\.? (?=[A-Z])', '', c)
    c = re.sub(r'\b([Dd])evotee(s?)\b', lambda m: ('B' if m.group(1) == 'D' else 'b') + 'hakta' + m.group(2), c)   # satsang word (Darpan, 18 Oct 2026)
    c = re.sub(r', (?:Shri|Smt\.?|Dr\.?|Mr\.?|Mrs\.?) [^,]+(?:, [^,]+)*,', '', c)   # 'Bapa and sponsors, Shri Mayurbhai and Shri Nimeshbhai, cut the ribbon'
    if JUNK.search(c):   # website link text that was crawled as a caption
        return ''
    c = re.sub(r'\b(a) (?=[aeiouAEIOU])', r'\1n ', c)                                           # 'in a illustrious mood'
    c = re.sub(r'\b(an) (?=[^aeiouAEIOU\W])', 'a ', c)
    c = re.sub(r"^(['\u2018\u201c].+?['\u2019\u201d])\s*[-\u2013\u2014:]\s*(?:Param Pujya |Pujya |HH )?(?:Pramukh|Mahant) Swami(?: Maharaj)?\s*$", r'\1', c)   # a quote of his: the card is already his
    c = re.sub(r'\s+([,;:])\s*', r'\1 ', c)   # 'Sharad Purnima ,Chants dhun'
    c = re.sub(rf'(?<=[a-z])\s*\d{{1,2}} {MONTH} \d{{4}}\s*[-\u2013\u2014]\s*', ': ', c)   # 'Chopda Puja28 October 2008 - Bapa blesses the bhaktas'
    c = re.sub(r"(['\u2019])['\u2019]+", r'\1', c)   # "bhajan, 'Taro Chatak rangilo''" (Darpan, 28 Oct 2026)
    return re.sub(r'\s+', ' ', c).strip(' ,;:')


ING = {'performing': 'Performs', 'blessing': 'Blesses', 'greeting': 'Greets', 'reading': 'Reads', 'writing': 'Writes', 'playing': 'Plays',
       'singing': 'Sings', 'offering': 'Offers', 'listening': 'Listens', 'watching': 'Watches', 'meeting': 'Meets', 'inaugurating': 'Inaugurates',
       'sanctifying': 'Sanctifies', 'meditating': 'Meditates', 'walking': 'Walks', 'arriving': 'Arrives', 'departing': 'Departs', 'giving': 'Gives',
       'receiving': 'Receives', 'showering': 'Showers', 'applying': 'Applies', 'lighting': 'Lights', 'explaining': 'Explains', 'discoursing': 'Discourses',
       'talking': 'Talks', 'speaking': 'Speaks', 'addressing': 'Addresses', 'enjoying': 'Enjoys', 'observing': 'Observes', 'engaged': 'Engaged'}
DARSHAN = 'Darshan'   # the caption when the website gives only his name ('Param Pujya Mahant Swami Maharaj')
CAPTIONS = 'all'      # 'all': every card captioned; 'special': only one-off moments, no 'In a divine mood'; 'none': no captions (mockups, 20 Oct 2026)


def shown_caption(x):
    """The caption that goes under the card, or '' when the mode leaves this card uncaptioned."""
    c = caption(x)
    if CAPTIONS == 'none' or (CAPTIONS == 'special' and (c == DARSHAN or x.get('crop') == 'close' or not is_special(c))):
        return ''
    return c


EVERYDAY = re.compile(   # the everyday lines that say nothing about that particular day, left off in 'special' mode
    r"mood|divine|jovial|^darshan$|^bless\w*( (all|everyone|bhaktas|sadhus|the assembly|after the \w+))?$|"
    r"^during (the |his )?(morning |evening |daily )?(assembly|arti|puja|sabha|satsang sabha)$|^performs (the |his )?(morning |evening |daily )?(arti|puja)$|"
    r"^(meditates|engrossed|seated) in (his )?(daily |morning )?puja|sadhana mantra|daily prayer|^(does|doing|turns the) mala|^bids jai swaminarayan|"
    r"^greets (all|everyone|bhaktas|sadhus)$|folded hands|^observes prasad$|^engaged in (letter-writing|darshan|thought)|^(reads|reading) the shikshapatri|"
    r"^in thought|^seated$|^(has|having) (lunch|dinner|breakfast|his meal)$|^arrives|^departs|^listens attentively$|"
    r"^(honou?rs|honou?red|garlands|welcomes|meets|greets|receives|is honou?red|accepts|bless\w*)\b|with a (shawl|garland)|^honou?red", re.I)   # honouring, meeting or blessing someone is not special (Darpan, 20 Oct 2026)
# who a guest is, after 'Bapa with', 'in conversation with', 'talks with' (Darpan, 16 Nov 2026)
_WHO = (r"(?:Shri|Smt|Dr|Mr|Mrs|Ms|Prof|Sir|Lady|H\.?\s?E\.?|Hon\w*)\b(?!\.? (?:Harikrishna|Ghanshyam|Gunatitanand|Akshar|Gopalanand|Thakorji|Nilkanth|Radha|Lakshmi|Ganesh|Hanuman|Sahajanand|Bhagatji|Shastriji|Yogiji|Swaminarayan|Guru Parampara))|"
        r"(?:Vice[- ])?President\b|(?:Deputy )?(?:Prime|Chief) Minister|Governor|Minister|Mayor|Ambassador|Consul|Senator|Congress\w*|"
        r"dignitar\w*|guests?\b|visitors?\b|industrialists?|officials?\b|leaders?\b|delegat\w*|trustees|donors|well-?wishers|businessm[ae]n")
_GROUP = r"(?:(?:leading|local|senior|prominent|eminent|tribal|elderly|the)\s+)+(?:\w+\s+)?(?:bhaktas|devotees|families)|(?:bhaktas|devotees|families)\b(?! of)"
GUEST = re.compile(r"(?i:^(honou?rs|honou?red|garlands|welcomes|meets|receives|is honou?red|accepts)\b|with a (shawl|garland)|"
                   r"\bmeets?\b|\bmeeting\b|calls on|courtesy (call|visit))|"   # Darpan, 24 Oct 2026: 'Pujya Devprasadji Maharaj meets Bapa' too, wherever the word comes
                   r"^Blesses (?:Shri |Smt\.? |Dr\.? |Mr\.? |Mrs\.? |H\.?E\.? )?[A-Z][a-z]+(?:bhai|ben|ji| [A-Z][a-z]+)|"
                   # Darpan, 16 Nov 2026 ('meeting people photos still show up'): the other ways a caption tells of meeting or
                   # honouring someone. 'Bapa with Shri Vijaybhai Rupani', 'In conversation with Shri ...', 'Bapa with the leading
                   # local bhaktas', 'Sadhus garland Bapa', 'Is garlanded', 'honored with a garland', 'a memento to a honored guest'.
                   # Never a murti ('Bapa with Shri Harikrishna Maharaj') and never his own sadhus ('In conversation with sadhus').
                   rf"(?i:^(?:Bapa )?(?:along )?with (?:the |his |a |an )?(?:{_WHO}|{_GROUP})|"
                   rf"\b(?:in |during (?:a |the )?)?conversation with (?:the |a |an )?(?:{_WHO})|"
                   rf"\b(?:talks|talking|converses|conversing|chats|chatting|speaks|speaking|interacts|interacting|discusses|discussing) with (?:the |a |an )?(?:{_WHO})|"
                   rf"^(?:{_WHO})\b.*\b(?:with|meets?|honou?rs?|garlands?) Bapa\b|"
                   r"\b(?:garlands?|garlanded|honou?rs?|felicitates?) Bapa\b|\bis garlanded\b|\b(?:offers?|presents?|offered|presented) (?:a |the )?(?:garland|shawl)s? to Bapa\b|"
                   r"\bhonou?red (?:with|by)\b|\bwelcomed and honou?red\b|\bhonou?red guests?\b|\bguests? honou?r|"
                   r"\b(?:presents?|presented|gives|gave) (?:a |the )?(?:photo |special )?(?:memento|momento)|"
                   r"\bwelcomed by (?:the )?(?:dignitar|guests|leaders|officials)|\barrives? for Bapa's darshan|"
                   r"\breceives (?:the )?(?:Shri|Smt|Pujya|Dr|Mr|Mrs|H\.?\s?E\.?|guests?|dignitar))")   # 'Blesses Shri Yashwantbhai Shah': a named guest   # guest photos lose when every year is a close up


# Darpan, 24 Oct 2026: "i dont like 'meeting other people' unless they are 'western' person, as bapa meets people all the time".
# A western guest is told by a title or a country (Mayor, Congressman, Mr Paul Mashatile, Australian Prime Minister), and never
# when the guest has an Indian name or post (Shri, Pujya, bhai, 'Consul General of India').
WESTERN = re.compile(r"\b(Mr|Mrs|Ms|Miss|Sir|Lady|Baroness|Baron|Rabbi|Rev|Reverend|Father|Bishop|Archbishop|Cardinal|Pope|Imam|Mayor|"
                     r"Senator|Congress(?:man|woman)|Ambassador|Consul|Councillor|Council\s?member|Sheriff|Prince|Princess|King|Queen|"
                     r"MP|MLA|Hon|Rt|Lord(?! (?:Swaminarayan|Harikrishna|Krishna|Rama?|Shiva|Ganesh|Hanuman))|"
                     r"American|British|English|Canadian|Australian|Israeli|European|French|German|Italian|Dutch|Swiss|Irish|Scottish|Welsh|Christian|Jewish|"
                     r"U\.?S\.? (?:Senator|Congress\w*)|(?:Prime Minister|President|Premier) of [A-Z]\w*)\b")
INDIAN = re.compile(r"\b(Shri|Smt|Pujya|P\.P\.|Sant|Swami\w*|Maharaj|Bapu|Muni|Mufti|Mahant|Acharya|Guru|Sadhus?|Kothari|"
                    r"of India|Indian|India's|Gujarat|Patel|Shah|Desai|Mehta|Kumar|Singh|Sharma|Kapoor|Joshi|Trivedi|Pandya|Amin|Modi|Gandhi|Nagarpalika|Panchayat|Samaj|Mandal|Sangh|Sabha)\b|"
                    r"\w+(bhai|ben|ji|das|lal|chand|nath|prasad|anand|aran)\b", re.I)


def western(c):
    """True when the caption is about meeting or honouring a western guest, which stays special (Darpan, 24 Oct 2026)."""
    c = re.sub(r'\s+', ' ', c or '').strip()
    return bool(GUEST.search(re.sub(NAME, 'Bapa', c)) and WESTERN.search(c) and not INDIAN.search(re.sub(NAME, '', re.sub(r'\bBapa\b', '', c))))


def summarise(c):
    """The same caption in fewer words: 'Discourses with sadhus via video conference' becomes 'Discourses with sadhus via video'."""
    for pat, rep in SHORT_WORDS:
        c = re.sub(pat, rep, c)
    return c


def range_title(c):
    """An album's own heading that baps.org lists as a photo's caption ('Gondal 22 to 24 October 2007 -',
    'Bochasan21 to 29 July 2009 -', '1 to 9 November 2004 -'): returns its place ('' when it has none), or None
    for a real caption. Darpan, 22 Oct 2026: 'Gondal 22 to 24 October 2007 -' showed under a card saying MUMBAI."""
    m = re.fullmatch(rf'\s*([A-Za-z][A-Za-z .]*?)?\s*\d{{1,2}}(?:st|nd|rd|th)?(?: {MONTH})? (?:to|-|–) \d{{1,2}}(?:st|nd|rd|th)? {MONTH},? \d{{4}}\s*[-–]?\s*', c or '')
    return (m.group(1) or '').strip() if m else None


GURU_CHANGE = datetime.date(2016, 8, 13)   # Bapa is Pramukh Swami Maharaj before this day, Mahant Swami Maharaj from it
TITLE = r"(?:(?:H\.?\s?H\.?|Param Pujya|Pujya|P\.?\s?P\.?)\s+)?"
NOT_HIM = r"(?<!Brahmaswarup )(?<!Brahmswarup )(?<!Shri )(?<!guru )(?<!Guru )(?<!Yugpurush )(?<!['‘\"])"   # 'Brahmaswarup Pramukh Swami Maharaj', 'Pujya Mahant Swami': named as someone in the photo
NOT_A_PLACE = r"(?!(?: Maharaj)? (?:Auditorium|Smruti|Vidya|Marg|Dwar|Computer|Nagar|Hall|Hospital|School|Institute|Janma|Janmotsav|Shatabdi|Centenary|Mahotsav|Jayanti|Road|Chowk|Gate|Vimalanandji)\b)(?!(?: Maharaj)?'s (?:Janma|Janmotsav|Shatabdi|Smruti)\b)"


def bapa_name(x):
    """The names that mean the Bapa of this card: 'Swamishri' always, and the guru of the photo's own day. The other guru
    keeps his name: on a 2019 card 'Swamishri engrossed in darshan of Brahmaswarup Pramukh Swami Maharaj' is Mahant Swami
    Maharaj before Pramukh Swami Maharaj's murti, and on a 2006 card 'Swamishri with Pujya Mahant Swami' is two people.
    Calling every one of those 'Bapa' gave 'Bapa with Pujya Bapa' (found 14 Nov 2026, after 'Bapa with Bapa' went out)."""
    try:
        when = datetime.date.fromisoformat((x.get('d') or '')[:10])
    except ValueError:
        when = datetime.date(x['y'], 7, 1) if x.get('y') else None
    if when is None:
        own = r"Pramukh Swami(?: Maharaj)?|Mahant Swami(?: Maharaj)?|"
    elif when < GURU_CHANGE:
        own = r"Pramukh Swami(?: Maharaj)?|"
    else:
        own = r"Mahant Swami(?: Maharaj)?|"
    return rf"{NOT_HIM}{TITLE}(?:{own}Swamishri|Bapa){NOT_A_PLACE}"


CAPTION_FAULTS = [   # words that must never reach a card (Darpan, 14 Nov 2026: 'Bapa with Bapa after their performance'. 'Not checking are you?')
    (r"^Bapa,? (?:with|and|along with|together with|before|meets?|greets?|blesses|honou?rs?|garlands?|doing darshan of) (?:\w+ )?Bapa\b(?! \w+s\b)", 'Bapa with himself'),
    (r"\bBapa(?:'s)? Bapa\b", 'Bapa twice in a row'),
    (r"\b(?:Brahmaswarup|Brahmswarup|Pragat|Pujya|Sadguru|Shri|guru|Yugpurush) Bapa\b", "another guru's name turned into Bapa"),
    (r"\bBapa(?:'s)? (?:Maharaj|Swami|Auditorium|Smruti Mandir|Vidya Mandir|Marg|Dwar|Nagar|Janma Jayanti|Shatabdi)\b", "a place or festival name turned into Bapa"),
    (r"^Bapa (?:sing|perform|play|present|dance|recite|enact|offer|greet|welcome|honou?r)\b", 'Bapa put in front of what other people do'),
    (r"(?<!['‘\"“])\bSwamishri\b(?! -)", 'Swamishri left in the words'),
    (r"^[a-z,;:.)\-]", 'starts part way through a sentence'),
    (r"^\.\.|\.\.$|^…|\.jpe?g\b|https?:|www\.|\(\s*\)|\s[,;:.](?:\s|$)|�", 'loose marks from the website'),
    (r"\b(the|a|an|of|to|in|on|and|for|at|with|by|from|his|is|was|are|were|their|this|it|as|be|has|have|Bapa|Swami|Maharaj) \1\b", 'the same word twice in a row'),
    (r"^(?:And|Of|But|Or) ", 'starts with a joining word'),
]
HELD_BACK = {}   # website caption -> why its own words were not used, printed at the end of a run


def caption_fault(c):
    """Why these words must not go on a card, or '' when they read as a caption."""
    for pat, why in CAPTION_FAULTS:
        if re.search(pat, c or ''):
            return why
    return ''


def caption(x):
    """The caption without the name repeated on every card: 'Swamishri blesses all' becomes 'Blesses all'.
    Where dropping the name wouldn't read well ('Swamishri's divine gestures', 'Sadhus honour Swamishri'),
    the name becomes 'Bapa'. Words that fail the check (caption_fault) never go on a card: the card says 'Darshan'
    and the run reports them."""
    if x.get('cap'):   # a festival pin's caption (archive/fest), written to be shown as it is
        return x['cap']
    if range_title(x.get('c')) is not None:   # only the album's dates: the card is a darshan
        return DARSHAN
    c = tidy(re.sub(r'\s+', ' ', x.get('c') or '').strip())
    him = bapa_name(x)
    if not c or re.fullmatch(rf'(?:Pujya |Shri )?{him}(?: Maharaj)?', c):
        return DARSHAN if x.get('c') else ''
    c = about_bapa(c)
    m = re.match(rf'^{him}[\s,]+(.+)$', c)
    if m and not re.match(r"(and|with|along|together|'s|’s)\b", m.group(1), re.I):
        c = m.group(1)[0].upper() + m.group(1)[1:]
    c = re.sub(him, 'Bapa', c)
    w = c.split(' ', 1)
    if w[0].lower() in ING and len(w) > 1:   # 'Performing sanctifying rituals' reads like the other cards: 'Performs sanctifying rituals'
        c = ING[w[0].lower()] + ' ' + w[1]
    c = re.sub(r'^(?:\(?[A-Za-z]\)|[-–—,;:]+)\s*', '', c.rstrip(' ,;:-–—'))   # 'Swamishri - forever relaxed', 'c) Bhagwan...'
    c = c[:1].upper() + c[1:]
    why = caption_fault(c)
    if why:
        if x.get('c') not in HELD_BACK:
            HELD_BACK[x.get('c')] = why
            print(f"  caption check: '{x.get('c')}' would read '{c}' ({why}); the card says {DARSHAN}")
        return DARSHAN
    return c


# Darpan, 26 Oct 2026: a card said INDIA (a 2012 Ahmedabad album whose caption named 'Vavli, India'). A card's place is
# always a town, never a country, a region, a date or a page heading; when a photo has no town, the nearest day of the
# same year that has one says where Bapa was.
COUNTRIES = {'india', 'uk', 'usa', 'us', 'united kingdom', 'united states', 'england', 'europe', 'uk & europe', 'africa',
             'east africa', 'kenya', 'tanzania', 'uganda', 'south africa', 'zambia', 'malawi', 'zimbabwe', 'botswana',
             'canada', 'australia', 'new zealand', 'uae', 'france', 'china', 'thailand', 'indonesia', 'israel', 'gujarat',
             'north america', 'fiji', 'mauritius', 'belgium', 'germany', 'portugal', 'italy', 'switzerland', 'netherlands'}


def is_town(t):
    t = re.sub(r'\s*\(.*?\)', '', t or '').strip()
    return bool(t) and t.lower() not in COUNTRIES and not re.fullmatch(r'[A-Z]{2}', t) and not re.search(r'\d|Vicharan|Maharaj', t)


def on_tour(p):
    """A tour page's whole list of towns ('Gondal, Dholka, Limbdi, Bochasan'): the photo's caption named none of them."""
    return sum(1 for t in (p or '').split(',') if is_town(t)) > 2


def town_of(p):
    """'Ahmedabad, India' -> 'Ahmedabad', '2004, London' -> 'London', 'India' -> ''.
    A whole tour ('Gondal, Dholka, Limbdi, Bochasan') -> '' (Darpan, 25 Nov 2026: its first town is not where the photo is
    from; 2001 Dholka and Bochasan photos said GONDAL). The card then shows no town rather than a wrong one."""
    if on_tour(p):
        return ''
    return next((re.sub(r'\s*\(.*?\)', '', t).strip() for t in (p or '').split(',') if is_town(t)), '')


def place(x):
    where = range_title(x.get('c'))
    if where and is_town(where):   # the album's heading says which of the day's places the photo is from ('Mumbai, Gondal' -> Gondal)
        return where
    return town_of(x.get('p'))


def nearby_town(y, when, reach=3):   # Darpan, 3 Nov 2026: only 3 days before or after the actual day (was 10)
    """Where Bapa was on the nearest day of year y to `when` (a date) that names a town: the vicharan pages, then the
    day lists, a day before and a day after, then two, and so on."""
    for k in range(1, reach + 1):
        for d in (when - datetime.timedelta(days=k), when + datetime.timedelta(days=k)):
            if d.year != y:
                continue
            mmdd = f'{d:%m-%d}'
            path = os.path.join(HERE, 'archive', 'vicharan', mmdd + '.txt')
            if os.path.exists(path):
                for line in open(path, encoding='utf-8'):
                    if line.startswith(f'#{y} '):
                        where, _, on = line.rstrip('\n').partition('|')[2].partition('|')
                        if not on and town_of(where):   # a nearby day's own album, not a photo borrowed from another day
                            return town_of(where)
            path = os.path.join(LISTS, mmdd + '.json')
            if os.path.exists(path):
                for x in json.load(open(path, encoding='utf-8')):
                    if x.get('y') == y and town_of(x.get('p')):
                        return town_of(x.get('p'))
    return ''


def settle_places(items, mmdd):
    """A photo whose place is only a country (or nothing) takes the town of the nearest day that has one."""
    found = {}
    for x in items:
        if place(x) or on_tour(x.get('p')):   # a tour photo whose caption names no town: no town is better than a nearby day's guess
            continue
        try:
            when = datetime.date.fromisoformat((x.get('d') or '')[:10])
        except ValueError:
            when = datetime.date(x['y'], *map(int, mmdd.split('-')))
        key = (x['y'], when)
        if key not in found:
            found[key] = nearby_town(x['y'], when)
        if found[key]:
            x['p'] = found[key] + ', ' + (x.get('p') or '')


def wrap(d, text, f, maxw, lines, shorten=True, min_words=0):
    """Up to `lines` lines no wider than maxw; whatever doesn't fit ends in an ellipsis.
    min_words: a natural cut that leaves fewer words than this is not used (so 'Sanctifies water' never stands for a sentence)."""
    words, out = text.split(), []
    while words and len(out) < lines:
        line = words.pop(0)
        if '-' in line[1:-1] and d.textlength(line, font=f) > maxw:   # 'mantra-pushpanjali' breaks after its hyphen
            head, _, tail = line.rpartition('-')
            while '-' in head[1:] and d.textlength(head + '-', font=f) > maxw:
                head, _, more = head.rpartition('-'); tail = more + '-' + tail
            line = head + '-'; words.insert(0, tail)
        while words and d.textlength(line + ' ' + words[0], font=f) <= maxw:
            line += ' ' + words.pop(0)
        out.append(line)
    cut = bool(words) or any(d.textlength(l, font=f) > maxw for l in out)
    if cut and shorten:   # say less rather than trail off: say it shorter, or cut the caption at a natural break so it fits
        short = summarise(text)
        for t in ([short] if short != text else []) + shorter_versions(short):
            if len(t.split()) < min_words:
                continue
            fits = wrap(d, t, f, maxw, lines, shorten=False)
            if not fits[-1].endswith('…'):
                return fits
    if cut and out:
        last = out[-1]
        while last and d.textlength(last + '…', font=f) > maxw:
            last = last[:-1]
        out[-1] = last.rstrip(' ,;:') + '…'
    return out


CAPTION_IVORY, CAPTION_GOLD = style.IVORY_TEXT, style.CREAM


class Card:
    """Ivory polaroid: thin border, nearly square photo, year and place in the bottom band.
    style: None (live look), 'B' caption on a soft band over the photo, 'C' year and caption in the band,
    'D' a small number on the photo for the caption list underneath ('A' draws its caption outside the card)."""
    def __init__(self, pw, aspect=1.08, band=.32, style=None):
        self.PW, self.PH = round(pw), round(pw * aspect)
        self.B, self.BB = max(6, round(pw * .045)), round(pw * band)
        self.CW, self.CH = self.PW + 2 * self.B, self.PH + self.B + self.BB
        self.style = style

    def make(self, x, num=None):
        PW, PH, B, BB, CW, CH = self.PW, self.PH, self.B, self.BB, self.CW, self.CH
        card = Image.new('RGBA', (CW, CH)); d = ImageDraw.Draw(card)
        for j in range(CH):
            t = j / CH
            d.line((0, j, CW, j), fill=tuple(round(a + (b - a) * t) for a, b in zip(IVORY_TOP, IVORY_BOTTOM)) + (255,))
        d.rectangle((0, 0, CW - 1, CH - 1), outline=IVORY_EDGE, width=max(1, round(SCALE)))
        card.paste(crop_to(x['im'], x['face'], PW, PH, x.get('crop', 'frame')), (B, B))
        if self.style == 'B' and caption(x):
            self.soft_band(card, caption(x))
        if self.style == 'D' and num is not None:
            r = PW * .085; cx, cy = B + r + PW * .035, B + r + PW * .035
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(96, 20, 32), outline=style.FOOTER_GOLD, width=max(1, round(PW * .008)))
            nf = garamond(r * 1.25, 700)
            d.text((cx, cy + r * .06), str(num), font=nf, fill=GOLD, anchor='mm')
        d.rectangle((B - 1, B - 1, B + PW, B + PH), outline=(150, 130, 100), width=max(1, round(SCALE)))
        if self.style == 'C':
            return self.year_and_caption(card, d, x)
        if self.style == 'E':
            return self.year_caption_place(card, d, x)
        if self.style == 'G':
            return self.quote_then_year(card, d, x)
        yf, yt = garamond(PW * .16, 600), str(x['y'])
        pl = place(x).upper()
        size, track = PW * .08, PW * .014
        while size > PW * .04 and spaced(d, pl, arimo_bold(size), track) > CW - 2 * B - 4:
            size -= 1
        pf = arimo_bold(size)
        yb = d.textbbox((0, 0), yt, font=yf, anchor='ls'); ab = d.textbbox((0, 0), 'A', font=pf, anchor='ls')
        yh, ph, gap = -yb[1], (-ab[1]) if pl else 0, PW * .055 if pl else 0
        top = B + PH + (BB - (yh + gap + ph)) / 2 - B * .2
        d.text(((CW - d.textlength(yt, font=yf)) / 2, top + yh), yt, font=yf, fill=YEAR_C2, anchor='ls')
        draw_spaced(d, (CW - spaced(d, pl, pf, track)) / 2, top + yh + gap + ph - pf.getmetrics()[0], pl, pf, track, PLACE_C2)
        return card

    def soft_band(self, card, text):
        """Caption in ivory over a soft dark fade across the bottom of the photo."""
        PW, PH, B = self.PW, self.PH, self.B
        d = ImageDraw.Draw(card); f = garamond(PW * .085, 500)
        lines = wrap(d, text, f, PW * .92, 2)
        lh = PW * .098
        h = round(len(lines) * lh + PW * .16)
        fade = Image.new('RGBA', (PW, h)); fd = ImageDraw.Draw(fade)
        for j in range(h):
            t = j / h
            fd.line((0, j, PW, j), fill=(30, 8, 12, round(205 * min(1, t / .55) ** 1.4)))
        card.alpha_composite(fade, (B, B + PH - h))
        y = B + PH - PW * .045 - (len(lines) - 1) * lh
        for i, line in enumerate(lines):
            d.text((B + PW / 2, y + i * lh), line, font=f, fill=CAPTION_IVORY, anchor='ms')

    def year_and_caption(self, card, d, x):
        """Year, then the caption in the polaroid band (the place when there's no caption)."""
        PW, PH, B, BB, CW = self.PW, self.PH, self.B, self.BB, self.CW
        yf, yt = garamond(PW * .14, 600), str(x['y'])
        cf = garamond(PW * .08, 500); lh = PW * .093
        lines = wrap(d, caption(x) or place(x), cf, CW - 2 * B - PW * .04, 3)
        yh = -d.textbbox((0, 0), yt, font=yf, anchor='ls')[1]
        block = yh + PW * .05 + len(lines) * lh
        top = B + PH + (BB - block) / 2
        d.text((CW / 2, top + yh), yt, font=yf, fill=YEAR_C2, anchor='ms')
        for i, line in enumerate(lines):
            d.text((CW / 2, top + yh + PW * .05 + (i + .8) * lh), line, font=cf, fill=PLACE_C2, anchor='ms')
        return card

    def year_caption_place(self, card, d, x):
        """Style E: year, caption, then the place in small spaced capitals, all in the polaroid band."""
        PW, PH, B, BB, CW = self.PW, self.PH, self.B, self.BB, self.CW
        yf, yt = garamond(PW * .13, 600), str(x['y'])
        cf = garamond(PW * .078, 500); lh = PW * .09
        pf, track = arimo_bold(PW * .05), PW * .012
        pl = place(x).upper()
        lines = wrap(d, caption(x), cf, CW - 2 * B - PW * .04, 2)
        yh = -d.textbbox((0, 0), yt, font=yf, anchor='ls')[1]
        ph = -d.textbbox((0, 0), 'A', font=pf, anchor='ls')[1] if pl else 0
        block = yh + PW * .04 + len(lines) * lh + (PW * .04 + ph if pl else 0)
        top = B + PH + (BB - block) / 2
        d.text((CW / 2, top + yh), yt, font=yf, fill=YEAR_C2, anchor='ms')
        y = top + yh + PW * .04
        for i, line in enumerate(lines):
            d.text((CW / 2, y + (i + .8) * lh), line, font=cf, fill=PLACE_C2, anchor='ms')
        y += len(lines) * lh + PW * .04 + ph
        if pl:
            draw_spaced(d, (CW - spaced(d, pl, pf, track)) / 2, y - pf.getmetrics()[0], pl, pf, track, (150, 96, 80))
        return card

    def quote_then_year(self, card, d, x):
        """Style G: the caption leads, in quotes, with the year and place underneath in small capitals."""
        PW, PH, B, BB, CW = self.PW, self.PH, self.B, self.BB, self.CW
        cf = garamond(PW * .084, 500); lh = PW * .097
        pf, track = arimo_bold(PW * .056), PW * .012
        c = caption(x)
        lines = wrap(d, f'“{c}”' if c else '', cf, CW - 2 * B - PW * .04, 3)
        tag = f'{x["y"]}  ·  {place(x).upper()}' if place(x) else str(x['y'])
        ph = -d.textbbox((0, 0), 'A', font=pf, anchor='ls')[1]
        block = len(lines) * lh + (PW * .05 if lines else 0) + ph
        top = B + PH + (BB - block) / 2
        for i, line in enumerate(lines):
            d.text((CW / 2, top + (i + .8) * lh), line, font=cf, fill=YEAR_C2, anchor='ms')
        y = top + len(lines) * lh + (PW * .05 if lines else 0) + ph
        draw_spaced(d, (CW - spaced(d, tag, pf, track)) / 2, y - pf.getmetrics()[0], tag, pf, track, PLACE_C2)
        return card

    def hang(self, card):
        m, top, bottom = round(px(40)), round(px(48)), round(px(46))
        sh = Image.new('RGBA', (self.CW + 2 * m, self.CH + 2 * m), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rectangle((m, top, self.CW + m, self.CH + bottom), fill=(0, 0, 0, 150))
        sh = sh.filter(ImageFilter.GaussianBlur(px(13))); sh.alpha_composite(card, (m, m))
        return sh


PEG = 'gloss'   # how the pegs on the cord are drawn: round varnished wood (Darpan's choice, 17 Oct 2026); 'flat' and 'bevel' are the others


def peg(img, cx, cy, s, look=None, short=1.0):
    look = look or PEG                                      # short < 1 makes a stubbier peg (the wide cards, Darpan 18 Oct 2026)
    if look == 'flat':
        dr = ImageDraw.Draw(img)
        w, h = 9 * s, 30 * s
        dr.rounded_rectangle((cx - w, cy - h * .45, cx + w, cy + h * .55), radius=3 * s, fill=(138, 94, 58), outline=(84, 52, 30), width=max(1, round(2 * s)))
        dr.line((cx - w + 3 * s, cy - h * .45 + 3 * s, cx - w + 3 * s, cy + h * .55 - 3 * s), fill=(176, 128, 84), width=max(1, round(2 * s)))
        dr.line((cx, cy - h * .4, cx, cy + h * .5), fill=(84, 52, 30), width=1)
        return
    # a round wooden clothes peg: soft rounded top, lit from the top left like the cards, a small dark spring and a soft shadow
    K = 4                                                   # drawn four times bigger, then shrunk, for smooth edges
    w, h = 10 * s * K * (.6 + .4 * short), 35 * s * K * short
    pw_, ph_ = int(2 * w + 16 * s * K), int(h + 16 * s * K)
    ox, oy = 6 * s * K, 4 * s * K                           # where the peg sits inside its little canvas
    yy, xx = np.mgrid[0:ph_, 0:pw_].astype(np.float32)
    v = (yy - oy) / h                                       # 0 at the top of the peg, 1 at the bottom
    # half width down the peg: the handle, a little waist where the spring sits, then the jaws taper slightly
    half = w * np.interp(v, (0, .38, .43, .5, .55, 1), (1, 1, .9, .9, .96, .86))
    dx = np.abs(xx - ox - w)
    rt, rb = w * .55, w * .25                               # softly rounded top corners, small ones at the jaws
    ty, by_ = yy - oy, oy + h - yy
    lim = np.where(ty < rt, half - rt + np.sqrt(np.clip(rt ** 2 - (rt - ty) ** 2, 0, None)), half)
    lim = np.where(by_ < rb, half - rb + np.sqrt(np.clip(rb ** 2 - (rb - by_) ** 2, 0, None)), lim)
    inside = (dx <= lim) & (v >= 0) & (v <= 1)
    mask = Image.fromarray((inside * 255).astype(np.uint8))
    # cylinder shading across the peg, a little lighter on the left
    n = np.clip((xx - ox - w) / half, -1, 1)
    light = np.sqrt(1 - n ** 2) * .5 + (-n) * .18 + .62
    base = np.array((150, 104, 64) if look == 'bevel' else (140, 90, 52), np.float32)
    grain = 1 + .035 * np.sin(xx / (K * s) * 1.7 + 3 * np.sin(yy / (K * s * 9)))
    col = base[None, None] * (light * grain)[..., None]
    if look == 'gloss':                                     # varnished: a soft bright streak and a little more colour
        streak = np.exp(-((n + .45) / .13) ** 2) * (.45 + .55 * (1 - v))
        col += (streak * 95)[..., None]
    else:                                                   # carved: a bright bevel along the left and top, dark along the right
        edge = np.clip(1 - (lim - dx) / (w * .16), 0, 1)
        top = np.clip(1 - ty / (w * .3), 0, 1)
        col += (np.maximum(edge * np.where(n < 0, 1, -.8), top) * 50)[..., None]
    sp = inside & (v > .42) & (v < .51)                                # the spring
    col[sp] = (col[sp] * .35 + np.array((60, 50, 44)) * .65) * (1 + .25 * np.sin((yy[sp] - oy) / (K * s) * 2.2))[..., None]
    split = inside & (v > .56) & (np.abs(xx - ox - w) < K * s * .5)   # the gap between the two jaws
    col[split] *= .55
    rgb = Image.fromarray(np.clip(col, 0, 255).astype(np.uint8))
    outline = mask.filter(ImageFilter.MaxFilter(3)); edge_ring = ImageChops.subtract(outline, mask)
    piece = Image.new('RGBA', (pw_, ph_), (0, 0, 0, 0))
    shadow = Image.new('RGBA', (pw_, ph_), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 120), (int(3 * s * K), int(4 * s * K)), mask)
    piece.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(4 * s * K)))
    piece.paste((70, 42, 24, 255), (0, 0), outline)
    piece.paste(rgb, (0, 0), mask)
    piece = piece.resize((pw_ // K, ph_ // K), Image.LANCZOS)
    img.paste(piece, (int(cx - (ox + w) / K), int(cy - h * .45 / K - oy / K)), piece)


def caption_list(img, photos, y0, y1):
    """Style D: the numbered captions in three columns between the photos and the footer."""
    dr = ImageDraw.Draw(img)
    cols = 3; per = -(-len(photos) // cols)
    nf, cf = garamond(25, 700), garamond(25, 500)
    lh = min(36, (y1 - y0) / per)
    colw = (W - 2 * 120) / cols
    for i, x in enumerate(photos):
        c, r = divmod(i, per)
        xl, yb = 120 + c * colw, y0 + (r + .8) * lh
        lead = f'{i + 1}.'
        dr.text((xl + 30, yb), lead, font=nf, fill=GOLD, anchor='rs')
        yt = f'{x["y"]}'
        dr.text((xl + 42, yb), yt, font=nf, fill=style.FOOTER_GOLD, anchor='ls')
        tx = xl + 42 + dr.textlength(yt, font=nf) + 16
        text = wrap(dr, caption(x) or place(x), cf, xl + colw - 30 - tx, 1)
        dr.text((tx, yb), text[0] if text else '', font=cf, fill=CAPTION_GOLD, anchor='ls')


# style H with bigger frames: H2 narrower margins and two line captions, H3 one line captions and polaroids may overlap a little
LAYOUT = {'H2': dict(M=70, min_gap=14, row_gap=40, lines=2, cap=360, top=212, bottom=H - 100),
          'H3': dict(M=60, min_gap=-14, row_gap=34, lines=1, cap=360, top=210),
          'P': dict(M=40, min_gap=6, row_gap=26, lines=0, cap=400, top=212, bottom=H - 100),   # photos only, no captions, biggest frames
          'W': dict(M=60, min_gap=12, row_gap=30, lines=1, cap=400, top=205, bottom=H - 90, rows=3, aspect=.75, band=.26)}   # wide photos, three cords
FRAME_ASPECT = {'W': 1 / .75, 'W1': 1 / .74, 'W2': 1 / .9, 'W3': 1.5}   # photo width / height per style; the tall live cards work out at about .69 on a full day


def under_card(x, card, gap, f, lh, style, rnd):
    cf_size = f.size
    """Style F: a small ivory paper tag on a short thread under the polaroid.
    Style H: ivory caption on a soft dark plate under the polaroid."""
    probe = ImageDraw.Draw(Image.new('L', (1, 1)))
    if style == 'F':
        lines = wrap(probe, caption(x), f, card.CW * .86 - 20, 3)
        tw = max(probe.textlength(l, font=f) for l in lines) + 30
        th = len(lines) * lh + 18
        im = Image.new('RGBA', (int(tw) + 40, int(th) + 60), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        cx = im.width / 2
        d.line((cx, 0, cx, 26), fill=(170, 132, 78), width=2)                          # the thread
        sh = Image.new('RGBA', im.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((20, 30, 20 + tw, 30 + th), radius=6, fill=(0, 0, 0, 120))
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)))
        d.rounded_rectangle((20, 24, 20 + tw, 24 + th), radius=6, fill=IVORY_TOP + (255,), outline=IVORY_EDGE)
        d.ellipse((cx - 4, 30, cx + 4, 38), fill=(150, 120, 90))                         # the hole
        for i, line in enumerate(lines):
            d.text((cx, 24 + 14 + (i + .8) * lh), line, font=f, fill=YEAR_C2, anchor='ms')
        return im.rotate(rnd.uniform(-2.5, 2.5), resample=Image.BICUBIC, expand=True), 2
    n = WIDE.get(style, LAYOUT.get(style, {})).get('lines', 3)
    text, maxw = shown_caption(x), card.CW + min(gap, px(30)) - px(40)
    half = max(3, len(text.split()) * 2 // 3)
    # the whole caption first, then a touch smaller; only then a natural cut, keeping at least two thirds of it; a shorter cut last
    for shrink, extra, cut, keep in ((1, 0, False, 0), (.9, 0, False, 0), (.82, 0, False, 0), (.82, 0, True, half), (.82, 0, True, 0)):
        f2 = garamond(f.size * shrink, 500) if shrink < 1 else f
        lines = wrap(probe, text, f2, maxw, n + extra, shorten=cut, min_words=keep)
        if not lines[-1].endswith('…'):
            f = f2
            break
    else:   # no whole sentence fits in n lines: the whole caption on one more line rather than trailing off (Darpan, 28 Oct 2026)
        f = garamond(f.size * .82, 500)
        for more in ((1, 2, 3, 4) if WIDE.get(style, {}).get('whole') else (1,)):   # 'whole': as many lines as the caption needs (the UK and Europe backups)
            lines = wrap(probe, text, f, maxw, n + more)
            if not lines[-1].endswith('…'):
                break
    lh = lh * f.size / cf_size
    # drawn four times bigger and shrunk: small text then keeps the font's true letter spacing (no 'Perform s') and smooth edges
    K = 4; fk = garamond(f.size * K, 500)
    tw = max(probe.textlength(l, font=fk) for l in lines) / K + px(34)
    th = len(lines) * lh + px(16)
    W4, H4 = round(tw) * K, round(th) * K
    im = Image.new('RGBA', (W4, H4), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, W4 - 1, H4 - 1), radius=int(H4 / 2) if len(lines) == 1 else round(px(14)) * K, fill=(30, 8, 12, 150))
    for i, line in enumerate(lines):
        d.text((W4 / 2, (px(8) + (i + .5) * lh) * K), line, font=fk, fill=CAPTION_IVORY, anchor='mm')
    return im.resize((round(tw), round(th)), Image.LANCZOS), 14


# wide polaroids (photos wider than tall) on three or four cords, so the width of the picture is used and little hangs below the cards
WIDE = {'W1': dict(rows=3, M=60, gap=16, ratio=.74, band='caption', row_gap=28, tilt=1.6),   # year, place and caption all in the ivory band
        'W2': dict(rows=3, M=44, gap=10, ratio=.9, band='yearline', pill=2, lines=2, row_gap=8, tilt=2.2, compact=True, one_title=True, lift=162, fill=True, straight=True),   # year and place in the band, caption on a pill below
        'W3': dict(rows=4, M=60, gap=18, ratio=2 / 3, band='none', row_gap=22, tilt=1.2)}    # thin ivory frames, year and caption over the photo


class WideCard(Card):
    """Ivory frame round a photo wider than it is tall. band: 'caption' (year, caption and place in the ivory band),
    'year' (year and place, as the live card) or 'none' (a thin frame, year and caption over the photo's foot)."""
    def __init__(self, pw, ratio, band):
        self.PW, self.PH, self.band = round(pw), round(pw * ratio), band
        self.B = max(6, round(pw * .035)) if band != 'none' else max(6, round(pw * .028))
        self.BB = {'caption': round(pw * .46), 'year': round(pw * .3), 'yearline': round(pw * .17), 'none': 0}[band]
        self.CW, self.CH = self.PW + 2 * self.B, self.PH + self.B + self.BB
        self.style = None

    def make(self, x, num=None):
        PW, PH, B, BB, CW, CH = self.PW, self.PH, self.B, self.BB, self.CW, self.CH
        card = Image.new('RGBA', (CW, CH)); d = ImageDraw.Draw(card)
        for j in range(CH):
            t = j / CH
            d.line((0, j, CW, j), fill=tuple(round(a + (b - a) * t) for a, b in zip(IVORY_TOP, IVORY_BOTTOM)) + (255,))
        d.rectangle((0, 0, CW - 1, CH - 1), outline=IVORY_EDGE, width=max(1, round(SCALE)))
        if x.get('words'):   # a story card: the day's words where the photo would be
            card.paste(story_panel(x, PW, PH), (B, B))
        else:
            photo = crop_to(x['im'], x['face'], PW, PH, x.get('crop', 'frame'), at=.3)   # Bapa high in the frame, no dead space over his head
            card.paste(polish(photo), (B, B))
        d.rectangle((B - 1, B - 1, B + PW, B + PH), outline=(150, 130, 100), width=max(1, round(SCALE)))
        if x.get('fest'):   # the festival this photo was taken on, a small gold tab at its top left (Darpan, 24 Oct 2026, mockup 7)
            fest_tag(d, x['fest'], B, PW)
        if self.band == 'none':
            self.foot_band(card, x)
            return card
        yf, yt = garamond(PW * .12 if self.band == 'caption' else PW * .15, 700 if self.band == 'yearline' else 600), str(x['y'])
        pl = place(x).upper()
        pf, track = arimo_bold(PW * .048 if self.band == 'caption' else PW * .06), PW * .012
        room = CW - 2 * B - 4 - (d.textlength(yt, font=yf) + PW * .035 if self.band == 'yearline' else 0)
        while pf.size > max(8, PW * .035) and spaced(d, pl, pf, track) > room:   # fonts stop at 8px: with 30+ small cards the old test never ended
            pf = arimo_bold(pf.size - 1)
        yh = -d.textbbox((0, 0), yt, font=yf, anchor='ls')[1]
        ph = -d.textbbox((0, 0), 'A', font=pf, anchor='ls')[1] if pl else 0
        if self.band == 'yearline':   # '2016  JUNAGADH' on one line, the year bigger, both sitting on the same baseline
            yw, pw_ = d.textlength(yt, font=yf), spaced(d, pl, pf, track)
            sp = PW * .035 if pl else 0
            x0 = (CW - (yw + sp + pw_)) / 2
            base = B + PH + BB / 2 + yh / 2                                   # the year's digits centred in the band
            d.text((x0, base), yt, font=yf, fill=YEAR_C2, anchor='ls')
            draw_spaced(d, x0 + yw + sp, base - (yh - ph) / 2 - pf.getmetrics()[0], pl, pf, track, PLACE_C2)   # the place centred on the year
            return card
        if self.band == 'year':
            gap = PW * .05 if pl else 0
            top = B + PH + (BB - (yh + gap + ph)) / 2 - B * .2
            d.text((CW / 2, top + yh), yt, font=yf, fill=YEAR_C2, anchor='ms')
            draw_spaced(d, (CW - spaced(d, pl, pf, track)) / 2, top + yh + gap + ph - pf.getmetrics()[0], pl, pf, track, PLACE_C2)
            return card
        cf = garamond(PW * .082, 500); lh = PW * .092
        lines = wrap(d, caption(x), cf, CW - 2 * B - PW * .03, 2)
        block = yh + PW * .035 + len(lines) * lh + (PW * .035 + ph if pl else 0)
        top = B + PH + (BB - block) / 2
        d.text((CW / 2, top + yh), yt, font=yf, fill=YEAR_C2, anchor='ms')
        y = top + yh + PW * .035
        for i, line in enumerate(lines):
            d.text((CW / 2, y + (i + .8) * lh), line, font=cf, fill=(70, 40, 40), anchor='ms')
        y += len(lines) * lh + PW * .035 + ph
        if pl:
            draw_spaced(d, (CW - spaced(d, pl, pf, track)) / 2, y - pf.getmetrics()[0], pl, pf, track, (150, 96, 80))
        return card

    def foot_band(self, card, x):
        """W3: one line over a soft dark fade at the foot of the photo: the year in gold, then the caption in ivory."""
        PW, PH, B = self.PW, self.PH, self.B
        d = ImageDraw.Draw(card)
        yf, cf = garamond(PW * .075, 700), garamond(PW * .062, 500)
        yt = str(x['y']); yw = d.textlength(yt, font=yf); sp = PW * .03
        lines = wrap(d, caption(x), cf, PW * .92 - yw - sp, 1)
        text = lines[0] if lines else ''
        h = round(PW * .17)
        fade = Image.new('RGBA', (PW, h)); fd = ImageDraw.Draw(fade)
        for j in range(h):
            fd.line((0, j, PW, j), fill=(30, 8, 12, round(205 * min(1, (j / h) / .55) ** 1.3)))
        card.alpha_composite(fade, (B, B + PH - h))
        tw = yw + (sp + d.textlength(text, font=cf) if text else 0)
        x0, y = B + (PW - tw) / 2, B + PH - PW * .04
        d.text((x0, y), yt, font=yf, fill=GOLD, anchor='ls')
        if text:
            d.text((x0 + yw + sp, y), text, font=cf, fill=CAPTION_IVORY, anchor='ls')


ROWS = []   # where each cord's cards sit on the last picture drawn (x0, y, CH, CW, n), for a festival's decorations in the free space


def compose_wide(photos, day, seed, style, history=None, title=None, cal=None, hero=None, short_bottom=0, subtitle=None):
    """Three (W1, W2) or four (W3) cords of wide cards, every year on the day, sized to fill the picture.
    `hero`: cards to hang bigger (each as wide as two cards, from the top cord down to the second row's foot),
    the others either side of them (Darpan, 30 Oct 2026: 'do a special card' on the Every festival pictures).
    `short_bottom`: that many fewer cards on the bottom cord, leaving its corners free for a festival's decorations."""
    lay = WIDE[style]
    rnd = random.Random(seed)
    img = background(); dr = ImageDraw.Draw(img)
    festive = diwali_week(day) and not (title or '').startswith('Every')   # the daily picture only; the festival pictures have their own dress
    if lay.get('oneline'):
        header_line(img, f'{day.day} {day:%B}', 'in Bapa’s Diary')
    elif lay.get('one_title'):
        header_one(img, title or f'{day.day} {day:%B}', subtitle or 'in Bapa’s Diary')   # subtitle: the UK and Europe backups (tools/uk_europe.py)
    else:
        header(img, f'{day.day} {day:%B}', 'in Bapa’s Diary', compact=lay.get('compact', False))
    n = len(photos)
    nrows = max(1, min(lay['rows'], -(-n // (5 if lay['rows'] == 3 else 6))))
    heroes = [x for x in (hero or []) if x in photos] if nrows >= 2 and n >= 6 else []
    nh = len(heroes)
    if heroes:   # each hero takes two places on each of the top two cords; the other cards sit either side of them
        rest = [x for x in photos if not any(x is h for h in heroes)]
        m = len(rest)
        if nrows == 2:
            per = [m - m // 2, m // 2]
        else:   # the top two rows and the heroes as wide as the bottom row, so every row fills the picture
            w = -(-(m + 4 * nh) // 3)
            per = [w - 2 * nh, w - 2 * nh, m - 2 * (w - 2 * nh)]
        rows, k = [], 0
        for c in per:
            rows.append(rest[k:k + c]); k += c
        cols = max([len(r) + 2 * nh for r in rows[:2]] + [len(r) for r in rows[2:]])
    else:
        per = [n // nrows + (1 if i < n % nrows else 0) for i in range(nrows)]
        if short_bottom and nrows >= 2:
            take = min(short_bottom, per[-1] - 1)
            per[-1] -= take
            for j in range(take):
                per[min(range(nrows - 1), key=lambda r: per[r])] += 1   # the emptiest upper cord takes it
        rows, k = [], 0
        for c in per:
            rows.append(photos[k:k + c]); k += c
        cols = per[0]
    M, gap, row_gap = px(lay['M']), px(lay['gap']), px(lay['row_gap'])
    top_space, bottom_space = (px(156), H - px(44 + SAG)) if lay.get('oneline') or lay.get('compact') else (px(200), H - px(96))
    if lay.get('lift'):   # the cord's lowest point (the middle) sits at the top line and its ends rise into the free corners beside the title
        top_space, bottom_space = px(lay['lift']), H - px(46)
    cf_a, lh_a = garamond(px(CAPTION_SIZE), 500), round(px(CAPTION_SIZE * 1.2))
    below = (lay.get('pill', 0) * lh_a + px(22)) if lay.get('pill') and CAPTIONS != 'none' else 0   # no captions: the cards take that room
    probe = WideCard(100, lay['ratio'], lay['band'])
    pw_w = min(px(440), ((W - 2 * M - gap * (cols - 1)) / cols) / (probe.CW / 100))   # as wide as the row allows
    row_h = (bottom_space - top_space - (nrows - 1) * row_gap - nrows * below) / nrows
    ph = min(pw_w * lay['ratio'], row_h - (probe.CH - probe.PH) / 100 * pw_w)     # as tall as the rows allow
    pw = min(pw_w, ph / lay.get('min_ratio', .6))            # a photo is never wider than 16:9 ish, so shrink the card if it would be
    card = WideCard(pw, ph / pw, lay['band'])
    gap = min(px(60), (W - 2 * M - cols * card.CW) / max(1, cols - 1))
    pitch = card.CH + below + row_gap
    block = (nrows - 1) * pitch + card.CH + below
    if lay.get('fill') and nrows > 1:   # spare height goes between the rows rather than above and below them
        pitch += max(0, bottom_space - top_space - block) / (nrows - 1); block = (nrows - 1) * pitch + card.CH + below
    first = top_space + max(0, (bottom_space - top_space - block) / 2)
    s = card.PW / 220
    if heroes:   # as wide as two cards and the gap between them, from the top cord down to the second row's cards' foot
        HW, HH = 2 * card.CW + gap, pitch + card.CH
        hp = HW / (card.CW / card.PW)
        probe = WideCard(hp, 1, lay['band'])
        hcard = WideCard(hp, (HH - probe.B - probe.BB) / probe.PW, lay['band'])
        L = len(rows[0]) // 2   # cards left of the heroes on each of the top two cords; the block of cards and heroes is centred
        bx0 = (W - (cols * card.CW + (cols - 1) * gap)) / 2
        hxs = [bx0 + (L + 2 * i) * (card.CW + gap) + card.CW + gap / 2 for i in range(nh)]
    ROWS.clear()
    for r, row in enumerate(rows):
        y_top = first + r * pitch
        if lay.get('lift'):
            sag = lambda xp: y_top - px(4) - px(SAG) * (1 - 4 * (xp / W) * (1 - xp / W))              # lowest in the middle, ends higher
        else:
            sag = lambda xp: y_top - px(4) + px(SAG) * 4 * (xp / W) * (1 - xp / W)                    # the cord dips a little in the middle
        rope(img, [(xp, sag(xp)) for xp in range(0, W + 1, 4)])   # drawn before the cards, so it always runs behind them
        if festive:
            cord_lights(img, sag, r)
        later = []   # pegs and captions go on after the whole row, so a card swinging over its neighbour never hides them
        if r == 0 and heroes:   # where the top cord runs at each hero's middle and its two pegs
            hqs = [{cx: sag(cx) + px(4) for cx in (hx - .3 * hcard.CW, hx, hx + .3 * hcard.CW)} for hx in hxs]
        if r == 1 and heroes:   # hung from the top cord, put on now so the second cord runs behind them
            for hx_card, hx, hq in zip(heroes, hxs, hqs):
                hung = hcard.hang(hcard.make(hx_card))
                qy = hq[hx]
                img.paste(hung, (int(hx - hung.width / 2), int(qy + hcard.CH / 2 - hung.height / 2)), hung)
                for cx, cy in hq.items():
                    if cx != hx:
                        later.append(lambda cx=cx, cy=cy: peg(img, cx, cy, s, short=.72))
                if lay.get('pill') and shown_caption(hx_card):
                    tag, pos = under_card(hx_card, hcard, gap, cf_a, lh_a, style, rnd)
                    later.append(lambda tag=tag, hx=hx, by=qy + hcard.CH: img.paste(tag, (int(hx - tag.width / 2), int(by + px(6))), tag))
        x0 = (W - (len(row) * card.CW + (len(row) - 1) * gap)) / 2
        slots = list(range(len(row)))
        if heroes and r < 2:   # either side of the heroes: the left half ends a gap before them, the right half starts a gap after
            slots = [c - L for c in range(L)] + [c - L + 2 * nh for c in range(L, len(row))]
            x0 = hxs[0] - card.CW - gap / 2   # the left edge of the first hero's first place
        for c, x in enumerate(row):
            cx = x0 + slots[c] * (card.CW + gap) + card.CW / 2
            if lay.get('straight'):   # every card hangs straight down from its peg on the curved cord (Darpan 18 Oct 2026: any swing looked messy)
                a, drop = 0, 0
            elif lay.get('playful'):   # a real line of photos: a few nearly straight, most swung a little, a couple swung well, some touching
                a = rnd.choice((-1, 1)) * lay['tilt'] * rnd.choice((.3, .7, 1, 1, 1.4)) * rnd.uniform(.85, 1.05)   # halfway between v9 and v10 (Darpan: v10 a bit too messy)
                cx += px(rnd.uniform(-11, 11)); drop = px(rnd.uniform(-3.5, 8))
            else:
                a = rnd.uniform(-lay['tilt'], lay['tilt']) * rnd.choice((.4, 1, 1))              # some hang nearly straight, some swing more
                cx += px(rnd.uniform(-6, 6)); drop = px(rnd.uniform(-3, 4))                               # pegged a little left or right, higher or lower
            t = np.radians(a)
            hung = card.hang(card.make(x)).rotate(a, resample=Image.BICUBIC, expand=True)
            qx, qy = cx, sag(cx) + px(4) + drop
            mx, my = qx + card.CH / 2 * np.sin(t), qy + card.CH / 2 * np.cos(t)
            img.paste(hung, (int(mx - hung.width / 2), int(my - hung.height / 2)), hung)
            later.append(lambda cx=cx: peg(img, cx, sag(cx) + px(4), s, short=.72))
            if lay.get('pill') and shown_caption(x):
                tag, pos = under_card(x, card, gap, cf_a, lh_a, style, rnd)
                bx, by = qx + card.CH * np.sin(t), qy + card.CH * np.cos(t)
                later.append(lambda tag=tag, bx=bx, by=by: img.paste(tag, (int(bx - tag.width / 2), int(by + px(6))), tag))
        for f in later:
            f()
        ROWS.append(dict(x0=x0 + min(slots) * (card.CW + gap), y=y_top, CH=card.CH + below, CW=card.CW, n=len(row)))
    if festive:
        corner_diyas(img)
    if not lay.get('oneline'):
        footer(img, small=lay.get('compact', False), history=history, cal=cal)
    return img


# Darpan, 31 Oct 2026 (idea 2, 'yes'): from Vagh Baras to Bhai Beej the daily picture keeps its usual photos but wears a
# light Diwali touch: small warm lights along the cords (only where the cord shows, never over a photo) and a lit diya
# in each top corner beside the title. The festival pictures (Every Diwali, Every Annakut) have their own dress.
DIWALI_FROM, DIWALI_TO = 'Vagh Baras', 'Bhai Beej'


def diwali_week(day):
    day = datetime.date.fromisoformat(str(day)[:10])
    back = any(DIWALI_FROM in festivals(day - datetime.timedelta(days=k)) for k in range(0, 8))
    ahead = any(DIWALI_TO in festivals(day + datetime.timedelta(days=k)) for k in range(0, 8))
    return back and ahead


LIGHTS = [(255, 196, 92), (255, 150, 52), (255, 222, 140)]   # warm amber, deep orange, soft gold: the maroon and gold palette


def cord_lights(img, sag, row):
    """A string of small glowing bulbs along one cord, drawn before the cards so the cards cover any behind them."""
    step, r = px(46), px(4.2)
    glow = Image.new('RGBA', img.size, (0, 0, 0, 0)); gd = ImageDraw.Draw(glow)
    bulbs = []
    k = 0
    x = step / 2 + (row % 2) * step / 2
    while x < W:
        y = sag(x) + px(9)   # hanging just under the cord
        col = LIGHTS[k % len(LIGHTS)]
        gd.ellipse((x - r * 3.4, y - r * 3.4, x + r * 3.4, y + r * 3.4), fill=col + (95,))
        bulbs.append((x, y, col)); x += step; k += 1
    glow = glow.filter(ImageFilter.GaussianBlur(r * 1.6))
    img.alpha_composite(glow) if img.mode == 'RGBA' else img.paste(glow, (0, 0), glow)
    d = ImageDraw.Draw(img)
    for x, y, col in bulbs:
        d.line((x, y - px(8), x, y - r), fill=(70, 46, 22), width=max(1, round(px(1.2))))   # the little wire up to the cord
        d.ellipse((x - r, y - r, x + r, y + r), fill=col)
        d.ellipse((x - r * .45, y - r * .55, x + r * .1, y - r * .05), fill=(255, 245, 215))   # the bright core


def diya(img, cx, cy, s):
    """A small clay diya with its flame, base centred at (cx, cy), about 70 * s layout px wide."""
    S = px(s)
    glow = Image.new('RGBA', img.size, (0, 0, 0, 0)); gd = ImageDraw.Draw(glow)
    gd.ellipse((cx - 70 * S, cy - 120 * S, cx + 70 * S, cy + 10 * S), fill=(255, 170, 60, 110))
    glow = glow.filter(ImageFilter.GaussianBlur(28 * S))
    img.alpha_composite(glow) if img.mode == 'RGBA' else img.paste(glow, (0, 0), glow)
    d = ImageDraw.Draw(img)
    d.chord((cx - 36 * S, cy - 30 * S, cx + 36 * S, cy + 8 * S), 0, 180, fill=(150, 66, 30))       # the bowl
    d.chord((cx - 32 * S, cy - 26 * S, cx + 32 * S, cy + 2 * S), 0, 180, fill=(184, 88, 38))
    d.polygon([(cx + 30 * S, cy - 11 * S), (cx + 46 * S, cy - 16 * S), (cx + 32 * S, cy - 4 * S)], fill=(150, 66, 30))   # the spout
    d.ellipse((cx - 36 * S, cy - 16 * S, cx + 36 * S, cy - 6 * S), fill=(120, 50, 22))             # the rim, oil inside
    for k, dx in enumerate((-20, -6, 8, 22)):
        d.ellipse((cx + dx * S - 3 * S, cy - 3 * S, cx + dx * S + 3 * S, cy + 3 * S), fill=(232, 176, 80))   # painted dots
    fx, fy = cx + 38 * S, cy - 18 * S
    d.ellipse((fx - 9 * S, fy - 20 * S, fx + 9 * S, fy + 2 * S), fill=(255, 140, 30))
    d.polygon([(fx - 9 * S, fy - 9 * S), (fx, fy - 44 * S), (fx + 9 * S, fy - 9 * S)], fill=(255, 140, 30))
    d.ellipse((fx - 5 * S, fy - 14 * S, fx + 5 * S, fy + 1 * S), fill=(255, 220, 120))
    d.polygon([(fx - 5 * S, fy - 7 * S), (fx, fy - 30 * S), (fx + 5 * S, fy - 7 * S)], fill=(255, 220, 120))
    d.ellipse((fx - 2 * S, fy - 10 * S, fx + 2 * S, fy - 1 * S), fill=(255, 250, 230))


def corner_diyas(img):
    """A lit diya in each top corner, in the free space beside the title."""
    for cx in (px(330), W - px(350)):
        diya(img, cx, px(96), 1.1)


ROPE = 7   # how thick the cord is, in pixels (Darpan, 19 Oct 2026: thicker, and always behind the photos; was a 2px line)


def rope(img, pts, w=None):
    """A twisted jute cord along pts: a soft shadow below, a dark edge, the rope colour, and a light twist every few pixels."""
    w = w or round(px(ROPE))
    shade = Image.new('RGBA', img.size, (0, 0, 0, 0)); sd = ImageDraw.Draw(shade)
    sd.line([(x, y + w * .7) for x, y in pts], fill=(0, 0, 0, 110), width=w + 2)
    img.paste(shade.filter(ImageFilter.GaussianBlur(w * .6)), (0, 0), shade.filter(ImageFilter.GaussianBlur(w * .6)))
    d = ImageDraw.Draw(img)
    d.line(pts, fill=(92, 62, 30), width=w + 2)
    d.line(pts, fill=(168, 126, 72), width=w)
    d.line([(x, y - w * .18) for x, y in pts], fill=(196, 156, 98), width=max(1, w // 3))
    step, k = w * 1.1, 0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        seg = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** .5
        while k <= seg:
            t = k / seg; x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            d.line((x - w * .35, y + w * .45, x + w * .35, y - w * .45), fill=(110, 76, 38), width=max(1, w // 4))
            k += step
        k -= seg


CAPTION_SIZE = 21   # caption text under each frame (was 24; smaller since 18 Oct 2026 so whole captions fit, people zoom in)
SAG = 60            # how far the cords dip in the middle, in pixels (Darpan 18 Oct 2026: 20 then 34 looked too straight, he wanted more)
LIVE_STYLE = 'W2'   # the daily picture: design B, wide cards hanging straight on three curved cords, PNG (Darpan locked it in, 18 Oct 2026)


def polish(photo):
    """Final touch on each resized photo (Darpan 19 Oct 2026 chose look 2 'Natural' with a touch of warmth, then 'D
    richer skin'): a light levels stretch, one gentle sharpening pass whose threshold keeps skin and smooth walls clean,
    a little more red and a little less blue so the photos sit warmly with the maroon and gold, then robe and skin tones
    drawn together (rich_skin)."""
    photo = ImageOps.autocontrast(photo, cutoff=(.2, .1), preserve_tone=True)
    photo = photo.filter(ImageFilter.UnsharpMask(radius=px(1), percent=45, threshold=4))
    a = np.asarray(photo).astype(np.float32)
    a[..., 0] *= 1.025
    a[..., 2] *= .965
    return rich_skin(Image.fromarray(a.clip(0, 255).astype(np.uint8)))


def rich_skin(photo, hue_k=.3, sat_up=.22):
    """Bring the orange robes and skin closer in colour without fading anything (Darpan disliked desaturated robes):
    in orange and skin hues only, the hues drift toward each other and paler warm areas (skin) gain a little richness.
    Reds, blues, gold, greys, white cloth and deep shadows are left alone."""
    hsv = cv2.cvtColor(np.asarray(photo), cv2.COLOR_RGB2HSV_FULL).astype(np.float32)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    w = np.clip((h - 6) / 6, 0, 1) * np.clip((44 - h) / 8, 0, 1)
    w *= np.clip((v - 40) / 40, 0, 1) * np.clip((s - 60) / 50, 0, 1)
    hsv[..., 0] = h + hue_k * w * (19 - h)
    hsv[..., 1] = s + sat_up * w * np.clip(200 - s, 0, None)
    return Image.fromarray(cv2.cvtColor(hsv.clip(0, 255).astype(np.uint8), cv2.COLOR_HSV2RGB_FULL))


def dump_photos(photos, folder):
    """Save the chosen photos and what make.py knows about them, so a layout can be redrawn offline (relayout.py)."""
    os.makedirs(folder, exist_ok=True)
    meta = []
    for i, x in enumerate(photos):
        x['im'].convert('RGB').save(os.path.join(folder, f'{i:02d}.jpg'), quality=95)
        meta.append({k: (v.tolist() if hasattr(v, 'tolist') else v) for k, v in x.items()
                     if k != 'im' and isinstance(v, (str, int, float, bool, list, tuple, dict, type(None), np.ndarray, np.generic))})
    json.dump(meta, open(os.path.join(folder, 'photos.json'), 'w'), default=float)


def compose(photos, day, seed, style=None, look=None, history=None, title=None, cal=None):
    if style in WIDE:
        if cal is None and title is None:   # the daily picture: the BAPS calendar's title and bottom line for this day
            title, cal = cal_title(day), cal_footer(day)
        return compose_wide(photos, day, seed, style, history, title, cal)
    rnd = random.Random(seed)
    img = background(); dr = ImageDraw.Draw(img)
    header(img, f'{day.day} {day:%B}', 'in Bapa’s Diary')

    n = len(photos)
    lay = LAYOUT.get(style, {})
    nr = lay.get('rows', 1 if n <= 5 else 2)
    rows = [photos[round(i * n / nr):round((i + 1) * n / nr)] for i in range(nr)]
    cols, M, min_gap = max(len(r) for r in rows), lay.get('M', 100), lay.get('min_gap', 30)
    list_h = (-(-n // 3) * 36 + 30) if style == 'D' else 0     # room for the numbered caption list
    top_space, bottom_space = lay.get('top', 222), lay.get('bottom', H - 128) - list_h
    row_gap = lay.get('row_gap', 58)
    band = lay.get('band') or {'C': .52, 'E': .6, 'G': .56}.get(style, .32)
    cf_a = garamond(CAPTION_SIZE, 500); lh_a = round(CAPTION_SIZE * 1.2)
    below = {'A': 3 * lh_a + 16, 'F': 3 * lh_a + 52, 'H': 3 * lh_a + 34}.get(style, 0)   # room under each card
    if style in LAYOUT:
        below = lay['lines'] * lh_a + 30
    pw_w = ((W - 2 * M - min_gap * (cols - 1)) / cols) / 1.09
    row_h = (bottom_space - top_space - row_gap * (len(rows) - 1)) / len(rows) - below
    pw = min(lay.get('cap', 300), pw_w, row_h / (lay.get('aspect', 1.08) + .045 + band))
    # on busy days the cards are narrower, so let the photos grow taller to fill the height instead
    card = Card(pw, lay.get('aspect') or max(1.08, min(1.45, row_h / pw - .045 - band)), band, style)
    gap = min(70, (W - 2 * M - cols * card.CW) / max(1, cols - 1))
    pitch = card.CH + below + row_gap
    block = (len(rows) - 1) * pitch + card.CH + below
    first = top_space + max(0, (bottom_space - top_space - block) / 2)
    s = card.PW / 220

    num = 0
    for r, row in enumerate(rows):
        y_top = first + r * pitch
        sag = lambda xp: y_top - 4 + 12 * 4 * (xp / W) * (1 - xp / W)
        dr.line([(xp, sag(xp)) for xp in range(0, W + 1, 6)], fill=(170, 132, 78), width=2)
        x0 = (W - (len(row) * card.CW + (len(row) - 1) * gap)) / 2
        for c, x in enumerate(row):
            cx = x0 + c * (card.CW + gap) + card.CW / 2
            # each polaroid swings a little on its peg, like a real one would
            a = rnd.uniform(-2.2, 2.2); t = np.radians(a)
            num += 1
            hung = card.hang(card.make(x, num)).rotate(a, resample=Image.BICUBIC, expand=True)
            qx, qy = cx, y_top                                  # the peg holds the middle of the top edge
            mx, my = qx + card.CH / 2 * np.sin(t), qy + card.CH / 2 * np.cos(t)
            img.paste(hung, (int(mx - hung.width / 2), int(my - hung.height / 2)), hung)
            peg(img, cx, sag(cx) + 4, s, look)
            if style == 'A' and caption(x):
                lines = wrap(dr, caption(x), cf_a, card.CW + gap - 14, 3)
                ty = y_top + card.CH + 18
                for i, line in enumerate(lines):
                    dr.text((cx, ty + (i + .8) * lh_a), line, font=cf_a, fill=CAPTION_GOLD, anchor='ms')
            if style and (style[0] in 'FH' or lay.get('lines')) and caption(x):
                tag, pos = under_card(x, card, gap, cf_a, lh_a, style, rnd)
                bx, by = qx + card.CH * np.sin(t), qy + card.CH * np.cos(t)   # middle of the tilted card's bottom edge
                img.paste(tag, (int(bx - tag.width / 2), int(by + pos)), tag)

    if style == 'D':
        caption_list(img, photos, bottom_space + 18, H - 112)
    footer(img)
    return img


# ---------------------------------------------------------------- the Today in BAPS History channel

TG_FILE = os.path.join(HERE, 'telegram', 'events.json')   # every dated story on t.me/TodayinBAPShistory, with our short lines (tools/telegram.py)
TG_PAGE = 'https://t.me/s/{channel}?before={n}'
SAT_FILE = os.path.join(HERE, 'telegram', 'satpurush', 'events.json')   # Bapa's day by day diary in the UK and Europe, t.me/SatpurushInUKEurope (tools/satpurush.py)
TG_SAME_PERSON = .38   # the channel's photos are often old video stills of a younger Bapa, and its story already says he is there
TG_GURU_FROM = 1900   # darshans of earlier gurus (Shastriji Maharaj, Yogiji Maharaj) from the channel, from this year
TG_NEAR, TG_NEAR_BEFORE = 0, 1999   # Darpan, 22 Oct 2026: a channel's story only on its exact day (was 3 days either side, so 24 Oct 1959 showed on 21, 22 and 23 Oct)
TG_GAP_BOOST = 1.0   # a channel photo from the very day beats a baps.org photo borrowed from a nearby day of the trip


def tg_all():
    """Both channels' stories: Today in BAPS History, then the Satpurush in UK & Europe diary."""
    return [e for f in (TG_FILE, SAT_FILE) if os.path.exists(f) for e in json.load(open(f, encoding='utf-8'))]


def tg_events(mmdd):
    return [e for e in tg_all() if e['date'][5:] == mmdd]


def tg_near(day):
    """Darpan, 19 Oct 2026 ('Both'): an old story from up to TG_NEAR days either side may give a year its card, as
    baps.org's photos already do for a trip spread over a few days. Only years before baps.org's photos start."""
    days = {f'{day + datetime.timedelta(k):%m-%d}' for k in range(-TG_NEAR, TG_NEAR + 1) if k}
    return [e for e in tg_all() if e['date'][5:] in days and int(e['date'][:4]) < min(TG_NEAR_BEFORE, day.year)]


def tg_photos(posts, channel='TodayinBAPShistory', pairs=False, numbered=False):
    """The channel's photo addresses for these posts, read fresh from its public web page (the addresses expire).
    pairs: (post, address) for each, photos only (the Satpurush channel's video stills are tiny). numbered: (post, address)
    for each, video stills too."""
    urls, pages = [], {}
    for n in posts:
        page = next((h for h in pages.values() if f'data-post="{channel}/{n}"' in h), None)   # one page shows about 20 posts
        if page is None:
            try:
                page = pages[n] = fetch(TG_PAGE.format(channel=channel, n=n + 1), tries=2).decode('utf-8', 'replace')
            except Exception as e:
                print('  could not read the channel page for post', n, e)
                continue
        kinds = 'photo_wrap' if pairs else '(?:photo_wrap|video_thumb)'   # photos and video stills
        for part in page.split('class="tgme_widget_message_wrap')[1:]:
            if f'data-post="{channel}/{n}"' in part:
                urls += [(n, u) for u in re.findall(rf"tgme_widget_message_{kinds}[^>]*background-image:url\('([^']+)'\)", part)]
    urls = list(dict.fromkeys(urls))
    return urls if pairs or numbered else list(dict.fromkeys(u for _, u in urls))


def tg_day(day, items):
    """Idea 2 and 5 (Darpan, 19 Oct 2026): the channel's photos of Bapa join the day as extra cards for years before
    baps.org's photos start, and stand in for a year whose baps.org photos come from a nearby day of the trip.
    Returns (extra items, the day's stories, the special story or None)."""
    mmdd = f'{day:%m-%d}'
    evs = [e for e in tg_events(mmdd) if int(e['date'][:4]) < day.year]
    if not evs:
        return [], [], None   # a day the channel has no story for
    exact = {x['y'] for x in items if x.get('d', '')[:10] == f'{x["y"]}-{mmdd}'}
    have = {x['y'] for x in items}
    near = [e for e in tg_near(day) if int(e['date'][:4]) not in have | {int(v['date'][:4]) for v in evs}]
    extra = []
    for e in evs + near:
        y = int(e['date'][:4])
        if not e.get('card') or not e.get('posts') or y < (TG_GURU_FROM if e.get('guru') else 1950) or y in exact:
            continue
        gap = y in have
        town = lambda p: re.split(r'[,(]', p or '')[0].strip().lower()
        if gap and town(e.get('place')) not in {town(x.get('p')) for x in items if x['y'] == y}:
            print(f'  channel story {e["date"]} is in {e.get("place")}, baps.org has that year elsewhere: left as it is')
            continue   # Darpan, 19 Oct 2026: only fill a gap when both say the same place (not Mahelav on one, Nairobi on the other)
        sat = e.get('channel') == 'SatpurushInUKEurope'
        urls = tg_photos(e['posts'], e['channel'], pairs=True) if sat else [(None, u) for u in tg_photos(e['posts'])]
        print(f'  + {len(urls)} photos from {"the UK diary" if sat else "the channel"} for {e["date"]} ({"stands in for a nearby day" if gap else "a year before baps.org"})')
        away = abs((datetime.date(2000, *map(int, e['date'][5:].split('-'))) - datetime.date(2000, day.month, day.day)).days)
        away = min(away, 366 - away)
        own = lambda n: (e.get('cards') or {}).get(str(n)) or {}   # the UK diary's photos carry their own caption ('Evening sabha – London')
        extra += [{'y': y, 'd': e['date'], 'p': own(n).get('place') or e.get('place') or '', 'c': own(n).get('card') or e.get('line') or e['card'], 'i': u,
                   'tg': True, 'post': e.get('url'), 'guru': e.get('guru', False), 'unframe': sat,
                   'boost': (TG_GAP_BOOST if gap else 0) - .2 * away - (1 if e.get('guru') else .01) * k}
                  for k, (n, u) in enumerate(urls)]   # the channel's lead photo first (for an earlier guru, well first), the very day before a nearby one
    special = max((e for e in evs if e.get('special')), key=tg_rank, default=None)
    return extra, evs, special


SPECIAL_FILE = os.path.join(HERE, 'archive', 'special-days.json')
SPECIAL_SITE = os.environ.get('SPECIAL_SITE', 'https://bapas-diary.com/special-days.json')
_CHOICES = None
SEARCHED = []   # what the day's deep search found, most special first (out/search.txt)
DAILY_SPECIAL = os.environ.get('DAILY_SPECIAL', '1') != '0'   # a special picture every day (Darpan, 13 Nov 2026: 'want 1 special picture everyday'; his yes to go live 21:34)


def special_choices():
    """Darpan, 13 Nov 2026 ('i want the ability to choose through any event, any day, any year, to make an event a
    special card'): his own choices, archive/special-days.json, written by this project or by the Studio.
      "add": [{"day": "11-13" every year | "2026-11-13" that day only,
               "kind": "story"  ref = the story's date (1905-11-13) or its channel post link
                       "news"   ref = the News article's path (/News/2003/....aspx)
                       "year"   year = a year of that day: its photos of the day
                       "photos" photos = [photo addresses], with year, place, headline, story
               optional: headline, story, place, year, photos (they win over what the builder finds), note}]
      "off": ["11-20" every year | "2026-11-20" that day only]
    Returns {'add': [...], 'off': [...]}; a broken or missing file is no choices at all."""
    global _CHOICES
    if _CHOICES is not None:
        return _CHOICES
    try:
        c = json.load(open(SPECIAL_FILE, encoding='utf-8'))
    except (OSError, ValueError):
        c = {}
    add, off = list(c.get('add') or []), list(c.get('off') or [])
    # Darpan, 13 Nov 2026: what he chooses on the Studio's Choose tab is kept at the website until it can write into the
    # repository; those come first (the newest word), the file's after. The website not answering changes nothing.
    try:
        w = json.loads(fetch(SPECIAL_SITE, tries=2, timeout=15).decode('utf-8'))
        add = [x for x in w.get('add') or [] if x not in add] + add
        off = [d for d in w.get('off') or [] if d not in off] + off
    except Exception as e:
        print('  his Studio choices could not be read from the website:', e)
    _CHOICES = {'add': [x for x in add if isinstance(x, dict) and x.get('day')], 'off': [str(d) for d in off]}
    kinds = [x.get('kind', 'story') for x in _CHOICES['add']]
    print(f"  his special choices: {', '.join(f'{kinds.count(k)} {k}' for k in sorted(set(kinds))) or 'none'}; off {len(_CHOICES['off'])};",
          'photo picks on', sorted({str(x['day']) for x in _CHOICES['add'] if x.get('kind') == 'photos'}) or 'no day')
    return _CHOICES


def on_day(d, day):
    return str(d) in (f'{day:%m-%d}', f'{day}')


def special_off(day):
    return any(on_day(d, day) for d in special_choices()['off'])


def switched_to(ev, f, keep=None):
    """Darpan, 17 Nov 2026 (through his website project): a Studio layout may carry 'from' {year, title, place, link}:
    he switched the picture to that post, so the picture's caption and the 2pm words tell that post. A history story
    the channel has is told in its own saved words; anything else in the title he sees."""
    if not isinstance(f, dict) or not (f.get('title') or f.get('link') or f.get('year')):
        return
    keep, link = keep or {}, str(f.get('link') or '').strip()
    y = str(f.get('year') or '')[:4]
    e = None
    if link:
        try:
            told = [e for e in tg_all() if e.get('url') == link or link in (e.get('posts') or [])]
            e = max(told, key=tg_rank) if told else None
        except Exception:
            e = None
        if not e and re.search(r'/News/', link, re.I):   # a baps.org News article: its saved words
            try:
                e = news_story(link[link.lower().index('/news/'):])
            except Exception:
                e = None
    if e and e.get('date') and e.get('line'):
        for k in ('line', 'whatsapp', 'card', 'video'):
            ev[k] = e.get(k)
        ev['date'], ev['article'] = e['date'], e.get('url') or link
        if not keep.get('headline'):
            ev['headline'] = e.get('headline') or e['line']
        if not keep.get('place'):
            ev['place'] = e.get('place') or ''
        if not keep.get('story'):
            ev['story'] = e.get('story')
    else:
        if re.fullmatch(r'\d{4}', y):
            ev['date'] = y + ev['date'][4:]
        if f.get('title'):
            ev['line'] = str(f['title']).strip().rstrip('.')
            ev['whatsapp'] = None   # the 2pm words are made from the title ('On this day in <year>, <title>.')
            if not keep.get('headline'):
                ev['headline'] = ev['line']
        if link:
            ev['article'] = link
    if f.get('place') and not keep.get('place'):
        ev['place'] = str(f['place'])
    if re.fullmatch(r'\d{4}', y) and ev['date'][:4] != y:
        ev['date'] = y + ev['date'][4:]


def chosen_specials(day, items=()):
    """The special pictures Darpan chose for this day, in his order, each as a story the special picture is drawn
    from: {date, place, headline, line, story, urls or posts}. A choice whose story or photos can't be found is left out."""
    out = []
    for c in special_choices()['add']:
        if not on_day(c['day'], day):
            continue
        kind, ref, ev = c.get('kind', 'story'), str(c.get('ref') or ''), None
        if kind == 'story':
            evs = [e for e in tg_all() if e.get('posts') and (e.get('url') == ref or e['date'][:10] == ref[:10])]
            ev = dict(max(evs, key=tg_rank)) if evs else None
            if ev and ev.get('channel'):   # the UK diary: its darshans as the day's picture has them (its channel's frame cut away)
                d = year_story(int(ev['date'][:4]), day, [x for x in items if x.get('tg')])
                if d:
                    ev.update(urls=d['urls'], paths=d['paths'], kind='year', paras=([ev['story']] if ev.get('story') else []) + ([d['line']] + d['paras'] if d else []))
        elif kind == 'news':
            ev = news_story(ref)
            if ev and not ev.get('urls'):
                news_day_photos(ev, day, items)
        elif kind == 'year':
            y = int(c.get('year') or 0)
            ev = year_story(y, day, list(items))
            if ev and ev.get('paths'):   # a year only the UK diary has (1977): its story of the day is the picture's words
                told = [e for e in tg_all() if e.get('channel') and e['date'][:10] == ev['date'][:10]]
                if told:
                    e = max(told, key=tg_rank)
                    more = [c for c in [ev['line']] + ev['paras'] if c.lower().rstrip('.') not in (e.get('story') or '').lower()]   # a caption the story already says isn't said twice
                    ev.update(paras=([e['story']] if e.get('story') else []) + more, line=e.get('line') or ev['line'],
                              place=ev.get('place') or e.get('place') or '')
        elif kind == 'photos':
            ev = {'date': f"{c.get('year') or day.year}-{day:%m-%d}", 'line': c.get('headline') or ''}
        elif kind == 'mix':   # Darpan, 17 Nov 2026: photos from several stories or News items in one picture, his own words
            ps = [p for p in c.get('photos') or [] if isinstance(p, dict) and p.get('photo')][:MOST_PHOTOS]
            if ps:
                first = str(ps[0].get('date') or '')
                ev = {'date': first[:10] if re.match(r'\d{4}-\d\d-\d\d', first) else f'{day.year}-{day:%m-%d}', 'line': c.get('headline') or '',
                      'place': ps[0].get('place') or '', 'urls': [p['photo'] for p in ps], 'paths': None, 'posts': [], 'many': True,
                      'labels': {p['photo']: (str(p.get('date') or '')[:4], p.get('place') or '') for p in ps},
                      'paras': [p['caption'] for p in ps if p.get('caption')] if not c.get('story') else []}
        if ev is None:
            print('  chosen special not found:', c)
            continue
        for k in ('headline', 'story', 'place'):
            if c.get(k):
                ev[k] = c[k]
        if c.get('year'):
            ev['date'] = f"{c['year']}{ev['date'][4:]}"
        if c.get('story'):   # his own words win, as he typed them (blank lines are paragraphs)
            ev['paras'] = [p.strip() for p in re.split(r'\n\s*\n', str(c['story'])) if p.strip()]
        if c.get('photos'):
            ev['urls'], ev['paths'], ev['posts'] = [p.get('photo') if isinstance(p, dict) else p for p in c['photos']][:MOST_PHOTOS], None, []
            ev['many'] = True   # Darpan, 17 Nov 2026: as many photos as he turned on in the Studio, up to 20
        if isinstance(c.get('layout'), dict):   # his own arrangement from the Studio, drawn exactly (compose_layout)
            ev['layout'] = c['layout']
            switched_to(ev, c['layout'].get('from'), keep=c)
        ev['chosen'] = True
        out.append(ev)
    return out


def year_story(y, day, items, lead=None):
    """One year of the day as a special picture's story: that year's photos of the day (the chosen card's first) and every
    different caption among them as its words."""
    # Darpan, 17 Nov 2026: only photos of that exact day in that year, never a day before or after
    mine = [x for x in items if x['y'] == y and str(x.get('d', ''))[:10] == f'{y}-{day:%m-%d}']
    own = [x for x in mine if not x.get('tg')]
    mine = own or [x for x in mine if 'path' in x]   # a year before baps.org's photos (1977): the UK diary's darshans, unframed as the picture shows them
    if lead is not None:
        mine = [lead] + [x for x in mine if x['i'] != lead['i']]
    if not mine:
        return None
    caps = list(dict.fromkeys(c for c in (caption(x) for x in mine) if c and c != DARSHAN))
    return {'kind': 'year', 'date': mine[0].get('d', '')[:10] or f'{y}-{day:%m-%d}', 'place': mine[0].get('p', ''),
            'line': caps[0] if caps else f'{day.day} {day:%B} {y}', 'paras': caps[1:], 'urls': [x['i'] for x in mine[:8]],
            'paths': [x.get('path') for x in mine[:8]] if not own else None,
            'places': [x.get('p') or '' for x in mine[:8]] if not own else None}


def day_search(day, items, photos, tg_evs):
    """Darpan, 13 Nov 2026 (deep search): before the day's special moment is chosen, everything the day has is gone
    through, not only the channel's stories: every photo caption of the day in every year, every baps.org News article
    of this exact date, every history story (with or without pictures, the UK diary's too), and every festival the
    calendar gives that date in a past year. Each find is a candidate with a score; one find per year. No AI: fixed
    rules, the same day always gives the same list. Returns the candidates, the most special first."""
    mmdd = f'{day:%m-%d}'
    exact = lambda y: [x for x in items if x['y'] == y and x.get('d', '')[:10] == f'{y}-{mmdd}' and not x.get('tg')]
    found = {}

    def put(key, score, ev, why):
        ev = dict(ev, score=round(score), why=why)
        if key not in found or found[key]['score'] < ev['score']:
            found[key] = ev
    # every history story of the day
    for d in {e['date'][:10] for e in tg_evs if e['date'][5:10] == mmdd}:
        same = [e for e in tg_evs if e['date'][:10] == d]
        e = dict(max(same, key=lambda e: (bool(e.get('posts') and e.get('photos')),) + tg_rank(e)), kind='story')
        y = int(d[:4])
        score = 100 + (50 if e.get('special') else 0) + min(e.get('reposts', 1), 5)
        if e.get('channel'):   # the UK diary: its own channel's photos
            ys = year_story(y, day, [x for x in items if x.get('tg')])   # (16 Nov 2026: this was kept in d, the loop's own date, so a UK diary day with photos stopped the whole search: 'unhashable type: dict')
            e['urls'], e['paths'] = (ys['urls'], ys['paths']) if ys else ([], None)
            if ys:
                e['kind'], e['paras'] = 'year', ([e['story']] if e.get('story') else []) + [ys['line']] + ys['paras']
            score = 80
        if not ((e.get('posts') and e.get('photos')) or e.get('urls')):   # a story told without pictures: that year's photos of the day
            e['urls'] = [x['i'] for x in exact(y)[:8]]
            score -= 30
        if e.get('urls') or (e.get('posts') and e.get('photos')):
            put(d, score, e, 'history story' + (' (a big day)' if e.get('special') else ''))
    # every News article of this exact date
    paths = [e['article'] for e in news_stories(day) if e.get('article')]
    if os.path.exists(ARCHIVE_DB):
        db = sqlite3.connect(ARCHIVE_DB)
        try:
            paths += [r[0] for r in db.execute('SELECT path FROM articles WHERE substr(date, 6, 5) = ? AND year < ? AND photos > 0',
                                               (mmdd, day.year)) if r[0] not in paths]
        except sqlite3.Error as e:
            print('  the News articles could not be read:', e)
        finally:
            db.close()
    for path in paths:
        ev = news_story(path)
        if ev and ev.get('urls') and ev.get('bapa', 0) > 0:   # never a special without Bapa in it (21 Nov 2026: the 20 Nov special was a president at Akshardham, no photo of Bapa)
            words = f"{ev.get('line', '')} {' '.join(ev.get('paras') or [])[:600]}"
            put(ev['date'][:10], 50 + min(ev.get('bapa', 0), 20) + (20 if SPECIAL.search(words) else 0) + (10 if ev.get('paras') else 0) + (25 if LEADER.search(ev.get('line') or '') else 0),
                ev, 'News article')
    # every photo caption of the day, year by year, and the festival the calendar gives that date
    for y in sorted({x['y'] for x in items if not x.get('tg')}):
        mine = exact(y)
        if not mine:
            continue
        caps = list(dict.fromkeys(c for c in (caption(x) for x in mine) if c and c != DARSHAN))
        moments = [c for c in caps if is_special(c)]
        try:
            d = datetime.date(y, day.month, day.day)
            fest = (festivals(d) if cal_day(d) else old_festivals(str(d))) or []
        except Exception:
            fest = []
        if not moments and not fest:
            continue
        card = next((x for x in photos if x['y'] == y and not x.get('tg') and is_special(caption(x))), None)
        lead = card or next((x for x in mine if is_special(caption(x))), None)
        ev = year_story(y, day, items, lead=lead)
        if not ev:
            continue
        if fest:
            ev['headline'] = f"{' and '.join(fest[:2])} {y}" + (f" in {ev['place'].split(',')[0]}" if ev.get('place') else '')
            ev['paras'] = caps
        key, score = f'{y}-{mmdd}', 40 + min(len(moments), 10) * 3 + (30 if fest else 0)
        why = ', '.join(([f'{fest[0]} that year'] if fest else []) + ([f'{len(moments)} special captions'] if moments else []))
        if key in found and found[key].get('kind') == 'news':   # the same day told by an article: its words, and both count
            if same_town(town_of(found[key].get('place')), [town_of(ev.get('place'))] if town_of(ev.get('place')) else ['?']):
                found[key]['score'] += round(score / 2); found[key]['why'] += ' + ' + why
            else:   # an article about somewhere Bapa was not that day (Toronto's annakut, while he was in Gondal) stays its own find
                put(key + '-year', score, ev, why)
        else:
            put(key, score, ev, why)
    try:   # the day reports, prasangs and other sites' stories kept in archive/days (Darpan, 16 Nov 2026)
        info_finds(day, items, photos, found, put, exact)
    except Exception as e:
        print('  the day reports could not be searched:', e)
    return sorted(found.values(), key=lambda e: (-e['score'], e['date']))


def daily_specials(day, items, photos, tg_evs):
    """Darpan, 13 Nov 2026: 'want 1 special picture everyday, so choose the most special item of that day, from all the
    information you have, and if youre not sure make multiple and i will decide.' For a day with no festival picture, no
    big day and no choice of his own: the best finds of day_search(). One find clearly ahead (a history story with
    nothing near it) is the day's special for sure; otherwise the best three are made (the first goes out, the others
    wait in the Studio). An ordinary day with no find at all: the year with the most photos of the day."""
    mmdd = f'{day:%m-%d}'
    out = day_search(day, items, photos, tg_evs)
    SEARCHED[:] = [f"{e['score']:4}  {e.get('kind'):5}  {e['date']}  {e.get('place') or '':18.18}  {e.get('headline') or e.get('line')}  ({e['why']})" for e in out]
    for l in SEARCHED[:8]:
        print('  search:', l)
    if out and out[0]['score'] >= 100 and (len(out) == 1 or out[1]['score'] < out[0]['score'] - 25):
        return out[:1]
    out = out[:3]
    if not out:   # an ordinary day: the year with the most photos of the very day
        years = collections.Counter(x['y'] for x in items if x.get('d', '')[:10] == f"{x['y']}-{mmdd}" and not x.get('tg'))
        for y, _ in years.most_common(1) or [(photos[0]['y'], 0)]:
            ev = year_story(y, day, items)
            if ev:
                out.append(ev)
    return out


TITLE_WORDS = re.compile(r'\b(?:and|of|the|for|is|in|on|with|says|celebrat\w*|shibirs?|camps?|inaugurations?|mahotsavs?|festivals?|'
                         r'conventions?|assembl\w*|exhibitions?|namavali|mahapuja|arti|parayan|katha|sabha|samaiyo|yatra)\b', re.I)


def news_place(place, title=''):
    """A News article's place as a town, or '' when it is not one. The crawl takes the place from the end of the title
    after its first comma, so a title with a comma and no town gave words of the title as the place (24 Nov 2018:
    'Shri Swaminarayan Mahapuja and Shri Sahajanand Namavali', Darpan 24 Nov 2026: not to be printed as a place)."""
    parts = [p.strip() for p in (place or '').split(',') if p.strip()]
    keep = [p for p in parts if not TITLE_WORDS.search(p) and not re.search(r'\d|[\'"‘’“”]', p) and len(p.split()) <= 3]
    if not keep or (title and len(keep) < len(parts) and parts[0] in title):
        return ''
    return ', '.join(keep)


def news_day_photos(ev, day, items=(), most=None):
    """Darpan, 24 Nov 2026: a News post he chose as a special that has no photo gallery of its own (24 Nov 2018, the Shri
    Swaminarayan Arti, Mahapuja and Sahajanand Namavali: PDFs and audio only) is drawn with Bapa's photos of that very
    day from the vicharan pages, with the post's own title and words, so it is still special 2, 3... and in the pack."""
    when, most = ev['date'][:10], most or MOST_PHOTOS
    own = [x for x in items if not x.get('tg') and str(x.get('d', ''))[:10] == when]
    mine = [x for x in own if not x.get('news')] or own   # the vicharan pages first, another News gallery of the day only when they have none
    urls, places = [x['i'] for x in mine], [x.get('p') or '' for x in mine]
    if not urls and os.path.exists(ARCHIVE_DB):   # a post of another day than the picture's: that day's vicharan photos with Bapa
        db = sqlite3.connect(ARCHIVE_DB)
        try:
            rows = db.execute("SELECT album, file, place FROM photos WHERE date = ? AND source != 'news' AND is_bapa = 1 "
                              'ORDER BY rowid', (when,)).fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            db.close()
        urls = [f'https://www.baps.org/Data/Sites/1/Media/GalleryImages/{a}/WebImages/{f}' for a, f, _ in rows]
        places = [p or '' for _, _, p in rows]
    if not urls:
        return ev
    ev['urls'], ev['bapa'], ev['day_photos'] = urls[:most], len(urls), True
    if not ev.get('place'):
        ev['place'] = town_of(next((p for p in places if town_of(p)), '')) or ''
    print(f"  News post {ev.get('article')}: no gallery of its own, {len(urls)} vicharan photos of {when}" + (f" ({ev['place']})" if ev['place'] else ''))
    return ev


def verses(text):
    """A News post's verses (an arti, a kirtan, a prayer: four or more short lines in a row that end in no full stop) as
    paragraphs of their own, a verse each (its number at the end left off), and the rest of the text. Without this the
    whole Shri Swaminarayan Arti ran into the post's first sentence (24 Nov 2018)."""
    lines, out, rest, k = [l.strip() for l in (text or '').split('\n')], [], [], 0
    short = lambda l: l and len(l) < 100 and not re.search(r'[.!?:;]["”’)]?$', l)
    while k < len(lines):
        j = k
        while j < len(lines) and short(lines[j]):
            j += 1
        if j - k >= 4 and sum(bool(re.search(r'(…|\.\.\.)\s*\d*$', l)) for l in lines[k:j]) >= 2:   # a verse block: a heading (lines ending in a letter) then verses ending in '…' or their number
            head, cur = [], []
            for l in lines[k:j]:
                if not cur and not head and re.search(r'[A-Za-z\u0100-\u017f]$', l) or head and not cur and re.search(r'[A-Za-z\u0100-\u017f]$', l):
                    head.append(l); continue
                if head:
                    out.append(' '.join(head)); head = []
                cur.append(l)
                if re.search(r'(…|\.\.\.)\s*\d*$', l) and not re.search(r',\s*$', l):
                    out.append(re.sub(r'\s+\d+$', '', ' '.join(cur))); cur = []
            out += [' '.join(head)] if head else []
            out += [re.sub(r'\s+\d+$', '', ' '.join(cur))] if cur else []
            k = j
        else:
            rest += lines[k:max(j, k + 1)]
            k = max(j, k + 1)
    return out, '\n'.join(rest)


def news_story(path):
    """A baps.org News article as a special picture's story: its saved line (archive/news/lines.json) or its title,
    its place and its gallery photos, from the archive's database."""
    ev = None
    try:
        lines = json.load(open(os.path.join(HERE, 'archive', 'news', 'lines.json'), encoding='utf-8'))
        k = next((k for k, v in lines.items() if v.get('article') == path), None)
        if k:
            ev = {'date': k[:10], 'place': lines[k].get('place', ''), 'line': lines[k]['line'], 'whatsapp': lines[k].get('whatsapp')}
    except (OSError, ValueError):
        pass
    if not os.path.exists(ARCHIVE_DB):
        return ev
    db = sqlite3.connect(ARCHIVE_DB)
    try:
        row = db.execute('SELECT date, place, title FROM articles WHERE path = ?', (path,)).fetchone()
        if row and not ev:
            ev = {'date': row[0][:10], 'place': news_place(row[1], row[2]), 'line': row[2] or ''}
        if ev:
            # photos with Bapa in them first (the archive's own mark), in the gallery's order
            rows = db.execute('SELECT a.album, a.file, COALESCE(p.is_bapa, 0) FROM article_photos a LEFT JOIN photos p '
                              'ON p.album = a.album AND p.file = a.file WHERE a.path = ? ORDER BY a.rowid', (path,)).fetchall()
            rows = [r for r in rows if r[2]] + [r for r in rows if not r[2]]
            ev['urls'] = [f'https://www.baps.org/Data/Sites/1/Media/GalleryImages/{a}/WebImages/{f}' for a, f, _ in rows[:8]]
            ev['bapa'] = sum(1 for r in rows if r[2])
            ev['kind'] = 'news'; ev['article'] = path
            try:   # its PDFs (with their covers) and audio, when the crawl kept them (tools/build_archive.py article_files)
                ev['files'] = [dict(kind=k, title=t, url=u, cover=c) for k, t, u, c in
                               db.execute('SELECT kind, title, url, cover FROM article_files WHERE path = ? ORDER BY rowid', (path,))]
            except sqlite3.Error:   # a database from before 24 Nov 2026
                pass
            text = (db.execute('SELECT text FROM articles WHERE path = ?', (path,)).fetchone() or [''])[0] or ''
            # the picture's words are English: a line in Gujarati or Hindi script is left out (its English translation is
            # in the post too), and so is the title said again and the site's own note of things still to come
            title = (row[2] if row else '') or ''
            indic = lambda l: len(re.findall(r'[\u0900-\u0AFF]', l)) > .3 * max(1, len(re.findall(r'\w', l)))
            text = '\n'.join(l for l in text.split('\n') if not indic(l) and l.strip() != title.strip()
                             and not re.match(r'\s*\(?Please Note\b', l, re.I))
            verse, text = verses(text)
            text = re.sub(r'^\s*Photo Gallery\b', '', text)
            text = re.sub(r'[^.()]{0,80}\(\d+ photos?\)', ' ', text)   # the gallery links at its top ('Chopada Pujan (42 photos)')
            text = re.sub(r'^\s*Introduction\b', '', ' '.join(text.split()))
            words = len(text.split())
            if words and len(re.findall(r'[.!?](\s|$)', text)) < words / 45:   # not written words: the gallery's captions run together
                caps = [c for (c,) in db.execute('SELECT DISTINCT p.caption FROM article_photos a JOIN photos p ON p.album = a.album '
                                                 'AND p.file = a.file WHERE a.path = ? AND p.caption IS NOT NULL ORDER BY a.rowid', (path,))]
                caps = list(dict.fromkeys(tidy(c).strip().rstrip('.') for c in caps if c and len(c.split()) > 2))[:14]
                text = '. '.join(caps) + ('.' if caps else '')
            paras, cur = [], ''
            for sent in re.split(r'(?<=[.!?])\s+(?=[A-Z"“])', text):   # the site keeps no paragraphs: about three sentences each
                cur = (cur + ' ' + sent).strip()
                if len(cur) > 260:
                    paras.append(cur); cur = ''
            paras = verse + paras + ([cur] if cur else [])
            if paras:
                ev['paras'] = paras
    finally:
        db.close()
    return ev


# Darpan, 16 Nov 2026: 'the daily 2pm On this day picture, and a special picture every single day, to always try to use
# all the new information we have collected about Bapa's days': what the old BAPS website wrote of each day at the time
# (day reports and prasangs, 1999 to 2011), the Daily Satsang prasangs, the old website's own photos and captions, and
# akshardham.com's stories. tools/day_info.py gathers them into archive/days/MM-DD.json; nothing is read from any of
# those sites on the day, and where a thing came from is never drawn on a picture. No AI: fixed rules, the website's own
# sentences.
DAYS_DIR = os.path.join(HERE, 'archive', 'days')
SATSANG_SITE = os.environ.get('SATSANG_SITE', 'https://bapas-diary.com/data/bprasang/{mmdd}.json')   # newer Daily Satsang prasangs than our saved copy
_INFO = {}
MOMENT = re.compile(r"pratishtha|inaugurat|foundation|shilanyas|sanctified (?:a|the) (?:plot|land|site)|ground.?breaking|khat.?muhurt|diksha\b|"
                    r"initiat|yagna|annakut|patotsav|centenary|jayanti|rath.?yatra|opened|consecrat|unveil|released|first\b|"
                    r"president|prime minister|governor|chief minister", re.I)
PAST = {'performed': 'performs', 'inaugurated': 'inaugurates', 'sanctified': 'sanctifies', 'laid': 'lays', 'visited': 'visits', 'blessed': 'blesses',
        'consecrated': 'consecrates', 'initiated': 'initiates', 'gave': 'gives', 'celebrated': 'celebrates', 'installed': 'installs',
        'invoked': 'invokes', 'opened': 'opens', 'presided': 'presides', 'attended': 'attends', 'released': 'releases', 'offered': 'offers',
        'lit': 'lights', 'addressed': 'addresses', 'unveiled': 'unveils', 'observed': 'observes', 'arrived': 'arrives', 'departed': 'departs',
        'honoured': 'honours', 'honored': 'honours', 'showered': 'showers', 'discoursed': 'discourses', 'met': 'meets', 'made': 'makes',
        'placed': 'places', 'conducted': 'conducts', 'welcomed': 'welcomes', 'carried': 'carries', 'wrote': 'writes', 'sang': 'sings', 'said': 'says'}
PRESENT = re.compile(r"in the (?:divine )?presence of (?:His Holiness |HH |Param Pujya )?(?:Pramukh|Mahant) Swami|"
                     r"(?:Swamishri|(?:Pramukh|Mahant) Swami Maharaj|Bapa) (?:also |then |personally |himself )?(?:arrived|visited|blessed|performed|inaugurated|"
                     r"presided|graced|consecrated|sanctified|addressed|met|welcomed|greeted|was welcomed|gave darshan|laid|unveiled|attended|led)\b", re.I)
LEADER = re.compile(r'\b(president|prime minister|king|queen|prince|chancellor|governor|minister|mayor|ambassador)\b', re.I)   # a leader's visit (Darpan, 16 Nov 2026)
LEAD_IN = (r"^(?:(?:At|By|Around|At about|At around) (?:about |around )?\d{1,2}[.:]\d\d ?(?:[ap]\.?m\.?|noon)?(?: \(IST\))?,?\s+|"
           r"(?:In|During|On) the (?:morning|evening|afternoon)(?: assembly| satsang assembly)?,?\s+|This (?:morning|evening|afternoon),?\s+|"
           r"(?:Thereafter|Then|Later|Finally|Afterwards|Also),?\s+|(?:After|Following|Prior to|Before) [^,.]{3,60},\s+)+")


def sentences(text):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+(?=[A-Z“"‘])', text or '') if s.strip()]


def day_info(day):
    """What archive/days holds for this date, year by year (past years only): {year: {pl, o, w, pr, ds, st, ph}}, see
    tools/day_info.py. The website's newer Daily Satsang prasangs of the date join it when the website answers."""
    mmdd = f'{day:%m-%d}'
    if (mmdd, day.year) in _INFO:
        return _INFO[mmdd, day.year]
    try:
        info = json.load(open(os.path.join(DAYS_DIR, mmdd + '.json'), encoding='utf-8'))
    except (OSError, ValueError):
        info = {}
    info = {int(y): v for y, v in info.items() if int(y) < day.year}
    norm = lambda ps: re.sub(r'\W+', '', ' '.join(ps).lower())[:80]
    try:   # {"YYYY": [[place, who, title, [English paragraphs], [Gujarati paragraphs], link]]}
        new = json.loads(fetch(SATSANG_SITE.format(mmdd=mmdd), tries=1, timeout=12).decode('utf-8'))
        for y, rows in new.items():
            for r in rows if int(y) < day.year else []:
                have = {norm(d['w']) for d in info.get(int(y), {}).get('ds', [])}
                en = [' '.join(p.split()) for p in r[3] if p.strip()]
                if en and norm(en) not in have:
                    info.setdefault(int(y), {}).setdefault('ds', []).append({'t': (r[2] or '').strip(), 'p': r[0] or '', 'who': r[1] or '', 'w': en})
    except Exception as e:
        if '404' not in str(e):   # no file for a date is the website's way of saying it has no prasang of that date
            print('  the website\'s newer Daily Satsang prasangs could not be read, the saved ones are used:', e)
    _INFO[mmdd, day.year] = info
    return info


def day_line(v, doing=False):
    line = _day_line(v, doing)   # no dashes on a card (Darpan's rule), and no stray comma before a bracket
    return re.sub(r',\s*\(', ' (', re.sub(r'\s+[-\u2013\u2014]+\s+', ': ', line))


def _day_line(v, doing=False):
    """The one moment of a day report that a card can say in a line, in the old website's own sentence, turned to read
    like the other cards ('Swamishri performed the murti-pratishtha rituals of...' -> 'Performs the murti-pratishtha
    rituals of...'). '' when the report tells of no one-off moment, or its sentence doesn't turn cleanly.
    doing=True (Darpan, 21 Nov 2026, 'add all this information in, as best as possible, when appropriate'): any sentence
    of what Swamishri did that day ('Visits the famous Govind Dev Mandir...'), for a card whose own caption says nothing."""
    said = sentences(' '.join(v.get('w') or []))
    travel = lambda s: bool(re.match(r"(?:\S+\s+){0,8}?Swamishri (?:then |also )?(?:arrived|departed|left|reached|returned|travelled)\b", s))
    for s in [s for s in said if not travel(s)]:   # what he did, never how he got there ('Departs for Khambhda village to perform...' is not the moment, 17 Nov 2026)
        if not (MOMENT.search(s) or doing) or len(s) > 260 or re.search(r'[“”"]', s):
            continue
        if GUEST.search(s) and not western(s):   # meeting and honouring guests is every day (Darpan, 20 Oct 2026)
            continue
        s = re.sub(LEAD_IN, '', s).rstrip('.').strip()
        if s.count('(') != s.count(')'):   # a sentence the split broke at an abbreviation ('Dharampur (S. Gujarat)')
            continue
        m = re.match(r"^Swamishri (?:also |then )?(\w+) (.+)$", s)
        if m and m.group(1).lower() in PAST and (MOMENT.search(s) or doing):
            rest = re.sub(r"\b(and|then) (?:also |then )?(" + '|'.join(PAST) + r")\b", lambda k: f'{k.group(1)} {PAST[k.group(2)]}', m.group(2))
            line = tidy(f"{PAST[m.group(1).lower()].capitalize()} {rest}")
            if re.search(r'\b(?:and|then) (?:also )?\w+ed\b', line) or caption_fault(line):   # a second thing he did that would still read as the past
                continue
            if doing and (EVERYDAY.search(line) or JUST_A_FACE.search(line) or GUEST.search(line) or re.match(r'(?i)\w+ (?:\w+ )?(?:him|her|them|it|these|those|this|both)\b', line)
                          or re.search(r'\b(?:' + '|'.join(PAST) + r')\b', line.split(' ', 1)[-1]) or re.search(r'\b(?:Dr|Mr|Mrs|Shri|St|[ap]\.m)$|\(For |\(\s*Detailed|\bcheck:|\b(?:our|we|us|saw|went|met|took|sat|spoke|came|was|were|had)\b', line)
                          or len(line.split()) < 4):   # nothing that only the sentence before explains, no everyday line, no meeting
                continue
            return line
        m = re.match(r"^The (.+?) (?:was|were) (?:carried out|performed|held|celebrated)\b", s)
        if m and MOMENT.search(m.group(1)):
            return tidy(m.group(1)[0].upper() + m.group(1)[1:])
    return ''


def same_town(p, towns):
    """True when the card's town is one of the day report's towns, however each spells it ('Khambhada' and 'Khambda',
    'Ahmedabad' and 'Amdavad'), or the report names no town."""
    norm = lambda t: re.sub(r'[^a-z]', '', re.sub(r'\s*\(.*?\)', '', t or '').lower()).replace('amdavad', 'ahmedabad').replace('baroda', 'vadodara')
    p, towns = norm(p), [norm(t) for t in towns if norm(t)]
    if not towns:
        return True
    return bool(p) and any(p in t or t in p or difflib.SequenceMatcher(None, p, t).ratio() >= .75 for t in towns)


def day_extras(day, items):
    """Before the day's photos are judged: a baps.org photo whose caption is only its album's title gets the old website's
    own caption of that very photo, and the old website's photos of the exact date join the day (only ones the website
    project's face files say show Bapa clearly; make.py's own face check then looks at each as at any photo)."""
    mmdd = f'{day:%m-%d}'
    try:
        caps = json.load(open(os.path.join(DAYS_DIR, 'captions.json'), encoding='utf-8'))
    except (OSError, ValueError):
        caps = {}
    n = 0
    for x in items:
        k = baps_key(x.get('i') or '')
        v = k and caps.get(f'{k[0]}/{k[1]}')
        if v and ' '.join((x.get('c') or '').split()).lower() in ('', v[0].lower()):
            x['c'] = v[1]; n += 1
    have, extra = {x['y']: x.get('p', '') for x in items}, []
    for y, v in day_info(day).items():
        towns, per = v.get('pl') or [], collections.Counter()
        for ph in v.get('ph') or []:
            album, file, cap, rel = ph[:4]
            per[cap] += 1
            if per[cap] > 2:   # two of each moment at most, as from the vicharan pages
                continue
            where = (ph[4] if len(ph) > 4 else '') or (towns[0] if len(towns) == 1 else '') or have.get(y, '') or (towns[0] if towns else '')
            extra.append({'y': y, 'd': f'{y}-{mmdd}', 'p': where, 'c': cap, 'rel': rel, 'old': True,
                          'i': f'https://photos.bapas-diary.com/o/{album}/{urllib.parse.quote(file)}'})
    items += extra
    if n or extra:
        print(f'  + {len(extra)} photos of Bapa from the old BAPS website, {n} photos given the old website\'s own caption')


def fuller(c, line):
    """True when line tells the caption c's moment in more words: nearly every word of c that matters is in it."""
    key = lambda t: {re.sub(r'(?:es|s|ed|ing)$', '', w) for w in re.findall(r'[a-z]{4,}', t.lower().replace('-', ' '))} - {'with', 'from', 'that', 'this', 'bapa', 'during', 'their'}
    mine, its = key(c), key(line)
    return len(line) > len(c) + 15 and bool(mine) and len(mine & its) >= .75 * len(mine)


def story_words(v):
    """A year's written story of the day for its story card: (title, words). The day report's own sentences first,
    then a Daily Satsang prasang, a prasang of the old website, or the Jivan Charitra's day."""
    bapa = lambda t: re.sub(r'\bSwamishri\b', 'Bapa', ' '.join((t or '').split()))
    for k in ('w', 'ds', 'pr', 'jc'):
        for e in (v.get(k) or []):
            if k == 'w':
                said = [x for x in sentences(' '.join(v['w'])) if not re.search(r'\(\s*Detailed|For more', x)]
                return '', bapa(' '.join(said))
            title, words = bapa(e.get('t') or ''), bapa(' '.join(e.get('w') or []))
            if title.isupper():
                title = title.title()
            if words or title:
                return title, words
    return '', ''


STORY_CARDS = False   # Darpan, 1 Dec 2026: 'no i only want photos changed my mind'. Photos only on the 2pm picture.


def story_cards(day, photos):
    """Darpan, 23 Nov 2026 ('yes story cards'): a year with a written story of the very day (a day report, a Daily
    Satsang prasang, an old website prasang or the Jivan Charitra) but no photo gets a card of words on the cord, with
    its year and town, like the website's story boxes. The photos stay as they are; only the drawn picture has them."""
    have = {x['y'] for x in photos}
    out = []
    for y, v in sorted(day_info(day).items()):
        if y in have or y >= day.year:
            continue
        title, words = story_words(v)
        if not words and not title:
            continue
        where = next((t for t in (v.get('pl') or []) if is_town(t)), '') or next((e.get('p') for k in ('ds', 'jc') for e in (v.get(k) or []) if is_town(e.get('p'))), '')
        print(f"  {y} story card ({where or 'no town'}): {title + ': ' if title else ''}{words[:90]}")
        line = day_line(v) or day_line(v, doing=True) or title   # the gist under the card at the usual size, the whole story on it
        out.append({'y': y, 'd': f'{y}-{day:%m-%d}', 'p': where, 'c': '', 'cap': line, 'i': '', 'words': (title, words),
                    'im': None, 'face': None, 'sim': 0, 'crop': 'whole'})
    return sorted(photos + out, key=lambda x: x['y'])


def story_panel(x, w, h):
    """The words of a story card in the photo's place: a deep maroon panel, a gold title, the story in ivory, as large
    as the whole story fits; only at the smallest size does it end at the last whole sentence."""
    w, h = round(w), round(h)
    im = Image.new('RGB', (w, h)); d = ImageDraw.Draw(im)
    for j in range(h):
        t = j / h
        d.line((0, j, w, j), fill=tuple(round(a + (b - a) * t) for a, b in zip(style.MAROON_GLOW, style.MAROON_OUT)))
    title, words = x['words']
    pad = w * .07
    tw = w - 2 * pad
    for size in (.075, .068, .062, .056, .05, .045, .041, .037, .034):
        bf, tf = garamond(w * size, 500), garamond(w * size * 1.1, 700)
        lh = bf.size * 1.22
        tl = wrap(d, title, tf, tw, 3, shorten=False) if title else []
        bl = wrap(d, words, bf, tw, 99, shorten=False) if words else []
        th = len(tl) * tf.size * 1.2 + (bf.size * .5 if tl and bl else 0)
        if th + len(bl) * lh <= h - 2 * pad - w * .04:
            break
    else:   # still too long at the smallest size: whole sentences only
        room = int((h - 2 * pad - w * .04 - th) // lh)
        bl = bl[:max(1, room)]
        text = ' '.join(bl)
        ends = [m.end() for m in re.finditer(r'[.!?][”"’]?(?=\s|$)', text)]
        if ends and len(bl) > 1:
            bl = wrap(d, text[:ends[-1]], bf, tw, 99, shorten=False)
    block = len(tl) * tf.size * 1.2 + (bf.size * .5 if tl and bl else 0) + len(bl) * lh
    y = (h - block) / 2 + w * .02
    diamond(d, w / 2, y - w * .045, w * .014, GOLD)
    for l in tl:
        d.text((w / 2, y + tf.size * .9), l, font=tf, fill=GOLD, anchor='ms'); y += tf.size * 1.2
    y += bf.size * .5 if tl and bl else 0
    for l in bl:
        d.text((w / 2, y + bf.size * .9), l, font=bf, fill=CAPTION_IVORY, anchor='ms'); y += lh
    return im


def tell_days(day, photos):
    """Darpan, 16 Nov 2026 ('for each year you show, look at that date in all of the above and try to bring the day's
    story into the picture and its words'): a card of the very day whose own caption says nothing of that day ('Darshan',
    'In a divine mood', 'Blesses the assembly') says the day report's moment instead, when the report has one and the
    photo is from one of the report's towns. A card that already tells a moment keeps its own words."""
    info = day_info(day)
    for x in photos:
        v = info.get(x['y'])
        if not v or x.get('tg') or x.get('cap') or x.get('d', '')[:10] != f"{x['y']}-{day:%m-%d}":
            continue
        c = caption(x)
        if c and c != DARSHAN and (MOMENT.search(c) or SPECIAL.search(c) or not EVERYDAY.search(c) and not JUST_A_FACE.search(c)):
            # (16 Nov 2026: 'Blesses the murti-pratishtha assembly' is a moment of its own and keeps its words.) Darpan,
            # 23 Nov 2026 ('you are shortening the extra information too much'): when the day report tells the same
            # moment in more words ('Performs murti-pratishtha rituals' -> '...of the murtis for new BAPS hari mandirs in
            # Charvi, Jamalpor and Nimeta'), the card says the report's whole sentence
            full = next((l for l in (day_line(v), day_line(v, doing=True)) if l and not caption_fault(l) and fuller(c, l)), '')
            if full and same_town(place(x), v.get('pl') or []):
                print(f"  {x['y']} card says the day's story in full: '{full}' (its own caption: '{c}')")
                x['cap'], x['told'] = full, True
            continue
        line = next((l for l in (day_line(v), day_line(v, doing=True), *(v.get('yt') or [])) if l and not caption_fault(l)), '')
        if not line or not same_town(place(x), v.get('pl') or []):
            continue
        print(f"  {x['y']} card says the day's story: '{line}' (its own caption: '{c}')")
        x['cap'], x['told'] = line, True


def info_finds(day, items, photos, found, put, exact):
    """The deep search's finds from archive/days: each year's day report (with its prasangs and any Daily Satsang
    prasang of that day) as one story with every word of it, and each akshardham.com story of the date."""
    mmdd = f'{day:%m-%d}'
    for y, v in day_info(day).items():
        key, mine = f'{y}-{mmdd}', exact(y)
        life = [w for j in v.get('jc') or [] for w in ([j['t']] if j.get('t') else []) + j['w']]
        if life and key in found and found[key].get('kind') == 'story':   # the life story tells the channel's day too: its words join, nothing is lost
            e = found[key]
            told = ' '.join(e.get('paras') or full_story(e) or [e.get('story') or e.get('line') or '']).lower()
            e['paras'] = (e.get('paras') or full_story(e) or [w for w in [e.get('story') or e.get('whatsapp') or e.get('line')] if w]) + [w for w in life if w.lower()[:60] not in told]
            e['score'] += 20; e['why'] += ' + Jivan Charitra'
            life = []
        guru = 'Pramukh Swami Maharaj' if datetime.date(y, day.month, day.day) < GURU_CHANGE else 'Mahant Swami Maharaj'
        paras = list(v.get('w') or [])
        for p in v.get('pr') or []:
            paras += ([p['t']] if p.get('t') else []) + [w for w in p['w'] if w not in paras]
        sat = [w for d in v.get('ds') or [] for w in ([d['t']] if d.get('t') else []) + d['w']]
        sat = [w for k, w in enumerate(sat) if w not in sat[:k] or len(w) < 40]   # several prasangs of one assembly share their opening paragraph: once
        sat += life   # the Jivan Charitra's story of that day, after the reports
        words = ' '.join(paras + sat)
        if words and mine:
            line = day_line(v)
            score = 45 + (25 if v.get('o') else 0) + (20 if line else 0) + min(len(MOMENT.findall(words)), 5) * 3 + min(len(words) // 300, 10) + (15 if sat else 0) + (20 if life else 0)
            why = ', '.join(w for w in ('day report' if paras else '', f"{v['o']}" if v.get('o') else '', 'a moment of its own' if line else '',
                                        'Daily Satsang prasang' if any(v.get('ds') or []) else '', 'Jivan Charitra' if life else '') if w)
            if key in found and found[key].get('kind') == 'news' and not (v.get('pl') and same_town(town_of(found[key].get('place')), v['pl'])):
                key = key + '-year'   # that day's article is about another town: Bapa's own day is a find of its own
            if key in found:   # the same day already found by its captions, an article or a history story: both count, and no word is lost
                e = found[key]
                e['score'] += round(score / 2); e['why'] += ' + ' + why
                if e.get('kind') == 'year':   # the day's report first, then what the photos' own captions add
                    caps = [c for c in [e.get('line')] + list(e.get('paras') or []) if c and len(c.split()) > 2 and c.lower().rstrip('.') not in words.lower()]
                    if line and not e.get('headline'):   # the report's own sentence names the moment better than the first photo's caption
                        e['headline'] = f'{guru} {line[0].lower()}{line[1:]}' if line.split()[0].lower() in PAST.values() else line
                    e['paras'] = paras + sat + (['. '.join(c.rstrip('.') for c in caps) + '.'] if caps else [])
                elif e.get('paras'):
                    e['paras'] = list(e['paras']) + [p for p in paras + sat if p not in e['paras']]
            else:
                card = next((x for x in photos if x['y'] == y and not x.get('tg') and x in mine), None) or next((x for x in photos if x['y'] == y and not x.get('tg')), None)
                ev = year_story(y, day, items, lead=card if card in mine else None)
                if ev:
                    town = (ev.get('place') or '').split(',')[0] or (v.get('pl') or [''])[0]
                    ev['paras'] = paras + sat
                    ev['headline'] = (f"{v['o']} {y}" + (f' in {town}' if town else '') if v.get('o') else
                                      (f'{guru} {line[0].lower()}{line[1:]}' if line.split()[0].lower() in PAST.values() else line) if line and len(line) < 150 else
                                      next((d['t'] for d in (v.get('jc') or []) + (v.get('ds') or []) if d.get('t')), '') or f'{day.day} {day:%B} {y}' + (f' in {town}' if town else ''))
                    put(key, score, ev, why)
        for st in v.get('st') or []:
            urls = ['archive:' + rel for rel in st.get('ph') or []]   # the files are only in his archive; no website is asked
            twin = any(e.get('kind') == 'news' and e['date'][:10] == f'{y}-{mmdd}' and difflib.SequenceMatcher(None, (e.get('line') or '').lower()[:60], st['t'].lower()[:60]).ratio() > .6 for e in found.values())
            there = PRESENT.search(' '.join([st['t']] + list(st['w'])))   # Bapa himself was there (21 Nov 2026: never a special without Bapa)
            key = f'{y}-{mmdd}'
            if not urls and there and key in found and st.get('w'):   # a story with no photo of its own: its words join that year's find, nothing is lost
                e = found[key]
                told = ' '.join(e.get('paras') or []).lower()
                add = [w for w in st['w'] if w.lower()[:60] not in told]
                if add:
                    e['paras'] = list(e.get('paras') or []) + add
                    e['score'] += 10; e['why'] += ' + ' + st['t'][:40]
                continue
            if urls and st.get('w') and not twin and there:   # baps.org News told the same visit: that find already stands
                leader = LEADER.search(st['t'])
                put(f'{y}-{mmdd}-site', 60 + (25 if leader else 0) + min(len(urls), 5),
                    {'kind': 'site', 'date': f'{y}-{mmdd}', 'place': st.get('p') or '', 'headline': st['t'], 'line': st['t'], 'paras': list(st['w']),
                     'urls': urls, 'rels': {u: u[8:] for u in urls}}, 'akshardham.com story' + (' (a leader\'s visit)' if leader else ''))


UNFRAME_CAPTION = 124   # the channel's caption written along the bottom of the darshan (Darpan, 22 Oct 2026: '...uja ashirwad - London' still showed at 88)


def unframe(items):
    """The Satpurush in UK & Europe photos come in the channel's frame (its title above, the date below, a caption
    written along the bottom of the darshan): keep only the darshan, above its written caption."""
    for x in items:
        if not x.get('unframe') or 'path' not in x or x['path'].endswith('-darshan.jpg'):
            continue
        out = x['path'][:-4] + '-darshan.jpg'
        if not os.path.exists(out):
            im = Image.open(x['path']).convert('RGB')
            g = np.asarray(im.convert('L'), dtype=float)
            h = g.shape[0]
            if im.width / h > .8 or h < 600:
                x.pop('path'); continue   # not the channel's frame
            d = np.abs(np.diff(g, axis=0)).mean(axis=1)   # the darshan's top and bottom are the sharpest lines across the frame
            top = int(np.argmax(d[int(.15 * h):int(.32 * h)])) + int(.15 * h) + 1
            bottom = int(np.argmax(d[int(.6 * h):int(.85 * h)])) + int(.6 * h) + 1
            if d[top - 1] < 20 or d[bottom - 1] < 20 or bottom - top < .4 * h:
                x.pop('path'); continue
            im = im.crop((0, top, im.width, bottom - UNFRAME_CAPTION))
            im.resize((im.width * 2, im.height * 2), Image.LANCZOS).save(out, quality=95)   # the channel's photos are small: twice the size finds his face more often
        x['path'] = out


tg_rank = lambda e: (bool(e.get('special')), not e.get('channel'), e.get('reposts', 1), -int(e['date'][:4]))   # Today in BAPS History leads, the UK diary follows


TELL_DAYS = 360   # a word on fewer days of the year than this (murti, not performs or blesses) ties a card to a story


def tells(x, e, limit=None):
    """True when the card x shows the channel's story e: the card is the channel's own photo of that day and town, or
    a photo of that day and town whose caption shares one of the story's uncommon words ('pratishtha', 'murti').
    Darpan, 31 Oct 2026: 2020's Nenpur card showed 'Blesses the PhD thesis', so the murti pratishtha of that same
    day was in neither the footer nor his caption; a card of the same day and town is not enough."""
    town = lambda p: re.split(r'[,(]', p or '')[0].strip().lower()
    if x.get('d', '')[:10] != e['date'][:10] or town(x.get('p')) != town(e.get('place')):
        return False
    if x.get('tg') or (x.get('post') and x.get('post') == e.get('url')):
        return True
    words = lambda c: {w for v in caption_words(c) for w in v.split('-') if w}   # 'Murti-Pratishtha' is two words
    story = words(f"{e.get('line') or ''} {e.get('card') or ''}") - words(e.get('place'))
    days = word_days()
    return any(SPECIAL.search(w) or days.get(w, 0) < (limit or TELL_DAYS) for w in story & words(x.get("c")))


def news_stories(day):
    """The saved story lines of the baps.org News articles of this English date in earlier years (archive/news/lines.json:
    {'YYYY-MM-DD#article number': {place, line, article}}), oldest first."""
    try:
        lines = json.load(open(os.path.join(HERE, 'archive', 'news', 'lines.json'), encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [dict(v, date=k[:10], news=True) for k, v in sorted(lines.items()) if k[5:10] == f'{day:%m-%d}' and int(k[:4]) < day.year]


def tg_story(evs, photos):
    """The story for the history line: never one a card already tells (Darpan, 19 Oct 2026: the older darshan card
    comes first, the line must say something different)."""
    left = [e for e in evs if not any(tells(x, e) for x in photos) and not e.get('channel')]   # the footer stays Today in BAPS History
    return max(left, key=tg_rank, default=None)


# The BAPS calendar, every day from 2010 to 2027 (calendar/baps-calendar.json, read from baps.org/Calendar). Darpan
# chose, 24 Oct 2026, from the calendar mockups: the Indian date in the bottom line, a small gold tab on a card taken on
# a festival, an 'Every Diwali' picture on big days, and calendar lines in the 2pm caption. 25 Oct 2026: the title is
# only ever the date; what is coming up goes in the caption; festivals follow the Indian date, birthdays and
# anniversaries the English date; and only the days he kept (DAYS, FIXED) are shown.
CALENDAR = {}
# the calendar's festivals and notes Darpan kept, as they are shown (Indian date)
DAYS = [(r'^diwali$', 'Diwali'), (r'annakut', 'Annakut'), (r'\bbestu|^new year$', 'New Year'), (r'janmashtami', 'Janmashtami'),
        (r'guru purnima', 'Guru Purnima'), (r'vasant panch', 'Vasant Panchami'), (r'^holi', 'Holi'),
        (r'pushpadol|dhuleti', 'Pushpadolotsav'), (r'ram ?navm', 'Ram Navami'), (r'hari.?nom|swaminarayan jayanti', 'Swaminarayan Jayanti'),
        (r'rathyatra', 'Rathyatra'), (r'jal jhilani', 'Jal Jhilani Ekadashi'), (r'^prabodhini ekadashi$', 'Prabodhini Ekadashi'),
        (r'^dev diwali$', 'Dev Diwali'), (r'akshar purnima', 'Akshar Purnima'), (r'shri hari navmi', 'Shri Hari Navmi'),
        (r'hindola prarambh', 'Hindola begins'), (r'hindola samapt', 'Hindola ends'), (r'devpodhi|devshayani', 'Devpodhi Ekadashi'),
        (r'vagh baras$', 'Vagh Baras'), (r'dhan te|dhan tray', 'Dhan Teras'), (r'kali ch?audas', 'Kali Chaudas'), (r'^bhai b', 'Bhai Beej'),
        (r'la+bh pancham', 'Labh Pancham'), (r'makar sankranti', 'Makar Sankranti'), (r'shivratri', 'Shivratri'),
        (r'raksha bandhan', 'Raksha Bandhan'), (r'republic day', 'Republic Day'), (r'independence day', 'Independence Day'),
        (r'jagaswami', 'Jagaswami Jayanti'), (r'grahan', 'Eclipse'), (r'shra+d+h', 'Shraddh'), (r'dhanurmas prarambh', 'Dhanurmas begins'),
        (r'dhanurmas (samapt|purn|end)', 'Dhanurmas ends'), (r'holashtak', 'Holashtak begins')]
ONCE = {'Shri Hari Navmi': 'Kartak', 'Akshar Purnima': 'Magshar'}   # on the calendar every month, shown once a year
# birthdays and anniversaries on their English date (Darpan, 25 Oct 2026); the calendar's tithi days for them are not used
FIXED = {'01-20': 'Gunatitanand Swami Diksha Day', '01-23': 'Yogiji Maharaj Smrutiparva', '01-31': 'Shastriji Maharaj Jayanti',
         '03-20': 'Bhagatji Maharaj Jayanti', '05-10': 'Shastriji Maharaj Smrutiparva', '05-21': 'Pramukh Varni Din',
         '05-23': 'Yogiji Maharaj Jayanti', '06-01': 'Bhagwan Swaminarayan Smrutiparva', '08-13': 'Pramukh Swami Maharaj Smrutiparva',
         '09-13': 'Mahant Swami Maharaj Jayanti', '10-11': 'Gunatitanand Swami Smrutiparva', '10-17': 'Gunatitanand Swami Jayanti',
         '11-07': 'Bhagatji Maharaj Smrutiparva', '12-07': 'Pramukh Swami Maharaj Jayanti'}
# Only photos whose caption says they are from the day go on its 'Every <day>' picture (Darpan, 25 Oct 2026: all the
# years of Bapa celebrating it, never random photos of that day). Fewer years than FEST_MIN: no picture.
BIG = {'Diwali': r'diwali|deepavali|chopda|sharda.?pujan|lakshmi.?pujan|account books',
       'Annakut': r'annakut|new year|bestu|nutan varsh',
       'Janmashtami': r'janmashtami|janmotsav|krishna|nand mahotsav|panjari',
       'Swaminarayan Jayanti': r'hari.?nom|ram.?navmi|swaminarayan jayanti|janmotsav',
       'Guru Purnima': r'guru.?purnima|guru.?pujan|guru.?bhakti',
       'Pramukh Swami Maharaj Jayanti': r'jayanti|birthday|janma|janmotsav',
       'Mahant Swami Maharaj Jayanti': r'jayanti|birthday|janma|janmotsav',
       'Gunatitanand Swami Jayanti': r'gunatitanand|jayanti|birthday|janma',
       'Pushpadolotsav': r'pushpadol|fuldol|dhuleti|colou?red water|saffron.scented'}
FEST_MIN = 5


# ---- the festival pictures' dress (Darpan, 30 Oct 2026): Every Diwali is a night sky with fireworks in the free
# corners and down the sides, little coloured bulbs along each cord, a lit diya at the foot of every card, and a row of
# diyas along the bottom edge either side of the footer line (31 Oct 2026: 'more fireworks in the background and diyas
# along the bottom')
HOLI = [(255, 61, 127), (255, 212, 0), (53, 199, 89), (61, 183, 255), (255, 138, 26), (176, 92, 255)]
FEST_DRESS = {'Diwali': dict(top=(10, 8, 26), glow=(150, 80, 20), fireworks=True, bulbs=True, foot='diya', diyas=True),
              'Annakut': dict(glow=(190, 100, 20), sweets=True, corners='food'),   # Darpan, 31 Oct 2026: Indian food only, stacked in the free corners, nothing on the cards
              # Every Fuldol (Darpan, 16 Nov 2026): soft puffs of colour in the corners, a cord of coloured beads, a little
              # tray of gulal heaps at the foot of every card
              'Pushpadolotsav': dict(glow=(170, 40, 90), puffs=HOLI, beads=HOLI[:5], foot='gulal')}


def drawn(size, draw):
    """Draw at 4x on a clear square and shrink, so small pictures stay smooth."""
    s = size * 4
    im = Image.new('RGBA', (s, s), (0, 0, 0, 0))
    draw(im, ImageDraw.Draw(im), s)
    return im.resize((size, size), Image.LANCZOS)


def draw_diya(im, d, s):
    g = Image.new('RGBA', im.size, (0, 0, 0, 0))
    ImageDraw.Draw(g).ellipse((s * .2, s * 0, s * .8, s * .6), fill=(255, 170, 40, 140))
    im.alpha_composite(g.filter(ImageFilter.GaussianBlur(s * .07)))
    d.polygon([(s * .5, s * .06), (s * .6, s * .3), (s * .6, s * .42), (s * .5, s * .5), (s * .4, s * .42), (s * .4, s * .3)], fill=(255, 150, 30))
    d.polygon([(s * .5, s * .18), (s * .555, s * .34), (s * .5, s * .46), (s * .445, s * .34)], fill=(255, 238, 150))
    d.chord((s * .08, s * .22, s * .92, s * .92), 0, 180, fill=(170, 70, 30))
    d.chord((s * .14, s * .34, s * .86, s * .84), 0, 180, fill=(205, 100, 40))
    d.ellipse((s * .08, s * .5, s * .92, s * .64), fill=(150, 55, 25))
    d.ellipse((s * .14, s * .52, s * .86, s * .6), fill=(110, 40, 20))
    d.line((s * .2, s * .72, s * .8, s * .72), fill=(255, 210, 120), width=s // 40)


def draw_gulal(im, d, s):
    """A brass tray with three heaps of coloured powder and a little colour in the air (Every Fuldol)."""
    d.ellipse((s * .02, s * .66, s * .98, s * .9), fill=(214, 160, 50), outline=(140, 90, 20), width=s // 60)
    for x, c in [(.24, HOLI[0]), (.5, HOLI[1]), (.76, HOLI[2])]:
        d.pieslice((s * (x - .18), s * .42, s * (x + .18), s * .98), 180, 360, fill=c)
    for x, y, c in [(.2, .3, HOLI[0]), (.5, .18, HOLI[1]), (.8, .28, HOLI[2])]:
        r = s * .05
        d.ellipse((s * x - r, s * y - r, s * x + r, s * y + r), fill=c + (150,))


FEST_PICS = {'diya': draw_diya, 'gulal': draw_gulal}


def burst(d, cx, cy, R, col, rnd):
    """One firework: streaks of sparks, brighter and bigger at their tips, drooping a little."""
    n = rnd.randint(22, 30)
    for i in range(n):
        a = i / n * 2 * math.pi + rnd.uniform(-.05, .05); rr = R * rnd.uniform(.82, 1.05)
        for k in range(9):
            f = (k + 1) / 9
            x, y = cx + math.cos(a) * rr * f, cy + math.sin(a) * rr * f + R * .12 * f * f
            s = px(1.2 + 2.6 * f)
            d.ellipse((x - s, y - s, x + s, y + s), fill=col + (int(60 + 190 * f),))


def fest_background(spec, plain):
    img = plain()
    a = np.asarray(img).astype(np.float32)
    hh, ww = a.shape[:2]
    yy = np.linspace(0, 1, hh)[:, None, None]; xx = np.linspace(0, 1, ww)[None, :, None]
    if spec.get('top'):   # night: dark at the top fading into the maroon by the middle
        t = np.clip(1 - yy / .7, 0, 1) ** 1.2
        a = a * (1 - t * .85) + np.array(spec['top']) * t * .85
    g = np.clip(1 - np.hypot((xx - .5) / .6, (yy - 1.05) / .34), 0, 1) ** 1.5
    a = a + np.array(spec['glow']) * g * .55
    img = Image.fromarray(a.clip(0, 255).astype('uint8')).convert('RGBA')
    rnd = random.Random('fest')
    if spec.get('fireworks'):
        layer = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
        cols = [(255, 205, 90), (255, 120, 170), (120, 220, 255), (255, 150, 60), (190, 255, 140)]
        spots = [(.06, .1, 120), (.17, .06, 80), (.94, .1, 125), (.83, .06, 78), (.035, .45, 70), (.965, .5, 72), (.26, .07, 55), (.74, .07, 55),
                 (.1, .3, 60), (.9, .3, 60), (.05, .68, 62), (.95, .7, 62), (.025, .92, 45), (.975, .92, 45), (.12, .12, 40), (.88, .13, 40)]
        for i, (fx, fy, r) in enumerate(spots):
            burst(d, W * fx, H * fy, px(r), cols[i % len(cols)], rnd)
        g = layer.filter(ImageFilter.GaussianBlur(px(10)))
        img.alpha_composite(g); img.alpha_composite(g); img.alpha_composite(layer)
    if spec.get('puffs'):   # soft clouds of Holi colour in the corners and down the sides, kept away from the cards
        layer = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
        spots = [(.06, .1, 120), (.17, .06, 80), (.94, .1, 125), (.83, .06, 78), (.035, .45, 70), (.965, .5, 72), (.03, .85, 60), (.97, .88, 60)]
        for i, (fx, fy, r) in enumerate(spots):
            for k in range(5):
                c = spec['puffs'][(i + k) % len(spec['puffs'])]
                x, y, rr = W * fx + px(rnd.uniform(-70, 70)), H * fy + px(rnd.uniform(-50, 50)), px(r * rnd.uniform(.6, 1.1))
                d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=c + (120,))
        img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(px(18))))
    if spec.get('diyas'):   # a row of lit diyas along the bottom edge, either side of the footer line
        s_ = round(px(34)); ic = drawn(s_, draw_diya)
        x = px(30)
        while x < W - px(30):
            if x < W * .27 or x > W * .73:
                img.alpha_composite(ic, (int(x), int(H - s_ - px(8))))
            x += px(58)
    return img.convert('RGB')


def lit_rope(img, pts, w=None):
    """The usual jute cord with a little coloured bulb hanging every so often, each with its own glow."""
    plain_rope(img, pts, w)
    layer = Image.new('RGBA', img.size, (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
    step, marks, acc, i = px(46), [], 0, 0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        acc += math.hypot(x1 - x0, y1 - y0)
        if acc >= step:
            acc = 0; marks.append((x1, y1, i)); i += 1
    cols = [(255, 70, 60), (255, 190, 40), (90, 220, 110), (80, 170, 255), (255, 110, 200)]
    for x, y, i in marks:
        r = px(13); c = cols[i % len(cols)]
        d.ellipse((x - r, y + px(4) - r, x + r, y + px(4) + r), fill=c + (150,))
    out = img.convert('RGBA'); out.alpha_composite(layer.filter(ImageFilter.GaussianBlur(px(9))))
    d = ImageDraw.Draw(out)
    for x, y, i in marks:
        c = cols[i % len(cols)]; r = px(6.5)
        d.rectangle((x - px(3), y, x + px(3), y + px(5)), fill=(60, 50, 40))
        d.ellipse((x - r, y + px(4), x + r, y + px(4) + 2.4 * r), fill=c)
        d.ellipse((x - r * .45, y + px(4) + r * .5, x - r * .05, y + px(4) + r * 1.2), fill=(255, 255, 255, 170))
    img.paste(out.convert('RGB'))


MARIGOLD = [(255, 159, 28), (255, 190, 40), (240, 120, 20)]


def beads_rope(cols):
    """The usual cord strung with round coloured beads, each with a little shine (Every Fuldol)."""
    def go(img, pts, w=None):
        plain_rope(img, pts, w)
        d = ImageDraw.Draw(img)
        step, acc, i = px(20), 0, 0
        for (x0, y0), (x, y) in zip(pts, pts[1:]):
            acc += math.hypot(x - x0, y - y0)
            if acc < step:
                continue
            acc = 0; c = cols[i % len(cols)]; r = px(9); i += 1
            d.ellipse((x - r, y - r, x + r, y + r), fill=c, outline=tuple(max(0, v - 60) for v in c))
            d.ellipse((x - r * .5, y - r * .6, x - r * .05, y - r * .15), fill=tuple(min(255, v + 60) for v in c))
    return go


def sweets_rope(img, pts, w=None):
    """The usual cord strung as a marigold garland, with a laddu every so often (Every Annakut)."""
    plain_rope(img, pts, w)
    import fest_food
    d = ImageDraw.Draw(img)
    step, marks, acc, i = px(20), [], 0, 0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        acc += math.hypot(x1 - x0, y1 - y0)
        if acc >= step:
            acc = 0; marks.append((x1, y1, i)); i += 1
    laddu = fest_food.ball(round(px(13)), (240, 150, 30), [(255, 195, 80), (200, 110, 20)], 3)
    for x, y, i in marks:
        if i % 6 == 0:
            img.paste(laddu, (int(x - laddu.width / 2), int(y + px(2))), laddu)
        else:
            c = MARIGOLD[i % len(MARIGOLD)]; r = px(8)
            d.ellipse((x - r, y - r, x + r, y + r), fill=c, outline=tuple(max(0, v - 60) for v in c))


def food_corners(img):
    """Stacked annakut food (towers, laddu pyramids, jalebis, katli, bowls) in the free corners beside the bottom cord's cards."""
    import fest_food
    row = ROWS[-1]
    room = row['x0'] - px(40)
    if room <= px(120):
        return img
    w = round(min(room, row['CW'] * 1.6)); h = round(min(row['CH'] * .95, w * 1.45))   # never bigger than the cards (Darpan: the design must not take away from the photos)
    out = img.convert('RGBA')
    for i, cx in enumerate((row['x0'] / 2, W - row['x0'] / 2)):
        out.alpha_composite(fest_food.display(w, h, seed=i), (int(cx - w / 2), int(row['y'] + row['CH'] - h)))
    return out.convert('RGB')


def dressed_card(draw, make_card):
    """The usual wide card, then its band redrawn: the festival's little picture at each foot corner (when it has one),
    year and town between, the town bigger than on the daily picture so it reads on a small card."""
    def go(self, x, num=None):
        card = make_card(self, x, num)
        B, PW, PH, BB, CW, CH = self.B, self.PW, self.PH, self.BB, self.CW, self.CH
        d = ImageDraw.Draw(card)
        for j in range(B + PH + 1, CH - 1):   # wipe the band back to plain ivory
            t = j / CH
            d.line((1, j, CW - 2, j), fill=tuple(round(a + (b - a) * t) for a, b in zip(IVORY_TOP, IVORY_BOTTOM)) + (255,))
        s = round(min(BB * .9, PW * .16)) if draw else 0
        if draw:
            pic = drawn(s, draw)
            y = round(B + PH + (BB - s) / 2)
            card.alpha_composite(pic, (round(B * .6), y)); card.alpha_composite(pic, (CW - s - round(B * .6), y))
        yf, yt = garamond(min(PW * .15, BB * .62), 700), str(x['y'])
        pl = place(x).upper()
        pf, track = arimo_bold(min(PW * .075, BB * .3)), PW * .012   # bigger than on the daily picture: these cards are small (Darpan, 5 Nov 2026: 'location names are too small')
        room = CW - 2 * (s + B) - (d.textlength(yt, font=yf) + PW * .035)
        while pf.size > 8 and spaced(d, pl, pf, track) > room:
            pf = arimo_bold(pf.size - 1)
        yh = -d.textbbox((0, 0), yt, font=yf, anchor='ls')[1]
        ph = -d.textbbox((0, 0), 'A', font=pf, anchor='ls')[1] if pl else 0
        yw, pw_ = d.textlength(yt, font=yf), spaced(d, pl, pf, track)
        sp = PW * .035 if pl else 0
        x0 = (CW - (yw + sp + pw_)) / 2
        base = B + PH + BB / 2 + yh / 2
        d.text((x0, base), yt, font=yf, fill=YEAR_C2, anchor='ls')
        draw_spaced(d, x0 + yw + sp, base - (yh - ph) / 2 - pf.getmetrics()[0], pl, pf, track, PLACE_C2)
        return card
    return go


def fest_dressed(name, draw_picture):
    """Draw the picture with the festival's dress on: its own background and cords, its little picture on every card."""
    global background, rope, plain_rope
    spec = FEST_DRESS.get(name)
    if not spec:
        return draw_picture()
    saved = background, rope, WideCard.make
    plain_rope = rope
    try:
        plain_background = saved[0]
        background = lambda: fest_background(spec, plain_background)
        if spec.get('bulbs'):
            rope = lit_rope
        if spec.get('sweets'):
            rope = sweets_rope
        if spec.get('beads'):
            rope = beads_rope(spec['beads'])
        WideCard.make = dressed_card(FEST_PICS.get(spec.get('foot')), WideCard.make)
        img = draw_picture()
        if spec.get('corners') == 'food':
            img = food_corners(img)
        return img
    finally:
        background, rope, WideCard.make = saved


def cal_day(day):
    if not CALENDAR:
        try:
            CALENDAR.update({x['date']: x for x in json.load(open(os.path.join(HERE, 'calendar', 'baps-calendar.json'), encoding='utf-8'))['days']})
        except Exception as e:
            print('  no BAPS calendar:', e); CALENDAR['_none'] = {}
    return CALENDAR.get(str(day)[:10])


def festivals(day):
    """The days Darpan kept that fall on this date: the calendar's (Indian date) then the fixed English ones."""
    c, out = cal_day(day), []
    for n in [f['name'] for f in (c or {}).get('festivals', [])] + (c or {}).get('notes', []):
        for part in re.split(r'\s*,\s*', n):
            for k, v in DAYS:
                if re.search(k, part.strip(), re.I) and v not in out and ONCE.get(v, c.get('month')) == c.get('month'):
                    out.append(v)
    for flag, word in (('punam', 'Punam'), ('amas', 'Amas')):   # a Punam or Amas the day's first tithi doesn't name
        if (c or {}).get(flag) and word not in tithi(c) and word not in out:
            out.append(word)
    fixed = FIXED.get(str(day)[5:10])
    return out + ([fixed] if fixed else [])


def tithi(c):
    """'Aso Vad Chaudas/Amas' reads as the day's first tithi."""
    return re.sub(r'/\w+', '', c.get('indian_date') or '') if c else ''


def ekadashi(c):
    """'Ekadashi' on an Ekadashi (no name, Darpan 25 Oct 2026), else ''."""
    return 'Ekadashi' if c and c.get('ekadashi') else ''


def cal_title(day):
    """The title is the date (Darpan, 25 Oct 2026), except on a birthday or anniversary, whose English date is fixed:
    'Pramukh Swami Maharaj Jayanti, 7 December' (Darpan, 26 Oct 2026)."""
    fixed = FIXED.get(f'{day:%m-%d}')
    return f'{fixed}, {day.day} {day:%B}' if fixed else None


def cal_parts(day):
    """['Ekadashi', 'Vagh Baras', 'Aso Vad Ekadashi'] or ['Aso Sud Teras', 'Vikram Samvat 2082']."""
    c = cal_day(day)
    if not c:
        return []
    fs = [f for f in festivals(day) if ('Ekadashi' not in f or not ekadashi(c)) and f != FIXED.get(str(day)[5:10])]   # a birthday is in the title
    ek = [f for f in festivals(day) if 'Ekadashi' in f][:1] or ([ekadashi(c)] if ekadashi(c) else [])
    return ek + fs + [tithi(c)] + ([] if ek or fs else [f'Vikram Samvat {c["vikram_samvat"]}'])


def cal_footer(day):
    """(the bottom line's calendar words, ''): what is coming up goes in the 2pm caption, not the picture (Darpan, 25 Oct 2026)."""
    parts = cal_parts(day)
    return (', '.join(parts), '') if parts else None


# The festivals a year's card may be tagged with (Darpan, 26 Oct 2026), and the caption words that show a photo is
# really from it: a tag only goes on a photo from the festival, never on any photo that happens to share the date.
TAGS = {'Diwali': BIG['Diwali'], 'Annakut': r'annakut', 'New Year': r'new year|bestu|nutan varsh',
        'Janmashtami': BIG['Janmashtami'], 'Guru Purnima': BIG['Guru Purnima'], 'Swaminarayan Jayanti': BIG['Swaminarayan Jayanti'],
        'Vasant Panchami': r'vasant|shikshapatri jayanti|shastriji maharaj.{0,20}(jayanti|birthday)',
        'Holi': r'\bholi|fuldol|pushpadol|dhuleti|colou?rs?\b|\brang', 'Pushpadolotsav': r'pushpadol|fuldol|dhuleti|colou?rs?\b|\brang|\bholi'}


OLD = {}


def old_festivals(d):
    """A day before 2010, when the BAPS calendar begins: its festivals as worked out from the moon by the website
    project (calendar/old-festivals.json), named as DAYS names them (Darpan, 4 Nov 2026: 2002's Diwali card had no tab)."""
    if not OLD:
        try:
            OLD.update(json.load(open(os.path.join(HERE, 'calendar', 'old-festivals.json'), encoding='utf-8'))['days'])
        except Exception as e:
            print('  no old festival days:', e); OLD['_none'] = []
    out = []
    for n in OLD.get(d, []):
        for k, v in DAYS:
            if re.search(k, n, re.I) and v not in out:
                out.append(v)
    return out


def festival_of(x):
    """The tagged festival this photo is from: its own date is that festival and its caption says so, else ''.
    Annakut is always New Year's day too, so its tab names both (Darpan, 4 Nov 2026)."""
    d = str(x.get('d') or '')[:10]
    if not re.fullmatch(r'\d{4}-\d\d-\d\d', d):
        return ''
    fs = festivals(d) if cal_day(d) else old_festivals(d)
    got = next((f for f in fs if f in TAGS and re.search(TAGS[f], x.get('c') or '', re.I)), '')
    if got in ('Annakut', 'New Year') and {'Annakut', 'New Year'} <= set(fs):
        return 'Annakut and New Year'
    return got


def prefer_festival(items, photos, seed, aspect, day):
    """A year whose date was a tagged festival shows a photo from the festival when one of Bapa can be found."""
    for k, x in enumerate(photos):
        if festival_of(x):
            continue
        fest = [i for i in items if i['y'] == x['y'] and festival_of(i)]
        if fest:
            got = pick_one_per_year(fest, seed=seed, aspect=aspect, day=day)
            if got:
                photos[k] = got[0]
                print(f'  {x["y"]}: the {festival_of(got[0])} photo instead ({caption(got[0])})')
    return photos


def tag_festivals(photos):
    """Each card whose photo is from a tagged festival carries it."""
    for x in photos:
        f = festival_of(x)
        if f:
            x['fest'] = f


def fest_tag(d, text, B, PW):
    f = garamond(PW * .115, 700)   # bigger than the first tab, which was easy to miss (Darpan, 4 Nov 2026)
    while d.textlength(text, font=f) > PW * .9 and f.size > PW * .06:
        f = garamond(f.size - 1, 700)
    tw, h, pad = d.textlength(text, font=f), f.size * 1.35, PW * .03
    x0 = y0 = B + PW * .03
    box = (x0, y0, x0 + tw + 2 * pad, y0 + h)
    d.rounded_rectangle(box, radius=h / 2, fill=(236, 192, 104), outline=(150, 100, 40), width=max(1, round(px(1))))
    d.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), text, font=f, fill=(96, 20, 32), anchor='mm')


PRAY = '\U0001F64F\U0001F3FD'   # folded hands in a light brown skin tone, always (Darpan, 25 Oct 2026)


def cal_caption(day, every=None):
    """The calendar lines for the 2pm caption: today, then tomorrow's day or Ekadashi, above the day's stories."""
    parts = cal_parts(day)
    if not parts:
        return ''
    c = cal_day(day)
    if not parts[-1].startswith('Vikram'):
        parts.append(f'Vikram Samvat {c["vikram_samvat"]}')
    lines = []   # no 'Today is' line, not even on a festival (Darpan, 26 Oct 2026): what's coming, then the stories
    nd = day + datetime.timedelta(days=1)
    n, nf = cal_day(nd), festivals(nd)
    when = f'{nd:%A} {nd.day} {nd:%B}'
    if ekadashi(n) and not any('Ekadashi' in f for f in nf):
        lines.append(f'{PRAY} Reminder: tomorrow, {when}, is Ekadashi')
    elif nf:
        icon = '\U0001F1EE\U0001F1F3' if re.search(r'republic|independence', ' '.join(nf), re.I) else '\U0001F315' if (n or {}).get('punam') else '\U0001FA94'
        lines.append(f'{icon} Tomorrow, {when}, is {" and ".join(nf)}')
    if every:
        name, first, last = every
        lines.append(f"\U0001FA94 {name} through the years: one darshan from each {name}, {first} to {last}")
    return '\n'.join(lines) + '\n' if lines else ''


# Darpan, 30 Oct to 3 Nov 2026: an Every <festival> picture he has gone through year by year is kept as pins in
# archive/fest/<festival>.json: {"name", "hero": year, "years": [{"y", "d", "p" town, "i" photo address, "alt" other
# addresses, "c" caption as shown, "crop" (frame, whole or all), "face" [x, y, w, h] at web size, "box" the website's face box}]}. Each
# festival wears its own dress (FEST_DRESS); Every Diwali: 29 years, Bapa with lights or fireworks (his yes, 3 Nov 2026).
FEST_FILE = {'Diwali': 'diwali', 'Annakut': 'annakut', 'Pushpadolotsav': 'fuldol'}   # Every Fuldol: 25 years (16 Nov 2026)


def fest_pins(name):
    path = os.path.join(HERE, 'archive', 'fest', FEST_FILE.get(name, '') + '.json')
    if not FEST_FILE.get(name) or not os.path.exists(path):
        return None
    return json.load(open(path, encoding='utf-8'))


def pinned_photos(pins, cache):
    """The pinned photos downloaded and opened, each with Bapa's face found (or the pin's own face box), sorted by year."""
    items = [dict(y=r['y'], d=r['d'], p=r.get('p', ''), c=r['c'], cap=r['c'], i=r['i'], fday=r['d'], pin=r) for r in pins['years']]
    download_all(items, cache)
    for x in items:   # the website's own copy of a photo baps.org no longer serves (and the pre 1999 'early' ones)
        for alt in x['pin'].get('alt', []):
            if 'path' in x:
                break
            x['i'] = alt
            download_all([x], cache)
    photos = []
    for x in items:
        if 'path' not in x:
            print(f'  pinned photo missing: {x["y"]} {x["i"]}')
            continue
        try:
            im = Image.open(x['path']).convert('RGB')
        except Exception:
            continue
        pin = x['pin']
        if pin.get('face'):   # measured on the web size copy
            k = im.width / 1200
            face, sim = tuple(v * k for v in pin['face']), 1
        elif pin.get('box'):   # the website's box: cx, cy, x, y, w, h as fractions
            b = pin['box']
            face, sim = (b[2] * im.width, b[3] * im.height, b[4] * im.width, b[5] * im.height), 1
        else:
            face, sim = bapa_face(im, x['d'])
            if not face:
                face, sim = bapa_face(im, x['d'], need=.38)
        x.update(im=im, face=face, sim=sim, crop=pin.get('crop') or ('frame' if face else 'whole'), nice=True)
        photos.append(x)
    full_size(photos)
    return sorted(photos, key=lambda x: x['y'])


def every_festival(day, cache):
    """On a big day (BIG), a second picture: one photo from each year's own day (a festival's Indian date, a
    birthday's English date) whose caption says it is from it. Returns (picture, (name, first, last)) or (None, None)."""
    name = next((f for f in festivals(day) if f in BIG), None)
    if not name:
        return None, None
    pins = fest_pins(name)
    if pins:   # his own year by year choice of photos, one big card, the festival's dress
        photos = pinned_photos(pins, cache)
        if len(photos) < FEST_MIN:
            return None, None
        hero = [x for x in photos if x['y'] == pins.get('hero')]
        shown = pins.get('name') or name   # the name he uses: Pushpadolotsav is 'Fuldol' on the picture
        line = f'One darshan from each {shown}, {photos[0]["y"]} to {photos[-1]["y"]}, each year on its own day'
        short = 1 if (FEST_DRESS.get(name) or {}).get('corners') and not hero else 0   # room for the food stacks beside the bottom cord
        img = fest_dressed(name, lambda: compose_wide(photos, day, seed=name, style=LIVE_STYLE, title=f'Every {shown}', cal=(line, ''), hero=hero, short_bottom=short))
        print(f'  every {shown} (pinned):', ', '.join(f'{x["y"]} ({x["fday"]})' for x in photos))
        return img, (shown, photos[0]['y'], photos[-1]['y'])
    cal_day(day)
    days = {}
    if name in FIXED.values():   # a birthday: the same English date every year, back to the first photos
        mmdd = next(k for k, v in FIXED.items() if v == name)
        for y in range(1950, day.year):
            days[y] = datetime.date(y, int(mmdd[:2]), int(mmdd[3:]))
    else:
        for d in sorted(CALENDAR):
            if d[:4].isdigit() and int(d[:4]) < day.year and int(d[:4]) not in days and name in festivals(d):
                days[int(d[:4])] = datetime.date.fromisoformat(d)
    words, items, lists = re.compile(BIG[name], re.I), [], {}
    for y, d in sorted(days.items()):
        mmdd, have = f'{d:%m-%d}', {x['i'] for x in items}
        if mmdd not in lists:
            lists[mmdd] = day_list(mmdd)
            path = os.path.join(HERE, 'archive', 'vicharan', mmdd + '.txt')
            if os.path.exists(path):
                lists[mmdd] = lists[mmdd] + vicharan_items(path, mmdd, {})
        for x in lists[mmdd]:
            if x['y'] == y and x['i'] not in have and words.search(x.get('c') or ''):
                have.add(x['i']); items.append(dict(x, fday=str(d)))
    if len({x['y'] for x in items}) < FEST_MIN:
        return None, None
    album_towns(items)
    download_all(items, cache)
    photos = pick_one_per_year(items, seed=name, aspect=FRAME_ASPECT[LIVE_STYLE])
    if len(photos) < FEST_MIN:
        return None, None
    img = compose_wide(photos, day, seed=name, style=LIVE_STYLE, title=f'Every {name}',
                       cal=(f'One darshan from each {name}, {photos[0]["y"]} to {photos[-1]["y"]}', ''))
    print(f'  every {name}:', ', '.join(f'{x["y"]} ({x["fday"]})' for x in photos))
    return img, (name, photos[0]['y'], photos[-1]['y'])

def whole_line(e):
    """A story's line for 'Also on this day' in its fullest saved sentence (Darpan, 23 Nov 2026: 'you are shortening
    the extra information too much'): 'Shastriji Maharaj writes a historic letter to the devotees of East Africa' becomes
    'Shastriji Maharaj wrote a historic letter to the devotees of East Africa explaining Gunatitanand Swami as Aksharbrahma'."""
    line = (e.get('line') or '').strip().rstrip('.')
    w = re.sub(r'^On this day in \d{4},?\s*', '', (e.get('whatsapp') or '').strip()).rstrip('.')
    return w if len(w) > len(line) + 10 and '\n' not in w else line


def tg_caption(ev, evs=None):
    """Idea 4: the story for the 2pm WhatsApp message, added under Darpan's own caption by his script."""
    text = ev.get('whatsapp') or f'On this day in {ev["date"][:4]}, {ev["line"]}.'
    if ev.get('video'):
        text += f'\n\U0001F3A5 {ev["video"]}'
    town = lambda e: (e['date'], re.split(r'[,(]', e.get('place') or '')[0].strip().lower())
    seen = {town(ev)}
    more = []
    for e in sorted(evs or [], key=lambda e: (e['date'], not e.get('video'))):   # Darpan, 19 Oct 2026: as much history as possible,
        if town(e) not in seen:                                                  # so every other story of the day, once each
            seen.add(town(e))
            more.append(f'{e["date"][:4]} {whole_line(e)}' + (f' \U0001F3A5 {e["video"]}' if e.get('video') else ''))
    if more:
        text += '\n\n\U0001F4DC Also on this day\n' + '\n'.join(more)
    return text + '\n'


# the channel photo (counted from 0, as the special picture shows them) that goes big instead of the first one
SPECIAL_FIRST = {
    'https://t.me/TodayinBAPShistory/2069': 3,   # 6 Nov 2005 Akshardham: Bapa on the lift beside the golden murti big, the mahapuja small (Darpan, 6 Nov 2026)
}


def full_story(ev):
    """Darpan, 13 Nov 2026 ('I want as much information as possible... please stop cutting everything out'): the whole
    of the channel's post for this story, as paragraphs, without its date and place lines, links and hashtags. The
    longest repost of the story is used. None when the post can't be found (the short saved words are used then)."""
    if ev.get('news') or ev.get('channel') or ev.get('kind') in ('news', 'year', 'photos', 'site') or not ev.get('date'):
        return None
    try:
        posts = [p for p in json.load(open(os.path.join(HERE, 'telegram', 'posts.json'), encoding='utf-8')) if p.get('date') == ev['date'][:10]]
    except (OSError, ValueError):
        return None
    norm = lambda t: re.sub(r'\W+', '', t.lower())

    def paras(text):
        text = re.sub(r'https?://\S+', '', text)
        lines = [l.strip() for l in text.split('\n')]
        head = 0   # the date, the Indian date and the place come first, each on a short line of its own
        for k, l in enumerate(lines[:5]):
            if l and len(l) <= 60 and not re.search(r'[.!?:]$', l):
                head = k + 1
            elif l:
                break
        out, cur = [], []
        for l in lines[head:] + ['']:
            if l and not re.match(r'^(#|\W*(Video|Watch|Audiobook|E-book|Book Purchase|Photo)\b)', l):
                cur.append(l)
            elif cur:
                out.append(' '.join(cur) if all(len(c) > 60 for c in cur[:-1]) else '\n'.join(cur)); cur = []   # short lines are verse: kept as lines
        return [o for o in out if o.strip()]
    key = norm(ev.get('story') or '')[:50]
    mine = [p for p in posts if not p['text'].rstrip().endswith('…') and (not key or key in norm(p['text']))]
    if not mine and len({norm(' '.join(paras(p['text'])))[:40] for p in posts if not p['text'].rstrip().endswith('…')}) == 1:
        mine = [p for p in posts if not p['text'].rstrip().endswith('…')]   # one story that day: its whole post
    if not mine:
        return None
    out = paras(max(mine, key=lambda p: len(p['text']))['text'])
    return out or None


def even_lines(d, text, f, maxw):
    """The text in as few lines as fit maxw, the lines then evened out so the last is never a word on its own
    (Darpan, 13 Nov 2026: 'why is there one word on its own????')."""
    out = wrap(d, text, f, maxw, 99, shorten=False)
    if len(out) < 2:
        return out
    lo, hi = maxw * .4, maxw
    for _ in range(14):   # the narrowest width that still takes no more lines
        mid = (lo + hi) / 2
        got = wrap(d, text, f, mid, 99, shorten=False)
        if len(got) <= len(out) and all(d.textlength(l, font=f) <= mid for l in got):
            hi, out = mid, got
        else:
            lo = mid
    return out


def story_block(dr, paras, tw, room, sizes=(36, 34, 32, 30, 28, 26)):
    """The story's paragraphs set as large as fits the room: [(line or None for a paragraph gap)], font, line height.
    At the smallest size what still doesn't fit ends at the last whole sentence."""
    for size in sizes:
        bf = garamond(px(size), 500); lh = px(size * 1.39); gap = px(size * .5)
        lines, h = [], 0
        for k, para in enumerate(paras):
            if k:
                lines.append(None); h += gap
            for part in para.split('\n'):
                for l in even_lines(dr, part, bf, tw):
                    lines.append(l); h += lh
        if h <= room:
            return lines, bf, lh, gap, True
    while h > room and lines:   # still too long at the smallest size: whole sentences only
        l = lines.pop(); h -= gap if l is None else lh
    text = ' '.join(l for l in lines if l is not None)
    ends = [m.end() - 2 for m in re.finditer(r'(?<!\bHon)(?<!\bMr)(?<!\bDr)(?<!\bRt)(?<!\bSt)[.!?][”"’]? ', text + ' ')]
    cut = ends[-1] if ends else -1   # never at 'Hon.' or 'Dr.' (16 Nov 2026: the Canada story ended '...included Hon.')
    if cut > 0:
        keep, n = [], 0
        for l in lines:
            if l is not None and n + len(l) + 1 > cut + 1:
                keep.append(l[:cut + 1 - n].rstrip()); break
            keep.append(l); n += (len(l) + 1) if l is not None else 0
        lines = [l for l in keep if l != '']
    while lines and lines[-1] is None:
        lines.pop()
    return lines, bf, lh, gap, False


def balanced(d, text, f, maxw, lines):
    """The words in as few lines as wrap() needs, each line as near the same length as the words allow."""
    out = wrap(d, text, f, maxw, lines, shorten=False)
    words = text.split()
    if len(out) < 2 or len(out) > lines or ' '.join(out) != text.strip():
        return out
    best, n = out, len(out)

    def splits(ws, k):
        if k == 1:
            yield [' '.join(ws)]; return
        for i in range(1, len(ws) - k + 2):
            for rest in splits(ws[i:], k - 1):
                yield [' '.join(ws[:i])] + rest
    width = lambda ls: max(d.textlength(l, font=f) for l in ls)
    for ls in splits(words, n):
        if width(ls) <= maxw and width(ls) < width(best):
            best = ls
    return best


def special_words(ev, from_card=False):
    """The words under a story special picture's title, as paragraphs: the channel's whole post; else the saved story,
    else its one line (never the title again)."""
    if ev.get('paras'):   # a News article's own words, a year's captions, or Darpan's own
        ps = list(ev['paras'])
        if ev.get('kind') == 'year' and len(ps) > 3 and all(len(p) < 120 and '\n' not in p for p in ps):
            # a year's photo captions run on as sentences, four to a paragraph, not one short line each (17 Nov 2026:
            # 20 November 2012's seventeen captions left no room for the photos); every caption is still there
            sent = [p.strip().rstrip('.') + '.' for p in ps]
            ps = [' '.join(sent[k:k + 4]) for k in range(0, len(sent), 4)]
        return ps
    full = full_story(ev)
    if full:
        return full
    words = (ev.get('whatsapp') if from_card else None) or ev.get('story') or ev.get('whatsapp') or ev['line']
    return [words] if words != (ev.get('headline') or ev['line']) else []


# One card of a special picture: the photo filling w x h on ivory, its year and town on the strip under it (none when label
# is False), with its soft shadow. Shared by the drawn special picture and the one he arranges in the Studio
def card_strip(w):   # the ivory strip under a card for its year and town (a smaller card, a narrower strip)
    return round(max(w * .1, px(56) * min(1, w / px(230))))

def special_card(im, w, h, yr, pl, label=True, focus=None):
    e = round(px(12))
    c = Image.new('RGBA', (w + 2 * e, h + 2 * e + (card_strip(w) if label else 0))); d = ImageDraw.Draw(c)   # no empty strip under a card with no year and place
    for j in range(c.height):
        t = j / c.height
        d.line((0, j, c.width, j), fill=tuple(round(a + (b - a) * t) for a, b in zip(IVORY_TOP, IVORY_BOTTOM)) + (255,))
    d.rectangle((0, 0, c.width - 1, c.height - 1), outline=IVORY_EDGE, width=max(1, round(SCALE)))
    r = max(w / im.width, h / im.height)
    p = im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)
    fx, fy = focus or (.5, .3)   # the point of the photo kept in view (his Studio crop), else the middle and a little high
    l, t = round((p.width - w) * fx), round((p.height - h) * fy)
    p = p.crop((l, t, l + w, t + h))
    c.paste(polish(p), (e, e))
    yf, pf = garamond(max(w * .07, px(40)), 700), arimo_bold(max(w * .03, px(19)))   # Darpan, 13 Nov 2026: 'location names too small' on the small cards
    yr, pl = str(yr or ''), str(pl or '').upper()
    yw = d.textlength(yr, font=yf); sp = w * .03 if pl and yr else 0
    k = (w * .94) / (yw + sp + spaced(d, pl, pf, w * .006))
    if k < 1:   # a small card: year and town made smaller until they fit inside it (16 Nov 2026: '009 NEW DELH')
        yf, pf = garamond(yf.size * k, 700), arimo_bold(pf.size * k)
        yw = d.textlength(yr, font=yf)
    x0 = (c.width - yw - sp - spaced(d, pl, pf, w * .006)) / 2; base = h + e + (c.height - h - e) * .72
    if label:
        d.text((x0, base), yr, font=yf, fill=YEAR_C2, anchor='ls')
        draw_spaced(d, x0 + yw + sp, base - pf.getmetrics()[0] - w * .008, pl, pf, w * .006, PLACE_C2)
    m, dy = round(px(30)), round(px(36))
    sh = Image.new('RGBA', (c.width + 2 * m, c.height + 2 * m))
    ImageDraw.Draw(sh).rectangle((m, dy, c.width + m, c.height + dy), fill=(0, 0, 0, 150))
    sh = sh.filter(ImageFilter.GaussianBlur(px(12))); sh.alpha_composite(c, (m, m))
    return sh


DESIGN_COLOURS = {'gold': 'gold', 'ivory': CAPTION_IVORY, 'light': CAPTION_GOLD, 'white': (255, 255, 255), 'maroon': YEAR_C2}


def design_lines(i, d, f, width, upper):
    """A design's text item as lines (None between paragraphs): the Studio's own lines, else wrapped to its width."""
    if isinstance(i.get('lines'), list):
        return [None if v is None or str(v) == '' else str(v) for v in i['lines']]
    lines = []
    for k, para in enumerate(re.split(r'\n\s*\n', str(i.get('text') or '').strip())):
        if k:
            lines.append(None)
        for row in para.split('\n'):
            lines += wrap(d, (row.upper() if upper else row).strip(), f, width, 999, shorten=False) or ['']
    return lines


def apart(items, num):
    """Words never printed on top of other words (17 Nov 2026: the headline's second line ran over the story): a text item
    that starts inside the words above it, in the same column, moves down just enough. Nothing else moves."""
    d = ImageDraw.Draw(Image.new('RGB', (10, 10)))
    ext = []
    for k, i in enumerate(items):
        if i.get('type') != 'text' or num(i.get('rotate')):
            continue
        size = num(i.get('size'), 34)
        f = any_font('sans' if i.get('font') == 'sans' else 'serif', num(i.get('weight'), 500), px(size))
        lhm = num(i.get('line_height'), 1.3); lh = lhm * size if lhm <= 5 else lhm
        gap = num(i.get('para_gap'), size * .5)
        lines = design_lines(i, d, f, px(num(i.get('w'), 300)) - px(num(i.get('indent'))), bool(i.get('upper')))
        tall = sum(gap if v is None else lh for v in lines)   # the Studio's line boxes
        ext.append([k, num(i.get('x')), num(i.get('y')), num(i.get('w'), 300), max(tall, 1)])
    out = [dict(i) for i in items]
    ext.sort(key=lambda e: e[2])
    for n, (k, x, y, w, tall) in enumerate(ext):
        for k2, x2, y2, w2, t2 in ext[:n]:
            if min(x + w, x2 + w2) - max(x, x2) > 20 and y < y2 + t2 - max(8, .4 * num(items[k].get('size'), 34)) and y >= y2:
                y = y2 + t2 + 6
        if y != ext[n][2]:
            print(f"  picture check: words moved down {round(y - ext[n][2])} so they don't sit on the words above: {' '.join(str(out[k].get('text') or '').split()[:5])}")
            out[k]['y'] = y; ext[n][2] = y
    return out


def design_faults(seen):
    """What is wrong with a drawn design, in plain words: words on words, words over a photo, the same photo twice,
    anything off the picture."""
    faults = []
    over = lambda a, b: min(a[2], b[2]) - max(a[0], b[0]) > px(10) and min(a[3], b[3]) - max(a[1], b[1]) > px(6)
    for n, a in enumerate(seen):
        if a['box'][0] < -2 or a['box'][1] < -2 or a['box'][2] > W + 2 or a['box'][3] > H + 2:
            faults.append(f"off the edge of the picture: {a['name']}")
        for b in seen[:n]:
            if a['kind'] == b['kind'] == 'text' and over(a['box'], b['box']):
                faults.append(f"words on top of words: '{b['name']}' and '{a['name']}'")
            elif a['kind'] == b['kind'] == 'photo' and np.abs(a['tiny'] - b['tiny']).mean() < 8:
                faults.append(f"the same photo twice: {a['name']}")
            elif a['kind'] != b['kind']:
                t, p = (a, b) if a['kind'] == 'text' else (b, a)
                ix = max(0, min(t['box'][2], p['box'][2]) - max(t['box'][0], p['box'][0])) * max(0, min(t['box'][3], p['box'][3]) - max(t['box'][1], p['box'][1]))
                if ix > .3 * max(1, (t['box'][2] - t['box'][0]) * (t['box'][3] - t['box'][1])):
                    faults.append(f"words over a photo: '{t['name']}'")
    return faults


def compose_design(lay, day, ready=None):
    """Darpan, 17 Nov 2026: the special picture page in the Studio is a designer. Layout version 2: 'items' drawn in
    order (the last on top) on the picture's 2796 x 1290 layout, each {type: text | photo, role, x, y, w, h, rotate}.
    x, y, w, h: the item's box (a framed photo's whole card, ivory edge and strip included); rotate in degrees, clockwise,
    about the box's centre.
      text:  text, lines (as the Studio broke them; '' between paragraphs), size, font serif | sans, weight, color gold |
             ivory | light | white | maroon (or #rrggbb), line_height (times the size), para_gap, indent (first line of
             each paragraph), align left | center | right | justify, upper, letter_spacing, diamonds (a small gold diamond
             each side of a line). Words are never cut or shrunk.
      photo: photo (address), date, frame (ivory card: 12 border, a strip under the photo one tenth of its width), label
             ({year, place}, a 'year place' line, true for its own date and place, or false), peg, focus [x, y] 0 to 1,
             zoom, brightness, contrast, saturation (100 is as taken).
    The background is always drawn; the date line, the line under it and the project's name only when the design has
    no item with role title, subtitle or footer."""
    img = background()
    num = lambda v, d=0.0: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else d
    items = [i for i in lay.get('items') or [] if isinstance(i, dict)]
    roles = {str(i.get('role') or '') for i in items}
    if not roles & {'title', 'subtitle'}:
        header(img, f'{day.day} {day:%B}', 'A special day in BAPS history', compact=True, sub_y=136)
    ready = ready or {}   # photos already in hand (the drawn special picture's own), by address
    photos = [{'i': str(i['photo']), 'y': 0} for i in items if i.get('type') == 'photo' and i.get('photo') and str(i['photo']) not in ready]
    if photos:
        download_all(photos, os.path.join(HERE, '.cache'))
    got = {x['i']: x for x in photos}

    def place(layer, i):   # the item's own drawing (its box, w x h) turned and put in its place
        bw, bh = layer.size
        cx, cy = px(num(i.get('x'))) + px(num(i.get('w'))) / 2, px(num(i.get('y'))) + px(num(i.get('h'))) / 2
        r = num(i.get('rotate'))
        if r:
            layer = layer.rotate(-r, resample=Image.BICUBIC, expand=True)
        img.paste(layer, (round(cx - layer.width / 2), round(cy - layer.height / 2)), layer)

    seen = []   # what was drawn where (the picture check, idea 7)
    items = apart(items, num)
    for i in items:
        w, h = max(1, round(px(num(i.get('w'), 300)))), max(1, round(px(num(i.get('h'), 200))))
        if i.get('type') == 'photo':
            x = got.get(str(i.get('photo') or ''))
            if str(i.get('photo') or '') in ready:
                im = ready[str(i['photo'])].convert('RGB')
            elif not x or 'path' not in x:
                print('  a photo in his design could not be found:', i.get('photo'))
                continue
            else:
                try:
                    im = ImageOps.exif_transpose(Image.open(x.get('full') or x['path'])).convert('RGB')
                except Exception as err:
                    print('  a photo in his design would not open:', i.get('photo'), err)
                    continue
            for k, f in (('brightness', ImageEnhance.Brightness), ('contrast', ImageEnhance.Contrast), ('saturation', ImageEnhance.Color)):
                v = num(i.get(k), 100)
                if v != 100:
                    im = f(im).enhance(max(0, v / 100))
            framed = i.get('frame', True) is not False
            lab = i.get('label')
            if lab is True:
                lab = {'year': str(i.get('date') or '')[:4], 'place': town_of(i.get('place')) or i.get('place') or ''}
            elif isinstance(lab, str):
                yr, _, pl = lab.strip().partition(' ')
                lab = {'year': yr, 'place': pl} if yr.isdigit() else {'year': '', 'place': lab}
            elif not isinstance(lab, dict):
                lab = None
            e = round(px(12)) if framed else 0
            pw = max(8, w - 2 * e)
            strip = (round(px(num(i.get('strip')))) if 'strip' in i else round(pw / 10)) if framed else 0   # strip: its own height when given
            ph = max(8, h - 2 * e - strip)
            z = num(i.get('zoom'), 100); z = z / 100 if z > 5 else z or 1
            r = max(pw / im.width, ph / im.height) * max(z, .1)
            p = im.resize((max(1, round(im.width * r)), max(1, round(im.height * r))), Image.LANCZOS)
            f = i.get('focus') if isinstance(i.get('focus'), list) and len(i['focus']) == 2 else [.5, .3]
            fx, fy = (min(1, max(0, num(v, 50) / (100 if num(v, 50) > 1 else 1))) for v in f)
            l, t = round((p.width - pw) * fx), round((p.height - ph) * fy)
            canvas = Image.new('RGB', (pw, ph), (0, 0, 0)); canvas.paste(p, (-l, -t))
            photo = polish(canvas)
            card = Image.new('RGBA', (w, h), (0, 0, 0, 0))
            if framed:
                d = ImageDraw.Draw(card)
                for j in range(h):
                    t2 = j / h
                    d.line((0, j, w, j), fill=tuple(round(a + (b - a) * t2) for a, b in zip(IVORY_TOP, IVORY_BOTTOM)) + (255,))
                d.rectangle((0, 0, w - 1, h - 1), outline=IVORY_EDGE, width=max(1, round(SCALE)))
                card.paste(photo, (e, e))
                if lab and (lab.get('year') or lab.get('place')):
                    yr, pl = str(lab.get('year') or ''), str(lab.get('place') or '').upper()
                    ls = i.get('label_size') if isinstance(i.get('label_size'), list) and len(i['label_size']) == 2 else None
                    yf, pf = (garamond(px(num(ls[0])), 700), arimo_bold(px(num(ls[1])))) if ls else (garamond(strip * .62, 700), arimo_bold(strip * .27))
                    sp = pw * .03 if yr and pl else 0
                    span = lambda: d.textlength(yr, font=yf) + sp + spaced(d, pl, pf, pw * .006)
                    while span() > pw * .94 and yf.size > 8:
                        yf, pf = garamond(yf.size * .92, 700), arimo_bold(pf.size * .92)
                    x0 = (w - span()) / 2; base = e + ph + (h - e - ph) * .68
                    d.text((x0, base), yr, font=yf, fill=YEAR_C2, anchor='ls')
                    draw_spaced(d, x0 + d.textlength(yr, font=yf) + sp, base - pf.getmetrics()[0] - pw * .008, pl, pf, pw * .006, PLACE_C2)
                m, dy = round(px(30)), round(px(36))   # the soft shadow under a card
                sh = Image.new('RGBA', (w + 2 * m, h + 2 * m))
                ImageDraw.Draw(sh).rectangle((m, dy, w + m, h + dy), fill=(0, 0, 0, 150))
                sh = sh.filter(ImageFilter.GaussianBlur(px(12))); sh.alpha_composite(card, (m, m))
                layer = sh
            else:
                card.paste(photo, (0, 0)); layer = card
            if framed and i.get('peg', True) is not False:   # the peg on the card's top edge, turned with it
                peg(layer, layer.width / 2, round(px(30)) + px(16), px(1.5) if w > px(700) else px(1))
            if not num(i.get('rotate')):
                seen.append(dict(kind='photo', box=(px(num(i.get('x'))), px(num(i.get('y'))), px(num(i.get('x'))) + w, px(num(i.get('y'))) + h),
                                 tiny=np.asarray(im.convert('L').resize((16, 16)), dtype=float), name=str(i.get('photo') or '')[-40:]))
            place(layer, i)
        elif i.get('type') == 'text':
            size = num(i.get('size'), 34)
            f = any_font('sans' if i.get('font') == 'sans' else 'serif', num(i.get('weight'), 500), px(size))
            colour = i.get('color') or 'ivory'
            fill = DESIGN_COLOURS.get(colour) or (tuple(int(colour[k:k + 2], 16) for k in (1, 3, 5)) if re.match(r'^#[0-9a-fA-F]{6}$', str(colour)) else CAPTION_IVORY)
            lhm = num(i.get('line_height'), 1.3); lh = px(lhm * size if lhm <= 5 else lhm)
            gap = px(num(i.get('para_gap'), size * .5)); indent = px(num(i.get('indent')))
            track = px(num(i.get('letter_spacing')))
            upper = bool(i.get('upper'))
            layer = Image.new('RGBA', (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
            width = lambda t: spaced(d, t, f, track) if track else d.textlength(t, font=f)
            sz = px(size)
            lines = design_lines(i, d, f, w - indent, upper)
            asc, desc = f.getmetrics()
            # the Studio's own line box (website project, 17 Nov 2026): the first baseline at y + (line height - size) / 2
            # + 0.8 size, each next line one line height lower. Words running past h are still drawn, all of them: the
            # box grows the same amount above and below, so it still turns about the same centre
            need = sum(gap if v is None else lh for v in lines) + sz
            extra = max(0, round(need - h))
            if extra:
                layer = Image.new('RGBA', (w, h + 2 * extra), (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
            y = extra + (lh - sz) / 2 + .8 * sz
            first = True
            for n, line in enumerate(lines):
                if line is None:
                    y += gap; first = True; continue
                t = line.upper() if upper else line
                last = n + 1 >= len(lines) or lines[n + 1] is None
                ind = indent if first else 0
                tw = width(t)
                al = i.get('align') or 'center'
                lx = ind if al in ('left', 'justify') else w - tw if al == 'right' else (w - tw) / 2
                words = t.split(' ')
                if al == 'justify' and not last and len(words) > 1:   # the space spread between the words, the paragraph's last line left as it is
                    ww = [width(v) for v in words]
                    sp = (w - ind - sum(ww)) / (len(words) - 1)
                    xx = ind
                    for v, vw in zip(words, ww):
                        pos = (xx, y)
                        if fill == 'gold':
                            gold_text(layer, (xx, y - asc), v, f)
                        elif track:
                            draw_spaced(d, xx, y - asc, v, f, track, fill)
                        else:
                            d.text(pos, v, font=f, fill=fill, anchor='ls')
                        xx += vw + sp
                else:
                    if fill == 'gold':
                        gold_text(layer, (lx, y - asc), t, f) if not track else draw_spaced(d, lx, y - asc, t, f, track, GOLD)
                    elif track:
                        draw_spaced(d, lx, y - asc, t, f, track, fill)
                    else:
                        d.text((lx, y), t, font=f, fill=fill, anchor='ls')
                if i.get('diamonds'):
                    mid = y - asc * .35
                    diamond(d, lx - px(26), mid, px(5), GOLD); diamond(d, lx + tw + px(26), mid, px(5), GOLD)
                y += lh; first = False
            if not num(i.get('rotate')):   # where the words really are, for the picture check
                top = px(num(i.get('y'))) + (lh - sz) / 2 + .8 * sz - asc
                seen.append(dict(kind='text', box=(px(num(i.get('x'))), top, px(num(i.get('x'))) + w, px(num(i.get('y'))) - extra + y - lh + desc),
                                 name=' '.join(str(i.get('text') or '').split()[:5])))
            place(layer, i)
    if 'footer' not in roles:
        footer(img, small=True)
    img.info['design'] = lay   # the design it was drawn from, for the Studio's pack
    img.info['faults'] = design_faults(seen)
    for f in img.info['faults']:
        print('  picture check:', f)
    return img


def compose_layout(ev, day):
    """Darpan, 17 Nov 2026: the special picture exactly as he arranged it in the Studio. ev['layout'] (from his choice in
    special-days.json), every number in the picture's layout units (2796 x 1290, x to the right, y down from the top):
      cards:    [{photo, x, y, w, h, year, place, label, focus, peg}] in drawing order (a later card lies on top).
                x, y, w, h: the card's whole outer box, ivory edge and year strip included. photo: its address (as in his
                choice's photos). year, place: the strip's words (both left out or label false: no strip). focus: [fx, fy]
                0 to 1, the part of the photo kept when it is cropped to the card (default [0.5, 0.3]). peg: false for none.
      headline: {text, x, y, w, size, lines, align}   gold, bold. y is the top of the first line. size in layout units.
      story:    {text, x, y, w, size, lines, align}   ivory. A blank line in text starts a new paragraph, a line break is kept.
                lines: the lines exactly as the Studio broke them (then text is not wrapped again). align: center (default),
                left or right, within x to x + w.
      title, subtitle: {text} to change the date line or the line under it.
    Nothing is moved, shrunk or left out: what he placed is what is drawn."""
    lay = ev['layout']
    if lay.get('version') == 2 or isinstance(lay.get('items'), list):
        return compose_design(lay, day)
    img = background(); dr = ImageDraw.Draw(img)
    header(img, (lay.get('title') or {}).get('text') or f'{day.day} {day:%B}',
           (lay.get('subtitle') or {}).get('text') or 'A special day in BAPS history', compact=True, sub_y=136)
    num = lambda v, d=0: float(v) if isinstance(v, (int, float)) else d
    cards = [c for c in lay.get('cards') or [] if isinstance(c, dict) and c.get('photo')]
    xs = [{'i': c['photo'], 'y': 0} for c in cards]
    if xs:
        download_all(xs, os.path.join(HERE, '.cache'))
    e = round(px(12)); m = round(px(30))
    for c, x in zip(cards, xs):
        if 'path' not in x:
            print('  his card photo could not be found:', c['photo'])
            continue
        try:
            im = ImageOps.exif_transpose(Image.open(x.get('full') or x['path'])).convert('RGB')
        except Exception as err:
            print('  his card photo would not open:', c['photo'], err)
            continue
        ow, oh = round(px(num(c.get('w'), 300))), round(px(num(c.get('h'), 260)))
        label = c.get('label', True) is not False and bool(c.get('year') or c.get('place'))
        pw = max(8, ow - 2 * e)
        ph = max(8, oh - 2 * e - (card_strip(pw) if label else 0))
        f = c.get('focus') if isinstance(c.get('focus'), list) and len(c['focus']) == 2 else None
        card = special_card(im, pw, ph, c.get('year') or '', c.get('place') or '', label, tuple(min(1, max(0, num(v, .5))) for v in f) if f else None)
        cx, cy = px(num(c.get('x'))), px(num(c.get('y')))
        img.paste(card, (round(cx - m), round(cy - m)), card)
        if c.get('peg', True) is not False:
            peg(img, cx + ow / 2, cy + px(16), px(1.5) if ow > px(700) else px(1))

    def words(box, bold, gold):
        if not isinstance(box, dict):
            return
        text = str(box.get('text') or '')
        size = num(box.get('size'), 60 if bold else 34)
        f = garamond(px(size), 700 if bold else 500)
        x, y, w = px(num(box.get('x'))), px(num(box.get('y'))), px(num(box.get('w'), 1300))
        lh = px(size * (1.2 if bold else 1.39))
        if isinstance(box.get('lines'), list):
            lines = [str(v) if v is not None else '' for v in box['lines']]
        else:
            lines = []
            for k, para in enumerate(re.split(r'\n\s*\n', text.strip())):
                if k:
                    lines.append(None)
                for row in para.split('\n'):
                    lines += wrap(dr, row.strip(), f, w, 999, shorten=False) or ['']
        y += f.size
        for line in lines:
            if line is None:
                y += px(size * .5); continue
            lw = dr.textlength(line, font=f)
            lx = x if box.get('align') == 'left' else x + w - lw if box.get('align') == 'right' else x + (w - lw) / 2
            if gold:
                gold_text(img, (lx, y - f.size), line, f)
            else:
                dr.text((lx, y), line, font=f, fill=CAPTION_IVORY, anchor='ls')
            y += lh
    words(lay.get('headline'), True, True)
    words(lay.get('story'), False, False)
    footer(img, small=True)
    return img


MOST_PHOTOS = 20   # Darpan, 17 Nov 2026: 'more photos and then make it 20 photos' on a story or News special picture


def compose_special(ev, day, lead=None, lead_url=None):
    """Idea 3: on a big day in BAPS history, a second picture of that day's story: the channel's lead photo large,
    four more beside it under the story, in the daily picture's colours. lead: the year card's own photo of the
    moment (baps.org), shown large first when the special picture comes from a story the card shows."""
    urls = special_urls(ev)
    if ev.get('layout'):
        return compose_layout(ev, day)
    look = ev.get('look') or SPECIAL_LOOK
    if look == 'learned':   # the look he picks most in the Studio (tools/learn.py), else one big photo
        import looks
        look = looks.learned().get('look') or 'hero'
    styled = look in ('hero', 'strip', 'then', 'phone')
    got = special_photos(ev, lead, urls, most=8 if styled and not ev.get('many') else None, lead_url=lead_url)
    if got is None:
        return None
    ims, plain, lab, most, src = got
    if styled:   # the magazine looks (17 Nov 2026): the look he picked, else the first that passes the picture check
        tries = [look] if ev.get('look') else [look] + [k for k in ('hero', 'strip', 'then') if k != look]
        first = None
        for k in tries:
            made = special_looks(ev, day, ims, plain, lab, only=k, src=src).get(k)
            if made and not serious(made['faults']):
                return made['img']
            first = first or made
            print(f'  special look {k}: ' + ('; '.join(made['faults']) if made else 'the whole story does not fit') + ', trying the next')
        if first:
            return first['img']
        ims, plain = ims[:MOST_PHOTOS if ev.get('many') else 5], plain[:MOST_PHOTOS if ev.get('many') else 5]
    return compose_drawn(ev, day, ims, plain, lab, most, lead, src)


DRAFTS = os.path.join(HERE, 'archive', 'drafts')   # the first draft of each day's special, to learn from his changes (idea 4)


def save_draft(day, ev):
    """What the morning's first draft of the special picture held, so tools/learn.py can see what he changed in the Studio."""
    try:
        os.makedirs(DRAFTS, exist_ok=True)
        json.dump(dict(day=str(day), look=ev.get('look') or SPECIAL_LOOK, story=ev['date'][:10], headline=ev.get('headline') or ev.get('line'),
                       photos=[u for _, u in special_urls(ev)][:20], faults={k: v['faults'] for k, v in LAST_LOOKS.items()}),
                  open(os.path.join(DRAFTS, f'{day}.json'), 'w'), indent=1, ensure_ascii=False)
    except Exception as e:
        print('  draft not saved:', e)


def serious(faults):
    """Faults that keep a look from going to Drive when another look has none (a soft photo is only a warning)."""
    return [f for f in faults if 'blown up' not in f]


def special_urls(ev):
    """The story's photos as (post number, address): Darpan's own choice first, real photos before video stills."""
    urls = [(None, u) for u in ev.get('urls') or []] or tg_photos(ev.get('posts') or [], numbered=True)   # Darpan's own choice may bring its photos
    if not ev.get('urls'):   # real photos before video stills (7 December's big card was a blurry still of a mandir model)
        real = {u for _, u in tg_photos(ev.get('posts') or [], pairs=True)}
        urls = [v for v in urls if v[1] in real] + [v for v in urls if v[1] not in real]
    return urls


def all_looks(ev, day, lead=None, lead_url=None):
    """Every look of a special (the Studio pack's choices), {} when it has no photos."""
    got = special_photos(ev, lead, special_urls(ev), most=8 if not ev.get('many') else None, lead_url=lead_url)
    return special_looks(ev, day, *got[:3], src=got[4]) if got else {}


SPECIAL_LOOK = os.environ.get('SPECIAL_LOOK', 'learned')   # the day's special picture: 'learned' (the look he picks most, else one big photo; Darpan, 17 Nov 2026: 'yes go live'), 'hero', 'strip', 'then', or 'drawn' (as before)
DAY_ITEMS = []      # the day's photos of every year (with their files), for the 'now' of a then and now look
LAST_LOOKS = {}     # every look of the last special picture made with special_looks(): {look: {img, faults, phone_dp}}


def special_looks(ev, day, ims, plain, lab, only=None, src=None):
    """The day's special in every look of looks.py (or only one), each with its picture check."""
    import looks
    yr, pl = ev['date'][:4], town_of(ev.get('place')) or ev.get('place') or ''
    photos = [dict(im=im, year=lab.get(id(im), (yr, pl))[0], place=lab.get(id(im), (yr, pl))[1] or pl, date=ev['date'][:10],
                   caption='', tg=not ev.get('news'), label=not plain[k], url=(src or {}).get(id(im))) for k, im in enumerate(ims)]
    now = looks.pick_now(DAY_ITEMS, ev) if only in (None, 'then') else None
    got = looks.make_looks(ev, day, photos, now, special_words(ev), only=only)
    LAST_LOOKS.clear(); LAST_LOOKS.update(got)
    for k, v in got.items():
        print(f"  special look {k}: " + ('; '.join(v['faults']) if v['faults'] else 'checked, nothing wrong') + f", smallest words {v['phone_dp']} points on a phone")
    return got


def special_photos(ev, lead, urls, most=None, lead_url=None):
    """The special picture's photos: (photos, which carry no year and place, their own year and town, how many)."""
    most = most or (MOST_PHOTOS if ev.get('many') else 5)
    labels, lab = ev.get('labels') or {}, {}   # a mix: each photo's own year and town
    urls = urls[:max(8, most)]
    cache = os.path.join(HERE, '.cache')
    ims = [lead.convert('RGB')] if lead is not None else []
    # Darpan, 13 Nov 2026 (7 December: four cards said '1921 CHANSAD' over photos of much later years): a photo the
    # channel posted with words of its own (a quote, a book) is not a photo of the story's day, so its card carries no
    # year and place
    try:
        worded = {p['id'] for p in json.load(open(os.path.join(HERE, 'telegram', 'posts.json'), encoding='utf-8')) if p.get('text', '').strip() and not p.get('date')}
    except (OSError, ValueError):
        worded = set()
    plain = [False] * len(ims)
    ready = dict(zip(ev.get('urls') or [], ev.get('paths') or []))   # photos the day's picture already holds (the UK diary's darshans)
    src = {id(ims[0]): lead_url or 'lead'} if ims else {}   # each photo's address, for the design the Studio opens
    for n, u in urls:
        x = {'i': u, 'y': 0, **({'rel': ev['rels'][u]} if (ev.get('rels') or {}).get(u) else {})}
        if ready.get(u) and os.path.exists(ready[u]):
            x['path'] = ready[u]
        else:
            download_all([x], cache)
        if 'path' in x:
            im = Image.open(x['path']).convert('RGB')
            if np.asarray(im.convert('L').resize((64, 64)), dtype=float).std() >= 25:   # not a plain night sky or a blank frame
                ims.append(im); plain.append(n in worded); src[id(im)] = u
                if u in labels:
                    lab[id(im)] = labels[u]
    tiny = [np.asarray(im.convert('L').resize((16, 16)), dtype=float) for im in ims]   # the same photo posted twice is shown once
    keep = [k for k in range(len(ims)) if not any(np.abs(tiny[k] - tiny[j]).mean() < 8 for j in range(k))]
    ims, plain = [ims[k] for k in keep], [plain[k] for k in keep]
    if ev.get('paths') and lead is None:   # the UK diary's photos of a chosen year: one Bapa is recognised in is the big card
        def likely(im):   # Bapa recognised and the most saffron first; a photo that is mostly a sheet of paper or a note last
            sim = bapa_face(im, ev['date'], TG_SAME_PERSON)[0] is not None
            h = cv2.cvtColor(np.array(im.resize((200, 150))), cv2.COLOR_RGB2HSV)
            saffron = ((h[..., 0] >= 3) & (h[..., 0] <= 24) & (h[..., 1] > 90) & (h[..., 2] > 110)).mean()
            paper = ((h[..., 1] < 40) & (h[..., 2] > 190)).mean()
            return (.3 if sim else 0) + float(saffron - paper)
        seen = [likely(im) for im in ims]
        order = sorted(range(len(ims)), key=lambda k: -seen[k])
        ims, plain = [ims[k] for k in order], [plain[k] for k in order]
    k = SPECIAL_FIRST.get(ev.get('url'))
    if k and lead is None and k < len(ims):   # Darpan's own choice of the big photo: it swaps places with the first
        ims[0], ims[k] = ims[k], ims[0]; plain[0], plain[k] = plain[k], plain[0]
    ims, plain = ims[:most], plain[:most]
    if not ims:
        return None
    return ims, plain, lab, most, src


def compose_drawn(ev, day, ims, plain, lab, most, lead=None, src=None):
    """The special picture as drawn since 13 Nov 2026: the big card at the left, the story and small cards beside it."""
    src = src or {}
    img = background(); dr = ImageDraw.Draw(img)
    header(img, f'{day.day} {day:%B}', 'A special day in BAPS history', compact=True, sub_y=136)   # Darpan, 13 Nov 2026: only the date (the story isn't always about Bapa), more space under it
    yr, pl = ev['date'][:4], (town_of(ev.get('place')) or ev.get('place') or '').upper()   # the town, as on the daily cards ('NEW DELHI', not 'NEW DELHI, INDIA', which was cut off on the small cards)

    strip = card_strip
    card = lambda im, w, h, label=True: special_card(im, w, h, *lab.get(id(im), (yr, pl)), label)
    small = ims[1:]
    paras = special_words(ev, lead is not None)
    head = ev.get('headline') or ev['line']

    def grid(rows, sw):   # the small cards' rows: (cards a row, height of all the rows)
        per = -(-len(small) // rows)
        return per, rows * (sw * .74 + px(24) + strip(sw)) + (rows - 1) * px(44) + px(70)
    # Darpan, 13 Nov 2026 ('stop cutting everything out'): the whole story always. A long one gets a smaller big card,
    # smaller small cards and smaller words, in that order, until every word is in; only then is anything left off.
    # Darpan, 17 Nov 2026: up to 20 photos. Many small cards go in rows under the story, as many rows as keeps them
    # biggest while the whole story still fits
    for hw, smax, sizes in ((1180, 330, (36, 34, 32, 30)), (1000, 270, (32, 30, 28)), (860, 230, (28, 27, 26, 25, 24)), (760, 200, (24, 23, 22)), (660, 170, (22, 21, 20, 19)), (560, 150, (18, 17, 16))):   # the last steps for a long News story (16 Nov 2026: the Canada visit lost its end; 24 Nov 2026: the Shri Swaminarayan Arti post with its whole arti)
        x0 = px(hw + 180); tw = W - x0 - px(90)
        for hs in ((60, 3), (54, 3), (48, 3), (44, 4), (40, 5)) if hw > 900 else ((52, 3), (48, 3), (44, 4), (40, 5)):   # Darpan, 23 Nov 2026: the whole title, smaller rather than cut
            hf = garamond(px(hs[0]), 700)
            heads = balanced(dr, head, hf, tw, hs[1])
            if not heads[-1].endswith('…'):
                break
        y0 = px(300 if hw == 1180 else 270) + hf.size * 1.2 * len(heads) + px(34)   # where the story's first line starts (its top)
        # every number of rows, each with the biggest cards that still leave room for the whole story; the biggest
        # cards win (fewer rows when equal). Cards smaller than a third of the first size: the next step instead
        best = None
        for rows in range(1, 5) if small else [1]:
            per = -(-len(small) // rows) if small else 1
            if small and rows > 1 and -(-len(small) // (rows - 1)) == per:
                continue
            gap = px(54) if per <= 5 else px(36)
            top_sw = min(px(smax), (tw - gap * (per - 1) - px(24)) / per) if small else 0
            for f in ((1, .9, .8, .7, .6, .5, .42, .36) if small else (1,)):
                sw = top_sw * f
                if small and sw < px(smax) * .36 and hw > 560:
                    break
                cards_h = grid(rows, sw)[1] if small else 0
                floor = H - px(90) - cards_h
                got = story_block(dr, paras, tw * (.86 if hw > 660 else .98), floor - y0, sizes) if paras else ([], None, 0, 0, True)
                if got[4]:
                    # the words and the cards both as big as they can be: each measured against its biggest size here
                    score = (got[1].size / px(sizes[0]) if got[1] else 1) + (sw / px(smax) if small else 1)
                    if best is None or score > best[6] + .01:
                        best = (sw, rows, per, gap, floor, got, score)
                    break
        whole = best is not None
        if whole:
            sw, rows, per, gap, floor, (lines, bf, lh, gap_p, whole), _ = best
        elif hw == 560:   # nothing fits whole even at the smallest: the last try, as before
            sw, rows, per, gap = top_sw, 1, len(small), px(36)
            floor = H - px(90) - (grid(1, sw)[1] if small else 0)
            lines, bf, lh, gap_p, whole = story_block(dr, paras, tw * .98, floor - y0, sizes) if paras else ([], None, 0, 0, True)
        if whole:
            break
    gap_c = gap
    # Darpan, 17 Nov 2026 ('one source of truth'): the picture is set out as a layout version 2, the same kind of design
    # the Studio's designer makes, and drawn from it, so the Studio opens exactly the drawing that goes out
    U = lambda v: round(v / SCALE, 1)   # picture pixels -> layout units
    e, m = round(px(12)), round(px(30))
    items, have = [], {}

    def photo_item(im, x, y, pw, ph, labelled, role, small=False):
        k = src.get(id(im)) or f'photo{len(have) + 1}'
        have[k] = im
        st = card_strip(pw) if labelled else 0
        yr_, pl_ = lab.get(id(im), (yr, pl))
        it = dict(type='photo', role=role, photo=k, date=ev['date'][:10], x=U(x), y=U(y), w=U(pw + 2 * e), h=U(ph + 2 * e + st),
                  rotate=0, frame=True, strip=U(st), focus=[.5, .3], peg=True, label={'year': str(yr_ or ''), 'place': str(pl_ or '')} if labelled else False)
        if labelled:   # the year and town as big as the drawn special picture has always had them (13 Nov 2026: 'location names too small')
            it['label_size'] = [U(max(pw * .07, px(40))), U(max(pw * .03, px(19)))]
        items.append(it)
    hh = round(px(hw) * 800 / 1180)
    hy = round(px(200) + (px(800) - hh) / 2)
    photo_item(ims[0], px(70) + m, hy + m, round(px(hw)), hh, True, 'big')
    if heads:
        s_ = hf.size
        base = y0 - px(34) - s_ * 1.2 * len(heads) + s_ - s_ + hf.getmetrics()[0]   # where the first line's letters sit
        items.append(dict(type='text', role='headline', x=U(x0), y=U(base - (.1 * s_ + .8 * s_)), w=U(tw), h=U(s_ * 1.2 * len(heads)), rotate=0,
                          text=head, lines=list(heads), size=U(s_), font='serif', weight=700, color='gold', line_height=1.2, align='center'))
    if lines and bf:
        s_ = bf.size; lhm = lh / s_
        base = y0 + s_
        hgt = sum(gap_p if v is None else lh for v in lines)
        items.append(dict(type='text', role='story', x=U(x0), y=U(base - ((lhm - 1) / 2 * s_ + .8 * s_)), w=U(tw), h=U(hgt), rotate=0,
                          text='\n\n'.join(paras), lines=['' if v is None else v for v in lines], size=U(s_), font='serif', weight=500,
                          color='ivory', line_height=round(lhm, 4), para_gap=U(gap_p), align='center'))
    if small:
        y_end = y0 + (bf.size if bf else 0) + sum(gap_p if v is None else lh for v in lines) - (lh if lines else 0)
        top = round(max(px(620) if rows == 1 else 0, min(y_end - (bf.size if bf else 0) + px(24), floor)))
        row_h = sw * .74 + px(24) + strip(sw) + px(44)
        for r in range(rows):
            row = small[r * per:(r + 1) * per]
            across = len(row) * sw + (len(row) - 1) * gap_c + px(24)
            for k, im in enumerate(row):
                n = r * per + k
                cx = x0 + (tw - across) / 2 - px(30) + k * (sw + gap_c)
                photo_item(im, cx + m, top + r * row_h + m, round(sw), round(sw * .74), not plain[n + 1], 'small')
    design = {'version': 2, 'auto': True, 'items': items}
    img = compose_design(design, day, ready=have)
    img.info['design'] = design
    return img


def main():
    global CAPTIONS, CLOSE_SHARE, PICK
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', help='YYYY-MM-DD (default: today in London)')
    ap.add_argument('--data', help='use this JSON file instead of downloading the day list')
    ap.add_argument('--cache', default=os.path.join(HERE, '.cache'))
    ap.add_argument('--out', default=os.path.join(HERE, 'out'))
    ap.add_argument('--workings', action='store_true', help='also make second-choice.jpg (H2) and workings.jpg')
    ap.add_argument('--compare', action='store_true', help='also make original.jpg and unique.jpg (captions shown) and captions.txt')
    ap.add_argument('--styles', default='', help='also make caption mockups, e.g. A,B,C,D (out/caption-A.jpg ...)')
    a = ap.parse_args()

    day = datetime.date.fromisoformat(a.date) if a.date else datetime.datetime.now(ZoneInfo('Europe/London')).date()
    mmdd = f'{day:%m-%d}'
    items = json.load(open(a.data)) if a.data else day_list(mmdd)
    collected = os.path.join(HERE, 'archive', mmdd + '.json')      # newer years found by collect.py
    if os.path.exists(collected):
        have = {x['i'] for x in items}
        items += [x for x in json.load(open(collected)) if x['i'] not in have and x['y'] < day.year]   # past years only: this year's photos join next year's picture (Darpan, 28 Oct 2026: a 2026 card showed)
    combed = os.path.join(HERE, 'archive', 'vicharan', mmdd + '.txt')   # every captioned photo of Bapa from that day's vicharan pages
    if os.path.exists(combed):
        have = {x['i'] for x in items}
        place = {x['y']: x.get('p', '') for x in items}
        extra = [x for x in vicharan_items(combed, f'{day:%m-%d}', place) if x['y'] < day.year]   # past years only
        full = {x['i']: x['c'] for x in extra}
        for x in items:                                                   # the day list's 'sanctifies water...' gets the carried on caption
            if (x.get('c') or '').endswith('...') and x['i'] in full:
                x['c'] = full[x['i']]
        # Darpan, 9 Nov 2026: a News photo with no words of its own (only its article's title) stands in only for a year
        # that has no other photo at all: a hoarding with Bapa's portrait passed the face check as 2010's card in the test
        named = {x['y'] for x in items + extra if x.get('news') != 'newstitle'}
        extra = [x for x in extra if x.get('news') != 'newstitle' or x['y'] not in named]
        items += [x for x in extra if x['i'] not in have]
        print(f'  + {len(items) - len(have)} more captioned photos from the vicharan pages ({sum(1 for x in extra if x.get("news"))} from the News galleries)')
    day_extras(day, items)
    album_towns(items)
    settle_places(items, mmdd)
    print(f'{day}: {len(items)} photos across {len({x["y"] for x in items})} years')

    tg_extra, tg_evs, special = tg_day(day, items)
    items += tg_extra
    settle_places(tg_extra, mmdd)
    download_all(items, a.cache)
    unframe(items)
    DAY_ITEMS[:] = [x for x in items if not x.get('tg')]   # the 'now' photos of a then and now special look
    tall = 1 / 1.45 if len({x['y'] for x in items}) > 10 else 1 / 1.08
    photos = pick_one_per_year(items, seed=mmdd, aspect=FRAME_ASPECT.get(LIVE_STYLE, tall), day=day)
    if not photos:
        raise SystemExit('No photos could be downloaded for ' + mmdd)
    try:
        photos = prefer_festival(items, photos, mmdd, FRAME_ASPECT.get(LIVE_STYLE, tall), day)
    except Exception as e:
        print('  festival photos not checked:', e)
    remember(day, photos)
    full_size(photos)
    tag_festivals(photos)
    tell_days(day, photos)
    story = tg_story(tg_evs, photos)
    unsure = [x for x in photos if x.get('tg') and not x.get('guru') and (not x['face'] or x['sim'] < SAME_PERSON)]   # Darpan: carry on, but flag it and keep a backup
    for x in photos:
        print(f'  {x["y"]}  {x.get("p", "")[:28]:28}  Bapa {"%.2f" % x["sim"] if x["face"] else "not found, shown whole"}  {x["crop"]:5}  {caption(x)}')

    os.makedirs(a.out, exist_ok=True)
    live = compose(story_cards(day, photos) if STORY_CARDS else photos, day, seed=mmdd, style=LIVE_STYLE, history=story)
    whatsapp = live.resize((4096, round(4096 * live.height / live.width)), Image.LANCZOS) if live.width > 4096 else live
    whatsapp.save(os.path.join(a.out, 'bapas-diary.jpg'), quality=93, optimize=True)   # WhatsApp photos go no wider than 4096; the 2pm photos use this copy
    live.save(os.path.join(a.out, 'bapas-diary.png'), optimize=True)   # the PNG is the final file (Darpan, 18 Oct 2026): crisp text
    workings_live = list(WORKINGS)
    for st in filter(None, a.styles.split(',')):
        if st in ('closeups-special', 'closeups-special-captions'):   # every year a close up unless it has a special action shot (Darpan, 20 Oct 2026); captions only on those, or on all
            PICK, CAPTIONS, was = 'special', ('all' if st.endswith('captions') else 'special'), (PICK, CAPTIONS)
            ps = pick_one_per_year(items, seed=mmdd, aspect=FRAME_ASPECT[LIVE_STYLE], day=day)
            compose(ps, day, seed=mmdd, style=LIVE_STYLE, history=story).save(os.path.join(a.out, f'caption-{st}.jpg'), quality=95, optimize=True)
            with open(os.path.join(a.out, f'caption-{st}.txt'), 'w', encoding='utf-8') as f:
                for x in ps:
                    f.write(f"{x['y']}  {'SPECIAL  ' if x.get('crop') != 'close' and is_special(caption(x)) else 'close up '} {caption(x)}\n")
            PICK, CAPTIONS = was
            continue
        if st.startswith('v-'):   # v-<close share>-<captions>, e.g. v-1.0-none: the live layout picked again with that share of close ups
            _, share, mode = st.split('-', 2)
            CLOSE_SHARE, CAPTIONS, was = float(share), mode, (CLOSE_SHARE, CAPTIONS)
            ps = pick_one_per_year(items, seed=mmdd, aspect=FRAME_ASPECT[LIVE_STYLE], day=day)
            compose(ps, day, seed=mmdd, style=LIVE_STYLE, history=story).save(os.path.join(a.out, f'caption-{st}.jpg'), quality=95, optimize=True)
            CLOSE_SHARE, CAPTIONS = was
            continue
        if st.startswith('captions-'):   # the live layout with fewer captions: captions-none, captions-special
            CAPTIONS, was = st[9:], CAPTIONS
            compose(photos, day, seed=mmdd, style=LIVE_STYLE, history=story).save(os.path.join(a.out, f'caption-{st}.jpg'), quality=95, optimize=True)
            CAPTIONS = was
            continue
        if st.startswith('peg-'):   # peg mockups on the live layout, e.g. peg-bevel
            compose(photos, day, seed=mmdd, style=LIVE_STYLE, look=st[4:]).save(os.path.join(a.out, f'caption-{st}.jpg'), quality=95, optimize=True)
            continue
        ps = photos
        if st in FRAME_ASPECT:   # a wide frame keeps more of each photo, so more action shots qualify: pick again for it
            ps = pick_one_per_year(items, seed=mmdd, aspect=FRAME_ASPECT[st], day=day)
            print(f'  {st}: ' + ', '.join(f'{x["y"]} {x["crop"]}' for x in ps))
            workings_sheet(day).save(os.path.join(a.out, f'caption-workings-{st}.jpg'), quality=88, optimize=True)
        im = compose(ps, day, seed=mmdd, style=st)
        im.save(os.path.join(a.out, f'caption-{st}.jpg'), quality=95, optimize=True)
        if st in WIDE:
            im.save(os.path.join(a.out, f'caption-{st}.png'), optimize=True)   # lossless copy, text stays crisp
            dump_photos(ps, os.path.join(a.out, f'photos-{st}'))
    WORKINGS[:] = workings_live
    if a.workings:
        seconds = second_choices()
        compose(seconds, day, seed=mmdd, style='H2').save(os.path.join(a.out, 'caption-second-choice.jpg'), quality=95, optimize=True)
        for st in filter(lambda st: st and st != 'H2', a.styles.split(',')):
            compose(seconds, day, seed=mmdd, style=st).save(os.path.join(a.out, f'caption-second-choice-{st}.jpg'), quality=95, optimize=True)
        workings_sheet(day).save(os.path.join(a.out, 'caption-workings.jpg'), quality=88, optimize=True)
        chosen = {id(w['pick']) for w in WORKINGS}
        with open(os.path.join(a.out, 'all-photos.txt'), 'w') as f:
            listed = collections.Counter(x['y'] for x in items)
            got = collections.Counter(x['y'] for x in items if 'path' in x)
            for y in sorted(listed):
                rows = sorted((r for r in ALL if r[0] == y), key=lambda r: -r[1])
                f.write(f'\n{y}: {listed[y]} photos listed, {got[y]} downloaded, {sum(r[2] for r in rows)} with Bapa recognised\n')
                for r in rows:
                    f.write(f'  {"Bapa %.2f" % r[1] if r[2] else "not recognised"}  {r[3] or "(no caption)"}  {r[4]}\n')
    if a.compare:
        photos_u = pick_one_per_year(items, seed=mmdd, unique=True)
        compose(photos, day, seed=mmdd, style='A').save(os.path.join(a.out, 'original.jpg'), quality=95, optimize=True)
        compose(photos_u, day, seed=mmdd, style='A').save(os.path.join(a.out, 'unique.jpg'), quality=95, optimize=True)
        with open(os.path.join(a.out, 'captions.txt'), 'w') as f:
            for name, ps in (('original', photos), ('unique', photos_u)):
                f.write(f'{name}:\n')
                for x in ps:
                    f.write(f'  {x["y"]}  {"UNIQUE  " if unique_caption(caption(x)) else "standard"}  {caption(x)}\n')
    for f in ('caption.txt', 'bapas-diary-special.png', 'bapas-diary-special.jpg', 'flags.txt', 'bapas-diary-backup.png'):   # nothing left over from another day
        if os.path.exists(os.path.join(a.out, f)):
            os.remove(os.path.join(a.out, f))
    for f in glob.glob(os.path.join(a.out, 'bapas-diary-special-*')):   # the second, third... chosen special pictures
        os.remove(f)
    if story:
        print('  story:', story['date'], story['line'], '(in the picture)')
    # Darpan, 20 Oct 2026: a story the picture already tells (its history line, or a card) is not told again under
    # his 2pm caption; the caption only carries the day's other stories, and nothing when there are none
    town = lambda e: (e['date'][:10], re.split(r'[,(]', e.get('place') or '')[0].strip().lower())
    pictured = {town(story)} if story else set()   # the footer's story, and any story a card shows (tells)
    pictured |= {(f'{x["y"]}', town({'date': '', 'place': x.get('p')})[1]) for x in photos}   # a year's card in that town already shows the UK diary's day
    cards = {x.get('post') for x in photos if x.get('post')}   # a UK diary day whose photo is a card (its town may read differently)
    left = [e for e in tg_evs if town(e) not in pictured and e.get('url') not in cards and not any(tells(x, e) for x in photos)
            and not (e.get('channel') and (e['date'][:4], town(e)[1]) in pictured)]
    told = max(left, key=tg_rank, default=None)
    # Darpan, 9 Nov 2026: a baps.org News article of this exact English date is one more story under 'Also on this day'
    # (archive/news/lines.json: each line written once, checked and saved, never made on the day), unless a card, the
    # bottom line or a channel story of that day and town already tells it
    said = {town(e) for e in tg_evs} | ({town(story)} if story else set())
    news = [e for e in news_stories(day) if town(e) not in said and not any(tells(x, e) for x in photos)]
    left += news
    told = told or (news[0] if news else None)
    every, story_lead, story_lead_url = None, None, None
    wins = 'Diwali' in festivals(day)   # Darpan, 3 Nov 2026: Diwali's own picture wins over the channel's story, which goes in the caption
    if not special or wins:   # a big festival with no special day in BAPS history: one darshan from each year's own festival day
        try:
            sp, every = every_festival(day, a.cache)
            if sp:
                sp.save(os.path.join(a.out, 'bapas-diary-special.png'), optimize=True)
                sp.save(os.path.join(a.out, 'bapas-diary-special.jpg'), quality=95, optimize=True)
        except Exception as e:
            print('  no festival picture:', e)
    if special and every:   # the story's special picture gives way: its story leads the caption instead
        print('  story', special['date'], special.get('headline'), 'goes in the caption: Every', every[0], 'is the special picture')
        left = [special] + [e for e in left if e is not special]
        told, special = special, None
    if not special and not os.path.exists(os.path.join(a.out, 'bapas-diary-special.png')):
        # Darpan, 31 Oct 2026 ('make special cards for all these events'): a day whose year card shows a story Today in
        # BAPS History remembers (2020's Nenpur murti pratishtha) gets that story's special picture too
        shown_stories = [e for e in tg_evs if not e.get('channel') and not e.get('guru') and e.get('posts')
                         and any(tells(x, e, RARE_DAYS) for x in photos)]
        special = max(shown_stories, key=tg_rank, default=None)
        lead_x = next((x for x in photos if special and x.get('im') is not None and tells(x, special, RARE_DAYS)), None)
        story_lead, story_lead_url = (lead_x['im'], lead_x['i']) if lead_x else (None, None)
    cal = cal_caption(day, every)
    text = cal + (('\n' if cal else '') + tg_caption(told, left) if told else '')
    if text.strip():
        open(os.path.join(a.out, 'caption.txt'), 'w', encoding='utf-8').write(text)
    if told:
        print('  caption story:', told['date'], told['line'], f'and {len({town(e) for e in left}) - 1} more' if len(left) > 1 else '')
    if unsure:   # a channel card where Bapa's face isn't surely recognised: say so, and keep the picture without it too
        with open(os.path.join(a.out, 'flags.txt'), 'w', encoding='utf-8') as f:
            for x in unsure:
                f.write(f"{x['y']} {x.get('p', '')}: {caption(x)}. Bapa {'not recognised' if not x['face'] else 'only a weak match (%.2f)' % x['sim']} "
                        f"in the channel's photo ({x.get('post')})\n")
        rest = [x for x in photos if x not in unsure]
        if rest:
            compose(rest, day, seed=mmdd, style=LIVE_STYLE, history=tg_story(tg_evs, rest)).save(
                os.path.join(a.out, 'bapas-diary-backup.png'), optimize=True)
        print('  flagged:', ', '.join(str(x['y']) for x in unsure))
    chosen = [] if special_off(day) else chosen_specials(day, items)
    if special_off(day) or chosen:   # Darpan's own choice wins: 'off' means none at all, a chosen story replaces the automatic one
        print('  special picture:', 'switched off by Darpan' if not chosen else f'{len(chosen)} chosen by Darpan')
        for f in os.listdir(a.out):
            if f.startswith('bapas-diary-special'):
                os.remove(os.path.join(a.out, f))
        special, story_lead = None, None
    def save_special(sp, why):   # the first is bapas-diary-special.png, then bapas-diary-special-2.png, -3...
        k = len([f for f in os.listdir(a.out) if f.startswith('bapas-diary-special') and f.endswith('.png')])
        name = 'bapas-diary-special' + (f'-{k + 1}' if k else '')
        sp.save(os.path.join(a.out, name + '.png'), optimize=True)
        sp.save(os.path.join(a.out, name + '.jpg'), quality=95, optimize=True)
        print(f'  {name}:', why)
    for ev in chosen:
        sp = compose_special(ev, day)
        if sp:
            save_special(sp, f"chosen by Darpan: {ev['date']} {ev.get('headline') or ev.get('line')}")
    if special:
        sp = compose_special(special, day, lead=story_lead, lead_url=story_lead_url)
        if sp:
            save_special(sp, f"{special['date']} {special.get('headline') or special.get('line')}")
    if DAILY_SPECIAL and not special_off(day) and not any(f.startswith('bapas-diary-special') for f in os.listdir(a.out)):
        try:   # the daily picture never waits on this
            for n, ev in enumerate(daily_specials(day, items, photos, tg_evs)):   # the first is the day's special picture, the others are for him to choose from
                sp = compose_special(ev, day)
                if sp:
                    save_special(sp, f"{ev.get('kind', 'story')}: {ev['date']} {ev.get('headline') or ev.get('line')}")
                    if n == 0:
                        save_draft(day, ev)
        except Exception as e:
            print('  no daily special picture:', e)
            traceback.print_exc()
        if SEARCHED:
            open(os.path.join(a.out, 'search.txt'), 'w', encoding='utf-8').write('\n'.join(SEARCHED) + '\n')
    open(os.path.join(a.out, 'date.txt'), 'w').write(f'{day}\n')
    open(os.path.join(a.out, 'summary.txt'), 'w').write(f'{len(photos)} years: ' + ', '.join(str(x['y']) for x in photos) + '\n')
    print('saved', os.path.join(a.out, 'bapas-diary.jpg'))


if __name__ == '__main__':
    main()
