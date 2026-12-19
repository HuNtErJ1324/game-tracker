# Coach

How the coach runs: its harness (prime-agent, or the Claude API directly) and the models it can use.

## Coach harness

The coach answers on each game page, on each match page, and on the **Coach** page, which keeps every conversation (grouped by date, searchable, with rename and delete). Each game has a current conversation; **New conversation** starts another, and each match gets its own. A conversation about **All games** covers your whole library.

When it's there, the coach runs through **[prime-agent](https://github.com/PrimeIntellect-ai/prime-agent)**, Prime
Intellect's agent harness, using your Claude API key or your ChatGPT plan (see [Models](#models) below): with Docker in
its own container (the `coach` service), without Docker as a process the server starts. It has continual learning and
history:

- **Own home folder.** prime-agent keeps its sessions, harness memory and Python kernel in `coach-home` in the data
  folder. This is separate from any prime-agent setup of your own; your `~/.prime` is never used.
- **Full data.** Before every question the tracker writes a read-only snapshot of its database to
  `snapshot/gametracker.db` in the data folder. That shows up in the agent's workspace as `data/gametracker.db`, and the
  workspace `AGENTS.md` explains the schema, so the agent can query any match, round or session. It never sees
  `config.json`. The death frames are mounted read-only too.
- **Tools.** It can search the web (when **Let the coach search the web** is on), read web pages, and save, fix or
  remove notes in the guides knowledge base.
- **The meta.** The agent can look up everyone's numbers, not just yours, on the stats sites players use: OP.GG for
  League (any champion's build and matchups) and VALORANT (each agent's pick and win rates, per map, and the most
  played team compositions), Blizzard's hero statistics through OverFast API for Overwatch (pick, win and ban rates by
  role, map and rank), and deadlock-api.com for Deadlock (each hero's pick, win and ban rates, the items its players
  buy and when, which ability they max first and its lane matchups, around your rank). For CS2 and anything else it
  searches the web.
- **Conversations.** Each conversation resumes the same prime-agent session. The agent's long-term memory of you
  carries over between conversations.

Setup:

- **With Docker** there's nothing to do: the image installs prime-agent (MIT licensed) with Prime Intellect's own
  installer, pinned to a release (0.10.8; `docker compose build --build-arg PRIME_AGENT_VERSION=x.y.z` for another).
  The coach readies its Python kernel on its first question, which takes a minute and stays in `coach-home`.
  `PRIME_AGENT_DIR` from earlier versions isn't used any more.
- **Without Docker**, install prime-agent on the machine that runs the server:
  `curl -fsSL https://app.primeintellect.ai/prime-agent/install.sh | sh` on Linux and macOS. The server finds it
  through `PRIME_AGENT_BIN`, your `PATH` or `~/.local/bin`, and runs it as an ordinary process under your account,
  with the coach's own home in the data folder. Use prime-agent 0.10.7 or later: older builds don't know that the
  Claude 5 models can read images (the death frames) or what they cost.

prime-agent is the harness for every model, Claude and ChatGPT. **Settings > Coach > Harness** is **Auto** by default:
prime-agent when it's there, and otherwise the Claude API directly, which needs nothing but the API key; Settings shows
which one Auto comes to. **prime-agent** or **None** fixes the choice. Without a harness, Claude models have no memory
between conversations and can't query the database (they get the same summary of your data with each question), but
they can use Claude's server-side web search. ChatGPT models always run through prime-agent.

### Models

**Settings > Coach > Model** picks the coach's model, and the chat page has a picker of its own for the questions
asked there. Each answer is labelled with the model that wrote it, and a conversation can switch models between
questions (prime-agent carries the session over).

- **Claude** models use your Claude API key.
- **GPT** models use your ChatGPT plan instead of API credit, through prime-agent's `openai-codex` provider. They
  show up once the coach is signed in: **Settings > Coach > Sign in with ChatGPT** opens OpenAI's sign-in page. It
  ends on a `localhost:1455` page that doesn't load (prime-agent's sign-in expects a browser on the same machine);
  paste that page's address back into Settings. The credential goes into the coach's own prime-agent home
  (`coach-home/.prime/agent/auth.json` in the data folder), separate from your Codex or host prime-agent sign-ins, and prime-agent
  keeps it fresh. The list of GPT models is whatever the installed prime-agent offers for the plan
  (`prime-agent model list`), so a newer prime-agent brings new ones (`prime-agent update`, or with Docker
  `docker compose build --build-arg PRIME_AGENT_VERSION=x.y.z`). A model OpenAI has released that prime-agent
  doesn't list yet can go in `NEW_GPT_MODELS` in `coach_runner.py` (GPT-6.3 Astra was the first): the coach adds it
  to `models.json` in its own home until prime-agent's model catalog has it. GPT models always run through prime-agent.
  Signing in from a terminal works too: `docker compose exec -u 1000 -e HOME=/prime-home coach prime-agent` (with
  your `PUID` in place of 1000), then `/login`.

Only the coach can use GPT models: improvement tips, death reviews and the guides knowledge base still run on Claude.
