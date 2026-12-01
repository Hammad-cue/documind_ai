"""Drive the DocuMind demo path in Microsoft Edge and record it.

Each scene starts at a logged time and lasts at least as long as its voice clip, so the clips can be laid over
the video. The page renders at twice the pixel density and is captured at 2880 px wide, so zooms stay sharp.
Areas worth zooming into are logged per scene ('zooms' in timeline.json) for the Remotion edit.
Usage: record.py [--dry] [--en]   (--dry: 3 s per scene; --en: time scenes to the older English voice clips)
"""
import base64, json, pathlib, re, shutil, sys, time
from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).parent / 'out'   # everything this writes
PROJECT = pathlib.Path(__file__).resolve().parents[2]
BASE = 'http://localhost:8080'
DRY = '--dry' in sys.argv
W, H = 1920, 1080          # CSS pixels of the page
CAP_W, CAP_H = 2880, 1620  # captured frame size (page rendered at 2x, scaled down by the browser)
PAD = 0.6                  # seconds of air after each scene's voice clip
# the demo accounts' password comes from the project's own seed file; it is never printed
PASSWORD = re.search(r"DEMO_PASSWORD\s*=\s*os\.environ\.get\(\s*['\"]DEMO_PASSWORD['\"]\s*,\s*['\"]([^'\"]+)['\"]",
                     (PROJECT / 'documents/management/commands/seed_demo.py').read_text(encoding='utf-8')).group(1)
HANDWRITTEN = PROJECT / 'ml/data/handwriting_real/smhd/0038.jpg'   # notes about a job interview

if DRY:
    durations = {}
elif '--en' in sys.argv:
    durations = json.loads((HERE / 'audio/durations.json').read_text())
else:
    durations = {k: v['duration'] for k, v in
                 json.loads((HERE / 'audio_hi/timing.json').read_text(encoding='utf-8')).items()}
SHOTS = HERE / 'shots'
SHOTS.mkdir(parents=True, exist_ok=True)

CURSOR = """
(() => {
  const put = () => {
    if (document.getElementById('__cur')) return;
    const c = document.createElement('div'); c.id = '__cur';
    c.style.cssText = 'position:fixed;left:-60px;top:-60px;width:22px;height:22px;border-radius:50%;' +
      'background:rgba(255,255,255,.9);border:3px solid #2F4BE0;box-shadow:0 2px 10px rgba(0,0,0,.35);' +
      'pointer-events:none;z-index:2147483647;transform:translate(-50%,-50%);transition:transform .12s';
    document.documentElement.appendChild(c);
    try { const p = JSON.parse(sessionStorage.getItem('__cur') || 'null'); if (p) { c.style.left = p[0] + 'px'; c.style.top = p[1] + 'px'; } } catch (e) {}
  };
  addEventListener('mousemove', e => { put(); const c = document.getElementById('__cur'); c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px';
    try { sessionStorage.setItem('__cur', JSON.stringify([e.clientX, e.clientY])); } catch (err) {} }, true);
  addEventListener('mousedown', () => { const c = document.getElementById('__cur'); if (c) c.style.transform = 'translate(-50%,-50%) scale(.7)'; }, true);
  addEventListener('mouseup', () => { const c = document.getElementById('__cur'); if (c) c.style.transform = 'translate(-50%,-50%)'; }, true);
  document.addEventListener('DOMContentLoaded', put);
})();
"""

CARD = """<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;700&family=Inter:wght@400;600&display=swap" rel="stylesheet">
<style>
html,body{margin:0;height:100%;background:#0E1424;color:#B7C0D4;font-family:Inter,Arial,sans-serif;overflow:hidden}
.wrap{position:absolute;inset:0;padding:150px 160px;display:flex;flex-direction:column;justify-content:center;gap:30px}
.eye{font-size:26px;font-weight:600;letter-spacing:4px;text-transform:uppercase;color:#8EA0FF}
h1{font-family:'Space Grotesk',Arial,sans-serif;font-size:132px;line-height:1;margin:0;color:#EEF1F8;letter-spacing:-3px}
.lead{font-size:38px;line-height:1.4;color:#B7C0D4;max-width:1400px;margin:0}
.meta{display:flex;gap:90px;margin-top:40px;font-size:28px}.meta b{display:block;color:#EEF1F8;font-weight:600}
.nums{display:grid;grid-template-columns:repeat(3,1fr);gap:36px;margin-top:20px}
.n{background:#182038;border:2px solid #2A3452;border-radius:22px;padding:36px}
.n p{margin:0}.n .v{font-family:'Space Grotesk',Arial,sans-serif;font-size:96px;font-weight:700;color:#8EA0FF;line-height:1}
.n .l{font-size:28px;line-height:1.4;margin-top:14px}
.rise{animation:rise .9s cubic-bezier(.2,.8,.2,1) both}@keyframes rise{from{opacity:0;transform:translateY(30px)}to{opacity:1;transform:none}}
svg{position:absolute;inset:0;opacity:.35}
</style></head><body>
<svg width="1920" height="1080" viewBox="0 0 1920 1080" fill="none" stroke="#2F4BE0" stroke-width="2">
%CONTOURS%
</svg>
<div class="wrap">%BODY%</div></body></html>"""

CONTOURS = '\n'.join(
    f'<ellipse cx="{1500}" cy="{820}" rx="{120 + i * 70}" ry="{70 + i * 46}" transform="rotate(-18 1500 820)" opacity="{1 - i * 0.07:.2f}"/>'
    for i in range(12))

TITLE = """<p class="eye rise">Final-year project · BS Computer Science</p>
<h1 class="rise" style="animation-delay:.15s">DocuMind AI</h1>
<p class="lead rise" style="animation-delay:.3s">A legal records intelligence system: ask your contracts, check them against policy, and see who did what.</p>
<div class="meta rise" style="animation-delay:.45s"><div><b>Hammad Khawar</b>SP23-BSE-006</div><div><b>M. Usman</b>SP23-BSE-021</div>
<div><b>Supervisor</b>Dr. Umar Rashid</div></div>
<p class="rise" style="font-size:24px;animation-delay:.6s">COMSATS University Islamabad, Vehari Campus · Department of Computer Science</p>"""

OUTRO = """<p class="eye rise">Evaluated on public datasets</p>
<h1 class="rise" style="font-size:96px;animation-delay:.15s">Results</h1>
<div class="nums">
<div class="n rise" style="animation-delay:.3s"><p class="v">94.5%</p><p class="l">of questions find the right passage in the top five</p></div>
<div class="n rise" style="animation-delay:.45s"><p class="v">90.5%</p><p class="l">of answers judged correct, each citing its source</p></div>
<div class="n rise" style="animation-delay:.6s"><p class="v">67</p><p class="l">automated tests, plus 16 system tests and 9 security checks</p></div>
</div>
<p class="lead rise" style="animation-delay:.9s;margin-top:30px"><b style="color:#EEF1F8">DocuMind AI</b> · Thank you for watching.</p>"""


def card(body):
    return CARD.replace('%CONTOURS%', CONTOURS).replace('%BODY%', body)


def main():
    log = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        ctx = browser.new_context(viewport={'width': W, 'height': H}, device_scale_factor=2, color_scheme='dark')
        ctx.add_init_script(CURSOR)
        page = ctx.new_page()
        page.set_default_timeout(30000)

        # capture the page through the browser's screencast: one JPEG per changed frame, with its timestamp
        frames_dir = HERE / 'frames'
        shutil.rmtree(frames_dir, ignore_errors=True)
        frames_dir.mkdir()
        frames = []
        cdp = ctx.new_cdp_session(page)

        cut = {'total': 0.0, 'paused': False}   # seconds left out of the video while waiting off camera

        def on_frame(params):
            cdp.send('Page.screencastFrameAck', {'sessionId': params['sessionId']})
            if cut['paused']:
                return
            name = f'{len(frames):06d}.jpg'
            (frames_dir / name).write_bytes(base64.b64decode(params['data']))
            frames.append((params['metadata']['timestamp'] - cut['total'], name))

        cast = {'format': 'jpeg', 'quality': 90, 'maxWidth': CAP_W, 'maxHeight': CAP_H, 'everyNthFrame': 1}
        cdp.on('Page.screencastFrame', on_frame)
        cdp.send('Page.startScreencast', cast)
        zooms = []
        t_start = time.time()

        def now():
            return time.time() - t_start - cut['total']

        def off_camera(wait):
            """Run `wait` (e.g. until an upload is processed) with the capture paused: the video jump-cuts over it."""
            cut['paused'] = True
            began = time.time()
            try:
                wait()
            finally:
                cut['total'] += time.time() - began
                cut['paused'] = False
                print(f'  cut {time.time() - began:.1f} s of waiting', flush=True)

        def pause(ms):
            page.wait_for_timeout(ms)

        def shot(name):
            page.screenshot(path=str(SHOTS / f'{name}.png'))

        def glide(x, y, steps=24):
            page.mouse.move(x, y, steps=steps)

        def click(loc, wait=350):
            loc.scroll_into_view_if_needed()
            box = loc.bounding_box()
            x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
            glide(x, y)
            pause(wait)
            page.mouse.click(x, y)

        def type_into(loc, text, delay=55):
            click(loc, 200)
            page.keyboard.type(text, delay=delay)

        def focus(loc, hold=2.6):
            """Log an area for the edit to zoom into (page px), then keep still while the zoom plays."""
            try:
                loc.scroll_into_view_if_needed(timeout=3000)
                b = loc.bounding_box(timeout=3000)
            except Exception:
                return
            if not b:
                return
            glide(min(b['x'] + b['width'] + 40, W - 40), min(b['y'] + b['height'] + 30, H - 40), 12)  # cursor aside
            zooms.append({'t': round(now(), 3), 'hold': hold, 'x': round(b['x']), 'y': round(b['y']),
                          'w': round(b['width']), 'h': round(b['height'])})
            pause(int((hold + 1.2) * 1000))

        def wheel(dy, steps=8):
            for _ in range(steps):
                page.mouse.wheel(0, dy / steps)
                pause(60)

        def sign_in(user):
            page.goto(f'{BASE}/login')
            pause(700)
            type_into(page.get_by_label('Username'), user, 60)
            type_into(page.get_by_label('Password'), PASSWORD, 30)
            click(page.get_by_role('button', name='Sign in'))
            page.wait_for_url(re.compile(r'/app/'))
            pause(1200)

        def sign_out():
            click(page.get_by_role('button', name='Sign out'))
            pause(1000)

        def ask(question):
            page.goto(f'{BASE}/app/ask')
            pause(1500)
            type_into(page.locator('#ask-input'), question, 45)
            pause(400)
            page.keyboard.press('Enter')
            pause(1200)
            page.wait_for_function("() => { const i = document.querySelector('#ask-input');"
                                   " return i && !i.disabled && !document.querySelector('[aria-busy=true]') }",
                                   timeout=120000)
            pause(800)

        voice_at = {}

        def voice():
            """The voice for the current scene starts now (default: when the scene starts), e.g. after a sign-in."""
            voice_at['t'] = now()

        def scene(key, actions):
            t0 = now()
            voice_at.clear()
            print(f'{key:12s} start {t0:6.1f}', flush=True)
            try:
                actions()
            except Exception as exc:  # keep recording; the log shows what went wrong
                print(f'  !! {key}: {str(exc).splitlines()[0][:160]}', flush=True)
                shot(f'error-{key}')
            v = voice_at.get('t', t0)
            target = v + (3 if DRY else durations[key]) + PAD
            while now() < target:
                pause(100)
            shot(key)
            log.append({'key': key, 'start': round(t0, 3), 'voice': round(v, 3), 'end': round(now(), 3)})

        # ---- scenes -------------------------------------------------------------------------------
        def s_title():
            page.set_content(card(TITLE))
            pause(500)

        def s_landing():
            page.goto(f'{BASE}/')
            pause(2500)
            glide(960, 540, 30)
            wheel(500)
            pause(2500)
            wheel(-500)
            pause(1500)
            sign_in('demo_manager')

        def s_records():
            page.goto(f'{BASE}/app/records')
            pause(2000)
            glide(1000, 420, 30)
            pause(1500)
            glide(1300, 560, 30)
            pause(1200)
            focus(page.locator('table').first, 3.0)
            type_into(page.locator('#rec-filter'), 'NDA', 120)
            pause(2500)
            page.locator('#rec-filter').fill('')
            page.locator('#rec-filter').dispatch_event('input')
            pause(1000)

        def s_review():
            page.goto(f'{BASE}/app/review')
            pause(2000)
            glide(1000, 380, 30)
            pause(2500)
            wheel(350)
            pause(2000)

        def s_extras():
            page.keyboard.press('Control+k')
            pause(900)
            page.keyboard.type('lease', delay=140)
            pause(3200)
            page.keyboard.press('Escape')
            pause(800)
            click(page.get_by_text('Light', exact=True).first)
            pause(3000)
            click(page.get_by_text('Dark', exact=True).first)
            pause(1500)

        def s_fact():
            ask('When was the NDA with Acme signed?')
            focus(page.locator('article').last, 2.4)
            click(page.get_by_role('button', name=re.compile(r'^Open page')))
            page.wait_for_url(re.compile(r'/app/documents/'))
            pause(2500)

        def s_law():
            ask('What does the Contract Act say about agreements without consideration?')
            pause(1500)
            cite = page.locator('[data-cite]').first
            focus(cite.locator('xpath=ancestor::*[self::li or self::p][1]'), 3.2)
            click(cite)
            page.wait_for_url(re.compile(r'/app/documents/'))
            pause(2000)

        def s_compare():
            ask('Compare the termination notice in all our NDAs')
            focus(page.locator('article').last, 3.4)

        def s_policy():
            page.goto(f'{BASE}/app/records')
            pause(1800)
            badge = page.get_by_text(re.compile(r'policy issue'))
            if badge.count():
                glide(*center(badge.first))
                pause(1200)
            click(page.get_by_role('link', name='NDA - Orion Ventures'))
            page.wait_for_url(re.compile(r'/app/documents/'))
            pause(2000)
            heading = page.locator('aside').get_by_text('Policy check', exact=True).first
            glide(1690, 600)
            for _ in range(12):   # scroll the facts panel down to the policy check
                if heading.bounding_box() and heading.bounding_box()['y'] < 420:
                    break
                wheel(220, 5)
            pause(800)
            rule = page.locator('aside button[class*="bg-mark"]')
            if rule.count():
                focus(rule.first.locator('xpath=..'), 2.8)
                click(rule.first)
                pause(2500)

        def center(loc):
            loc.scroll_into_view_if_needed()
            b = loc.bounding_box()
            return b['x'] + b['width'] / 2, b['y'] + b['height'] / 2

        def s_versions():
            page.goto(f'{BASE}/app/documents/1')
            pause(1800)
            click(page.get_by_text(re.compile(r'^Versions · \d')).first)
            pause(1500)
            changed = page.get_by_text(re.compile(r'^What changed from v', re.I)).first
            if changed.count():
                focus(changed.locator('xpath=..'), 3.4)

        def s_handwriting():
            page.goto(f'{BASE}/app/documents')
            pause(1200)
            click(page.get_by_role('button', name=re.compile(r'Add document')))
            pause(800)
            page.locator('input[type=file]').set_input_files(str(HANDWRITTEN))
            pause(600)
            title = page.locator('#up-title')
            title.fill('')
            type_into(title, 'Interview notes (handwritten)', 45)
            pause(500)
            click(page.get_by_role('button', name='Upload', exact=True))
            pause(2500)
            if '/app/documents/' not in page.url or page.url.rstrip('/').endswith('/documents'):
                click(page.get_by_role('link', name=re.compile(r'Interview notes \(handwritten\)')).first)
            page.wait_for_url(re.compile(r'/app/documents/\d+'))
            pause(2500)            # the "Reading version 1" banner is shown for a moment, then cut to the result
            off_camera(lambda: page.wait_for_function(
                "() => !document.body.innerText.includes('Reading version')", timeout=300000, polling=1000))
            pause(1200)
            click(page.get_by_text('Text', exact=True).first)
            pause(1200)
            focus(page.locator('aside').last, 3.4)

        def s_employee():
            sign_out()
            sign_in('demo_employee')
            voice()
            ask('What is the salary in the employment contract with Hira Ahmed?')
            focus(page.locator('article').last, 3.0)
            page.goto(f'{BASE}/app/documents')
            pause(2500)

        def s_hr():
            sign_out()
            sign_in('demo_hr')
            voice()
            page.goto(f'{BASE}/app/documents')
            pause(1200)
            click(page.get_by_role('link', name=re.compile(r'Employment Contract - Hira Ahmed')).first)
            pause(2500)

        def s_audit():
            sign_out()
            sign_in('demo_auditor')
            voice()
            page.goto(f'{BASE}/app/audit')
            pause(2500)
            glide(900, 600)
            wheel(400)
            pause(1500)

        def s_outro():
            page.set_content(card(OUTRO))
            pause(500)

        for key, fn in [('title', s_title), ('landing', s_landing), ('records', s_records), ('fact', s_fact),
                        ('law', s_law), ('compare', s_compare), ('policy', s_policy), ('versions', s_versions),
                        ('handwriting', s_handwriting), ('review', s_review), ('extras', s_extras),
                        ('employee', s_employee), ('hr', s_hr),
                        ('audit', s_audit), ('outro', s_outro)]:
            scene(key, fn)
        pause(1500)
        total = now()
        cdp.send('Page.stopScreencast')
        pause(300)
        ctx.close()
        browser.close()
    (HERE / 'timeline.json').write_text(json.dumps(
        {'t_start': t_start, 'total': round(total, 2), 'scenes': log, 'zooms': zooms, 'frames': frames}, indent=0))
    print('frames', len(frames), 'length', round(total, 1), 's')


main()
