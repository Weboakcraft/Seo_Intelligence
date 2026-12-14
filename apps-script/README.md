# Google Sheets mirror (Apps Script)

A read-only daily copy of the platform's key tables in Google Sheets: summary, audit history, keywords,
action plan and approvals. Uses a **viewer API token** — it cannot change anything in the app or on the website.

Setup steps are at the top of `Code.gs`. Run it from the Google account that owns the sheet
(recommended: marketing@oakcraft.in), so any failure alerts come from and go to that mailbox.
