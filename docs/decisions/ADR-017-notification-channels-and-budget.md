# ADR-017: Notification channels and budget

- **Status:** Accepted (Phase 6, decisions Q1, Q2, Q5 and Q6, 2026-12-05)
- **Date:** 2026-12-06

## Context

An alert matters only if someone sees it. v1 is web-only (ADR-001): no app store and no SMS
(PRD 12). Notifications must reach the driver, who often has only viewer access; must never
mute a safety warning; and must not nag so much that people turn them off. It has to cost
nothing.

## Decision

1. **Channels:**
   - **Web push** over VAPID (`pywebpush`) to every browser the person subscribed. It's free, and works when the app is closed (PRD 5: an installed PWA, Phase 7).
   - **Email** through Gmail SMTP with an app password (Q1), behind one function, so another provider is a settings change.
   - **In-app** for everything.
2. **Who:** everyone with current access to the car: owner, managers and viewers (Q2). Each person can narrow it.
3. **Policy by tier** (Q5, `config/alerts/rules.yaml`):
   - **Stop safely:** push and email, always, ignoring quiet hours and the cap.
   - **Service soon:** push (not in the person's quiet hours, default 22:00–07:00 in their time zone) and email.
   - **Watch / Info:** in-app and the weekly report only.
   - **The cap:** at most 3 non-urgent pushes per person per car per day.
   - **Preferences** (`notification_prefs`) can raise or lower the push tier, set quiet hours, turn either channel off, and opt into the weekly email.
4. **No personal data in a push:** the title ("Service soon: Charging voltage at idle"), a fixed line, the alert id, the tier and a link. The app fetches the rest after login. Emails go only to the account's own address and name the car by its nickname, never the VIN.
5. **Every attempt is logged** in `notifications`: sent, failed or skipped, and why. It feeds the cap and an admin view. An unconfigured channel is "skipped", never an error. A push subscription the service reports gone (404 / 410) is deleted.
6. **Tests can't send:** the harness forces the VAPID private key and the SMTP password empty, so a real `.env` can never mail anyone from a test.

## Why

- **Web push + email cover phones and desktops for free;** SMS and WhatsApp cost money per message.
- **Quiet hours and the cap protect attention, so Stop safely is still noticed;** exempting Stop safely keeps safety first.
- **A payload with no personal data is safe even though it passes through Google, Mozilla or Apple** (and it's encrypted to the browser anyway).

## Consequences

- **The driver must have the app installed with notifications on.** There's no in-car buzzer in v1, and the UI must say so (PRD 5).
- **Gmail sends from a personal address and limits volume** (~500 a day). Fine for the MVP; for real users, move to a provider with a domain you own.
- **Changing the VAPID key pair means every browser must subscribe again.**
