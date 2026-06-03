# Running Ripple on Real Open-Source Projects

> **Complete beginner guide** — step by step, with every command explained.

This guide shows you how to run every Ripple feature on two popular open-source Python projects:
- **[`requests`](https://github.com/psf/requests)** — The most-used HTTP library in Python
- **[`httpie`](https://github.com/httpie/httpie)** — A user-friendly command-line HTTP client

---

## Prerequisites

Before you start, make sure you have these installed:

| Tool | How to check | Install link |
|------|-------------|--------------|
| Python 3.10+ | `python --version` | [python.org](https://python.org) |
| Git | `git --version` | [git-scm.com](https://git-scm.com) |
| Node.js 18+ | `node --version` | [nodejs.org](https://nodejs.org) |
| pip | `pip --version` | Comes with Python |

---

## Part 1 — Install Ripple

```bash
# Clone the Ripple repository
git clone https://github.com/your-username/ripple.git
cd ripple

# Install Ripple in "editable" mode so the `ripple` command is available everywhere
pip install -e .

# Verify the install worked — you should see a help menu
ripple --help
```

You should see something like:

```
Usage: ripple [OPTIONS] COMMAND [ARGS]...

  Pre-commit impact mapping — see what your change affects before you push.

Commands:
  analyze  Full impact analysis with risk scoring, CI integration...
  check    Parse the project and display the discovered symbol table.
  impact   Show the blast radius of changing a specific function.
  index    Build and emit a JSON index of all functions and call-sites.
  serve    Start the Ripple dashboard API server.
```

---

## Part 2 — Download a Target Project

We'll use the `requests` library as our example. It's a great target because:
- It has many functions that call each other
- It has a real git history (great for temporal coupling)
- It has an existing test suite we can generate coverage from

```bash
# Go to your home/projects folder (or wherever you keep code)
cd ~

# Clone the requests library
git clone https://github.com/psf/requests.git

# Go into it
cd requests
```

You now have the requests source code at `~/requests/`.

---

## Part 3 — Feature 1: `ripple check` (Explore the Symbol Table)

**What it does:** Parses every Python file in the project and shows you a table of every
function it found — their names, files, and how many parameters they have.

```bash
# Run from inside the requests folder
ripple check .
```

**What you'll see:**

```
Ripple — analysing /home/you/requests

┌─────────────────────────────────────────────────────────────────────────────────┐
│                         Symbol Table (142 functions)                           │
├────────────────────────────────────┬──────────────────────┬───────┬────────────┤
│ Qualified Name                     │ File                 │ Lines │ Params     │
├────────────────────────────────────┼──────────────────────┼───────┼────────────┤
│ requests.api.get                   │ requests/api.py      │ 12–26 │ url, **kw  │
│ requests.api.post                  │ requests/api.py      │ 27–41 │ url, data… │
│ requests.sessions.Session.request  │ requests/sessions.py │ 95–110│ method, …  │
│ ...                                │ ...                  │ ...   │ ...        │
└────────────────────────────────────┴──────────────────────┴───────┴────────────┘
```

> **Tip:** The leftmost column shows **qualified names** — these are the names you'll use
> in later commands. Note them down! For example: `requests.api.get`

---

## Part 4 — Feature 2: `ripple index` (Export Symbol Table to JSON)

**What it does:** Same as `check`, but saves the result as a JSON file instead of printing
it. Useful for feeding data into other tools or inspecting programmatically.

```bash
# Inside the requests folder — saves to a file
ripple index --path . > ripple_index.json

# Peek at the first 50 lines
head -50 ripple_index.json
```

**What the JSON looks like:**

```json
{
  "functions": {
    "requests.api.get": {
      "qualified_name": "requests.api.get",
      "file": "requests/api.py",
      "line_start": 12,
      "line_end": 26,
      "params": ["url"]
    },
    ...
  },
  "call_sites": [
    {
      "caller": "requests.api.get",
      "callee_raw": "request",
      "callee_resolved": "requests.api.request",
      "file": "requests/api.py",
      "line": 25
    },
    ...
  ]
}
```

---

## Part 5 — Feature 3: `ripple impact` (Blast Radius Analysis)

**What it does:** Given ONE function name, Ripple walks **upward** through the call graph
to find every function that calls the target (and every function that calls those callers,
and so on). This tells you what might break if you change the function.

### ⚠️ Important: Choose the Right Function

`requests.api.get` is a **public API function** — it is meant to be called by *users* of
the library (your code, not the library's own code). Nothing inside `requests` itself
calls `get()`. So `ripple impact requests.api.get` correctly shows **blast radius: 0**
because there are no internal callers to propagate a change to.

Ripple finds the **internal propagation path**. You want to analyse functions that sit
in the **middle** of the call chain, not at the very top.

**How to find good target functions:** Run `ripple check .` first and look for functions
that appear many times as callees (called by others). In `requests`, the best targets are:

| Function | Why it's interesting |
|----------|---------------------|
| `requests.api.request` | Called by `get`, `post`, `put`, `delete`, `patch` |
| `requests.sessions.Session.request` | The central dispatch method called by everything |
| `requests.adapters.HTTPAdapter.send` | The actual HTTP layer |
| `requests.utils.to_key_val_list` | A utility called across many modules |

### Run the analysis:

```bash
# This function IS called internally — by get(), post(), put(), etc.
ripple impact requests.api.request --path .
```

**What you'll see:**

```
Ripple Impact — analysing requests.api.request

╭─────────────────────────────────────────────────────────────╮
│  requests.api.request                                        │
│  Blast radius: 6 functions                                   │
╰─────────────────────────────────────────────────────────────╯

  Depth 1: requests.api.get      (calls api.request)
  Depth 1: requests.api.post     (calls api.request)
  Depth 1: requests.api.put      (calls api.request)
  Depth 1: requests.api.delete   (calls api.request)
  Depth 1: requests.api.patch    (calls api.request)
  Depth 1: requests.api.head     (calls api.request)
```

  Depth 1: requests.adapters.HTTPAdapter.send (called by api.get)
  Depth 2: requests.sessions.Session.request (called by adapters...)
  ...
```

### Try different functions:

```bash
# The most impactful function — everything flows through here
ripple impact requests.sessions.Session.request --path .

# Analyse with a deeper search (default is 6 levels)
ripple impact requests.api.request --path . --depth 10

# See what requests.api.get CALLS (downward) instead of who calls it
# This is how you'd check get() — look at its dependencies, not callers
ripple impact requests.api.get --path . --direction downward

# Get the output as JSON (useful for scripts)
ripple impact requests.api.request --path . --json
```

> **Rule of thumb:** If blast radius = 0, the function is a **top-level entry point**
> (public API). Switch to `--direction downward` to see what it depends on, or pick
> a function one level deeper in the call chain.

---

## Part 6 — Feature 4: `ripple impact` with Git History (Temporal Coupling)

Temporal coupling finds files that always change **together** in commits, even if they
don't directly call each other in the code. This reveals hidden dependencies.

```bash
# Use a function with real callers — not a public API endpoint
ripple impact requests.api.request --path . --git-days 90
```

**What you'll additionally see:**

```
Git history: 847 commits, 12 hidden couplings

╭──────────────────────────────────────────────────────────────────╮
│                    Hidden Temporal Couplings                     │
│  [████████████████░░░░] 0.81  requests/api.py ↔ requests/compat.py │
│  [███████████░░░░░░░░░] 0.57  requests/utils.py ↔ requests/auth.py │
╰──────────────────────────────────────────────────────────────────╯
```

This tells you: `api.py` and `compat.py` have been changed together in 81% of commits
where either was touched — even though one doesn't directly call the other.

---

## Part 7 — Feature 5: `ripple impact` with Coverage Data (Risk Scoring)

Coverage data tells Ripple which lines of code have tests. Functions with no tests
are far riskier to change. Let's generate real coverage data from the requests test suite.

### Step 1: Install test dependencies inside requests

```bash
# Make sure you're in the requests folder
cd ~/requests

# Install requests' own test dependencies
pip install pytest pytest-cov
```

### Step 2: Run tests and generate coverage XML

```bash
# Run the test suite and save coverage to coverage.xml
pytest --cov=requests --cov-report=xml

# You should now have a coverage.xml file
ls coverage.xml
```

### Step 3: Run Ripple with coverage

```bash
# Use a function that has internal callers
ripple impact requests.api.request \
    --path . \
    --coverage-xml coverage.xml
```

**What you'll additionally see:**

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│                                    Blast Radius                                          │
├──────────────────────────────────────────────────┬───────┬───────┬──────────┬────────────┤
│ Function                                          │ Depth │ Fan-In│ Coverage │ Risk  Tier │
├──────────────────────────────────────────────────┼───────┼───────┼──────────┼────────────┤
│ requests.sessions.Session.request                 │   1   │   7   │ COVERED  │ MEDIUM     │
│ requests.adapters.HTTPAdapter.send                │   2   │   3   │ PARTIAL  │ HIGH       │
│ requests.auth.HTTPBasicAuth.__call__              │   2   │   1   │ UNCOVERED│ CRITICAL   │
└──────────────────────────────────────────────────┴───────┴───────┴──────────┴────────────┘

⚡ 1 CRITICAL risk function(s) in blast radius
```

### Step 4: Generate test stubs for uncovered critical functions

```bash
ripple impact requests.api.request \
    --path . \
    --coverage-xml coverage.xml \
    --safety-net safety_net_tests.py

# View the generated stubs
cat safety_net_tests.py
```

The generated file will contain ready-to-fill test function stubs for every uncovered
function in the blast radius.

---

## Part 8 — Feature 6: `ripple analyze` (Full Analysis — The Main Command)

`analyze` is the all-in-one command that combines everything above plus CI integration.

### Basic analysis of a specific function:

```bash
ripple analyze --function requests.api.request --path ~/requests
```

### Analyze with coverage + generate safety net:

```bash
cd ~/requests
pytest --cov=requests --cov-report=xml

ripple analyze \
    --function requests.api.request \
    --path . \
    --coverage-xml coverage.xml \
    --safety-net stubs.py
```

### Analyze staged git changes (before committing):

This is the **pre-commit workflow** — you edit some files, stage them with `git add`,
then run Ripple to see the blast radius of your changes before pushing.

```bash
cd ~/requests

# Pretend you edited a function
echo "# changed" >> requests/utils.py
git add requests/utils.py

# Ripple finds every function you changed and analyses its blast radius
ripple analyze --staged --path .
```

### CI mode (for GitHub Actions):

```bash
# Emits JSON to stdout (for parsing), Rich to stderr (for humans)
# Exits with code 1 if any HIGH or CRITICAL risk is found
ripple analyze --function requests.api.request --path . --ci --fail-on high
echo "Exit code: $?"
```

---

## Part 9 — Feature 7: `ripple serve` + Dashboard

This starts a live visual dashboard where you can type any function name and see
its blast radius as an interactive graph.

### Terminal 1 — Start the API server:

```bash
# From the requests folder
ripple serve --path ~/requests
```

You'll see:
```
Ripple Server — http://127.0.0.1:8000
INFO: Application startup complete.
```

### Terminal 2 — Start the React dashboard:

```bash
# Navigate to your Ripple install's dashboard folder
cd ~/ripple/dashboard

# Install frontend dependencies (first time only)
npm install

# Start the dashboard
npm run dev
```

Then open your browser to **http://localhost:3000**

### Using the Dashboard:

1. **Type a function name** in the search box:
   ```
   requests.api.get
   ```
2. **Click Analyze** — The graph appears showing all affected functions as colored nodes:
   - 🔴 Red = CRITICAL risk
   - 🟠 Orange = HIGH risk
   - 🟡 Yellow = MEDIUM risk
   - 🟢 Green = LOW risk

3. **Click any node** → See its depth, fan-in, coverage status, and risk breakdown

4. **Filter the graph** using the toolbar:
   - Toggle risk tiers on/off (e.g. hide LOW risk nodes)
   - Toggle edge types (Static / Temporal / Hidden coupling)
   - Collapse deep nodes with "Depth ≤ N"

5. **Toggle Coverage Heatmap** — Nodes become transparent based on test coverage.
   Nearly invisible = no tests. Solid = fully tested.

6. **AI Report tab** (requires Groq API key):
   ```bash
   # Stop the server, set key, restart
   export GROQ_API_KEY=gsk_your_key_here
   ripple serve --path ~/requests
   ```
   Then click **✨ AI Report** tab → **Generate AI Report** to get a 3-4 sentence
   developer-facing risk assessment from LLaMA 3.3 70B.

7. **Export** — Click the **Export** button (top bar) to download `ripple-report.md`,
   a structured Markdown report with the risk table, danger zone, AI assessment, and
   test stubs. Share it with your team before a big refactor.

---

## Part 10 — Trying httpie Instead

Everything above works identically with httpie. Here's the quick version:

```bash
# Clone httpie
cd ~
git clone https://github.com/httpie/httpie.git
cd httpie

# Install its test dependencies
pip install pytest pytest-cov

# Generate coverage
pytest --cov=httpie --cov-report=xml 2>/dev/null || true

# Explore what functions exist
ripple check .

# Pick an interesting function from the output, e.g.:
ripple impact httpie.core.main --path .

# Full analysis with the dashboard
ripple serve --path .
```

---

## Quick Reference — All Commands

```bash
# ── Discovery ────────────────────────────────────────────────────────────────
ripple check .                           # Show all discovered functions
ripple index --path . > index.json       # Export function index as JSON

# ── Impact Analysis ───────────────────────────────────────────────────────────
ripple impact <function> --path .        # Basic blast radius
ripple impact <function> --path . --depth 10          # Deeper search
ripple impact <function> --path . --direction downward # What it calls
ripple impact <function> --path . --json              # Machine-readable
ripple impact <function> --path . --git-days 180      # More git history
ripple impact <function> --path . \
    --coverage-xml coverage.xml \
    --safety-net stubs.py                # With coverage + test stubs

# ── Full Analysis ─────────────────────────────────────────────────────────────
ripple analyze --function <fn> --path .  # Full analysis
ripple analyze --staged --path .         # From git staged files
ripple analyze --function <fn> --path . \
    --coverage-xml coverage.xml \
    --safety-net stubs.py                # With everything
ripple analyze --function <fn> --ci --fail-on high  # CI mode

# ── Dashboard ─────────────────────────────────────────────────────────────────
ripple serve --path .                    # Start API server (port 8000)
ripple serve --path . --port 9000        # Custom port
ripple serve --path . --coverage-xml coverage.xml  # With coverage
```

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| `ripple: command not found` | Run `pip install -e .` from the ripple folder again |
| `Function not found` in dashboard | Use the exact qualified name from `ripple check` |
| `Blast radius: 0 functions` | The function is a public API entry point — nothing inside the library calls it. Use `--direction downward` to see its dependencies, or pick a deeper function like `requests.api.request` instead of `requests.api.get` |
| Graph shows no nodes | The function name must match exactly (copy from `ripple check` output) |
| `No git repository found` | Temporal coupling requires a git repo — clone instead of downloading a zip |
| Coverage XML not loading | Run `pytest --cov=<package> --cov-report=xml` inside the target project |
| Dashboard blank page | Make sure both servers are running: `ripple serve` (port 8000) AND `npm run dev` (port 3000) |
| AI report shows "Set GROQ_API_KEY" | Get a free key at [console.groq.com](https://console.groq.com) and set `export GROQ_API_KEY=gsk_...` |
