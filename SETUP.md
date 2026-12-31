# Setup on Windows, step by step

Everything here is free. If any page asks for a card or billing, skip that page.

## 1. Accounts (once)

1. **YouTube channel:** create it, then verify your phone at https://www.youtube.com/verify
2. **Gemini key:** https://aistudio.google.com/apikey . Do not set up billing.
3. **Google Cloud project:** https://console.cloud.google.com/projectcreate
   - Enable **YouTube Data API v3**.
   - Credentials > Create credentials > **API key**.
   - Consent screen: choose **External** and add your own Gmail under **Test users**.
   - Credentials > Create credentials > **OAuth client ID** > **Desktop app** > download the JSON.

## 2. Install (once)

1. Install Python 3.12, 3.13 or 3.14 from https://www.python.org/downloads/ and tick **Add to PATH**.
2. Unzip this folder, for example to `Documents\shorts-agent`.
3. Double-click `setup.bat`. It opens `.env` in Notepad. If Windows blocks it, open a terminal in the folder and run
   `python -m venv .venv`, then `.venv\Scripts\python -m pip install -r requirements.txt`, then copy `.env.example` to `.env`.
4. Paste your Gemini key after `GEMINI_API_KEY=` and your YouTube key after `YOUTUBE_API_KEY=`. Save.
5. Rename the JSON file to `client_secret.json` and put it in the `secrets` folder.

### Update to a newer version

Extract the new zip over the same folder and choose **Replace the files in the destination**. The zip never contains
`.env`, `secrets`, `models` or `data`, so your keys, sign-in, voice files and results stay. Then run
`.venv\Scripts\python -m pip install -r requirements.txt`.

## 3. First run

Open the folder, click the address bar, type `cmd`, press Enter. Then run these one at a time:

| Command | What it does |
|---|---|
| `.venv\Scripts\python -m agent check` | Tests both keys and the voice (downloads about 350 MB the first time) |
| `.venv\Scripts\python -m agent auth` | Signs in to YouTube. Google warns that the app is unverified, because it is your own app: choose **Continue** |
| `.venv\Scripts\python -m agent skits` | Adds the three finished 3D Shorts |
| `.venv\Scripts\python -m agent list` | Shows every video and its number |
| `.venv\Scripts\python -m agent publish 1` | Uploads video 1 after you have watched it |
| `.venv\Scripts\python -m agent research` | Finds the reference channels and writes the playbook. It shows progress and saves as it goes, so you can stop it with Ctrl+C and run it again to continue |
| `.venv\Scripts\python -m agent trends` | Shows the trending topics it found, with their sources |
| `.venv\Scripts\python -m agent run` | The agent finds a trending topic, checks its facts against the source, writes a new 3D story, checks it and makes the video. It uses Chrome or Edge in the background and can take many minutes |

### Change the voice

- **Speed:** change `VOICE_SPEED` in `.env`. Lower is slower, and 1.12 is the default.
- **Gemini voice:** set `VOICE_ENGINE=gemini` in `.env`. Try others with `GEMINI_VOICE`, for example `Fenrir`.
- **Your own voice (the most human):** run `.venv\Scripts\python -m agent script 1`, read those lines aloud into your phone, copy the file to
  this folder, then run `.venv\Scripts\python -m agent voiceover 1 myvoice.m4a`. Captions and animation follow your timing.
- `.venv\Scripts\python -m agent starters` makes the older 2D Shorts. To make them again, for example after changing the voice, delete the `data` folder **before you have
  published or researched anything**, then run `.venv\Scripts\python -m agent starters`.

## 4. Let it run by itself

1. Make a video with `.venv\Scripts\python -m agent run` and watch it yourself.
2. Run `.venv\Scripts\python -m agent trial`. It shows the reviewer one good video and four broken ones. Automatic
   publishing works only after it judges all five correctly.
3. Set `AUTO_PUBLISH=true` in `.env`.
4. Run `.venv\Scripts\python -m agent autopilot` and leave the window open. Turn off sleep on the PC.

It publishes at the times in `PUBLISH_TIMES` without asking you, and records views every hour. It only publishes videos
that the agent wrote and that passed its review.

## 5. Reports

Run `.venv\Scripts\python -m agent report`. It writes `research.md`, `results.md`, `cost.md` and `metrics.csv` in `data\reports`.
Copy those into a `docs` folder in the repo, because `data` is never uploaded to GitHub.
See the live dashboard with `.venv\Scripts\streamlit run dashboard.py`.

## If something fails

- **A video is private on YouTube:** check its visibility and your upload defaults in YouTube Studio.
- **Gemini limit reached:** the agent tries the next model. If all fail, wait and run it again.
- **Sign-in expired:** Google expires test sign-ins after 7 days. Run `.venv\Scripts\python -m agent auth` again.
- **Linux only:** Skia needs `sudo apt install libegl1 libgl1`.
