# Detection Pipeline

This page covers how Tractor finds what to suggest in a document's text: the detectors, the span rules, deduplication, and deciding whose information each span is. For how the text is extracted and the task that runs all this, see [Document Processing](processing.md).

## Detectors

Every document runs through four detectors. Presidio runs twice, once for administrators' custom recognizers and once for its built-in ones, so there are five stages. Their results are combined by [deduplication](#deduplication).

### SpanCat (trained model)

A custom SpanCat (span categorisation) model, trained by Tractor (see [Model Training](training.md)). Its job is to find **OPERATIONAL** text: reference numbers, case IDs and other organisation-specific operational markings, learned from accepted Operational Data redactions in cases and from training documents.

It also has a **THIRD_PARTY** label, for contrast: a model trained on OPERATIONAL alone learned to mark nothing. That label is learned only from highlights in training documents, and in practice trained models rarely if ever use it. Accepted Third-Party PII redactions from cases are left out, so SpanCat doesn't learn and reinforce GLiNER's mistakes. Third-party information is left to the detectors below.

SpanCat is loaded as a singleton (`SpanCatModelManager`) and has the second-highest priority in deduplication, after custom recognizers. Until a model is trained and activated, this stage is skipped. Trained models are stored in `nlp_models/`.

Long documents run through SpanCat in pieces (`detection/extractors/spancat_extractor.py`). The ngram suggester proposes every span up to the ceiling, so memory grows with the length of what the model is given. A 97k-character document needed 12.4GB of GPU memory in one call. The document is tokenised once and divided into windows of 1,500 tokens. Each piece is its window, plus 64 tokens of context before it, and the ceiling plus 64 tokens after it. A span belongs to the piece its first token falls in. A span's score depends only on its own tokens and the encoder's four tokens of context either side, so the pieces give exactly the spans a whole-document run would. The spans are put back in the order a whole-document run lists them, all one-token spans first, then two-token spans, and so on. Deduplication keeps the first of two overlapping SpanCat spans, so that order decides which one wins. Pieces run one at a time, because batching them through `nlp.pipe` would bring back the whole document's peak.

### GLiNER (zero-shot NER)

[GLiNER](https://github.com/urchade/GLiNER) is a zero-shot named-entity model, downloaded from HuggingFace by the `download_models` management command. It finds **THIRD_PARTY** entities: person names, organisations, locations, dates of birth and addresses.

GLiNER is loaded as a singleton (`GLiNERModelManager`). The model is set by `GLINER_MODEL`, as its HuggingFace identifier (default `urchade/gliner_medium-v2.1`). `detection/loader.py` maps it to a local directory (`nlp_models/urchade_gliner_medium_v2_1/`) and loads it with `local_files_only=True` when present, downloading only when it's missing. GLiNER has no `Model` row, so any clean-up keyed on `Model.path` must leave it alone. Long texts are chunked to stay within the model's limit of about 1,500 characters per chunk.

### Presidio (patterns)

[Microsoft Presidio](https://microsoft.github.io/presidio/) matches patterns and checksums. Its built-in recognizers run as two analyzers:

**THIRD_PARTY analyzer:**

| Recognizer                        | Entities detected                   |
|-----------------------------------|-------------------------------------|
| Built-in (spaCy `en_core_web_sm`) | Phone numbers, email addresses, NHS numbers |
| Pattern                           | UK postcodes                        |
| Pattern                           | National Insurance numbers          |
| Pattern                           | Person names in record layouts: `SURNAME, Forename`, `SURNAME, FORENAME`, `SURNAME, I.` and names after a title (`Mr Alan Turing`) |

The name patterns need a structural marker, such as a comma, a full stop or a title. A bare `Forename Surname` can't be told apart from ordinary capitalised text by pattern alone, so it's left to the NER models. Presidio compiles patterns case-insensitively by default, and capitalisation is the whole signal here, so these patterns turn that off with `(?-i:…)`.

**OPERATIONAL analyzer:**

| Recognizer | Entities detected                            |
|------------|----------------------------------------------|
| Pattern    | Crime reference numbers (e.g. `42/12345/24`) |
| Pattern    | Collar numbers (e.g. `PC 1234`)              |

Analyzer engines are built lazily inside an immutable `PresidioSnapshot` (`detection/extractors/presidio_provider.py`). Each document acquires one snapshot through `PresidioEngineProvider.get_instance().acquire_snapshot()`. It fingerprints the custom-recognizer tables with a content hash and swaps in a fresh snapshot whenever they've changed, in every process, with no signals involved.

#### Custom recognizers

Organisation-specific patterns are added on the Settings page (**Custom Recognizers** card). Each `CustomRecognizer` has an entity label and one or more detection methods:

- **Pattern**: a regex with a confidence score, validated against Presidio's scoring rules.
- **Deny list**: a list of strings matched exactly, such as known case codes.

They're stored in the `CustomRecognizer`, `CustomPattern` and `CustomDenyListItem` models in the `detection` app, and managed through `/api/model-management/custom-recognizers`. Because each document's snapshot is fingerprinted by content, any edit, including a bulk update that bypasses `save()`, takes effect on the next document processed, in both the web and worker processes, with no restart.

### Gemma (contextual AI)

[Gemma](https://ollama.com/library/gemma4) (`gemma4:e4b` by default; see [Choosing a model](../running/configuration.md#choosing-a-model)) is a language model served by [Ollama](https://ollama.com/) on the same host. Unlike the other detectors, it doesn't match patterns or use trained NER: it reads the text and judges what should be withheld, guided by the system prompt.

The prompt is set on the Settings page (**Contextual AI Prompt** card) and stored in the `LLMPromptSettings` singleton. A change takes effect on the next document processed.

Gemma's spans have `source=LLM` and show in the review sidebar with an **AI (Contextual)** badge. It has the lowest priority in deduplication, and its Operational Data fills the text the other detectors leave uncovered instead of being dropped on any overlap: see step 5 of [Deduplication](#deduplication) and [ADR-0005](../adr/0005-gemma-fills-gaps.md).

The stage is optional: with `OLLAMA_ENABLED=False` it's skipped, and processing continues with the other detectors if Ollama is unavailable.

Large documents are split into overlapping chunks (`OLLAMA_CHUNK_SIZE` / `OLLAMA_CHUNK_OVERLAP`), and character offsets are corrected before the results are merged.

Ollama answers `OLLAMA_NUM_PARALLEL` requests at a time (1 by default) and queues the rest, so the workers take turns rather than queueing inside it. Before each chunk, a worker takes one of `OLLAMA_MAX_CONCURRENT` Postgres advisory locks, sends the chunk while holding it, and releases it once the reply is in. If none is free, it waits in Postgres's lock queue (`pg_advisory_lock` under a 5-second `lock_timeout`, then checks for a cancel and queues again). Postgres hands a released lock to a request already waiting and puts new requests behind those, so a worker that has just sent a chunk can't take the lock straight back: documents processing at once take turns chunk by chunk. Polling with `pg_try_advisory_lock` was tried first, and the worker that had just released won nearly every time, so one document held Ollama for its whole run. The read timeout (`OLLAMA_TIMEOUT`) therefore covers only Gemma's own work. An advisory lock locks no table or row, and a crashed worker's lock is released with its connection. Because turns go chunk by chunk, no wait lasts longer than a few chunks whatever the document sizes. A cancelled run stops waiting within 5 seconds.

## Span rules

Some fields of a record can be disclosed only when the data subject holds a particular role on it (see `GLOSSARY.md`). `ExtractionPipeline` takes an optional list of span rules, which run on every detector's output **before** deduplication. A rule can drop detector spans and add spans of its own, which outrank every detector. `build_default_pipeline` attaches one rule, the occurrence-report rule in `detection/span_rules.py`, built for the case's data subject.

The rule logic is generic. The occurrence-report wording is declarative rule data (`OCCURRENCE_REPORT`): the `Involved persons:` section heading, the role `Person reporting`, and the field labels `Reported time:`, `Summary:` and `Original Incident Report:`.

- **Recognition.** A document with no `Involved persons:` section isn't an occurrence report, so the rule does nothing. With one section the rule runs. With two or more, the document holds several records and the role is unknown.
- **Reading the role.** Each line in the section is a person entry: a name, optional bracketed codes, then ` / `-separated roles and details. A part containing a colon (`DOB: ...`) is a detail, and one part can combine roles with semicolons (`Person reporting; Victim`). The date of birth is read with the identity matcher's own date formats (`parse_dob` in `cases/identity.py`), so long-form dates such as `2 January 1960` count. The name and date of birth go through the identity matcher, and only an unambiguous match counts as the data subject; a partial name with a matching date of birth is a match. A date of birth on or before 1 January 1900 is a source system's placeholder for "not known" (`01/01/1800`), so the matcher ignores it and goes by the name alone. The data subject holds the role if it's among the roles on every matching line. No matching line, an ambiguous match, a line with no role, or matching lines that disagree all give an unknown role. A line whose date of birth is present but unreadable gives an unknown role whenever its name matches the data subject at all, so a name alone never confirms them.
- **Field extent.** A field starts at its label at the beginning of a line. It runs to just before the next label line or blank line, so a value that wraps onto following lines is included. A label line starts with a capitalised word, has at most four words before the colon, and has whitespace or the end of the line after it (`Officer in charge:`). So a wrapped value line such as `advised as follows: the matter…` stays part of the value, as does a label that appears mid-line (`Closure Summary:`).
- **Edge-crossing spans.** In both branches below, a detector span that crosses a field's edge is first trimmed to its part outside the field, with one piece on each side it reaches out of, and surrounding whitespace dropped. So neither branch's decision spills onto the text around the field.
- **The data subject is the reporting person.** From every detector's output, the rule drops each span within a field that either reaches into its label or covers its whole value. Spans strictly inside the value are kept. Because this happens before deduplication, a third party named in the summary by a lower-priority detector still wins once SpanCat's whole-line span is gone. No redaction row records the disclosure.
- **Not the reporting person, or unknown.** The rule adds one `THIRD_PARTY` span per field, covering label and value, with entity type `ROLE_DEPENDENT_FIELD`. That type is outside the attribution whitelist, so [attribution](#whose-information-it-is) never reattributes it, and it becomes a pending Third-Party PII suggestion with no rationale.

Configurable per-instance rules, and per-team rules once teams exist, are the intended future. See [ADR-0001](../adr/0001-role-dependent-fields-as-committed-rule-data.md) and [ADR-0002](../adr/0002-teams-not-modelled-yet.md).

## Deduplication

Overlapping spans are combined in this priority order:

1. Custom recognizer results are kept in full: administrators' patterns always win.
2. SpanCat results are added where they don't overlap custom recognizer spans, with one exception. If a SpanCat span **strictly contains** a custom recognizer span of the same label (SpanCat gives "OIC / HUGHES, R. #0723222" where the custom pattern caught only "HUGHES, R. #0723222"), SpanCat's wider span replaces the narrower one. This lets the trained model capture surrounding context without being clipped.
3. Built-in Presidio results are added where they don't overlap either of the above.
4. GLiNER results are added where they don't overlap any of the above.
5. Gemma **fills the gaps** with its Operational Data (see [ADR-0005](../adr/0005-gemma-fills-gaps.md)). A Gemma Operational Data span that overlaps nothing is added whole. One that overlaps anything is cut into the runs of characters no span covers. Spans from any detector, of any type, block, as do span-rule spans. Each run is trimmed of surrounding whitespace and separator punctuation (the characters the removal export treats as nothing between two redactions) and added as its own suggestion. A whole span or a piece is added only if, trimmed, it has a letter or digit and is at least `GEMMA_GAP_FILL_MIN_CHARS` long (default 30). Gemma spans are taken in order, and what's kept covers later ones, so its pieces never overlap. Gemma's Third-Party PII doesn't fill gaps: it's added only where it overlaps nothing.

The superset rule is limited to the SpanCat stage on purpose. Lower-priority detectors (GLiNER, Gemma) can't widen higher-priority matches, and Gemma's gap-filling never relabels or re-suggests text another detector marked.

A gap-fill piece has `source=LLM`, label `OPERATIONAL` and its own offsets. From there it's an ordinary suggestion. A piece trimmed more than two characters from a neighbouring same-type span shows as a separate item in review. A piece a reviewer accepts is human-accepted Operational Data and feeds SpanCat training.

Spans a [span rule](#span-rules) adds outrank every stage. Any detector span overlapping one is dropped, except Gemma's Operational Data, which is cut around it as above.

## Whose information it is

After deduplication, each span gets its redaction type, whether it's decided already, and a reason a reviewer can judge (`cases/resolution.py`). Three judgements feed it:

- `cases/identity.py`: is this name the case's data subject? It matches full names, name parts and inverted layouts such as `COOPER, ALEX` for a stored "Alex Cooper", and dates of birth in common formats.
- `cases/blocks.py`: what reads as one unit? A table row, a paragraph or a heading. Pasted text, and a PDF read as plain text, carry no structure, so each line is a block.
- `cases/attribution.py`: which person is a detail about?

There are three outcomes:

- **Recognition.** The span is the data subject's name or date of birth as the case record holds it. That's the case's own entry recognised in the document, not an inference, so it becomes Data Subject Information, **accepted**, with the provenance "Data subject record match".
- **Inference.** The span is a detail, such as a phone number, address, email, postcode, NHS or NI number, in the same block as a name that matches the data subject. The layout says it's theirs, but nothing confirms it, so it becomes Data Subject Information, **pending**, with the reason shown (*"In the same table row as "BLOGGS, Joe", which matches the name recorded on this case."*). The document can't be marked complete until a reviewer decides on it.
- **Everything else** stays third-party. That includes every uncertain answer: a block with two people or none resolves to nothing. Over-redaction is the direction this is built to fail in, because the opposite failure discloses someone else's details.

Operational markings are never reattributed, whatever block they're in: what makes them redactable is the marking, not whose record they're in.

**Corrections stick for the case.** Once a reviewer marks a detail as Third-Party PII, it's never proposed as the data subject's again in that case. The correction is read back from the reviewer's own decision, so nothing else has to stay in step with it.

**Propagation.** When a reviewer accepts a redaction as Data Subject Information, by highlighting text, changing a suggestion's type or confirming an inference, the same text can be marked across every document in the case (`cases/ds_info_propagation.py`, previewed and applied through `/api/cases/document/redaction/<id>/propagation`). It's never triggered by a machine-made label, which would spread an unconfirmed guess.

## Scoring it on the control set

A model is scored on the control set both on its own and as part of everything on this page. `evaluation/whole_process.py` runs the same code as a case document, with two arguments to `build_default_pipeline`: `spancat_nlp`, the model being scored, and `contextual_ai=False`, which leaves Gemma out. So a change to a detector, a span rule, deduplication or `cases/resolution.py` can change those figures. See [Scoring on the control set](training.md#scoring-on-the-control-set) and [ADR-0009](../adr/0009-whole-process-scored-beside-the-trained-model.md).

## GPU acceleration

During document processing, GLiNER and SpanCat use the best available device. GLiNER picks it with `_get_device()` and SpanCat with `use_gpu_if_available()`, both in `detection/loader.py`:

| Device | Condition               | Models using it |
|--------|-------------------------|-----------------|
| CUDA   | NVIDIA GPU available    | GLiNER, SpanCat |
| MPS    | Apple Silicon (no CUDA) | GLiNER only     |
| CPU    | Fallback                | GLiNER, SpanCat |

SpanCat needs `cupy` for CUDA, which is installed on Linux x86_64 only. On the GPU it routes its memory through PyTorch's allocator, so it shares one pool with GLiNER. On an RTX 4000 Ada it ran 4.8× faster than on the CPU, with identical spans. It doesn't use MPS: thinc runs only PyTorch layers there, and these pipelines have none.

Presidio stays on the CPU. Its recognizers are patterns and checksums, and its spaCy model (`en_core_web_sm`) only supplies tokens and context words, which a GPU doesn't speed up.

Ollama uses the GPU when its container is given one: see [Choose the Compose files](../running/deployment.md#choose-the-compose-files). Training always runs on the CPU: see [Training on a GPU](training.md#training-on-a-gpu).
