# Hermes - Gmail Integration

## Quick Start

### 1. Install Dependencies

```bash
cd c:\Users\Rahul\OneDrive\Documents\hermes
uv sync
```

### 2. Set Up Gmail OAuth

Follow the detailed guide in [GMAIL_SETUP.md](GMAIL_SETUP.md) to:

1. Create Google Cloud project
2. Enable Gmail API
3. Download `credentials.json`
4. Place it in project root

### 3. Run Hermes

```bash
uv run hermes
```

On first run, a browser will open for OAuth authentication. Grant read-only Gmail access.

## How It Works

Hermes now automatically:

1. **Fetches** unread emails from your Gmail
2. **Parses** HTML content to plain text
3. **Processes** each email through the crew:
   - **Zeus** - Filters and analyzes emails
   - **Athena** - Researches context
   - **Apollo** - Drafts responses
4. **Tracks** processed emails to avoid duplicates

## Features

- ✅ OAuth authentication (secure, no passwords)
- ✅ HTML email parsing
- ✅ Automatic email tracking
- ✅ Batch processing
- ✅ Error handling

## Files

- `credentials.json` - OAuth credentials (download from Google Cloud)
- `token.json` - Auto-generated OAuth token
- `last_processed_email.txt` - Tracks last processed email

**Important:** Add these to `.gitignore` - they contain sensitive data!

## Configuration

Edit `.env` to customize paths:

```bash
GMAIL_CREDENTIALS_PATH=credentials.json
GMAIL_TOKEN_PATH=token.json
```

## Troubleshooting

See [GMAIL_SETUP.md](GMAIL_SETUP.md) for detailed troubleshooting steps.

## What Changed

- **NEW**: `src/hermes/email_fetcher.py` - Gmail integration module
- **MODIFIED**: `src/hermes/main.py` - Now fetches from Gmail
- **MODIFIED**: `pyproject.toml` - Added Gmail dependencies
- **MODIFIED**: `.env` - Added OAuth configuration
