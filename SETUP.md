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

## 2. Open the app

1. Unzip this folder, for example to `Documents\shorts-agent`.
2. Double-click **Shorts Agent.bat**. The first time it installs what it needs, which takes a few minutes. If Python is missing,
   it opens the download page: install Python 3.12, 3.13 or 3.14, tick **Add to PATH**, and double-click the file again.
   If Windows shows "Windows protected your PC", choose **More info**, then **Run anyway**.
3. The app opens in its own window. Its **Setup** page asks for the keys and files from step 1 and signs you in to YouTube.

No commands are needed. The app can be used only from this computer.

### Update to a newer version

Turn off the schedule in the app and close any other agent window. Extract the new zip over the same folder and choose
**Replace the files in the destination**, then double-click **Shorts Agent.bat**. The zip never contains `.env`, `secrets`,
`models` or `data`, so your keys, sign-in, voice files and results stay.

## 3. Use the Studio page

1. **Make videos:** choose how many and click once. Each one gets a different topic. One that fails does not stop the others.
2. **Review:** watch them, change a title if you like, and approve or reject each one.
3. **Publish one at a time:** turn on the schedule. It publishes one approved video at each time in `PUBLISH_TIMES`, up to
   `MAX_PER_DAY` a day. **Publish now** sends one at once, after asking you.

The schedule can also run without your approval. For that, the agent's reviewer must first pass a test in the app.

You can close the window. Videos and the schedule go on in the background while the PC is awake, so turn off sleep. After a
restart of the PC, open the app and turn on the schedule again.

### Change the audience

Open the **Audience** page, describe the new audience and check the plan that the agent suggests. A new audience needs its own research first, and that uses the free YouTube searches of the day. The research for your earlier audiences is kept, and you can go back to one with a click. A video that is being made keeps its audience.

## Commands, if you prefer them

Open the folder, click the address bar, type `cmd`, press Enter. The app and the commands never do the same job twice at a time.

| Command | What it does |
|---|---|
| `.venv\Scripts\python -m agent check` | Tests both keys and the voice (downloads about 350 MB the first time) |
| `.venv\Scripts\python -m agent auth` | Signs in to YouTube |
| `.venv\Scripts\python -m agent research` | Finds the reference channels and writes the playbook. Stop it with Ctrl+C and run it again to continue |
| `.venv\Scripts\python -m agent trends` | Shows the trending topics it found, with their sources |
| `.venv\Scripts\python -m agent batch 5` | Makes 5 videos that wait for your approval |
| `.venv\Scripts\python -m agent run` | Makes one video. With `AUTO_PUBLISH=true` it also publishes it if it passes the review |
| `.venv\Scripts\python -m agent list` | Shows every video and its number |
| `.venv\Scripts\python -m agent publish 1` | Uploads video 1 now |
| `.venv\Scripts\python -m agent autopilot --approved` | Publishes approved videos on schedule |
| `.venv\Scripts\python -m agent autopilot` | Publishes on schedule without asking. Needs `AUTO_PUBLISH=true` and a passed `trial` |

### Change the voice

- **Speed:** change `VOICE_SPEED` in `.env`. Lower is slower, and 1.12 is the default.
- **Gemini voice:** set `VOICE_ENGINE=gemini` in `.env`. Try others with `GEMINI_VOICE`, for example `Fenrir`.
- **Your own voice (the most human):** run `.venv\Scripts\python -m agent script 1`, read those lines aloud into your phone, copy the file to
  this folder, then run `.venv\Scripts\python -m agent voiceover 1 myvoice.m4a`. Captions and animation follow your timing.
- `.venv\Scripts\python -m agent starters` makes the older 2D Shorts. To make them again, for example after changing the voice, delete the `data` folder **before you have
  published or researched anything**, then run `.venv\Scripts\python -m agent starters`.

## Reports

Run `.venv\Scripts\python -m agent report`. It writes `research.md`, `results.md`, `cost.md` and `metrics.csv` in `data\reports`.
Copy those into a `docs` folder in the repo, because `data` is never uploaded to GitHub.

## If something fails

- **The app does not open:** the reason is in `data\logs\app.log`. The logs of the other jobs are in the same folder.
- **A video is private on YouTube:** check its visibility and your upload defaults in YouTube Studio.
- **Gemini limit reached:** the agent tries the next model. If all fail, wait and run it again.
- **Sign-in expired:** Google expires test sign-ins after 7 days. Use **Sign in again** on the Setup page.
- **Linux only:** Skia needs `sudo apt install libegl1 libgl1`.
