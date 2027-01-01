# Processing

The **Processing** page shows what Tractor is doing with documents across every case: what's being processed now, what's waiting, and how each document's latest run ended. Use it to see whether processing is backed up, stuck or failing without opening cases one at a time.

Click **Processing** in the sidebar. Only administrators can see it.

The page is for looking only. To cancel or re-submit a document, click its case reference and do it there.

## Now

Documents being processed or waiting to be. While there are any, the page updates itself every few seconds.

| Status | Meaning |
| --- | --- |
| **Running** | Tractor is processing the document. |
| **Queued** | The document is waiting its turn. It starts when a running document finishes. |
| **Waiting for training** | A training run is in progress. The document starts automatically when it ends. See [When training runs](training.md#when-training-runs). |

- **Wait** is how long the document waited before it started, or has waited so far.
- **Running for** is how long it's been running.

Many queued documents with a long wait means the queue is long. One document running much longer than the others is a slow document. Processing has a 30-minute limit, so a document that's stuck ends in **Error** by itself, within about 40 minutes of starting.

When nothing is in progress the page stops updating. Refresh it, or go to another tab and back, to see new documents.

## Finished

Documents whose latest run has ended, newest first.

| Status | Meaning |
| --- | --- |
| **Finished** | Processing worked. The document may or may not have been reviewed: open its case to see. |
| **Error** | Processing couldn't finish. The reason is under the document's name. |

- **Wait** is how long the document waited before it started. It includes any time held for a training run.
- **Time taken** is how long processing took.

A dash (—) means the time isn't known. Documents processed before Tractor recorded waits have no wait, and a document whose processing was interrupted has no time taken, because Tractor doesn't know when it stopped.

Only a document's latest run is listed. Re-submitting it moves it back to **Now**. Cancelled documents aren't listed, nor are those processed before Tractor recorded finish times. When a document or its case is deleted, it goes from this page too.

A finished document can have a warning under its name. Part of its processing failed, and whoever reviews it sees the same warning. See [When Part of the Processing Failed](redaction.md#when-part-of-the-processing-failed). If several documents say the trained model couldn't be loaded, ask whoever runs your server to find the reason in the worker log, or activate another model on the Model Management page. If several say the contextual AI didn't check them, the contextual AI may be stopped or overloaded.

## What to do about a failure

Click **Errors** to list only the failures, then click a case reference to open the case. The re-submit button there processes the document again.

| Reason | What to do |
| --- | --- |
| **Processing took longer than the time limit.** | Re-submit it when less is being processed. If it happens again, the document may be too long: split it and upload the parts. |
| **No text could be read from this file.** | Re-submitting won't help. The file is probably a scan with no text in it: upload a version with text. |
| **Processing stopped before it finished.** | The server restarted or ran out of memory. Re-submit it. If it keeps happening, ask whoever runs your server to check its memory. |
| **Processing failed.** | Re-submit it. If it fails again, ask whoever runs your server to find the full error in the worker log. |

A document in a case that's completed, closed or withdrawn can't be re-submitted.
