# PantryPal

A mobile-friendly, server-backed app for Systems Analysis and Design Team 8. Students keep a private pantry, get curated recipe matches that use up food first, and can (with permission) chat with a Gemini-powered recipe assistant that creates recipes or finds them online, generate a one-off AI recipe, or scan a food photo. The build follows the Deliverable 3 ERD, data dictionary, external-systems table and sequence diagrams SD-01 and SD-02.

## Run locally

Requires Python 3.11 or newer and pip. Run these commands in the repository folder.

### macOS and Linux

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

### Windows PowerShell

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver
```

Open http://127.0.0.1:8000/ and create an account. `migrate` also loads the curated recipe catalog. The `db.sqlite3` file stores local accounts and pantry data and is ignored by Git. If you already have a `db.sqlite3` from the first prototype, `migrate` upgrades it in place: items are linked to catalog ingredients and saved exclusions are kept.

Run the automated checks with `python manage.py test`.

## What works

- **Accounts.** Sign up, sign in and out, and delete the account along with its pantry, exclusions and consent records.
- **Pantry (PANTRY_ITEM).** Add, edit and confirm removal of items, with a fridge, freezer or pantry location and an optional date. Each name is linked to a shared **ingredient catalog** (INGREDIENT). Matching is case-insensitive and whitespace-insensitive, and singular/plural forms such as "egg"/"eggs", "tomato"/"tomatoes" or "berry"/"berries" are linked. The add form suggests catalog names as you type, and a likely typo ("spinch") asks *Did you mean "spinach"?* with **Use "spinach"** and **Keep "spinch"** buttons. Suggestions only ever come from the curated catalog and your own items, never from names other students typed.
- **Pantry updates across devices.** While the pantry is open, it checks for changes every five seconds and refreshes counts, ingredients and curated matches for the signed-in account.
- **Recipe box.** Each account keeps its five latest validated recipes from the generator and recipe assistant. Send a recipe by username. Inbox and Sent keep a copy when it leaves the sender’s history. The sharing form only sends recipes.
- **Duplicate warning.** When adding or renaming an ingredient you already have, choose **Save another entry** to keep both. Each entry keeps its own location and date.
- **Safe repeat on Confirm (SD-02).** Opening an add or confirm screen issues one request ID. A double tap, or a retry after a lost response, returns the already-saved item instead of creating a second one, enforced by `UNIQUE (user_id, request_id)`. If a save fails, the form stays on screen with "Could not save item. Try again." and no success message.
- **Date reminders.** "Use soon" (today through three days ahead), "Entered date has passed" and "No date entered" are computed on each request, not stored.
- **Ingredient filter: "Only what I have" vs "Allow extra ingredients".** Every recipe surface (curated matches, the AI recipe and the recipe chat) has this switch.
  - *Only what I have:* curated recipes need every required ingredient in your pantry (up to five shown). One-off AI recipes use your pantry ingredients. Recipe chat also allows basic staples (water, salt, pepper and cooking oil).
  - *Allow extra ingredients:* curated recipes may need up to three more items, sorted by fewest missing, with a "Need N more" tag and a "To buy:" line. AI recipes may add up to five extras, which are highlighted.
- **Curated recipes (RECIPE / RECIPE_INGREDIENT).** No required ingredient may be excluded, and the recipe must fit the optional 1–120 minute limit. Optional ingredients are shown as extras. Matches that use "use soon" items rank first.
- **Exclusions (INGREDIENT_EXCLUSION).** Stored as one row per catalog ingredient. An exclusion matches whole words and plurals, so excluding "nut" blocks "nuts" but not "nutmeg", and excluding "pepper" also blocks "bell peppers".
- **Recipe chat (`/chef/`, "Chat" in the nav).** Requires the AI recipe consent. Type what you have ("I have chicken, rice and broccoli, something spicy?") and the assistant picks out the ingredients, remembers them for the conversation (shown as removable chips), and replies with up to three recipes. Options next to the message box:
  - **Create new recipes:** the AI writes original recipes.
  - **Find recipes online:** Gemini searches the web with Google Search grounding and curates published recipes, each linked to its source, plus a "Web sources used" list.
  - The ingredient filter above, "Include my saved pantry", and a time limit.

  Every recipe, created or found online, goes through the same validation as SD-01 (exclusions, the ingredient filter, time limit, required fields) before it is shown. Recipes that fail are dropped with a note. If the provider is unavailable, the chat shows D3's error message and curated matches instead. Only ingredient names, exclusion names, the time limit and the last few chat messages are sent.
- **AI recipe generation (SD-01).** Requires consent first. The request includes usable ingredient names, use-soon priorities, excluded ingredient names and cooking filters. The call has a 30-second timeout, no automatic retries, and a Generating… screen with Cancel. Every reply is validated (title, time, ingredients, instructions, pantry-only, no exclusions, within the limit) before it is shown with an AI label. Failures show D3's messages, and an unavailable provider falls back to curated recommendations.
- **AI food-photo scan.** Requires consent first. One JPEG/PNG/GIF/WebP photo of up to 3.5 MB is sent and is not stored. The suggestion opens the editable confirm screen, and nothing is saved until you confirm.
- **Consent (CONSENT_RECORD).** Grant and withdraw per purpose in Preferences. Switching providers requires permission for the selected provider. Older permissions without a recorded provider require a fresh confirmation. Withdrawing sets `withdrawn_at` and re-granting adds a new row, so the history is kept.
- **Inventory reads** wait up to 5 s and retry once. If the read still fails, the page shows "We couldn't load your pantry. Try again."
- **Logging.** Provider status codes, timeouts, rejections and database errors are logged to the console (`pantry` logger).

## Look and feel

The interface uses the "fresh market" design from the team's Lovable prototype: leafy green on warm cream, tomato accents, and mustard for "use soon". All of it lives in `pantry/static/pantry/app.css` (colour tokens at the top) and works without a build step.

- Fraunces (headings) and DM Sans (text) load from Google Fonts. Offline, the app falls back to system fonts.
- Icons are inline [Lucide](https://lucide.dev) SVGs (ISC License), added with `{% load pantry_ui %}{% icon 'carrot' %}`. Food pictures beside pantry items are chosen from the item name and are decoration only.
- Pantry items are tinted mustard when they should be used soon and tomato when the entered date has passed. Recipe cards show a "You have X of Y" bar.
- On phones, the bottom tab bar (Pantry, Meals, Chat, Box, More) shows one column of the pantry page at a time, and a floating + button adds an ingredient. The account menu (top right) holds invite, account settings and sign out.

## AI providers

Set `PANTRYPAL_AI_PROVIDER` before starting the server. To use Gemini:

```sh
export PANTRYPAL_AI_PROVIDER=gemini
# Set GEMINI_API_KEY privately in the server environment.
python manage.py runserver
```


| Value | What happens |
|---|---|
| `gemini` | Uses Google Gemini (`gemini-3.8-flash` by default; override with `GEMINI_MODEL`) through the official `google-genai` SDK. Created recipes, chat replies and photo scans use JSON output with a response schema. "Find recipes online" turns on the Google Search tool instead (Gemini does not combine it with a schema here, so the JSON is read from the reply text) and links each recipe to the page it came from. Get a key at https://aistudio.google.com/apikey. |
| `demo` | A local, rule-based stand-in. Nothing leaves your computer. Recipes are labeled "demo provider", "Find recipes online" searches the curated catalog instead of the web, and the photo "scan" reads the file name (for example `black_beans.jpg`). Use this for class demos and testing. |
| `anthropic` | Uses Claude (`claude-opus-5-5` by default; override with `PANTRYPAL_AI_MODEL`) through the official `anthropic` SDK. Sign in with `ant auth login`, or set `ANTHROPIC_API_KEY`. Requests use structured JSON output and server-side refusal fallback. The recipe chat supports "Create new recipes" only with this provider. |
| `off` (default) | AI features are hidden. Manual entry and curated recipes still work. |

## Curating recipes

Curated recipes live in `pantry/data/curated_recipes.json` so changes can be reviewed in pull requests. After editing, run:

```sh
python manage.py load_recipes
```

The loader rejects recipes the data dictionary forbids, such as no required ingredient, a time outside 1–120, an empty title or empty instructions. Recipes removed from the file are archived, not deleted.

## Settings

| Variable | Purpose |
|---|---|
| `PANTRYPAL_AI_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `PANTRYPAL_AI_MODEL` | See above |
| `GA_MEASUREMENT_ID` | Loads Google Analytics (fire-and-forget) only when set. What is collected and the consent notice still need approval. |
| `PANTRYPAL_DB_PATH` | SQLite file location |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | Production overrides |

## Open decisions carried over from Deliverable 3

These are implemented as proposed and are easy to change, but still need Product Owner approval:

- 30 s AI timeout, no automatic retries, 429 handled like a 5xx, 5 s database timeout with one read retry.
- The 1–120 minute range, the effort and cleanup labels, and the fridge/freezer/pantry labels.
- Ingredient normalization rules (currently trim, case, spacing, s/es/ies plurals, and whole-word exclusion matching).
- The ingredient filter limits (up to three missing items for curated recipes, five extras for AI recipes) and the staples assumed in "Only what I have" mode.
- Whether recipes found online may be shown when the source site's terms limit reuse. Today the title, the steps as Gemini summarizes them, and a link are shown.
- No "no duplicate entries" rule. Two cartons of eggs with the same date are allowed. Add `UNIQUE (user_id, ingredient_id, expiration_date)` if the team decides otherwise.
- Consent retention, image format and size limits, and what Google Analytics collects.

## Not yet ready for public use

This configuration is for local development, not deployment: it uses a development secret, debug mode, SQLite and an unencrypted local HTTP server. Public hosting needs a production configuration, HTTPS, secure secrets and cookies, a managed database and backups, account recovery and email, abuse protection and rate limits on the AI endpoints, and a deployment and security review. Exclusions cannot guarantee allergy safety, date labels are reminders and do not show whether food is safe, and AI recipes are not reviewed by the team.

The earlier standalone prototype is still available as `index.html`. Its browser-local data is separate and is not imported into an account.

## Shared local demo login

When you run `python manage.py migrate` with the default local development settings, PantryPal creates a regular demo account if it does not already exist. Every teammate can sign in to their own local copy with:

- Username: `pantrydemo`
- Password: `Green-Cooking-42!`

The account persists between browser sessions. Each teammate's local database and pantry data are separate; this does not host or synchronize the app. The migration never resets an existing account, and it does not create the account when `DJANGO_DEBUG=0`. To restore an account that was removed from a local development database, run `python manage.py create_demo_user`. That command also leaves any existing account unchanged. The demo account uses a publicly known password and is intended only for disposable local development, never a public deployment.

## Shared demo on Vercel

Deploy the Django project with a dedicated Neon Postgres database. The production
environment requires DATABASE_URL, DJANGO_SECRET_KEY and PANTRYPAL_DEMO_PASSWORD.
For Gemini, set PANTRYPAL_AI_PROVIDER to gemini and store GEMINI_API_KEY as a
sensitive production variable. The build applies migrations and creates the
ordinary pantrydemo user once. Testers using this login share its pantry and preferences.
In Preferences, choose **Invite a teammate** to get a seven-day sign-up link.
Each invited teammate chooses their own username and password. An email is optional.
Personal accounts have separate pantries, permissions and recipe boxes. Teammates can
delete their own accounts. The original shared demo account is protected from deletion.

### Preview and release

The current hosted team site is [pantrypal-team8.vercel.app](https://pantrypal-team8.vercel.app/).
Vercel serves the production deployment from `main`. A PR targeting
`codex/vercel-demo` is for review. Getting those changes onto the public site
requires promoting the reviewed changes to the production branch.

In the Vercel project, configure `DATABASE_URL`, `DJANGO_SECRET_KEY` and
`PANTRYPAL_DEMO_PASSWORD` for the **Preview** environment before building a PR.
Use a separate PostgreSQL database and credentials for Preview. The build runs
Django migrations and checks the hosted account against the configured database.
Leave real AI providers disabled in Preview unless the team has configured
and approved them for that environment.

Open the Vercel status on the PR to inspect a failed deployment. The project
team can view the failure details in Vercel or run `vercel inspect <deployment-id> --logs`
from an authenticated Vercel CLI. Keep credentials and sensitive log values
in the deployment environment.
