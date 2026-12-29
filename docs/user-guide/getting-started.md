# Getting Started

This guide will help you get started with Tractor as a reviewer. If you're an administrator, also see [Accounts and Access](accounts.md).

## Prerequisites

- **Browser**: Tractor should work on any modern browser (Chrome, Firefox, Edge, Safari)
- **Account**: You will need an account to access Tractor. Either:

  - An administrator creates an account for you, or
  - If your organisation uses Microsoft Entra ID, you will need to be granted permissions to the application in your tenant

## Logging In

Tractor supports two authentication methods:

### Username and Password

If an administrator has created an account for you, enter your username and password on the login page.

### Microsoft Entra ID (SSO)

If your organisation has configured Microsoft Entra ID integration, a "Sign in with Microsoft" option will appear on the login page. Click this to authenticate with your organisation's Microsoft account.

!!! note
    The Microsoft sign-in option only appears if it has been configured for your deployment.

## Creating Your First Case

To create your first case, click **+ New Case** in the sidebar on the left.

Enter the case details:

- **Case reference**: your organisation's reference for the case, up to 6 characters. Each case needs its own reference.
- **Data subject name**: the person the documents are about.
- **Data subject date of birth** (optional): used with the name to keep the data subject's own details visible, and to work out the retention date for a minor.

!!! tip
    Enter the date of birth whenever you know it, especially for a child: without it, the retention date is worked out as if they were an adult, so the case comes up for deletion too early. If you don't know it, leave it blank. Don't enter a placeholder such as 01/01/1800.

Click **Create Case** to open the new case's page.

## Adding Documents

After navigating to the cases page of the case you would like to add documents to, underneath the Case information you will see a section for the case documents.

To add a new document, click 'Add Document' on the top right of this section. A modal will open with two tabs:

### Upload File

Drag and drop files into the area, or click to open the file browser. Supported formats are DOCX and PDF.

Once files are selected they will appear below the drop area, where you can rename each file before it is saved. Click 'Upload' to submit — the modal will close and the document will appear under 'Case Documents' with the status of 'Processing'.

### When a document shows Error

If processing can't finish, the document shows **Error** with the reason underneath:

- **Processing took longer than the time limit.** Processing has a 30-minute limit, and several long documents at once can reach it.
- **No text could be read from this file.** For example, a scanned PDF with no text layer.
- **Processing stopped before it finished.** The server running it stopped, for example during a restart. The document shows this within about 35 minutes.
- **Processing failed.** Something else went wrong; the worker log has the details.

Click the re-submit button next to the document to process it again. Its earlier suggestions are removed first.

### Paste Text (Alpha)

!!! warning
    This feature is in alpha. Behaviour when pasting from certain systems may be unpredictable.

If you have text you want to analyse without a file, switch to the 'Paste Text' tab. Enter a document name, paste the content into the text area, and click 'Create'.

The content is processed through the same NER pipeline as uploaded documents. Note that **table formatting is not preserved** — if your source document contains tables, the text within them will be extracted as plain text only.

## Next Steps

Once you've created a case and uploaded documents, learn how to [redact documents](redaction.md).
