# What AutoCare sends to push and email services

Phase 6 adds notifications (decisions Q1, Q2 and Q5; ADR-017). This note is for the NDPA
record (PRD 10) and for anyone changing the notification code.

## Who receives it

| Service | Role | What it gets |
|---|---|---|
| **Google (Gmail SMTP)** | Sends email for AutoCare (decision Q1) | The recipient's email address, and the email's subject and text |
| **Browser push services** (Google FCM for Chrome / Android, Mozilla for Firefox, Apple for Safari) | Deliver web pushes to the browsers that subscribed | The subscription endpoint the browser created, and an encrypted payload they can't read |

## What a push contains

The payload is encrypted end to end to the user's browser (Web Push encryption), so the
push service can't read it. It still carries **no personal data**:
- a title such as "Service soon: Charging voltage at idle";
- a fixed line ("something on your car needs attention");
- the alert's number and tier, and a link inside the app.

There's no car name, VIN, location or owner name; the app fetches details after login.
Tested in `backend/tests/test_notify.py`.

## What an email contains

- **Sent only to the user's own account address**, for Service soon and Stop safely alerts, if they kept email on.
- **Names the car** by its nickname, or its make and model. **Never the VIN.**
- **The body** has the alert's plain explanation (no personal data, per the LLM rules) and a link to the app.

## Who is notified

Everyone with **current** access to the car (owner, managers, viewers: decision Q2). Each
person controls their own push, email, minimum tier and quiet hours. Revoked access stops
notifications at once. Stop safely ignores quiet hours and the daily cap.

## Records

`notifications` keeps every attempt:
- who (user id) and which channel;
- sent / failed / skipped, and why;
- when.

It keeps no message text. It's deleted with the user's account.

## To check before launch

- **Gmail** suits an MVP (about 500 emails a day), but mail comes from a personal address. For real users, move to a provider with a domain you own (Resend / Brevo); that's a settings change.
- **Cross-border transfer:** both Google and the push services process data outside Nigeria. Record the basis alongside `llm-processing.md`.
