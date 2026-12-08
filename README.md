# Tractor

[![License: MPL 2.0](https://img.shields.io/badge/License-MPL_2.0-brightgreen.svg)](https://opensource.org/licenses/MPL-2.0)

**AI-assisted document redaction and disclosure management, running on your own servers.**

Before documents leave your organisation, someone has to read every page and remove what the recipient mustn't see: other people's personal data, and information you're entitled to withhold. Tractor reads the documents first and suggests what to redact. Your team accepts or rejects each suggestion, and Tractor keeps a record of every decision, from the first upload to the day the case is deleted.

**[Read the documentation](https://msped.github.io/tractor/)**

## Key features

* **Suggestions, not decisions.** Four detectors mark names, addresses, contact details, reference numbers and other sensitive text. Nothing is redacted until a person accepts it.
* **Every decision on record.** The audit log records who accepted, rejected, viewed or downloaded what, and when.
* **Disclosures you can stand behind.** A disclosed case is locked. Reopen it through an internal review, change only what's needed and re-disclose. Every past disclosure is kept.
* **Your documents stay with you.** Tractor and its AI models run on your own servers.
* **Learns from your team.** Train Tractor's own model on the redactions your team accepts.
* **Retention handled.** Cases are deleted when their retention date passes, along with their audit history.

## Technology

| Area | Technology |
| :--- | :--- |
| **Frontend** | Next.js (React) with Material UI |
| **Backend** | Django and Django REST Framework |
| **Database** | PostgreSQL |
| **Detection** | SpanCat (spaCy), GLiNER, Microsoft Presidio, Gemma through Ollama (optional) |
| **Hosting** | Docker Compose, on your own infrastructure. An NVIDIA GPU is recommended: GLiNER and SpanCat run several times faster on one, and Gemma needs one to run at a practical speed. |

How the detectors work together is described in [Architecture](docs/dev/architecture.md).

## Getting started

* **Run it locally for development:** [Development Setup](docs/dev/setup.md)
* **Deploy it:** [Production Deployment](docs/dev/deployment.md)
* **Use it:** [User Guide](docs/user-guide/getting-started.md)

## Security, accessibility and contributing

* [Security Policy](SECURITY.md): supported versions, reporting a vulnerability, and production security settings
* [Accessibility Statement](ACCESSIBILITY.md) and [Remediation Log](REMEDIATION-LOG.md): the service is built to align with the UK Government Digital Service (GDS) standards
* [Contributing](CONTRIBUTING.md) and [Code of Conduct](CODE_OF_CONDUCT.md)

## Licence

Tractor is licensed under the [Mozilla Public License 2.0](LICENSE.md).
