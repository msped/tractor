# Retention Review

The Retention Review page shows administrators the disclosed cases that are approaching or have passed their retention date, and lets them delete the ones that have reached it when automatic deletion is disabled. Cases that were never disclosed aren't listed: they are deleted from their own page.

## How retention dates work

Every case has a retention date calculated automatically when the case is created:

- **Adult data subjects** — retention date is `CASE_RETENTION_YEARS` years after the case creation date (default: 6 years).
- **Minor data subjects** — retention date is the data subject's 18th birthday plus `CASE_RETENTION_YEARS` years.

The date can be changed in the case's settings. Any signed-in user can change it until the case's first disclosure package starts generating, even if the case is Completed, Closed or Withdrawn. After that only an administrator can, either while the case is under review or through the API, because a disclosed case that is Completed, Closed or Withdrawn can't be edited on its page.

A case can't be disclosed for the first time if its retention date is today or earlier, because it could then be deleted straight away. **Generate Disclosure Package** is refused with a message giving the date. Correct it in the case's settings, then generate the package again. This doesn't apply to a case that has already been disclosed, so an internal review can still be completed after the retention date has passed.

Once a case passes its retention date it is either deleted automatically (if `AUTO_CASE_DELETION_ENABLED=true`) or, if it was disclosed, listed on the Retention Review page for manual action.

## Automatic vs manual deletion

| Mode | How to enable | What happens |
|------|--------------|--------------|
| **Automatic** | `AUTO_CASE_DELETION_ENABLED=true` (default) | A scheduled task runs daily and permanently deletes all cases whose retention date has passed. No manual action is required. |
| **Manual** | `AUTO_CASE_DELETION_ENABLED=false` | No automatic deletion occurs. Administrators must use the Retention Review page to delete overdue cases that were disclosed. Overdue cases that were never disclosed have to be found and deleted from their own pages. |

The current mode is shown on the **Settings** page under the **Auto Case Deletion** card.

## Accessing the Retention Review page

Click **Retention Review** in the sidebar. This item is only visible to administrators.

## Understanding the table

The page shows two groups of disclosed cases, combined and sorted by retention date (earliest first):

| Group | Description |
|-------|-------------|
| **Overdue** | Cases whose retention date has already passed. |
| **Upcoming** | Cases whose retention date falls within the next `RETENTION_WARNING_DAYS` days (default: 30). |

If neither group contains any cases, the message "No cases require review." is shown.

### Columns

By default the table shows all available columns. Click the **column chooser** icon (top-left of the table) to hide columns you do not need:

| Column | Description |
|--------|-------------|
| Case reference | The unique reference assigned when the case was created. |
| Name | The data subject's name. |
| Date of birth | The data subject's date of birth, used to calculate retention for minors. |
| Retention date | The date on or after which the case is eligible for deletion. |
| Created date | When the case was first created. |
| Case outcome | The current status of the case (e.g. Completed, Closed). |

## Reviewing a case before deleting

Click the **open in new tab** icon on any row to open the case in a new browser tab. Review the case and its documents before deciding whether to delete it.

## Deleting cases

!!! warning
    Deletion is permanent and cannot be undone. All documents, redactions, and exports associated with a case are removed when it is deleted.

    The case's audit history is deleted too: every audit log entry about the case and its records, including who viewed or downloaded them. Nothing records that the case was deleted or who deleted it. See [ADR-0006](../adr/0006-audit-history-goes-with-its-case.md).

### What can be deleted

| Case | From its own page | From the Retention Review page |
|------|-------------------|--------------------------------|
| Disclosed, before its retention date | No | No |
| Disclosed, on or after its retention date | Yes | Yes |
| Never disclosed, with documents | No: delete its documents first | Not listed |
| Never disclosed, without documents | Yes | Not listed |

A case counts as disclosed once it has been exported. Its status makes no difference, so a disclosed case that is under review is still kept until its retention date.

Automatic deletion only takes cases whose retention date has passed, and deletes them whether or not they were disclosed or have documents.

### Delete a case from its own page

Any signed-in user can do this. Open the case, click the **settings** icon on **Case Details**, then **Delete Case**, and confirm the prompt. If the case can't be deleted, the button is disabled and the reason is shown above it.

A case that is Completed, Closed or Withdrawn can't be edited, except for the retention date of one that was never disclosed. You can also still delete that case's documents and then the case. If it was disclosed, the settings icon is disabled, and an administrator deletes it from the Retention Review page once it reaches its retention date.

### Delete a single case

Click the **delete** icon on the case's row, then confirm the prompt.

### Delete multiple cases

1. Check the checkbox on each row you want to delete. Use the header checkbox to select every case that has reached its retention date. The others can't be selected.
2. Click **Delete selected (N)** in the toolbar above the table.
3. Confirm the prompt.

A success notification confirms how many cases were deleted. The table refreshes automatically to reflect the changes.
