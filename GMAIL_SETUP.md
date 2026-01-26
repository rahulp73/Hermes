# Gmail OAuth Setup Guide

This guide will help you set up Google Cloud OAuth credentials for the Hermes Gmail integration.

## Prerequisites

- Google account with Gmail access
- Access to Google Cloud Console

## Step-by-Step Setup

### 1. Create Google Cloud Project

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Click on the project dropdown at the top
3. Click **"New Project"**
4. Enter project name (e.g., "Hermes Email Assistant")
5. Click **"Create"**

### 2. Enable Gmail API

1. In the Google Cloud Console, select your project
2. Go to **"APIs & Services"** → **"Library"**
3. Search for **"Gmail API"**
4. Click on it and press **"Enable"**

### 3. Configure OAuth Consent Screen

1. Go to **"APIs & Services"** → **"OAuth consent screen"**
2. Select **"External"** user type (unless you have a Google Workspace)
3. Click **"Create"**
4. Fill in the required fields:
   - App name: `Hermes Email Assistant`
   - User support email: Your email
   - Developer contact: Your email
5. Click **"Save and Continue"**
6. Skip the "Scopes" section (click **"Save and Continue"**)
7. Add your email as a test user
8. Click **"Save and Continue"**

### 4. Create OAuth Credentials

1. Go to **"APIs & Services"** → **"Credentials"**
2. Click **"Create Credentials"** → **"OAuth client ID"**
3. Select **"Desktop app"** as application type
4. Name it: `Hermes Desktop Client`
5. Click **"Create"**
6. Click **"Download JSON"** on the popup

### 5. Configure Hermes

1. Rename the downloaded file to `credentials.json`
2. Move it to your Hermes project directory:
   ```
   c:\Users\Rahul\OneDrive\Documents\hermes\credentials.json
   ```

### 6. First Run

1. Open terminal in the Hermes directory
2. Run the application:
   ```bash
   uv run hermes
   ```
3. A browser window will open asking you to sign in to Google
4. Select your Google account
5. Click **"Continue"** on the warning (this is your own app)
6. Grant permission to read Gmail
7. The browser will show "The authentication flow has completed"
8. Return to the terminal - the app should now be fetching emails!

## Files Created

After successful authentication, you'll see:

- `credentials.json` - Your OAuth client credentials (keep private!)
- `token.json` - Cached OAuth token (auto-generated, keep private!)
- `last_processed_email.txt` - Tracks last processed email ID

## Security Notes

> [!WARNING]
> **Keep These Files Private**
>
> - `credentials.json` - Contains your OAuth client secret
> - `token.json` - Contains your access token
>
> Do NOT commit these files to version control!

Add to `.gitignore`:

```
credentials.json
token.json
last_processed_email.txt
```

## Troubleshooting

### "credentials.json not found"

- Make sure you downloaded the OAuth credentials
- Verify the file is named exactly `credentials.json`
- Check it's in the project root directory

### "Access blocked: This app's request is invalid"

- Make sure you enabled the Gmail API
- Verify OAuth consent screen is configured
- Add yourself as a test user

### "Token has been expired or revoked"

- Delete `token.json`
- Run the app again to re-authenticate

## Permissions

The app requests **read-only** access to your Gmail:

- `https://www.googleapis.com/auth/gmail.readonly`

This means it can:

- ✅ Read your emails
- ❌ Send emails
- ❌ Delete emails
- ❌ Modify emails

## Next Steps

Once setup is complete:

1. Send yourself a test email
2. Run `uv run hermes`
3. Watch it fetch and process your email!
