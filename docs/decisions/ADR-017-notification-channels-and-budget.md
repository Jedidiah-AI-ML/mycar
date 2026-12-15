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
   - **Email** through **Resend's HTTPS API** (changed 2026-12-15 from Gmail SMTP, Q1), behind one function; Gmail SMTP stays as a fallback (`EMAIL_PROVIDER`). See "Amendment" below.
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
6. **Tests can't send:** the harness forces the VAPID private key, the SMTP password and the Resend key empty, so a real `.env` can never mail anyone from a test.

## Why

- **Web push + email cover phones and desktops for free;** SMS and WhatsApp cost money per message.
- **Quiet hours and the cap protect attention, so Stop safely is still noticed;** exempting Stop safely keeps safety first.
- **A payload with no personal data is safe even though it passes through Google, Mozilla or Apple** (and it's encrypted to the browser anyway).

## Consequences

- **The driver must have the app installed with notifications on.** There's no in-car buzzer in v1, and the UI must say so (PRD 5).
- **Resend without a domain only sends to the Resend account's own address**, from `onboarding@resend.dev`. Fine while Wisdom is the only user; **before other users get email, verify a domain in Resend** and set `EMAIL_FROM` to it. Free tier: 3,000 a month, 100 a day.
- **Changing the VAPID key pair means every browser must subscribe again.**

## Amendment (2026-12-15): Resend instead of Gmail SMTP

Gmail kept rejecting the app password during the live test ("Username and Password not accepted"), and SMTP ports are often blocked: port 587 is blocked on Wisdom's network, and cloud hosts such as Railway may block outbound SMTP. Resend sends over ordinary HTTPS with an API key, so neither problem applies. It's free at this volume, so **no new bill**. Gmail SMTP stays in the code (`EMAIL_PROVIDER=smtp`, ports 587 or 465).
