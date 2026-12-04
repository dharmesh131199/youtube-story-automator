# PC-Independent Cloud Midnight Scheduler

This runs your **5-videos-per-day midnight upload** completely in the cloud—even when your Windows PC is turned off, asleep, or disconnected.

---

## Option A: GitHub Actions (Free, Zero Server Maintenance)

The workflow file [`.github/workflows/midnight-youtube-upload.yml`](.github/workflows/midnight-youtube-upload.yml) runs on GitHub's Linux cloud runners (`ubuntu-latest`) every night at **00:00 IST (`18:30 UTC`)**.

### One-Time Setup (5 Minutes)

> **Account split:** Use **`dharmesh.qtonz.dev@gmail.com`** for Google Cloud, YouTube Studio, and Google AI Studio (`GEMINI_API_KEY`). Use your **separate Git/GitHub account** for the private repository below.

1. **Authenticate `dharmesh.qtonz.dev@gmail.com` once on your PC:**
   - Signed in as **`dharmesh.qtonz.dev@gmail.com`** in Google Cloud Console, enable **YouTube Data API v3** and save your Desktop OAuth JSON to `credentials/dharmesh-qtonz-dev/client_secret.json`.
   - Run:
     ```powershell
     python -m story_automator youtube-auth --profile dharmesh-qtonz-dev --no-browser
     python -m story_automator youtube-whoami --profile dharmesh-qtonz-dev
     ```
   - Paste the login URL into an **Incognito** window signed into **`dharmesh.qtonz.dev@gmail.com`** so it links the new channel.

   > **Important:** In Google Cloud Console → **OAuth consent screen**, tokens issued while **Testing** expire after **7 days**. Switch Publishing Status to **In production** (you can click through the unverified screen once for your own channel, or submit for verification) so the cloud refresh token does not expire weekly.

2. **Push this project to your *private* GitHub repository** (using your Git account):
   *(Credentials and `.env` are excluded automatically by `.gitignore`.)*
   ```powershell
   git init
   git add .
   git commit -m "Initial YouTube story automation"
   # Create a private repo on GitHub, then:
   git remote add origin https://github.com/<your-user>/<your-repo>.git
   git push -u origin main
   ```

3. **Add 3 Repository Secrets in GitHub** (`Repo → Settings → Secrets and variables → Actions → New repository secret`):
   - `GEMINI_API_KEY` — Your Gemini API key (from `dharmesh.qtonz.dev@gmail.com` Google AI Studio)
   - `YOUTUBE_CLIENT_SECRET_JSON` — Full contents of `credentials/dharmesh-qtonz-dev/client_secret.json`
   - `YOUTUBE_TOKEN_JSON` — Full contents of `credentials/dharmesh-qtonz-dev/token.json`

4. **Test immediately from your phone or browser:**
   - Open GitHub → **Actions** → **Midnight YouTube Story Batch** → **Run workflow**.
   - Start with `count: 1`, `dry_run: true` to confirm it runs cleanly, then `count: 1`, `dry_run: false` to test a real cloud upload.
   - Every night at **00:00 IST**, it will automatically generate 5 stories, upload them with staggered `publishAt` times (`06:00`, `10:00`, `14:00`, `18:00`, `22:00`), and commit `channel/published_history.json` back to your repo so topics are never duplicated.

---

## Option B: Docker / Cloud Run / VPS

If you prefer Google Cloud Run Jobs + Cloud Scheduler, Railway, or a Linux VPS, build from [`Dockerfile`](Dockerfile) and pass the same 3 environment variables (`GEMINI_API_KEY`, `YOUTUBE_CLIENT_SECRET_JSON`, `YOUTUBE_TOKEN_JSON`) with a persistent volume mounted on `/app/channel` and `/app/credentials`.
