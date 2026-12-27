# Assurenodia User Manual

This manual is for auditors and non-technical users who want to start Assurenodia and use it for an audit.

Assurenodia runs locally on your computer. Your audit project files are stored in the local `projects` folder.

You do not need to know programming to use Assurenodia. Some setup steps require copying and pasting commands into a terminal, but the commands are provided exactly as you need them.

## Quick Answer: How Long Will Setup Take?

For a non-technical user:

- First-time setup: usually 15-30 minutes
- First app startup: usually 3-10 minutes because Docker may build the app
- Later startups: usually 1-2 minutes
- Learning the main audit workflow: about 15-20 minutes

The slowest parts are installing Docker Desktop and waiting for the first build.

## Table of Contents

- [What Assurenodia Does](#what-assurenodia-does)
- [Before You Start](#before-you-start)
- [Option 1: Start with Docker Desktop](#option-1-start-with-docker-desktop)
- [Option 2: Use Local AI with Ollama](#option-2-use-local-ai-with-ollama)
- [Option 3: Use OpenAI or Claude](#option-3-use-openai-or-claude)
- [How to Use Assurenodia](#how-to-use-assurenodia)
- [Deleting Cards](#deleting-cards)
- [Where Your Data Is Stored](#where-your-data-is-stored)
- [Troubleshooting](#troubleshooting)

## What Assurenodia Does

Assurenodia helps you turn a short audit description into a visual audit map:

```text
Planning -> Fieldwork -> Findings -> Reporting
```

You can use it to:

- Generate audit objectives
- Generate risks
- Generate audit tests
- Review planning readiness
- Track fieldwork items
- Draft findings
- Generate executive summaries and draft reports
- Export a markdown report

AI output is a draft. You remain responsible for reviewing, editing, validating, and applying professional judgment.

For a more detailed explanation of the tool, the audit steps, and where AI can support the process, see:

[Assurenodia Tool Overview](TOOL_OVERVIEW.md)

## Before You Start

For the easiest setup, you need:

- A computer running Windows, macOS, or Linux
- Docker Desktop installed
- The Assurenodia project folder

You do not need an AI account to try the app. Demo mode is enabled by default.

### What Is Docker Desktop?

Docker Desktop is the easiest way to run Assurenodia without installing developer tools one by one.

Instead of asking you to install Python, Node.js, frontend dependencies, and backend dependencies separately, Docker starts the full app for you.

### What Is a Terminal?

A terminal is a simple window where you can paste startup commands.

On macOS it is usually called `Terminal`.

On Windows it may be called `Command Prompt`, `PowerShell`, or `Terminal`.

You do not need to understand the commands. In this manual, copy and paste them exactly.

## Option 1: Start with Docker Desktop

This is the recommended setup for most users.

### Step 1: Install Docker Desktop

Download Docker Desktop from:

```text
https://www.docker.com/products/docker-desktop/
```

Install it and open Docker Desktop.

Wait until Docker Desktop says it is running.

### Step 2: Get Assurenodia

If you are using GitHub and do not know Git:

1. Open the Assurenodia GitHub page:

```text
https://github.com/erdemcapci/audit-ai
```

2. Click the green `Code` button.
3. Click `Download ZIP`.
4. Unzip the downloaded file.
5. Move the folder somewhere easy to find, such as Desktop or Documents.

If you know Git, you can clone the repository instead.

Clone command:

```text
git clone https://github.com/erdemcapci/audit-ai.git
```

### Step 3: Open a terminal in the project folder

You need to run two commands from the Assurenodia folder.

On macOS:

1. Open the Assurenodia folder in Finder.
2. Right-click the folder area.
3. Choose `New Terminal at Folder` if available.

On Windows:

1. Open the Assurenodia folder in File Explorer.
2. Click the address bar.
3. Type `cmd`.
4. Press Enter.

If these options are not available, open Terminal or Command Prompt and navigate to the project folder.

The important point is that the terminal must be opened inside the same folder that contains files such as:

- `README.md`
- `.env.example`
- `docker-compose.yml`
- `frontend`
- `backend`

### Step 4: Create the environment file

Copy and paste this command:

```bash
cp .env.example .env
```

On Windows Command Prompt, if `cp` does not work, use:

```bat
copy .env.example .env
```

### Step 5: Start the app

Copy and paste:

```bash
docker compose up
```

The first start can take several minutes because Docker builds the app.

When it is running, open your browser and go to:

```text
http://localhost:3000
```

Leave the terminal window open while using Assurenodia. If you close it, the app may stop.

### Step 6: Stop the app

Go back to the terminal window where Docker is running.

Press:

```text
Ctrl + C
```

To start again later, open the project folder and run:

```bash
docker compose up
```

## Daily Startup After First Setup

After the first setup, you normally only need to:

1. Open Docker Desktop.
2. Open a terminal in the Assurenodia folder.
3. Run:

```bash
docker compose up
```

4. Open:

```text
http://localhost:3000
```

## Option 2: Use Local AI with Ollama

This is optional.

By default, Assurenodia uses demo mode, so it can work without Ollama or API keys.

If you want local AI:

1. Install Ollama:

```text
https://ollama.com/
```

2. Pull the default model:

```bash
ollama pull llama3.1:8b
```

3. Open `.env`.
4. Set:

```env
DEMO_MODE=false
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://host.docker.internal:11434
```

For non-Docker local development, use:

```env
OLLAMA_BASE_URL=http://localhost:11434
```

## Option 3: Use OpenAI or Claude

This is optional and sends prompts to the provider you configure.

Only use external AI providers if your organization allows it.

### Use OpenAI or Claude from the Settings screen

After the app is open:

1. Click `Settings`.
2. Choose `OpenAI` or `Claude` as the provider.
3. Enter the model name.
4. Paste your API key into the API key box.
5. Turn off `Demo mode deterministic audit data`.
6. Click `Save Settings`.
7. Click `Test Provider`.

API keys entered in the Settings screen are used by the running backend session. If you stop and restart Docker, enter the key again or save it in `.env`.

### Use OpenAI or Claude from `.env`

In `.env`, set:

```env
DEMO_MODE=false
LLM_PROVIDER=openai
OPENAI_API_KEY=your_key_here
```

or:

```env
DEMO_MODE=false
LLM_PROVIDER=claude
ANTHROPIC_API_KEY=your_key_here
```

Restart the app after changing `.env`.

## How to Use Assurenodia

### 1. Start a New Audit

When the app opens, you will see the start screen.

Enter:

- Audit Title
- Audit Description

Optional fields:

- Business / Process Area
- Initial Concern
- Extra Context

Click:

```text
Build my audit map
```

Assurenodia creates a local project and opens the audit workspace.

### 2. Understand the Main Map

The main map is a visual audit board.

Cards represent audit objects:

- Workstreams
- Objectives
- Risks
- Tests
- Agent cards

Arrows show relationships between cards.

### 3. Move Around the Map

You can:

- Use the horizontal and vertical scrollbars on the map.
- Use the zoom controls.
- Right-click or middle-click and drag to pan.
- Use `Fit View` to reset the view.

To select several cards, left-click and drag on empty map space.

### 4. Edit a Card

Click a card.

The inspector overlay shows editable fields for that card.

You can edit titles, descriptions, risk severity, test details, finding fields, and other card-specific information.

Click `Save Card` or `Save Agent` after editing.

### 5. Use Agent Cards

AI generation should happen through agent cards on the map.

Agent cards can generate outputs such as:

- Risks
- Tests
- Findings
- Report drafts

Typical use:

1. Add an agent card from the `Add Agent` control.
2. Connect it to related cards.
3. Configure the agent in the inspector overlay.
4. Run the agent from the agent card on the map.

If the connected cards already have outputs, Assurenodia asks whether you want to:

- Cancel
- Delete old outputs and create new ones
- Keep old outputs and add new ones

### 6. Use Planning Views

The Planning area contains the audit plan and Planning Readiness.

Use the Planning tabs and map controls to work with:

- Audit plan cards
- Readiness findings
- AI Planning Review results

Editing and review happen directly inside the map cards and inspector overlay.

### 7. Planning Workflow

A typical planning flow is:

1. Generate objectives.
2. Review and edit objective cards.
3. Confirm objectives and generate risks.
4. Review and edit risk cards.
5. Confirm risks and generate tests. Each test covers one subject in two steps: is the control designed properly, and was it followed?
6. Review and edit test cards.
7. Review Planning Readiness.
8. Run the AI Planning Review if AI execution is enabled.
9. Approve planning.

The goal is not to accept AI output blindly. Treat generated content as a draft.

### 8. Fieldwork

Create fieldwork items from approved planning.

Each test can become a fieldwork item.

You can update:

- Status
- Notes
- Expected evidence
- Evidence placeholders

### 9. Data Analytics: Coverage Assessment

Open **Data Analytics** in the sidebar. Coverage Assessment shows what data analytics can test with your data, what it could test if you had more data, and what to ask for. It covers data analytics only, not work done by hand.

1. Choose the tables. Files tested in Data Quality are listed already; **+ Add CSV file** adds more. Each audit has its own tables; **Remove** takes one out of this audit only. Running data quality tests first is optional.
2. Choose all tests of the audit plan, or one test, and add business context if useful (for example approval limits).
3. Click **Assess coverage**. The AI sees column names, types and up to three common values per column, never the rows. In demo mode fixed rules are used instead.
   Tables that belong together are combined automatically, so several tables can cover a test that none covers alone. To try it out, add sample files from the folder `frontend/public/sample-data` with **+ Add CSV file**. For a purchasing audit, four files fit together: suppliers with their onboarding, bank-detail changes, orders with receipts, and invoices with approvals and payments. They hold raw records with a few hidden exceptions, and leave one gap on purpose: there are no credit notes or refunds, so nobody can see yet whether duplicate payments came back. For an employee expense audit there are six: the expense policy, claims, exchange rates, approvals, who may approve up to which amount, and payments. Employee records are missing, so nobody can see yet who reports to whom, who had already left, and whether the money went to the right account.
4. Read the map row by row; tests your data covers come first. Each row is one audit test: the test, the data it uses, the checks, and what is still needed. "Needs data" means the check would work if you had the data. "Possible now" means your data is enough; it does not mean the work is done. A check with the same number (for example A3) is the same check in another test. Tests data analytics cannot answer, such as a policy review, are only named in a list below the map. If one belongs on the map, click it there and use **Ask AI**.
5. Click a card to see what it does and what you get. Use the buttons above the map to show only covered, partly covered or other tests.
6. To change something, click a test and use **Ask AI**. You accept or reject each suggestion. To edit or remove a check or a request yourself, click its card: **Edit** and **Remove** are at the top. Removing a check also removes requests that only served it. **Undo** brings everything back until you make another change.
7. Approve tests one by one, or with **Approve all**.
8. **What to ask for**, under the map, lists the data and answers you still need. Open requests are ticked already. **Draft email** makes one text to copy or download; nothing is sent. Mark requests as received or not needed.
   **More checks your data allows** lists useful checks that no audit test asks for. Choose a test in **Add to a test** to use one. If a selected table serves no check, the top of the page says so, with the reason under **Why?**.
9. When new data arrives, or to get a new opinion, use **Run again**. The AI starts from zero, so checks can differ from the last time. Approved tests stay exactly as they are, so approve what you want to keep. Every run is kept: choose one under **Run version**. "New data" on an approved test means tables were added after you approved it: click the test and use **Undo approval** to include it in the next run.
10. **Ready to run** lists the approved checks. **Proceed to Analysis** sends them to Analysis Execution.

**Advanced**, at the bottom, shows how your tables fit together. You rarely need it.

#### Analysis Execution

The second tab of **Data Analytics** runs the checks you sent and shows what they find.

1. Open a check and click **Prepare the steps**. The AI writes a few steps from your tables to the result. It sees column names, types and up to three common values per column, not the rows. Nothing runs yet.
2. Read the explanation and click a step to see what it does. Points under **Please confirm before you approve** are choices the AI made that would change the result. Files are lettered (A, B) and steps are numbered (1, 2). Each step shows which of them it uses and the name of the table it creates, and the SQL carries the same labels.
3. Click **Approve & run**, or **Approve only** to run it later. Your approval counts for exactly these steps; any change needs a new one.
4. The result says how many possible exceptions were found in how many records. They are possible: you decide what they mean. The map shows how many rows each step kept. A note appears when values in a file could not be read as a number or date.
5. To change something, describe it under **Change something?**. For this the AI also gets the first 10 rows of the result. You see the suggested change and accept or reject it.
6. **Download CSV** saves the whole result with an ID for every record. **Accept result** marks it as the result of this check. **History** keeps every earlier run.

The steps run on your computer. They can only read the tables of the check: they cannot change your files, open other files or use the internet. A step stops after two minutes or two million rows. In demo mode no AI is available, so every check only lists records with blank fields.

#### Sampling

The third tab of **Data Analytics** chooses which records of an accepted result you look at one by one.

1. Open a result. **Suggest with AI** proposes a method and a number of records with a reason. The AI sees a summary of each column, such as totals and the most common groups, not the records. You can change everything, or choose without AI.
2. Choose a method. **Random** gives every record the same chance. **Highest values** takes the top of a column, so it says nothing about the other records. **Spread over groups** takes records from every group of a column, at least one each if the number allows. Both can use several columns (**Add a column…**): for the highest values the columns take turns, each adding its next highest record; for groups every combination of the values is a group, up to 50. **All records** is for small results.
3. Click **Select records**. The app selects them, not the AI. The same seed on the same result always gives the same records.
4. **Download Excel** gives the records with yellow columns to fill in: Review Status, Review Conclusion and Comments. Keep Table ID and Record ID. A second sheet says how the records were selected.

**Select again** makes a new version; earlier ones stay under **Version**. If you accept a new result later, the old sample stays and says that it comes from an earlier result. The number of records is your judgement: the app does not calculate a statistical sample size. Filled-in files cannot be loaded back yet.

### 10. Findings

Findings can be drafted from fieldwork observations.

A finding may include:

- Issue / condition
- Criteria
- Root cause
- Impact
- Recommendation
- Management action
- Severity

Review and edit all finding text before using it.

### 11. Reporting

Use reporting actions to generate:

- Executive summary
- Audit conclusion
- Issue summary
- Draft report structure

Edit report cards before sharing with stakeholders.

### 12. Export a Report

Use the export action to create a markdown report.

Markdown files can be opened in many editors and converted later to other formats.

## Deleting Cards

When you select a card, the inspector overlay can show cleanup actions.

You may see:

- Delete outputs
- Delete card
- Delete all cards in the same dimension

Examples:

- Selecting a test card can delete all tests.
- Selecting a risk card can delete all risks and tests.
- Selecting a finding card can delete all findings.

Be careful. These actions update your local project files.

## Where Your Data Is Stored

Projects are stored in:

```text
projects/
```

Each project has JSON files such as:

```text
audit.json
planning.json
fieldwork.json
findings.json
report.json
```

If you want to back up your audits, back up the `projects` folder.

## Troubleshooting

### Docker is not running

Open Docker Desktop and wait until it says it is running.

Then run:

```bash
docker compose up
```

### The app does not open at localhost:3000

Check that Docker is still running.

Try opening:

```text
http://127.0.0.1:3000
```

### Port already in use

Another app may already be using port 3000 or 8000.

Open `.env` and change:

```env
FRONTEND_PORT=3001
BACKEND_PORT=8001
```

Then restart:

```bash
docker compose up
```

Open:

```text
http://localhost:3001
```

### AI output is generic

Add more context in the audit description or optional fields.

Useful context includes:

- Process name
- Systems used
- Known concerns
- Regulations or policies
- Time period
- Business unit

### External AI is not working

Check:

- `DEMO_MODE=false`
- Correct provider in `.env`
- API key is present
- Your network allows access to the provider

## Important Disclaimer

Assurenodia provides AI-assisted audit planning, fieldwork, finding drafting, and reporting support.

AI-generated outputs may be incomplete or inaccurate. Users remain responsible for professional judgment, validation, regulatory compliance, and compliance with their organization’s policies.

## Feedback

Assurenodia was created by [Erdem Capci](https://www.linkedin.com/in/erdemcapci/).

For feedback, questions, suggestions, or collaboration, feel free to reach out on LinkedIn.
