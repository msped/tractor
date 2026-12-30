# Tractor

Redaction of documents about a person before they are released: what the recipient receives, and what is withheld from them.

## People

**Data Subject (DS)**:
The person whose personal data a case is about.
_Avoid_: Requestor, requester, applicant

**Recipient**:
Whoever a disclosure is made to. Often the data subject, as in a subject access request, but it can be another person or organisation.
_Avoid_: Requester, applicant

**Reporting Person (RP)**:
The person who raised the matter a record is about. A data subject may or may not be the reporting person on any given record.
_Avoid_: Reporter, informant, complainant

**Role**:
The capacity in which a person appears on one record, such as reporting person or subject of the matter. A role belongs to the record, not to the case, so the same data subject can hold different roles across a case's documents.
_Avoid_: Designation, involvement type

## Source documents

**Record**:
A single matter documented by a source system, such as an incident, a complaint or a referral, together with the people involved in it.
_Avoid_: Occurrence, incident (these name one source system's kind of record)

**Role-dependent Field**:
A field of a record whose disclosure depends on the data subject's role on that record.
_Avoid_: Conditional field, RP field

## Redaction

**Operational Data**:
Information about how the organisation operates, such as internal references or methods, withheld from the recipient under an exemption.
_Avoid_: Internal data, op data

**Third-Party PII**:
Personal data about anyone other than the data subject. It is withheld by default and needs no exemption.
_Avoid_: Third-party data, PII on its own

**Data Subject Information**:
The data subject's own personal data. It is disclosed, never withheld.
_Avoid_: DS data, requester data

**Exemption**:
The stated basis for withholding Operational Data, chosen from a list the organisation maintains. Other types never carry one: Third-Party PII is withheld by default and Data Subject Information is disclosed. A template can be excluded from training, so Operational Data withheld under it does not teach the model.
_Avoid_: Rejection reason, justification

## Models

**Training Document**:
A Word file with its redactions highlighted, uploaded for a model to learn from.
_Avoid_: Labelled document, sample

**Control Set**:
A fixed group of documents with every correct redaction highlighted, used to compare models. No model is ever trained on them. Each one is a control document.
_Avoid_: Golden set, golden dataset, test set, evaluation set
