# PantryPal

A mobile-friendly, server-backed app for Systems Analysis and Design Team 8. Students keep a private pantry, get curated recipe matches that use up food first, and can (with permission) generate AI recipes or scan a food photo. The build follows the Deliverable 3 ERD, data dictionary, external-systems table and sequence diagrams SD-01 and SD-02.

## Run locally

Requires Python 3.10 or newer and pip. From this folder:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open http://127.0.0.1:8000/ and create an account. `migrate` also loads the curated recipe catalog. The `db.sqlite3` file stores local accounts and pantry data and is ignored by Git. If you already have a `db.sqlite3` from the first prototype, `migrate` upgrades it in place: items are linked to catalog ingredients and saved exclusions are kept.

Run the automated checks with `python manage.py test`.

## What works

- **Accounts.** Sign up, sign in and out, and delete the account along with its pantry, exclusions and consent records.
- **Pantry (PANTRY_ITEM).** Add, edit and confirm removal of items, with a fridge, freezer or pantry location and an optional date. Each name is linked to a shared **ingredient catalog** (INGREDIENT). Matching is case-insensitive and whitespace-insensitive, and singular/plural forms such as "egg"/"eggs" or "tomato"/"tomatoes" are linked. The add form suggests catalog names as you type.
- **Safe repeat on Confirm (SD-02).** Opening an add or confirm screen issues one request ID. A double tap, or a retry after a lost response, returns the already-saved item instead of creating a second one, enforced by `UNIQUE (user_id, request_id)`. If a save fails, the form stays on screen with "Could not save item. Try again." and no success message.
- **Date reminders.** "Use soon" (today through three days ahead), "Entered date has passed" and "No date entered" are computed on each request, not stored.
- **Curated recipes (RECIPE / RECIPE_INGREDIENT).** A recipe matches when every *required* ingredient is in your pantry, no required ingredient is excluded, and it fits the optional 1–120 minute limit. Optional ingredients are shown as extras. Matches that use "use soon" items rank first, and up to five are shown, plus "one ingredient away" suggestions that name the missing item.
- **Exclusions (INGREDIENT_EXCLUSION).** Stored as one row per catalog ingredient.
- **AI recipe generation (SD-01).** Requires consent first. Only the names of usable pantry ingredients and the time limit are sent. The call has a 30-second timeout, no automatic retries, and a Generating… screen with Cancel. Every reply is validated (title, time, ingredients, instructions, pantry-only, no exclusions, within the limit) before it is shown with an AI label. Failures show D3's messages, and an unavailable provider falls back to curated recommendations.
- **AI food-photo scan.** Requires consent first. One JPEG/PNG/GIF/WebP photo of up to 3.5 MB is sent and is not stored. The suggestion opens the editable confirm screen, and nothing is saved until you confirm.
- **Consent (CONSENT_RECORD).** Grant and withdraw per purpose in Preferences. Withdrawing sets `withdrawn_at` and re-granting adds a new row, so the history is kept.
- **Inventory reads** wait up to 5 s and retry once. If the read still fails, the page shows "We couldn't load your pantry. Try again."
- **Logging.** Provider status codes, timeouts, rejections and database errors are logged to the console (`pantry` logger).

## AI providers

Set `PANTRYPAL_AI_PROVIDER` before starting the server:

| Value | What happens |
|---|---|
| `demo` (default) | A local, rule-based stand-in. Nothing leaves your computer. Recipes are labeled "demo provider", and the photo "scan" reads the file name (for example `black_beans.jpg`). Use this for class demos and testing. |
| `anthropic` | Uses Claude (`claude-opus-5-5` by default; override with `PANTRYPAL_AI_MODEL`) through the official `anthropic` SDK. Sign in with `ant auth login`, or set `ANTHROPIC_API_KEY`. Requests use structured JSON output (the ingredient list is limited to your pantry names) and server-side refusal fallback. |
| `off` | AI features are hidden. Manual entry and curated recipes still work. |

## Curating recipes

Curated recipes live in `pantry/data/curated_recipes.json` so changes can be reviewed in pull requests. After editing, run:

```sh
python manage.py load_recipes
```

The loader rejects recipes the data dictionary forbids, such as no required ingredient, a time outside 1–120, an empty title or empty instructions. Recipes removed from the file are archived, not deleted.

## Settings

| Variable | Purpose |
|---|---|
| `PANTRYPAL_AI_PROVIDER`, `PANTRYPAL_AI_MODEL` | See above |
| `GA_MEASUREMENT_ID` | Loads Google Analytics (fire-and-forget) only when set. What is collected and the consent notice still need approval. |
| `PANTRYPAL_DB_PATH` | SQLite file location |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | Production overrides |

## Open decisions carried over from Deliverable 3

These are implemented as proposed and are easy to change, but still need Product Owner approval:

- 30 s AI timeout, no automatic retries, 429 handled like a 5xx, 5 s database timeout with one read retry.
- The 1–120 minute range, the effort and cleanup labels, and the fridge/freezer/pantry labels.
- Ingredient normalization rules (currently trim, case, spacing and s/es plurals).
- No "no duplicate entries" rule. Two cartons of eggs with the same date are allowed. Add `UNIQUE (user_id, ingredient_id, expiration_date)` if the team decides otherwise.
- AI recipes are shown but not stored. A validated AI recipe could be saved as a `RECIPE` row with `source_type='ai'`.
- Consent retention, image format and size limits, and what Google Analytics collects.

## Not yet ready for public use

This configuration is for local development, not deployment: it uses a development secret, debug mode, SQLite and an unencrypted local HTTP server. Public hosting needs a production configuration, HTTPS, secure secrets and cookies, a managed database and backups, account recovery and email, abuse protection and rate limits on the AI endpoints, and a deployment and security review. Exclusions cannot guarantee allergy safety, date labels are reminders and do not show whether food is safe, and AI recipes are not reviewed by the team.

The earlier standalone prototype is still available as `index.html`. Its browser-local data is separate and is not imported into an account.

## Shared local demo login

When you run `python manage.py migrate` with the default local development settings, PantryPal creates a regular demo account if it does not already exist. Every teammate can sign in to their own local copy with:

- Username: `pantrydemo`
- Password: `Green-Cooking-42!`

The account persists between browser sessions. Each teammate's local database and pantry data are separate; this does not host or synchronize the app. The migration never resets an existing account, and it does not create the account when `DJANGO_DEBUG=0`. To restore an account that was removed from a local development database, run `python manage.py create_demo_user`. That command also leaves any existing account unchanged. The demo account uses a publicly known password and is intended only for disposable local development, never a public deployment.
