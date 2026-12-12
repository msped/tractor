# Tractor

**AI-assisted document redaction and disclosure management, running on your own servers.**

Before documents leave your organisation, someone has to read every page and remove what the recipient mustn't see: other people's personal data, and information you're entitled to withhold. That applies whether you're answering a subject access request, disclosing records to another organisation, or releasing them for any other reason.

Tractor reads the documents first and suggests what to redact. Your team accepts or rejects each suggestion, and Tractor keeps a record of every decision, from the first upload to the day the case is deleted.

[Get started](user-guide/getting-started.md){ .md-button .md-button--primary }
[Deploy Tractor](running/deployment.md){ .md-button }

## Why Tractor

<div class="grid cards" markdown>

-   :material-text-search:{ .lg .middle } **Suggestions, not decisions**

    ---

    Tractor marks names, addresses, contact details, reference numbers and other sensitive text. Nothing is redacted until a person accepts it.

-   :material-history:{ .lg .middle } **Every decision on record**

    ---

    The audit log records who accepted, rejected, viewed or downloaded what, and when.

-   :material-lock-outline:{ .lg .middle } **Disclosures you can stand behind**

    ---

    A disclosed case is locked. If the disclosure is challenged, open an internal review, change only what's needed and re-disclose. Every past disclosure is kept.

-   :material-server-security:{ .lg .middle } **Your documents stay with you**

    ---

    Tractor and its AI models run on your own servers, so documents are never sent to an outside AI service.

-   :material-school-outline:{ .lg .middle } **Learns from your team**

    ---

    Train Tractor's own model on the redactions your team accepts, so it learns your organisation's reference numbers and formats.

-   :material-calendar-clock:{ .lg .middle } **Retention handled**

    ---

    Every case gets a retention date when it's created. Once that date passes, the case is deleted along with its audit history.

</div>

## How it works

1. **Create a case** for the person the documents are about, the data subject.
2. **Upload the documents** in Word or PDF format.
3. **Review the suggestions.** Accept them, reject them, or add anything Tractor missed. Record the exemption you're relying on, and mark the data subject's own information so it stays visible across the whole case.
4. **Generate the disclosure package:** a PDF with redactions shown as black bars, or with the redacted text removed.
5. **Reopen it if it's challenged,** through an [internal review](user-guide/internal-review.md).

## Who it's for

- **Disclosure and information rights teams** preparing documents for release. Start with [Getting Started](user-guide/getting-started.md) and [Redacting Documents](user-guide/redaction.md).
- **Administrators** who manage accounts and set up exemptions, custom patterns, retention and model training. Start with [Accounts and Access](user-guide/accounts.md).
- **IT teams** deploying Tractor with Docker Compose and PostgreSQL. An NVIDIA GPU is recommended: it makes detection several times faster, and the optional contextual AI needs one to run at a practical speed. See [Deployment](running/deployment.md), [Architecture](dev/architecture.md) and [Security and Data Protection](security.md).

## Project status

Tractor is open source under the [MPL 2.0 licence](https://github.com/msped/tractor/blob/main/LICENSE.md). It is before version 1.0: ready to try out, with changes still expected. Support is best effort, through [GitHub issues](https://github.com/msped/tractor/issues). See [Known Limitations](limitations.md) for what it doesn't do yet.

See the [Changelog](reference/changelog.md) for what's new, and the [Security Policy](reference/security-policy.md) to report a vulnerability.
