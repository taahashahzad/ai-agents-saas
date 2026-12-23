# Release checks

Run these checks on staging with the same configuration as production. Keep secrets in the hosting provider's environment settings.

## Backend

From `backend`, upgrade pip, install `requirements.txt`, then run `python -m pip check` and `python -m scripts.check_release`. The second command checks configuration locally and exits with code 1 on blocking errors. Review warnings separately. It does not authenticate with providers.

- Set `APP_ENV=production` and `LOG_LEVEL=INFO`. Production startup requires explicit comma-separated HTTPS frontend origins in `CORS_ORIGINS` without paths or trailing slashes, and a stable random `WIDGET_RATE_LIMIT_SECRET` of at least 32 characters.
- Mount the Firebase service account at `FIREBASE_CREDENTIALS_PATH` or configure Application Default Credentials. Confirm the project matches the frontend. Verify Firestore rules prevent unauthorized direct access. Production checks revoked tokens and requires verified email for invitations.
- Confirm R2, OpenAI and Qdrant settings. Use HTTPS or an isolated private network for internal services. Set `EVOLUTION_WEBHOOK_BASE_URL` to the public HTTPS backend origin. Confirm Render can reach `EVOLUTION_API_URL`.
- Keep `BILLING_ENFORCE_LIMITS=true`. Test checkout, webhook delivery and cancellation in Polar sandbox. For real payments set `POLAR_MODE=live` together with live product IDs, access token and the signing secret for the live webhook endpoint. Verify each plan and billing interval.

## Frontend

From `frontend`, use Node 24.24.0 and run `npm ci`, `npm test`, `npm audit` and `npm run build`. Set `VITE_API_BASE_URL` to the public HTTPS backend origin before building. Omit `/api/v1`. All VITE-prefixed settings are public. Rebuild after changing them.

## Before opening registration

Use separate staging accounts to check login, email verification, invitations and account isolation. Confirm a free account cannot add a second business or WhatsApp connection. Verify Other businesses answer from uploaded knowledge without taking actions. Check clinic and restaurant workflows separately. Inspect the browser console and confirm webhook deliveries reach staging.
