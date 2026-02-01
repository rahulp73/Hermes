# Re-authentication Required

After adding draft creation functionality, you need to re-authenticate to grant new permissions.

## Steps

1. **Delete the token file**:

   ```bash
   rm token.json
   ```

   Or manually delete: `c:\Users\Rahul\OneDrive\Documents\hermes\token.json`

2. **Run Hermes**:

   ```bash
   crewai run
   ```

3. **Grant Permissions**:
   - Browser will open automatically
   - Sign in to your Google account
   - You'll see a new permission request for "Compose emails"
   - Click "Allow" to grant both read and compose permissions

4. **Done!**
   - New `token.json` will be created
   - Apollo can now create drafts in Gmail

## What Changed

- **Old permission**: Read-only access to Gmail
- **New permission**: Read + Compose (create drafts)

## Verification

After re-authentication:

1. Send yourself a test email
2. Run `crewai run`
3. Check your Gmail Drafts folder
4. You should see the draft created by Apollo!
