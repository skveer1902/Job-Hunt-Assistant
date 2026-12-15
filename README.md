# Job Hunt Assistant

![tests](https://github.com/skveer1902/job-hunt-assistant/actions/workflows/tests.yml/badge.svg)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![MCP](https://img.shields.io/badge/MCP-2.x-purple)

An **MCP server** and **Claude agent** for your job search. Give it a job posting URL and it
fetches the posting, scores how well your CV matches it, lists your skill gaps, tracks the
application in SQLite and drafts a tailored cover letter that **you approve before it is saved**.

Built with Python, the [Model Context Protocol](https://modelcontextprotocol.io), the
Claude Agent SDK and the Claude API.

![Job board](docs/ui-board.png)

## Features

- **Tracks your applications from your inbox.** Reads "thank you for applying", interview,
  offer and rejection emails (Greenhouse, Workday, Ashby, Workable, Dayforce, Wellfound and
  company emails), moves the right card on your board, and shows a Tracker: applied today vs your
  daily goal, this week, reply and interview rates, a 30-day chart and who to follow up with.
- **Reads your job alert emails.** Connect Gmail (read-only) and the app pulls every job out of
  your LinkedIn, Indeed and ZipRecruiter alerts, merges repeats, rates how well each fits the roles
  you want and your CV's skills, and shows the best fits first, 20 at a time. Low-fit jobs are hidden.
- **Find jobs for you.** Searches the companies you watch (their Greenhouse, Lever or Ashby
  job boards), remote jobs on Remotive and, with a free key, jobs across the US on Adzuna.
  Every opening is scored against your CV and shown best match first, 20 at a time.
- **Fetch job postings** from any public URL. Reads schema.org `JobPosting` data when the
  site has it, and falls back to cleaned page text. Blocks private and internal addresses
  (SSRF protection), including after redirects.
- **Score your CV** from 0 to 100 against a posting, with matched skills, missing skills and
  required years. Deterministic and unit-tested, so the same input always gives the same score.
- **Track applications** in SQLite with a full status history
  (saved, applied, interviewing, offer, rejected, withdrawn).
- **Draft cover letters** with Claude, using only facts from your CV. Drafts stay *pending*
  until you approve or edit them, and only then are written to `letters/`.
- **A dark-themed web interface** with a board of job cards by stage, match-score rings,
  skill gaps at a glance, drag and drop between stages, notes, history and cover-letter review.
- **Or skip the interface:** a terminal agent (Claude Agent SDK), or plug the MCP server into
  Claude Desktop or any other MCP client.

## Architecture

![Architecture](docs/architecture.png)

```
src/job_hunt_assistant/
├── server.py        MCP server: registers 8 tools with annotations, maps errors
├── tools.py         Tool logic, independent of MCP (easy to test and reuse)
├── fetcher.py       httpx download, URL safety checks, HTML/JSON-LD parsing
├── gmail.py         Gmail API (read-only): sign-in and reading alert emails
├── tracking.py      Classifies application emails and finds company and role
├── alerts.py        Parses LinkedIn, Indeed and ZipRecruiter alerts; rates each job's fit
├── search.py        Job search: Greenhouse, Lever, Ashby, Remotive, Adzuna; ranking and paging
├── matcher.py       Skill extraction and CV scoring
├── cover_letter.py  Claude API call with an anti-fabrication prompt
├── db.py            SQLite store: applications, status history, letters
├── web.py           FastAPI JSON API for the web interface (local-only)
├── static/index.html  The web interface: plain HTML, CSS and JavaScript, no build step
├── providers.py     Gemini or Claude for cover letters, chosen in the app
├── agent_gemini.py  Terminal chat with Gemini function calling
├── agent.py         Claude Agent SDK client with a human-approval gate
├── cli.py           `jobhunt` command
├── config.py        Settings from environment / .env, logging to stderr
└── errors.py        User-facing error types
```

### MCP tools

| Tool | What it does | Writes data? |
|---|---|---|
| `fetch_job_posting` | Title, company, location and clean text from a URL | No |
| `score_cv_match` | 0–100 score, matched skills, gaps, years required | No |
| `save_application` | Save or update an application (upsert by URL) | Yes |
| `update_application_status` | Change status, recorded in history | Yes |
| `list_applications` | All applications plus counts per status | No |
| `draft_cover_letter` | Tailored draft stored as **pending** | Yes |
| `approve_cover_letter` | Save a pending draft (optionally edited) to `letters/` | Yes |
| `reject_cover_letter` | Discard a pending draft | Yes |
| `search_jobs` | Search watched companies and job sites, ranked by CV match, 20 at a time | No |
| `more_jobs` | The next 20 results of a search | No |
| `save_search_result` | Add a search result to the tracker | Yes |
| `watch_company` | Add a company's job board to the watchlist | Yes |
| `check_email_alerts` | Read new job alert emails and rate each job's fit | Yes |
| `list_email_jobs` | Best-fitting jobs from alert emails, 20 at a time | No |
| `add_email_job` | Add a job from an alert email to the tracker | Yes |

## Setup

Requires Python 3.10+ and one AI key: [Gemini](https://aistudio.google.com/apikey) (free tier) or
[Claude](https://console.anthropic.com/settings/keys) (pay as you go). Only cover letters and the
chat use AI; scoring, job search, email and tracking work without any key.

**Quickest on Windows:** double-click `setup.bat`. It checks Python, installs everything, asks for your
API key (hidden input, saved only to `.env`), opens your CV in Notepad and opens the app in your browser.
After that, double-click `start.bat` (web interface) or `chat.bat` (terminal chat).

**Or by hand:**

**Windows (PowerShell)**
```powershell
git clone https://github.com/skveer1902/job-hunt-assistant.git
cd job-hunt-assistant
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env          # then put your API key in .env
copy data\cv.example.md data\cv.md   # then replace with your own CV
```

**macOS / Linux**
```bash
git clone https://github.com/skveer1902/job-hunt-assistant.git
cd job-hunt-assistant
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env && cp data/cv.example.md data/cv.md
```

Your `.env`, CV, database and letters are in `.gitignore`, so they never get committed.

## Usage

### 1. Web interface

```bash
jobhunt ui          # opens http://127.0.0.1:8765
```

- **Add a job** from a link (or paste the description if the site needs JavaScript). You see the
  match score and skill gaps before deciding to save it.
- **Board:** one column per stage. Each card shows the company, role, location, a match-score
  ring (green 75+, amber 50 to 74, red below 50), your matching skills and what's missing.
  Drag a card to change its stage, or search by company, role or skill.
- **Details:** click a card for the full match summary, stage buttons, notes, the history of
  stage changes, and cover letters. Drafts are editable and saved only when you approve them.

![Job details](docs/ui-details.png)

**Find jobs:** type the kind of job you want, optionally a location or "Remote only", and the app
searches every source, scores each opening against your CV and shows the best 20. **Show 20 more**
loads the next 20. Click **Add to board** on the ones you want; jobs already on your board are
left out of new searches. Add companies to watch by name or by pasting a link to one of their job
pages; the app finds their Greenhouse, Lever or Ashby board.

![Find jobs](docs/ui-find.png)

**From email:** reads your job alert emails and shows the jobs that fit you best. Each job gets a
fit score from how well its title matches the roles you want (until you add your own, the names
of your LinkedIn alerts are used) and which of your CV's skills the email mentions. Senior and
lead roles can be ranked lower, and jobs below your minimum fit are hidden. Jobs that appear in
several alerts are merged. Click **Add to board** or **Not for me**; **Show 20 more** loads the
next 20. The app checks automatically when you open this page if it hasn't checked in 6 hours,
or run `jobhunt check-email` (for example from Windows Task Scheduler) to check on a schedule.

![From email](docs/ui-email.png)

LinkedIn and Indeed aren't included because their terms forbid automated scraping. Search
results are cached for 30 minutes so paging and repeat searches don't hit the sites again.

The server listens on `127.0.0.1` only and rejects requests whose `Host` isn't local, so the
app isn't exposed to your network and other websites can't call it through your browser.
Everything scraped from job pages is escaped before it's shown.

### 2. Terminal agent

```bash
jobhunt chat "https://boards.example.com/jobs/12345"
```

Claude fetches the posting, scores your CV, summarises your strengths and gaps and saves the
application. Ask it for a cover letter and it shows you the draft; when it tries to save it,
the app asks **you** `Save cover letter draft 1 as final? [y/N]`.

The agent can only use the job hunt tools: built-in tools such as the shell and file editing
are turned off, and any other tool call is denied.

### 3. Claude Desktop (or another MCP client)

Add this to `claude_desktop_config.json`
(Windows: `%APPDATA%\Claude\claude_desktop_config.json`), using your own paths:

```json
{
  "mcpServers": {
    "job-hunt": {
      "command": "C:\\MyFolder\\Projects\\job-hunt-assistant\\.venv\\Scripts\\python.exe",
      "args": ["-m", "job_hunt_assistant.server"],
      "env": {
        "ANTHROPIC_API_KEY": "your-key-here",
        "JOBHUNT_DB_PATH": "C:\\MyFolder\\Projects\\job-hunt-assistant\\data\\jobhunt.db",
        "JOBHUNT_CV_PATH": "C:\\MyFolder\\Projects\\job-hunt-assistant\\data\\cv.md",
        "JOBHUNT_LETTERS_DIR": "C:\\MyFolder\\Projects\\job-hunt-assistant\\letters"
      }
    }
  }
}
```

Restart Claude Desktop and ask: *"Check this job against my CV and track it: &lt;url&gt;"*.

### 4. Plain commands

```bash
jobhunt list                       # all applications with counts
jobhunt list --status applied
jobhunt status 3 interviewing --notes "Call with Sam on Friday"
jobhunt letters pending            # drafts waiting for review
jobhunt letters show 2
jobhunt letters approve 2
jobhunt check-email                # read new job alerts and list the best fits
```

**Tracker:** your job search in numbers. Applications today against your daily goal, this
week, jobs that came in through alerts, reply rate, interview rate and the typical wait for a
reply; a 30-day chart (with a table view); where your applications are (applied, got a reply,
interview, offer); applications to follow up on (no reply after 14 days); and every update read
from your email.

The app reads application emails and decides what happened with plain, tested rules:
an offer beats a rejection, which beats an interview invite, which beats a confirmation (rejections
often begin "Thank you for applying"). It finds the company and role, matches them to a card on
your board (same company and a similar role), and moves it forward, dated by the email. It never
moves a card backwards, so an old confirmation can't undo an interview. Applications that aren't
on your board yet are added. Job alerts and marketing emails (Jobright, ZipRecruiter, LinkedIn
alerts) are ignored.

![Tracker](docs/ui-tracker.png)

## Applying: split view and My details

Click any job link (on a card, in a job's details, in search or email results) and the app opens a
**split view**: your details on the left, the job posting on the right. Click a detail to copy it,
then paste it into the application form. Most job sites (LinkedIn, Workday, Greenhouse) refuse to
be shown inside another page, so the app checks first; when a site refuses, the posting opens in a
window sized to the right half of your screen instead, and your details stay on the left.
Ctrl+click opens a normal tab.

**My details** holds what application forms ask for again and again: names, email, phone, address,
LinkedIn, GitHub, current role, salary expectation, start date, work authorization and sponsorship,
education, a short "about me", voluntary self-identification, and any fields of your own. It saves
as you type, to `data/profile.json` on your computer (never uploaded).

## Choosing the AI: Gemini or Claude

The **AI** dropdown at the top of the app chooses which model writes cover letters (and which one
`chat.bat` talks to). Your choice is saved.

| | Gemini | Claude |
|---|---|---|
| Cost | Free tier with daily limits | Pay as you go |
| Key | `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/apikey) | `ANTHROPIC_API_KEY` from the [Claude Console](https://console.anthropic.com/settings/keys) |
| Default model | `gemini-3.5-flash-lite` (`GEMINI_MODEL`) | `claude-sonnet-5-5` (`JOBHUNT_MODEL`) |
| Terminal chat | Gemini function calling | Claude Agent SDK |

Put the key in `.env` (setup does this for you) and restart the app. When Gemini's free limit is
used up for the day, the app says so instead of failing; switch to Claude or wait until it resets.
On Google's free tier, what you send may be used to improve Google's products, so your CV and job
descriptions are shared with Google when you use it. See Google's
[rate limits](https://ai.google.dev/gemini-api/docs/rate-limits) for the current daily numbers.

## Connect Gmail

The app uses Google's official Gmail API with **read-only** access. You sign in on Google's own
page, so the app never sees your password, and it only asks Gmail for messages from job alert
senders. Only the jobs it finds are stored; email bodies are not. The sign-in token stays in
`data/gmail_token.json` on your computer (never uploaded to GitHub). You can revoke access any
time at [myaccount.google.com/permissions](https://myaccount.google.com/permissions).

One-time setup (about 5 minutes):

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create a project
   (any name, e.g. "Job Hunt").
2. **APIs & Services → Library**: search for **Gmail API** and click **Enable**.
3. **APIs & Services → OAuth consent screen**: choose **External**, fill in the app name and your
   email, and add yourself under **Test users**. Then click **Publish app** so your sign-in doesn't
   expire every 7 days. Google will show an "unverified app" warning when you sign in; that's
   expected for a personal app. Click **Advanced → Go to Job Hunt**.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**, type
   **Desktop app**. Download the JSON file.
5. Save it as `data\gmail_credentials.json` in the project folder.
6. In the app, open **From email** and click **Connect Gmail**.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | none | Gemini key (free tier) for cover letters and chat |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model to use |
| `ANTHROPIC_API_KEY` | none | Claude key for cover letters and chat |
| `JOBHUNT_AI_PROVIDER` | `gemini` if its key is set | Starting choice; the dropdown in the app overrides it |
| `JOBHUNT_MODEL` | `claude-sonnet-5-5` | Claude model to use |
| `JOBHUNT_DB_PATH` | `data/jobhunt.db` | SQLite database |
| `JOBHUNT_CV_PATH` | `data/cv.md` | Your CV, as plain text or Markdown |
| `JOBHUNT_LETTERS_DIR` | `letters` | Where approved letters are saved |
| `JOBHUNT_LOG_LEVEL` | `INFO` | Logging level (logs go to stderr) |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | none | Optional: turn on US-wide search ([free key](https://developer.adzuna.com/)) |
| `ADZUNA_COUNTRY` | `us` | Adzuna country code |
| `JOBHUNT_GMAIL_CREDENTIALS` | `data/gmail_credentials.json` | Google OAuth client file |
| `JOBHUNT_GMAIL_TOKEN` | `data/gmail_token.json` | Where the Gmail sign-in token is kept |

## Testing

```bash
pytest --cov=job_hunt_assistant
```

163 tests cover the Gemini/Claude choice, the database, application emails modelled on real ones (confirmations,
rejections hidden behind friendly subjects, interview invites, offers), job search (each source's format, ranking, paging, filters),
reading job alert emails (each sender's real layout, fit scores, merging repeats),, URL safety rules, HTML parsing, scoring, the approval flow,
the CLI, the web API (including the local-only check), the agent's permission rules, and an end-to-end test that starts the real MCP server
and calls it over stdio. No test touches the network or the real Claude API (they use
`httpx.MockTransport` and a fake client). GitHub Actions runs them on every push.

## Design choices

- **Why separate tools?** Each tool does one thing with a clear input and output, so Claude
  can combine them freely (score without saving, save without a letter) and each is easy to test.
- **Why is scoring not an LLM call?** It is fast, free, repeatable and testable. Claude adds
  the judgement on top, using the structured matched/missing lists.
- **Human in the loop.** Letters go out under your name, so nothing is final until you
  approve it. The MCP tool marks this, and the terminal agent enforces it with a permission
  callback.
- **Safe inputs.** URLs are checked for scheme, host and private IP ranges, including after
  redirects; responses are size-limited and timed out. Bad inputs return clear error messages
  that Claude can act on, not stack traces.
- **No secrets in code.** Keys come from the environment or `.env`, which is git-ignored.
- **Logs go to stderr**, because stdout carries the MCP protocol.

## Roadmap

- Support postings that need JavaScript (Playwright)
- Read the CV straight from PDF or DOCX
- Weekly summary of applications and follow-up reminders
- Saved searches that email you new matches
- Embedding-based matching alongside the skill list

## License

MIT
