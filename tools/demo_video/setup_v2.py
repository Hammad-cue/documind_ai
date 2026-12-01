"""One-off setup (not recorded): upload version 2 of the Acme NDA to the Docker app, as the local demo has it."""
import pathlib, re, sys
from playwright.sync_api import sync_playwright

PROJECT = pathlib.Path(__file__).resolve().parents[2]
V2 = next((PROJECT / 'media').rglob('v2_3274260b.pdf'))
PASSWORD = re.search(r"DEMO_PASSWORD\s*=\s*os\.environ\.get\(\s*['\"]DEMO_PASSWORD['\"]\s*,\s*['\"]([^'\"]+)['\"]",
                     (PROJECT / 'documents/management/commands/seed_demo.py').read_text(encoding='utf-8')).group(1)
BASE = 'http://localhost:8080'

with sync_playwright() as p:
    b = p.chromium.launch(channel='msedge', headless=True)
    page = b.new_page(viewport={'width': 1600, 'height': 1000})
    page.goto(f'{BASE}/login')
    page.get_by_label('Username').fill('demo_manager')
    page.get_by_label('Password').fill(PASSWORD)
    page.get_by_role('button', name='Sign in').click()
    page.wait_for_url(re.compile('/app/'))
    page.goto(f'{BASE}/app/documents/1')
    page.get_by_role('button', name='New version').click()
    page.locator('input[type=file]').set_input_files(str(V2))
    page.locator('#up-note').fill('Term extended to 3 years, 60 days notice')
    page.get_by_role('button', name='Upload', exact=True).click()
    page.wait_for_timeout(3000)
    page.goto(f'{BASE}/app/documents/1')
    page.get_by_text(re.compile(r'^Reading version')).wait_for(state='hidden', timeout=180000)
    page.wait_for_timeout(2000)
    page.get_by_text(re.compile(r'^Versions · \d')).first.click()
    page.wait_for_timeout(4000)
    page.screenshot(path=str(pathlib.Path(__file__).parent / 'out' / 'setup_v2.png'))
    print('versions tab:', page.get_by_text(re.compile(r'^Versions · \d')).first.inner_text())
    b.close()
