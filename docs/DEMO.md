# Demo day

How to run the DocuMind AI demo for the FYP evaluation: what to do before, a fixed 10-minute path through the
system, and what to do if something fails. The demo accounts and their password are in
`documents/management/commands/seed_demo.py` (`DEMO_PASSWORD`).

## The day before

- **Do not run any evaluation scripts** (`evaluation/…`, `ml/train_…`) the day before or on the day: they use the
  free daily quotas of Groq and Gemini that the demo needs.
- Record a **backup video** (3–4 minutes) of the demo path below, in case the network or a provider fails.
- Copy `ml/models/` to a USB stick or Google Drive (it is not in git; see *Another computer* below).
- Charge the laptop; turn off sleep, notifications and Windows updates for the day.

## 30 minutes before

1. Start **Docker Desktop**, then the database: `docker start documind-postgres`
2. Start the three processes, each in its own terminal (from the project folder):
   - `venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000`
   - `npm --prefix frontend run dev -- --port 5173`
   - `venv\Scripts\python.exe manage.py run_worker` (needed for the live upload)
3. Run the check and warm the answers:
   `venv\Scripts\python.exe manage.py demo_check --clear-cache --warm --vision`
   It must end with **Ready for the demo.** Warming asks the demo questions once, so the written answers come
   back instantly; it saves nothing to anyone's history.
4. Open http://localhost:5173, sign in as `demo_manager`, and pick the colour mode (dark is the default).
5. Have the handwritten page for the live upload ready on the desktop, e.g. a copy of
   `ml/data/handwriting_real/smhd/0012.jpg`, or a phone photo of your own handwriting.

Ask each demo question as a **New question** (button at the top right of the Ask screen): the answer cache is
per conversation, so a follow-up inside an earlier conversation is answered fresh. Leave about half a minute
between written answers: the free Groq tier allows 8,000 tokens a minute.

## The demo path (about 10 minutes)

| # | Who | Do | What the audience sees |
|---|---|---|---|
| 1 | — | Landing page | What the system is for; the moving contour background |
| 2 | demo_manager (Sana Riaz, Legal manager) | Ask **When was the NDA with Acme signed?** | A fact straight from the records register in about a second; **Open page** shows the signing line highlighted |
| 3 | demo_manager | Ask **What does the Contract Act say about agreements without consideration?** | A written answer with numbered citations and "Checked: … match their sources"; a citation opens Section 25 on its page, highlighted |
| 4 | demo_manager | Ask **Compare the termination notice in all our NDAs** | A table, one row per NDA, each value linked to its page; the differences listed underneath |
| 5 | demo_manager | **Records** → *NDA - Orion Ventures* (badge "2 policy issues") | Policy check: the 7-year term breaks the handbook's NDA rule; the quoted rule opens the handbook page |
| 6 | demo_manager | *NDA - Acme Corp* → **Versions** | "What changed from v1": new expiry, term 2 → 3 years, notice 30 → 60 days, each with its page |
| 7 | demo_manager | **Documents → Add document**: upload the handwritten page (leave "handwritten" unticked) | Processed in a few seconds; the **Text** tab shows the vision model's reading; facts it was unsure of appear in **Review** |
| 8 | demo_employee (Bilal Ahmed, Legal employee) | Ask **What is the salary in the employment contract with Hira Ahmed?** | Not answered: that contract belongs to the HR department, so it is never searched for him; it is also missing from his Documents list |
| 9 | demo_hr (Ayesha Noor, HR) | Open *Employment Contract - Hira Ahmed* | HR can see it: access is by role, department and named person |
| 10 | demo_auditor (Usman Tariq) | **Activity log** | Every sign-in, view, download, search and change, read-only |

Optional extras if there is time: the **Review** queue (confirm or correct a fact, with its history), **History**
on the Ask screen, **Ctrl K** search, the light/dark switch and the backgrounds in **Profile**.

## If something fails

| Problem | What to do |
|---|---|
| A written answer says the language model is unavailable | Groq or Gemini is rate-limited. Lookups (step 2), comparisons (4), the register, policy check, versions and search still work without it. Move on and show the backup video for that step. |
| A written answer is slow (30 s or more) | The per-minute quota: wait half a minute before the next written question. |
| The upload stays "Queued" | The worker is not running: start `manage.py run_worker`. |
| Login fails or pages are empty | The database is down: start Docker Desktop, then `docker start documind-postgres`. |
| `demo_check` says the stored vectors were made with another search model | `venv\Scripts\python.exe manage.py reembed` (about 15 s). |
| The demo data is damaged | `venv\Scripts\python.exe manage.py seed_demo --reset`, then `run_worker` until all documents are processed, then `demo_check --warm` (this deletes and recreates the demo organization). |

## Another computer

The trained models are not in git (`ml/models/` is git-ignored). Copy the whole `ml/models/` folder
(`clause-classifier` and `embed-cuad-minilm`, about 240 MB; `clause-classifier-cpu-10k` is an older model the app does not use) into the project on the other computer. Without
`embed-cuad-minilm` the system falls back to the general search model automatically; if the folder is added
later, run `manage.py reembed`. The backup zip in `backups/` holds both models.

### With Docker Compose (rehearsed on 27 Nov 2026)

```
docker compose up -d --build                                   # first build ~5 min (installs packages)
docker compose cp ml/models/clause-classifier backend:/app/ml/models/
docker compose cp ml/models/embed-cuad-minilm backend:/app/ml/models/
docker compose restart backend worker                          # so the running processes load the models
docker compose exec backend python manage.py seed_demo         # demo organization, users and documents
docker compose exec backend python manage.py reembed           # only if documents existed before the copy
docker compose exec backend python manage.py demo_check --clear-cache --warm --vision
```

The app is then at http://localhost:8080. The models live in the `models` volume, shared by the backend and
the worker, so they survive rebuilds. `seed_demo` adds anything missing, including the Contract Act from
`demo_data/`, and the worker container processes it in under a minute. `demo_check` must end with
**Ready for the demo.**
