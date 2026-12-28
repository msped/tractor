# Accounts and Access

Tractor has two kinds of user:

- **Reviewers** work on cases: they create cases, upload documents, review suggestions and generate disclosures.
- **Administrators** can do everything a reviewer can, and also look after the system: settings, exemption templates, custom recognizers, model training, retention and API keys.

Every signed-in user can see and work on every case. There are no per-team or per-case restrictions yet, so only give accounts to people who should see all of your cases. See [Who can do what](../security.md#who-can-do-what) for the full list.

## Managing accounts

Accounts are managed in the Django admin, at `/admin/` on your Tractor site. You need a superuser account to use it. The first one is created when Tractor is deployed (see [Create the first administrator](../running/deployment.md#7-create-the-first-administrator)).

### Adding a reviewer

1. In the Django admin, go to **Users → Add user**.
2. Enter a username and a password, and click **Save**.
3. Give the person their username and password. They sign in to Tractor on its login page.

If your organisation signs in with Microsoft, you don't need to add accounts: one is created the first time each person signs in with Microsoft.

### Making someone an administrator

1. In the Django admin, go to **Users** and open the person's account.
2. Under **Permissions**, tick **Staff status**.
3. Click **Save**. The person signs out of Tractor and back in to see the administrator pages.

**Staff status** makes someone a Tractor administrator. **Superuser status** also does, and in addition gives them the whole Django admin, including accounts and the audit log. Keep superusers to the few people who manage accounts.

### Removing access

Open the account in the Django admin, untick **Active** and click **Save**. The person can no longer sign in, and their name stays on everything they did.

Don't delete the account instead. Deleting it removes the person's name from the cases, exports and internal reviews they created and from their audit log entries, including every decision they made, and deletes the training documents they uploaded.

## The audit log

Superusers read the audit log in the Django admin, under **Audit log → Log entries**. It records changes, decisions, sign-ins, views and downloads, with who did each one and when. See [Audit log](../security.md#audit-log) for what it covers and what it doesn't.
