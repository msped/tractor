# Known Limitations

This page lists what Tractor doesn't do, or doesn't do yet, so you can decide whether it fits your work and plan around the gaps. Some are planned for later releases. Others are deliberate, and the page says so.

## Documents

- **Word (`.docx`) and PDF only.** Tractor doesn't accept older Word (`.doc`) files, emails (`.msg`), spreadsheets or images. Save them as `.docx` or PDF first. You can also paste text in directly.
- **No OCR.** A scanned PDF is a picture of each page, with no text for Tractor to read. It shows **Error** with *No text could be read from this file.* Run it through OCR software first, and check the result: Tractor can only redact the text the OCR produced.
- **Only the body of a Word document is read.** Tractor reads its paragraphs and tables. Headers, footers, footnotes, comments and images aren't read, so nothing in them is suggested, reviewed or included in the disclosure. Hidden text is skipped too. Check the original for anything the recipient is entitled to in those places.
- **A PDF's layout is rebuilt, but not its look.** Tractor finds a PDF's headings, paragraphs and tables, so they show as such in review and in the disclosure. Fonts, colours, shading and pictures aren't kept. A table is drawn with borders only if the PDF has lines both across and down it, so one with only a line under each row is drawn without any.
- **Only the body of a PDF is read.** As with Word, a PDF's page headers, footers and pictures aren't read. The disclosure gets its own header and footer from your [export settings](user-guide/settings.md#document-export-settings).
- **Labels without a colon aren't read as a table when there are no borders.** In a PDF, a block of labels and values with no ruling lines becomes a table when its labels end in a colon (*Author:* next to a name, *Report time:* next to a time). Without the colon, or when every row of a block with two labels to a row has a value missing, it can come through as separate lines instead. Nothing is lost, but a value may not sit beside its label in review. The same block with borders is read as a table.
- **Tables without borders can put a line in the wrong row when cells are centred.** In a PDF table with no ruling lines whose cells are centred in their rows, part of a tall cell can be read as part of the row above. Nothing is lost, but it can sit with the wrong row in review.
- **A PDF whose layout can't be read is processed as plain text.** This also happens when rebuilding the layout would lose any of the PDF's text, or when the PDF is over 200 pages (administrators can [change the limit](running/configuration.md#processing-and-training)). Its tables become lines of text, as they did before layout was rebuilt.
- **The disclosure is a new PDF, not an edited copy of the original.** Tractor builds it from the document's text with your [export settings](user-guide/settings.md#document-export-settings), so its layout and fonts differ from the original and it has no images. This is also why redacted text can't be recovered from it (see [Protecting what's disclosed](security.md#protecting-whats-disclosed)).
- **Paste Text is in alpha.** Tables in pasted text become plain text, and text pasted from some systems can behave unpredictably.
- **100 MB per file.**
- **English only.** The detection models are built and tested for English-language documents.

## Suggestions

- **Tractor misses things.** Its suggestions are a first pass. Someone must still read every page of every document.
- **The contextual AI needs a GPU.** Without one it takes minutes per document, so it's left off. The other detectors still run, but they find names, contact details, reference numbers and other recognisable items rather than passages that are sensitive only because of what they say.
- **A trained model learns your reviewers' habits.** Training learns from accepted redactions, mistakes included. A redaction that a reviewer missed teaches the model that the text is safe to disclose.
- **Training scores can't be compared between runs.** Each run is scored on a random fifth of the same redactions it learns from, so a higher score doesn't prove a better model. To compare models, score them on a [control set](user-guide/training.md#building-a-control-set). A new model isn't used until an administrator activates it.
- **Control set figures don't cover everything.** The trained model's figures cover Operational Data only, and leave out what other detectors find. The whole process's figures cover both types, but leave out the contextual AI. Neither includes what your reviewers find, and a small set gives rough figures.
- **Near-copies of a control document aren't kept out of training.** Tractor recognises a document only when its text is the same, apart from spacing and capital letters. An edited copy, or a PDF of the same document, isn't recognised, so a model could learn from it and score better than it should.
- **No model import.** A model trained on another Tractor installation can't be loaded through the app.

## Processing

- **30 minutes per document.** A document still processing after 30 minutes stops with *Processing took longer than the time limit.* This mostly affects long documents with the contextual AI on, when the GPU is slow or busy.
- **Processing pauses while a model trains.** Training runs on the CPU and took 33–45 minutes on a 32GB test server. Documents uploaded meanwhile wait and start automatically when it ends. Schedule training out of hours.
- **Training needs a lot of memory.** It peaked at 16–19GB of RAM in tests, and the peak grows as more documents are reviewed. See [Training and memory](running/operations.md#training-and-memory).

## Access and records

- **Access is flat.** Every signed-in user can see and change every case. Teams aren't modelled yet (see [ADR-0002](adr/0002-teams-not-modelled-yet.md)).
- **Deleting a case deletes its record.** A deleted case takes its audit history with it, including the record of the deletion. This is deliberate, so personal data doesn't outlive its retention period (see [ADR-0006](adr/0006-audit-history-goes-with-its-case.md)).
- **The audit log has no screen in the app.** Superusers read it in the Django admin.
- **Sign-outs aren't recorded.**
- **Accounts are managed in the Django admin.** There's no user management screen in the app. Accounts signing in through Microsoft Entra ID are created on first sign-in.

## Hosting

- **One server.** The supplied setup runs every service on one host with Docker Compose. Running Tractor across several hosts isn't documented or tested.
- **Backups are yours to run.** Tractor doesn't back up its database or files. See [Your responsibilities when you deploy](security.md#your-responsibilities-when-you-deploy).
