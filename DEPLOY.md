# Deploying to Streamlit Community Cloud

The error you saw —

> The app's code is not connected to a remote GitHub repository.

— is not a bug in the app. Streamlit Cloud deploys **from GitHub**, and this project
was built in a local folder with no git remote. Fix it by publishing the folder to a
GitHub repository; the local repo is already initialised and committed for you.

---

## 0 · What is already done

- `git init -b main` has been run inside `tilesview-qa-agent/`.
- Everything is committed on branch `main` (73 files, ~25 MB; the largest file is the
  deliberately oversized 12.8 MB demo image).
- `.gitignore` excludes `runs/`, `.env`, virtualenvs and caches, so no generated reports
  or secrets can leak into the repo.

All that is left is creating an empty GitHub repo and pushing.

---

## 1 · Create the GitHub repository

1. Go to <https://github.com/new>.
2. **Repository name:** `tilesview-qa-agent` (any name works).
3. **Visibility:** Public (free Streamlit Cloud) or Private (also supported once you
   grant Streamlit access).
4. **Do not** tick "Add a README", "Add .gitignore" or "Choose a license" — the repo must
   be empty, otherwise the first push is rejected.
5. Click **Create repository**.

Copy the URL from the page, e.g. `https://github.com/rohitkumar/tilesview-qa-agent.git`.

---

## 2 · Push the code

Open PowerShell in the project folder and run the two commands (replace `<YOUR-USERNAME>`
and the repo name):

```powershell
cd "C:\Users\lucky\OneDrive\Desktop\New folder\tilesview-qa-agent"

git remote add origin https://github.com/<YOUR-USERNAME>/tilesview-qa-agent.git

git push -u origin main
```

A browser window may open asking you to sign in to GitHub — that is Git Credential
Manager doing the authentication, not the app. Sign in once and the push completes.

Verify: refresh the GitHub repo page; you should see `app.py`, `qaagent/`, `sample_data/`
and `requirements.txt`.

> **No Git installed / prefer clicking?** On the empty repo page choose
> **"uploading an existing file"**, drag the contents of `tilesview-qa-agent` (not the
> folder itself) into the browser, and commit. Skip to step 3. Do **not** upload the
> `runs/` folder.

---

## 3 · Deploy on Streamlit Cloud

1. Go to <https://share.streamlit.io> and sign in with GitHub.
2. **Create app** → **Deploy a public app from GitHub** (or "Yup, I have an app").
3. Fill in:

| Field | Value |
|---|---|
| Repository | `<YOUR-USERNAME>/tilesview-qa-agent` |
| Branch | `main` |
| Main file path | `app.py` |
| App URL | pick a subdomain, e.g. `tilesview-qa-demo` |

4. Open **Advanced settings**:
   - **Python version:** choose **3.12** if offered. 3.13 also works with the current
     dependencies; 3.11 is the safest fallback.
   - **Secrets:** leave empty for the offline demo, or paste:

     ```toml
     OPENAI_API_KEY = "sk-..."
     OPENAI_MODEL = "gpt-4o-mini"
     ```

     `app.py` bridges `st.secrets` into the environment variables the pipeline reads, so
     the LLM narrative switches on with no code change. Without a key the deterministic
     analyst writes the same report structure.
5. Click **Deploy**. First build takes 3–6 minutes (installing NumPy/Pandas/Pillow/OpenAI).

---

## 4 · What changes on Cloud (and why the demo still works)

| Area | Local | Streamlit Community Cloud |
|---|---|---|
| Modules 1, 2, 4 | full | **full** — identical output |
| Module 3 (visualizer) | Playwright + Chromium, screenshots | Chromium is **not** installed by `requirements.txt`, so the app automatically falls back to the HTTP-only check |
| Visualizers tab | shows `playwright` engine | shows `http` engine with a note; no screenshots |
| `runs/` output | persists on disk | ephemeral — downloads work during the session, files disappear on redeploy/restart |
| Demo data | `sample_data/` on disk | committed to the repo, so the demo catalogue works unchanged |
| OpenAI | optional `.env` | optional Cloud secret |

Module 3's fallback is deliberate: the module catches a missing browser and reports
"HTTP-only" instead of crashing the run. For the session, run the full Playwright demo on
your laptop and use the Cloud URL as a shareable link for attendees — the shared link will
show all data/image findings and the report, with the visualizer section in HTTP mode.

If you want real browser testing on Cloud, that needs a container host (Render, Railway,
Fly.io, Azure App Service) where you can run `playwright install chromium` during the
build. Community Cloud does not support that install step.

---

## 5 · Post-deploy checklist

- [ ] Open the app URL, press **Run the demo audit**.
- [ ] Expect **49/100 · F**, 35 rows / 25 images / 3 URLs, 31 findings.
- [ ] Click through all six tabs; open the HTML report in Downloads.
- [ ] Press **Show a clean baseline (100/100)** → 0 findings, grade A.
- [ ] If the build fails, open **Manage app → Logs**; 99 % of failures are a bad
      `requirements.txt` line or a Python version with no wheel for NumPy/Pandas.

---

## 6 · Updating the deployed app

```powershell
cd "C:\Users\lucky\OneDrive\Desktop\New folder\tilesview-qa-agent"
git add -A
git commit -m "describe the change"
git push
```

Streamlit Cloud watches the branch and redeploys automatically (about a minute).

Never commit `.env`, real customer CSVs, or `runs/` — all three are already ignored.
