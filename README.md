# Shorts Agent

[![CI](https://github.com/Vivek-katariya97/shorts-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Vivek-katariya97/shorts-agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12_to_3.14-blue)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C)
![Gemini](https://img.shields.io/badge/Gemini-free_tier-4285F4)
![three.js](https://img.shields.io/badge/three.js-000000?logo=threedotjs&logoColor=white)
![Cost](https://img.shields.io/badge/cost-%E2%82%B90-brightgreen)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

An agent that runs a YouTube Shorts channel for people who build AI agents. It studies recently launched channels, finds what people who build with AI talk about now, writes 3D robot stories about it, checks every number in code, makes the video, publishes it, and uses the view counts to choose what to make next. It runs on a normal PC with free tiers and open source software only.

**Research:** [the channels studied and what worked for them](docs/research.md)

**Watch it live: [Agent Debug Log](https://www.youtube.com/channel/UCL5VNWslpNSl-6mFnoWaHTg)** · First Short: [My AI agent found a loophole](https://youtube.com/shorts/Aq7DD6Yr6h0)

## How it works

```mermaid
flowchart LR
    R[Research<br/>new channels] --> L[Learn<br/>what gets views]
    T[Trends<br/>with sources] --> C
    L --> C[Choose<br/>topic and hook]
    C --> W[Write<br/>a 3D story]
    W --> K{Checks}
    K -- problems, up to 5 rewrites --> W
    K -- pass --> V[Voice, 3D scene,<br/>music, captions]
    V --> R2{Watch the<br/>finished video}
    R2 -- unclear or unsupported claim --> W
    R2 -- pass --> F[Predict<br/>the views]
    F --> P[Publish]
    P --> M[Measure views]
    M -- how wrong was I? --> C
```

| Step | What happens | Code |
|---|---|---|
| Research | Finds channels that launched in the last year and reads their first three public videos | [`research.py`](agent/research.py) |
| Learn | Computes which title and length features go with more views, then writes a playbook | [`learn.py`](agent/learn.py) |
| Trends | Reads Hacker News, GitHub and YouTube, picks topics, and extracts facts from the source page | [`trends.py`](agent/trends.py) |
| Choose | Takes the best fresh topic, and picks the hook from measured views per hour, with a bonus for hooks it has not tried | [`strategy.py`](agent/strategy.py) |
| Write and check | Gemini writes a scene. Code checks numbers, length, cameras and props. A second Gemini call scores it as a critic | [`skit.py`](agent/skit.py), [`create.py`](agent/create.py) |
| Voice | Kokoro speech on the PC, with a different voice for each robot | [`voice.py`](agent/voice.py) |
| Video | Robots act out the story in a three.js set, drawn frame by frame. Music and sound effects are generated in code | [`stage.js`](stage/stage.js), [`stage.py`](agent/stage.py), [`sound.py`](agent/sound.py) |
| Review | Watches the finished file without knowing the script, and compares what it hears and claims with the script and the facts | [`review.py`](agent/review.py) |
| Predict | Stores a view prediction before the upload, then learns from the miss | [`predict.py`](agent/predict.py) |
| Publish and measure | Uploads with the YouTube Data API and reads back the real privacy status | [`publish.py`](agent/publish.py) |
| Orchestration | LangGraph state graph | [`graph.py`](agent/graph.py) |

## Key design decisions

- **Numbers are checked by code, not by a prompt.** Every number in a script must exist in the facts of its topic. A draft with an invented number is sent back.
- **Trend facts need proof.** Gemini must copy a quote for each fact, and code drops the fact if the quote is not in the source page. The source link goes in the video description.
- **Doubtful channels do not count.** Channels with almost no likes, or with far more subscribers than their age explains, are listed separately and kept out of the playbook.
- **One viral channel cannot write the playbook.** A finding is used only if it holds when any single channel is left out and the difference is large. Code writes these rules from the numbers. Gemini only describes the top titles.
- **The reviewer has to earn its job.** It is shown one good video and four that were broken on purpose: no sound, black picture, garbled speech and a false claim. Automatic publishing stays blocked until it judges all five correctly.
- **The agent predicts before it publishes.** It cannot change the prediction later. The report compares it with the real views and with a simple guess, and the miss changes the next choice.
- **Reports come from the database.** Views, automation rate, token counts and cost are never typed by hand.
- **The automation rate is honest.** Scripts written by a person and manual approvals count as human steps. View checks, reviews and predictions are left out, because they would inflate it. A second figure counts 5 jobs once per video, so retries cannot raise it.
- **It asks before publishing.** `AUTO_PUBLISH=true` turns on full autonomy, only for videos that passed the review. Scripts written by a person always wait for approval.
- **Research survives a stop.** Every search and channel is saved at once, and the daily limits of the free tiers are respected.

## Quick start

Double-click **Shorts Agent.bat** on Windows. It installs what it needs, opens the app and guides you through the two free keys
and the YouTube sign-in. [SETUP.md](SETUP.md) explains every step.

In the app you make several videos with one click, review them together, and let the agent publish the approved ones one at a
time. Everything also works from the command line:

| Command | What it does |
|---|---|
| `python -m agent check` | Tests the keys and the voice |
| `python -m agent auth` | Signs in to YouTube |
| `python -m agent research` | Finds channels and writes the playbook |
| `python -m agent playbook` | Rebuilds the playbook from saved research, without new searches |
| `python -m agent trends` | Shows the trending topics it found, with sources |
| `python -m agent run` | Makes one new video from start to finish |
| `python -m agent title 1 "New title"` | Changes a title before publishing |
| `python -m agent review 1` | Lets the agent watch video 1 and list problems |
| `python -m agent trial` | Tests the reviewer with videos broken on purpose |
| `python -m agent publish 1` | Uploads video 1 after you have watched it |
| `python -m agent batch 5` | Makes 5 videos on different topics that wait for approval |
| `python -m agent autopilot --approved` | Publishes approved videos on a schedule and records views every hour |
| `python -m agent autopilot` | The same without approval, for videos that passed the review |
| `python -m agent report` | Writes the research, results and cost reports |

Run these with the Python in `.venv`, for example `.venv\Scripts\python -m agent check`.

## Tests

```bash
python -m pytest -q
```

Outside services are faked, so the tests need no keys. The rules, storage, state graph and 2D drawing are real.

## Project structure

```
├── agent/          # the agent
├── stage/          # 3D set and robots (three.js)
├── skits/          # 3D stories
├── seeds/          # scripts for the older 2D style
├── knowledge/      # facts that scripts may use
├── docs/           # study of what works on Shorts
├── dashboard_ui/   # pages, styles and data of the app
├── tests/
├── dashboard.py    # the app (Streamlit)
└── Shorts Agent.bat
```

To use it for another audience, open the **Audience** page. Each audience has its own research, playbook, topics and results. To change the 3D set, edit `stage/stage.js`, then run `npm i three esbuild` and `npx esbuild stage.js --bundle --minify --format=iife --outfile=stage.bundle.js` in `stage`.

## Limitations

- Topics come from Hacker News and GitHub, so audiences outside technology may often get none.
- Public view counts are the only feedback signal. Swipe-away rate has to be read in YouTube Studio.
- A few videos cannot prove which topic is best, so early choices are mostly exploration.
- "First three videos" means the three oldest public ones. The API does not show deleted videos or paid views.
- The shop and the dialogue in the stories are acted. In the stories about my own projects, the bugs, fixes and numbers are real.
- A checked quote shows that a source says something. It does not prove that the source is right.

## Author

Made by **Vivek Katariya** · [GitHub](https://github.com/Vivek-katariya97)

MIT License. three.js is also under the MIT License. The Inter and JetBrains Mono fonts are under the SIL Open Font License.
