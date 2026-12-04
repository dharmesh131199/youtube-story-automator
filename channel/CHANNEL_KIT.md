# New YouTube Channel Kit: Archive of the Unexplained

Everything you need to set up your brand-new YouTube channel (hosted on a separate Gmail account) and run **5 automated 5–10 minute story uploads every day at midnight**.

---

## 1. Channel Identity (Copy & Paste into YouTube Studio)

- **Primary Channel Name:** `Archive of the Unexplained`
- **Alternative Name Ideas:**
  1. `Midnight Archive Stories`
  2. `Chronicles of the Unknown`
  3. `The Forgotten Folio`
  4. `Lantern & Lore`
  5. `Oddities of History`
- **Handle:** `@ArchiveOfTheUnexplained`
- **Category:** `Education` (Category ID `27`)
- **Language:** `English`
- **Channel Branding Files:**
  - Profile Picture (`800×800`): `channel/branding/avatar.png`
  - Channel Banner (`2560×1440` with safe center area): `channel/branding/banner.png`

### Channel "About" Description
> Every midnight, the archive opens.
>
> **Archive of the Unexplained** brings you 5 cinematic 5–10 minute documentary stories every single day—exploring vanished ships, forgotten expeditions, ancient lost cities, bizarre historical enigmas, and true tales of human survival against impossible odds.
>
> New illustrated stories with full narration drop daily. Subscribe and turn on notifications so you never miss a chapter.

### Channel Keywords (YouTube Studio → Settings → Channel → Basic info)
```text
unsolved mysteries, true historical stories, maritime mysteries, lost cities, strange history, documentary storytelling, forgotten expeditions, survival stories, unexplained phenomena, history archive
```

---

## 2. Daily 5-Video Programming Grid (Midnight Batch → Staggered Publish)

At **00:00 (midnight)**, the automation generates and uploads 5 videos and schedules them to go live across peak viewing windows:

| Slot | Publish Time | Content Pillar | Mood |
| :--- | :--- | :--- | :--- |
| **1** | `06:00` | Maritime & Ghost Ship Mysteries | `mystery` |
| **2** | `10:00` | Forgotten Historical Disappearances | `history` |
| **3** | `14:00` | Ancient Wonders & Lost Civilizations | `history` |
| **4** | `18:00` | Strange Science & Nature Enigmas | `scifi` |
| **5** | `22:00` | True Survival & Expedition Epics | `calm` |

> [!NOTE]
> **YouTube Quota & OAuth Mode:**
> - Uploading 5 videos + 5 custom thumbnails costs **`8,250` YouTube Data API units/day**, which fits inside the default **`10,000` units/day** quota.
> - Google Cloud OAuth apps in **Testing** mode restrict API-uploaded videos to **`private`** until your OAuth project is verified or audited. Our uploader defaults to `privacy_status: "private"` with staggered `publishAt` timestamps; if your app is in Testing mode and `publishAt` is rejected or stays private, publish from YouTube Studio or request Google API verification.

---

## 3. Connecting `dharmesh.qtonz.dev@gmail.com` Safely

Because this channel uses **`dharmesh.qtonz.dev@gmail.com`** (separate from your Git/GitHub account), credentials are isolated under `credentials/dharmesh-qtonz-dev/`:

1. Sign into [Google Cloud Console](https://console.cloud.google.com/) as **`dharmesh.qtonz.dev@gmail.com`**:
   - Create a project (e.g. `youtube-story-automator`).
   - Enable **YouTube Data API v3**.
   - Configure **OAuth consent screen** (External → add `dharmesh.qtonz.dev@gmail.com` under **Test Users**, or switch Publishing Status to **In production** so tokens don't expire after 7 days).
   - Go to **Credentials → Create Credentials → OAuth client ID → Desktop app** → download JSON and save it to:
     `credentials/dharmesh-qtonz-dev/client_secret.json`
2. Run the isolated auth helper (`--login-hint dharmesh.qtonz.dev@gmail.com` is pre-filled by default):
   ```powershell
   python -m story_automator youtube-auth --profile dharmesh-qtonz-dev --no-browser
   ```
3. Verify which YouTube channel is linked:
   ```powershell
   python -m story_automator youtube-whoami --profile dharmesh-qtonz-dev
   ```

---

## 4. Registering the Midnight (00:00) Windows Automation

Run once in PowerShell:
```powershell
powershell -ExecutionPolicy Bypass -File .\setup_midnight_schedule.ps1
```
This creates a Windows Scheduled Task (`YouTubeStoryMidnightBatch`) that runs `python -m story_automator daily-run` every night at **12:00 AM**.
