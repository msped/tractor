# Models are compared by how much text they got right, running SpanCat on its own

Each training run scores itself on a random fifth of its own examples, so two runs are never measured on the same documents. The control set gives every model the same documents, with the correct redactions highlighted. This records how a model is scored on them.

Text is counted, not exact spans. Precision, recall and F1 on exact spans treat a redaction one word too long as a miss and a mistake, though the text was withheld. Training needs exact spans, but an administrator choosing a model needs to know how much would be missed and how much extra a reviewer would have to undo. So a highlight counts as found as far as the model marked it. Only letters and digits count, because where a highlight's surrounding spaces and punctuation fall is an accident of highlighting.

That gives two shares: how much highlighted text was **missed**, and how much marked text was **marked unnecessarily**. On their own they would let one long passage outweigh dozens of short reference numbers, each of which matters as much. So the number of **highlights missed**, where the model marked nothing at all, is shown beside them. Combining the three into one score was rejected: missing a redaction and marking too much have different costs, and how to weigh them is the organisation's decision.

SpanCat runs alone. It is the only detector that changes between one trained model and the next, so running the others too would hide differences between models, and with the contextual AI on it would make scoring slow and less repeatable. The price is that the figures don't say how accurate Tractor is as a whole: text a model misses may still be found by another detector. The documentation has to say so wherever the figures are explained. [ADR-0009](0009-whole-process-scored-beside-the-trained-model.md) adds a second set of figures for the whole process, and leaves these as they are.

Only Operational Data is scored, because finding it is SpanCat's only job. Third-party highlights in training documents are there for contrast, and other detectors find third-party information. Third-party information it marks as Operational Data counts as marked unnecessarily.

A score is tied to a fingerprint of the control set it was made on. When the set changes, earlier scores are shown as out of date rather than removed, and scores are only comparable when both are current.

Activating a model that is worse on any figure, or that can't be compared with the active one, asks for confirmation and never blocks. Blocking was rejected because the control set is small and made by people: a few highlights either way may mean nothing, and an organisation may have good reason to accept more unnecessary marks for fewer misses. No threshold is applied for the same reason. Choosing one would hide small drops, so every drop is shown with the number of documents and highlights behind it.
