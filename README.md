# PantryPal

A mobile-friendly, server-backed development app for Systems Analysis and Design Team 8. It supports separate accounts, a saved pantry, ingredient exclusions, and a small set of curated recipe matches.

## Run locally

Requires Python 3.10 or newer and pip. From this folder:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) and create an account. The server must be running to use the app. To stop it, press Ctrl+C in its terminal. The `db.sqlite3` file stores local accounts and pantry data and is ignored by Git; back it up if the data matters.

Run the automated checks with `python manage.py test`.

## What works

- Create an account, sign in and out, and delete the account and its associated data.
- Add, edit, and confirm removal of pantry items, with a fridge, freezer or pantry location and an optional date. Each account can access only its own items and preferences.
- Ingredient names are cleaned up on save: extra spaces are collapsed, and singular or plural forms of a recipe ingredient (for example "Egg" or "tomato") are saved as the standard recipe label. Likely misspellings (for example "spinch") prompt "Did you mean...?" with options to use the suggestion or keep the name as typed.
- See date reminders, save or clear ingredients to exclude, filter by cooking time, and view instructions for up to five matching curated sample recipes.
- Use the responsive interface on a phone-sized screen. The development server is configured for the local computer only.

The earlier standalone prototype is still available as `index.html`. Its browser-local data is separate and is not automatically imported into an account. Recipe matching ignores capitalization, extra spaces, and simple plurals, so "egg" in the pantry matches "eggs" in a recipe. Exclusions match whole words, so excluding "egg" removes recipes with "eggs" but not "eggplant", and excluding "bean" removes recipes with "black beans". Spelling suggestions only cover ingredients used in the curated recipes. Results are shown in recipe-list order; ranking is planned. Exclusions cannot guarantee allergy safety; dates are reminders and do not determine whether food is safe.

## Not yet ready for public use

AI photo recognition and AI recipe generation are disabled by project choice. They require an approved provider, consent and retention disclosures, output validation, content review, and the quality and cost gates described in the team's requirements before release. The sample recipes are limited and should be reviewed by the team.

This configuration is for local development, not deployment: it uses a development secret, debug mode, SQLite, and an unencrypted local HTTP server. Public hosting needs a production configuration, HTTPS, secure secrets and cookies, a managed database and backups, account recovery, abuse protection, and deployment/security review. Do not enter real passwords or personal data into a publicly exposed development server.# PantryPal

A mobile-friendly, server-backed development app for Systems Analysis and Design Team 8. It supports separate accounts, a saved pantry, ingredient exclusions, and a small set of curated recipe matches.

## Run locally

Requires Python 3.10 or newer and pip. From this folder:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) and create an account. The server must be running to use the app. To stop it, press Ctrl+C in its terminal. The `db.sqlite3` file stores local accounts and pantry data and is ignored by Git; back it up if the data matters.

Run the automated checks with `python manage.py test`.

## What works

- Create an account, sign in and out, and delete the account and its associated data.
- Add, edit, and confirm removal of pantry items, with a fridge, freezer or pantry location and an optional date. Each account can access only its own items and preferences.
- Ingredient names are cleaned up on save: extra spaces are collapsed, and singular or plural forms of a recipe ingredient (for example "Egg" or "tomato") are saved as the standard recipe label. Likely misspellings (for example "spinch") prompt "Did you mean...?" with options to use the suggestion or keep the name as typed.
- See date reminders, save or clear ingredients to exclude, filter by cooking time, and view instructions for up to five matching curated sample recipes.
- Use the responsive interface on a phone-sized screen. The development server is configured for the local computer only.

The earlier standalone prototype is still available as `index.html`. Its browser-local data is separate and is not automatically imported into an account. Recipe matching ignores capitalization, extra spaces, and simple plurals, so "egg" in the pantry matches "eggs" in a recipe. Exclusions match whole words, so excluding "egg" removes recipes with "eggs" but not "eggplant", and excluding "bean" removes recipes with "black beans". Spelling suggestions only cover ingredients used in the curated recipes. Results are shown in recipe-list order; ranking is planned. Exclusions cannot guarantee allergy safety; dates are reminders and do not determine whether food is safe.

## Not yet ready for public use

AI photo recognition and AI recipe generation are disabled by project choice. They require an approved provider, consent and retention disclosures, output validation, content review, and the quality and cost gates described in the team's requirements before release. The sample recipes are limited and should be reviewed by the team.

This configuration is for local development, not deployment: it uses a development secret, debug mode, SQLite, and an unencrypted local HTTP server. Public hosting needs a production configuration, HTTPS, secure secrets and cookies, a managed database and backups, account recovery, abuse protection, and deployment/security review. Do not enter real passwords or personal data into a publicly exposed development server.