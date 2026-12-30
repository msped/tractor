# Model Training

Tractor can train its own model (SpanCat) to recognise your organisation's **Operational Data**: reference numbers, case IDs and other identifiers in the formats your documents use. Training is for administrators, on the **Model Management** page in the sidebar.

## What the model learns from

There are two ways to train, and each learns from a different source:

| | Learns from | Started from |
|---|---|---|
| **Scheduled training** | Operational Data your reviewers accepted in completed documents | The schedule you set |
| **Manual training** | Every training document you've uploaded | **Go to Manual Training** |

- **Accepted redactions.** Only Operational Data a reviewer accepted counts. Third-Party PII is left out, because most of it starts as another detector's suggestions and the model would learn that detector's mistakes. Also left out: Data Subject Information, decisions made by auto-accept mode, and anything withheld under an exemption template whose **Trains model** switch is off (see [Exemption Templates](settings.md#exemption-templates)).
- **Training documents** are Word files with the text to learn highlighted: **bright green** for third-party information and **turquoise** for Operational Data. Highlights in body text and in table cells both count.

The model learns from what reviewers accept, mistakes included. Text a reviewer left unredacted teaches it that the text is safe to disclose.

A run needs at least 75 examples, or it stops without producing a model.

Each run trains a new model from scratch. It doesn't build on an earlier model, so a model only knows what its own run learned from.

## When training runs

Training takes a while and uses a lot of memory: 33–45 minutes on a 32GB test server. While it runs, **document processing pauses**. Documents uploaded or re-submitted meanwhile show **Waiting for training** and start automatically when it finishes. Exports keep working. So schedule training out of hours, and avoid starting a manual run while people are working.

A banner at the top of the Model Management page shows while training is running. Click **Stop training** to stop it: the run finishes its current step and no model is saved.

## Scheduled training

1. On the **Model Management** page, click **Schedule Training**.
2. Choose a **Frequency** (weekly, monthly, quarterly or yearly) and the **First Run Time**.
3. Click **Create**.

There's one schedule at a time. To change it, delete it and create a new one.

## Manual training

1. On the **Model Management** page, click **Go to Manual Training**.
2. Upload one or more training documents (`.docx`) with **Upload Training Document**.
3. Click **Run Training on … Unprocessed Document(s)**.

The button needs at least one document that hasn't been trained on yet. Each run then learns from every training document, old and new, so earlier documents keep counting. You only upload new documents: don't upload one again, because a second copy counts twice. To stop a document being used, delete it.

## Checking a run

**Training Run History** on the Model Management page lists every run, with its status, its source, and for a successful run the model it produced and its scores: precision, recall and F1. For a run that didn't succeed, hover over the info icon next to its status to see why. Open a run to see when it started and finished, the reason if it didn't succeed, and the documents it used. A run that didn't succeed still lists the documents it collected before it ended.

Each run has one of these statuses:

| Status | Meaning |
| --- | --- |
| **Running** | The run is in progress. |
| **Succeeded** | The run produced a model. Activate it to use it. |
| **Skipped** | The run found fewer than 75 examples to learn from, so it didn't train. The reason shows how many it found. |
| **Stopped** | Someone stopped the run. No model was saved. |
| **Failed** | Something went wrong. The reason says what, for example running out of memory or disk space. Whoever runs your server can find the full error in the worker log. |
| **Abandoned** | The run stopped responding, usually because the server ran out of memory. It shows within about 20 minutes of the run stopping. Whoever runs your server can check the worker log and the server's memory. |

A run that didn't succeed has no model or scores, and the model you had active stays active. If you have the Model Management page open when a run fails, a message tells you why.

Each run scores itself on a random fifth of its own examples, so scores from different runs aren't measured on the same documents. A higher score doesn't prove a better model. To compare models, [build a control set](#building-a-control-set).

## Building a control set

A control set is a fixed group of documents with every correct redaction highlighted, which no model is ever trained on. It gives you the same answers to check every model against.

**Choose the documents:**

- Aim for 20 to 30. Cover the kinds of document you handle most, with short reference numbers, long passages and tables.
- Include a few with nothing to redact, to show whether a model marks text it should leave alone.
- Use documents that are different from your training documents. Ones that share their layout and wording make every model look better than it is.

**Add them:**

1. Highlight each document in Word (`.docx`): **turquoise** for Operational Data and **bright green** for third-party information, the same as a training document. Highlight everything that should be redacted and nothing else.
2. Ask someone else to check the highlights. A wrong one makes every model's figures wrong.
3. On the **Model Management** page, click **Go to Control Set**, then upload the files. A file that can't be read is refused, with the reason.
4. Check the number of highlights in the list is what you expect. A document marked **No highlights** is fine if nothing in it should be redacted.

To change a control document, delete it and upload the new version.

### Using real documents

Made-up documents are the safest choice, because a control document isn't part of a case:

- It has no retention date, so Tractor keeps it, and any personal data in it, until an administrator deletes it.
- Every administrator can download the original file.

If you do use real documents, take out personal data the test doesn't need, check that your organisation allows this use, and set a date to review or delete them. A deleted document's name stays in the figures of models scored on it, so don't put personal data in file names.

### Keeping control documents out of training

A model does well on documents it has learned from, so scoring it on one would make it look better than it is. Tractor keeps the two apart:

- A control document is refused if it was uploaded as a training document, or if a training run has already used it from a case.
- A training document is refused if it's in the control set.
- Every training run leaves out any training document or case document that's in the control set.

Tractor compares the text, ignoring spacing and capital letters. It can't recognise an edited copy, or a PDF of the same document, so keep those out of training yourself. It also can't tell that a model learned from a training document that has since been deleted.

## Scoring a model

Once there's a control set, the models list shows how each model does on it, in place of precision, recall and F1. Each new model is scored automatically after its training run. For models from before then, click **Score** next to one, or **Score all** to score every model without up-to-date figures, one after another. Scoring runs in the background, and the figures appear when it finishes.

| Figure | What it tells you |
| --- | --- |
| **Missed** | How much of the highlighted Operational Data the model didn't mark. |
| **Highlights missed** | How many of the highlights it marked nothing in. This shows missed reference numbers that a long passage would otherwise hide. |
| **Wrongly marked** | How much of what it marked isn't highlighted as Operational Data. This is extra work for reviewers. |

Lower is better for all three. Only letters and digits are counted, so spaces and punctuation at the edge of a highlight make no difference.

- **The figures don't tell you how accurate Tractor is.** They describe the trained model on its own. Another detector or a reviewer may still find a highlight it missed. Use the figures to compare one model with another.
- **They cover Operational Data only.** Other detectors find third-party information. If the model marks third-party information as Operational Data, that counts as wrongly marked.
- **A small set gives rough figures.** With 20 or 30 documents, a difference of a few highlights may not mean much.

To see which documents a model struggles with, click the list icon in its row. It shows the three figures for each control document, those with the most missed first.

The **Score** button goes once a model has up-to-date figures, because scoring it again would give the same ones.

**Out of date** means the control set has changed since the model was scored. Click **Score again**, or **Score all**, before comparing it with other models. **Scoring failed** has an info icon that says why. A model can't be scored while a training run is in progress.

## Using a new model

A new model isn't used until you activate it.

1. In the models list on the Model Management page, find the new model. If there's a control set, compare its figures with the active model's.
2. Click **Set Active**. The previous model stops being used.

If there's a control set, Tractor compares the two models first. It asks you to confirm when the new model is worse on any of the three figures, however small the difference, or when the two can't be compared because one has no up-to-date score. The message shows both models' figures and marks the ones that are worse. It's a warning, not a block: click **Activate anyway** to go ahead.

Documents uploaded from then on use the new model. Documents already processed aren't processed again.

A model from scheduled training learns only from accepted Operational Data, not from your training documents. If your active model was trained on training documents, activating a scheduled model in its place loses everything those documents taught it, including which text is third-party information. If you only want models trained on training documents, don't create a schedule.

A model can be deleted only if it has never processed a document.
