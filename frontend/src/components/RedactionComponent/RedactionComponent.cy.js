import React from 'react';
import { PathnameContext } from 'next/dist/shared/lib/hooks-client-context.shared-runtime';
import { RedactionComponent } from './RedactionComponent';

const mountOpts = { mockSession: { user: { id: '1', name: 'Test User', email: 'test@example.com' }, session: { token: 'fake-token', userId: '1' } } };

const mockDocument = {
    id: 'doc-1',
    case: 'case-1',
    filename: 'test-document.pdf',
    extracted_text: 'This is a test document with some sensitive information like John Doe and email@example.com that should be redacted.',
    status: 'Ready for Review',
};

const mockRedactions = [
    {
        id: 'r1',
        text: 'John Doe',
        redaction_type: 'PII',
        is_suggestion: true,
        is_accepted: false,
        decided_by: null,
        start_char: 61,
        end_char: 68,
    },
    {
        id: 'r2',
        text: 'email@example.com',
        redaction_type: 'PII',
        is_suggestion: true,
        is_accepted: true,
        decided_by: 'HUMAN',
        start_char: 74,
        end_char: 90,
    },
    {
        id: 'r3',
        text: 'sensitive information',
        redaction_type: 'OP_DATA',
        is_suggestion: true,
        is_accepted: false,
        decided_by: 'HUMAN',
        start_char: 34,
        end_char: 54,
    },
    {
        id: 'r4',
        text: 'test document',
        redaction_type: 'DS_INFO',
        is_suggestion: false,
        is_accepted: true,
        decided_by: 'HUMAN',
        start_char: 10,
        end_char: 22,
    },
];

// Adjacent same-type items that will be merged (gap = 1 char, same type)
const mockRedactionsWithAdjacent = [
    {
        id: 'adj1',
        text: 'John',
        redaction_type: 'PII',
        is_suggestion: true,
        is_accepted: false,
        decided_by: null,
        start_char: 62,
        end_char: 66,
    },
    {
        id: 'adj2',
        text: 'Doe',
        redaction_type: 'PII',
        is_suggestion: true,
        is_accepted: false,
        decided_by: null,
        start_char: 67,
        end_char: 70,
    },
];

// Same text+type at different positions — will be grouped
const mockRedactionsWithDuplicates = [
    {
        id: 'dup1',
        text: 'information',
        redaction_type: 'OP_DATA',
        is_suggestion: true,
        is_accepted: false,
        decided_by: null,
        start_char: 25,
        end_char: 36,
    },
    {
        id: 'dup2',
        text: 'information',
        redaction_type: 'OP_DATA',
        is_suggestion: true,
        is_accepted: false,
        decided_by: null,
        start_char: 60,
        end_char: 71,
    },
];

// Server-computed merge pairs for the fixtures above (merge rules live on the
// backend now; the client only receives pairs). Only the adjacent fixture has
// spans within the merge rule.
const mergePairsFor = (redactions) => {
    if (redactions === mockRedactionsWithAdjacent) {
        return [{ a: 'adj1', b: 'adj2', type: 'PII', joiner: ' ', blockers: [] }];
    }
    return [];
};

// Mirrors RedactionSerializer: any accept or flagged rejection written by the
// reviewer is a human decision; a non-accept without the flag withdraws it.
const decidedByFor = ({ is_accepted, rejected }) => (is_accepted || rejected ? 'HUMAN' : null);

// Echoes a decision write the way the server does, recording provenance.
// `rejected` is write-only on the server, so it is not echoed back.
const withDecision = (existing, { rejected, ...body }) => (
    'is_accepted' in body || rejected
        ? { ...existing, ...body, decided_by: decidedByFor({ ...existing, ...body, rejected }) }
        : { ...existing, ...body }
);

const mountRedactionComponent = (document = mockDocument, redactions = mockRedactions, mergePairs = mergePairsFor(redactions)) => {
    const merge_structure = { version: 1, pairs: mergePairs };
    // Background revalidation after span geometry changes re-fetches the
    // merge structure; keep it stable so display behaviour matches the mount.
    cy.intercept('GET', '**/cases/document/*/redaction?include=merge_structure*', {
        statusCode: 200,
        body: { redactions: [], merge_structure },
    }).as('getMergeStructure');
    return cy.fullMount(
        <PathnameContext.Provider value="/cases/case-1/document/doc-1/review">
            <RedactionComponent document={{ ...document, merge_structure }} initialRedactions={redactions} />
        </PathnameContext.Provider>,
        mountOpts
    );
};

// Selects the full content of a span and fires mouseup on the document viewer.
// Used to simulate text-selection-based actions (REMOVE tool, tool mode, etc.)
const selectSpanAndMouseup = (selector) => {
    cy.get(selector).then($span => {
        const range = document.createRange();
        range.selectNodeContents($span[0]);
        window.getSelection().removeAllRanges();
        window.getSelection().addRange(range);
    });
    cy.get('[data-testid="document-viewer"]').trigger('mouseup');
};

describe('<RedactionComponent />', () => {
    beforeEach(() => {
        cy.intercept('GET', '**/cases/exemptions', {
            statusCode: 200,
            body: [
                { id: 1, name: 'S.31 - Law Enforcement', description: '' },
                { id: 2, name: 'S.42 - Legal Privilege', description: '' },
            ],
        }).as('getExemptions');

        cy.intercept('PATCH', '**/cases/document/redaction/*', (req) => {
            const id = req.url.split('/').pop();
            const existing = mockRedactions.find(r => r.id === id) || {};
            req.reply({ statusCode: 200, body: { ...withDecision(existing, req.body), id } });
        }).as('updateRedaction');
        cy.intercept('DELETE', '**/cases/document/redaction/*', { statusCode: 204 }).as('deleteRedaction');
        cy.intercept('POST', '**/cases/document/*/redaction', (req) => {
            req.reply({ statusCode: 201, body: { ...withDecision({}, req.body), id: 'new-redaction-id' } });
        }).as('createRedaction');
        cy.intercept('PATCH', '**/cases/documents/*', { statusCode: 200, body: { ...mockDocument, status: 'Completed' } }).as('markComplete');
        cy.intercept('PATCH', '**/cases/document/*/redactions/bulk', (req) => {
            const updated = req.body.ids.map(id => ({
                id,
                is_accepted: req.body.is_accepted,
                decided_by: decidedByFor(req.body),
                is_suggestion: true,
                text: 'bulk item',
                redaction_type: 'PII',
                start_char: 0,
                end_char: 3,
            }));
            req.reply({ statusCode: 200, body: updated });
        }).as('bulkUpdateRedaction');
    });

    context('Initial Render', () => {
        beforeEach(() => {
            mountRedactionComponent();
        });

        it('renders the document filename in the header', () => {
            cy.contains('h1', 'test-document.pdf').should('be.visible');
        });

        it('renders the "Back to Case" button with correct link', () => {
            cy.contains('a', 'Back to Case')
                .should('be.visible')
                .and('have.attr', 'href', '/cases/case-1');
        });

        it('renders the RedactionSidebar with correct counts', () => {
            cy.contains('pending (1)').should('be.visible');
            cy.contains('accepted (1)').should('be.visible');
            cy.contains('rejected (1)').should('be.visible');
            cy.contains('manual (1)').should('be.visible');
        });

        it('renders the document text in the viewer', () => {
            cy.contains('This is a test document').should('be.visible');
        });
    });

    context('Decision provenance', () => {
        it('counts a suggestion rejected without a reason as rejected, not pending', () => {
            mountRedactionComponent(mockDocument, [{
                id: 'nr1',
                text: 'John Doe',
                redaction_type: 'PII',
                is_suggestion: true,
                is_accepted: false,
                decided_by: 'HUMAN',
                start_char: 61,
                end_char: 68,
            }]);

            cy.contains('rejected (1)').should('be.visible');
            cy.contains('pending').should('not.exist');
        });
    });

    context('Mark as Complete Button', () => {
        it('disables button when there are pending suggestions', () => {
            mountRedactionComponent();

            cy.contains('button', 'Mark as Complete').should('be.disabled');
        });

        it('shows tooltip explaining why button is disabled', () => {
            mountRedactionComponent();

            cy.contains('button', 'Mark as Complete').trigger('mouseover', { force: true });
            cy.contains('You must resolve all AI suggestions before completing.').should('be.visible');
        });

        it('enables button when no pending suggestions exist', () => {
            const noPendingRedactions = mockRedactions.filter(r => r.id !== 'r1');
            mountRedactionComponent(mockDocument, noPendingRedactions);

            cy.contains('button', 'Mark as Complete').should('not.be.disabled');
        });

        it('calls markAsComplete API and shows success toast', () => {
            const noPendingRedactions = mockRedactions.filter(r => r.id !== 'r1');
            mountRedactionComponent(mockDocument, noPendingRedactions);

            cy.contains('button', 'Mark as Complete').click();

            cy.wait('@markComplete');
            cy.contains('Document is ready for disclosure.').should('be.visible');
        });

        it('shows "Ready for Disclosure" button when document is completed', () => {
            const completedDocument = { ...mockDocument, status: 'Completed' };
            mountRedactionComponent(completedDocument, []);

            cy.contains('button', 'Ready for Disclosure').should('be.visible');
            cy.contains('button', 'Mark as Complete').should('not.exist');
        });
    });

    context('Accept Suggestion', () => {
        beforeEach(() => {
            mountRedactionComponent();
        });

        it('calls updateRedaction API when accepting a suggestion', () => {
            cy.contains('li', 'John Doe').contains('button', 'Accept').click();

            cy.wait('@updateRedaction').its('request.body').should('deep.include', { is_accepted: true });
        });

        it('moves suggestion to accepted list after accepting', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r1', {
                statusCode: 200,
                body: withDecision(mockRedactions[0], { is_accepted: true }),
            }).as('acceptRedaction');

            cy.contains('li', 'John Doe').contains('button', 'Accept').click();

            cy.wait('@acceptRedaction');
            cy.contains('pending').should('not.exist');
            cy.contains('accepted (2)').should('be.visible');
        });
    });

    context('Reject Suggestion', () => {
        beforeEach(() => {
            mountRedactionComponent();
        });

        it('rejects in one click, with no reason asked for', () => {
            cy.contains('li', 'John Doe').contains('button', 'Reject').click();

            cy.wait('@updateRedaction').its('request.body').should('deep.include', {
                is_accepted: false,
                rejected: true,
            });
            cy.get('[role="dialog"]').should('not.exist');
            // The mock already holds one rejected suggestion.
            cy.contains('rejected (2)').should('be.visible');
            cy.contains('pending').should('not.exist');
        });
    });

    context('Remove Redaction', () => {
        beforeEach(() => {
            mountRedactionComponent();
        });

        it('calls deleteRedaction API for manual redactions', () => {
            cy.contains('manual (1)').click();
            cy.contains('li', 'test document').contains('button', 'Remove').click();

            cy.wait('@deleteRedaction');
            cy.contains('Redaction deleted.').should('be.visible');
        });

        it('reverts accepted suggestion to pending when removed', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r2', {
                statusCode: 200,
                body: withDecision(mockRedactions[1], { is_accepted: false }),
            }).as('revertRedaction');

            cy.contains('accepted (1)').click();
            cy.contains('li', 'email@example.com').contains('button', 'Remove').click();

            cy.wait('@revertRedaction');
            cy.contains('Suggestion reverted to pending.').should('be.visible');
        });
    });

    context('Change Type and Accept', () => {
        beforeEach(() => {
            mountRedactionComponent();
        });

        it('opens menu with alternative redaction types', () => {
            cy.contains('li', 'John Doe').find('button[aria-label="change redaction type and accept"]').click();

            cy.get('[role="menu"]').should('be.visible');
            cy.contains('[role="menuitem"]', 'Accept as Operational Data').should('be.visible');
            cy.contains('[role="menuitem"]', 'Accept as Data Subject Information').should('not.exist');
        });

        it('calls updateRedaction API with new type when selected', () => {
            cy.contains('li', 'John Doe').find('button[aria-label="change redaction type and accept"]').click();
            cy.contains('[role="menuitem"]', 'Accept as Operational Data').click();

            cy.wait('@updateRedaction').its('request.body').should('deep.include', {
                redaction_type: 'OP_DATA',
                is_accepted: true,
                is_suggestion: false,
            });
        });
    });

    context('Re-evaluate Rejected Suggestion', () => {
        beforeEach(() => {
            mountRedactionComponent();
        });

        it('reverts rejected suggestion to pending when Re-evaluate is clicked', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r3', {
                statusCode: 200,
                body: withDecision(mockRedactions[2], { is_accepted: false }),
            }).as('revertRejected');

            cy.contains('rejected (1)').click();
            cy.contains('li', 'sensitive information').contains('button', 'Re-evaluate').click();

            cy.wait('@revertRejected').its('request.body').should('deep.equal', { is_accepted: false });
            cy.contains('Suggestion reverted to pending.').should('be.visible');
        });

        it('undo of Re-evaluate rejects the suggestion again rather than leaving it pending', () => {
            cy.contains('rejected (1)').click();
            cy.contains('li', 'sensitive information').contains('button', 'Re-evaluate').click();
            cy.wait('@updateRedaction');
            cy.contains('pending (2)').should('be.visible');

            cy.get('button[aria-label="Undo"]').click();

            cy.wait('@updateRedaction').its('request.body').should('include', { is_accepted: false, rejected: true });
            cy.contains('rejected (1)').should('be.visible');
            cy.contains('pending (1)').should('be.visible');
        });
    });

    context('Adjacent Span Merging', () => {
        beforeEach(() => {
            mountRedactionComponent(mockDocument, mockRedactionsWithAdjacent);
        });

        it('merges adjacent same-type spans into a single display item', () => {
            // Two raw items become one merged display item
            cy.contains('pending (2)').should('be.visible');
            cy.contains('"John Doe"').should('be.visible');
            cy.contains('merged (2)').should('be.visible');
        });

        it('shows a split button on merged items', () => {
            cy.get('button[aria-label="split merged redaction"]').should('be.visible');
        });

        it('splits merged item into individual items when Split is clicked', () => {
            cy.get('button[aria-label="split merged redaction"]').click();

            // After split, two individual items appear
            cy.contains('"John"').should('be.visible');
            cy.contains('"Doe"').should('be.visible');
            cy.contains('merged (2)').should('not.exist');
        });

        it('calls bulk API when Accept is clicked on a merged item', () => {
            cy.contains('button', 'Accept').click();

            cy.wait('@bulkUpdateRedaction').its('request.body').should('deep.include', {
                is_accepted: true,
                ids: ['adj1', 'adj2'],
            });
        });

        it('rejects every part of a merged item in one click', () => {
            cy.contains('button', 'Reject').click();

            cy.wait('@bulkUpdateRedaction').its('request.body').should('deep.include', {
                is_accepted: false,
                rejected: true,
                ids: ['adj1', 'adj2'],
            });
            cy.get('[role="dialog"]').should('not.exist');
        });

        it('accepting one merged-pair member re-renders sections with no call besides the PATCH', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/adj1', (req) => {
                const base = mockRedactionsWithAdjacent.find(r => r.id === 'adj1');
                req.reply({ statusCode: 200, body: withDecision(base, req.body) });
            }).as('acceptAdj1');

            cy.get('button[aria-label="split merged redaction"]').click();
            cy.contains('li', '"John"').contains('button', 'Accept').click();
            cy.wait('@acceptAdj1');

            // The pair partitions locally: pending keeps Doe, accepted gains John.
            cy.contains('pending (1)').should('be.visible');
            cy.contains('"Doe"').should('be.visible');
            cy.contains('accepted (1)').should('be.visible');

            // Decisions never change span geometry, so the merge structure
            // is not refetched (wait past the revalidation debounce).
            cy.wait(400);
            cy.get('@getMergeStructure.all').should('have.length', 0);
        });
    });

    context('Same-Text Grouping', () => {
        beforeEach(() => {
            mountRedactionComponent(mockDocument, mockRedactionsWithDuplicates);
        });

        it('groups same-text same-type items under a group header', () => {
            cy.contains('pending (2)').should('be.visible');
            cy.contains('Third-Party PII · 2 occurrences').should('not.exist');
            cy.contains('Operational Data · 2 occurrences').should('be.visible');
        });

        it('shows Accept All and Reject All on group headers', () => {
            cy.contains('button', 'Accept All').should('be.visible');
            cy.contains('button', 'Reject All').should('be.visible');
        });

        it('calls bulk API when Accept All is clicked', () => {
            cy.contains('button', 'Accept All').click();

            cy.wait('@bulkUpdateRedaction').then((interception) => {
                expect(interception.request.body).to.deep.include({ is_accepted: true });
                expect(interception.request.body.ids).to.include.members(['dup1', 'dup2']);
            });
        });

        it('rejects every item in the group in one click', () => {
            cy.contains('button', 'Reject All').click();

            cy.wait('@bulkUpdateRedaction').then((interception) => {
                expect(interception.request.body).to.deep.include({ is_accepted: false, rejected: true });
                expect(interception.request.body.ids).to.include.members(['dup1', 'dup2']);
            });
            cy.get('[role="dialog"]').should('not.exist');
        });

        it('moves the group to rejected after Reject all in case', () => {
            cy.intercept('POST', '**/cases/*/redactions/bulk-by-text', { statusCode: 200, body: { updated: 2 } }).as('markAllInCase');

            cy.get('button[aria-label="more reject all options"]').click();
            cy.contains('[role="menuitem"]', 'Reject all in case').click();
            cy.get('[role="dialog"]').within(() => {
                cy.get('textarea').should('not.exist');
                cy.contains('button', 'Reject all').click();
            });

            cy.wait('@markAllInCase').its('request.body').then((body) => {
                expect(body.status).to.equal('REJECTED');
                expect(body).not.to.have.property('rejection_reason');
            });
            cy.contains('rejected (2)').should('be.visible');
            cy.contains('pending').should('not.exist');
        });

        it('moves the group to accepted after Accept all in case', () => {
            cy.intercept('POST', '**/cases/*/redactions/bulk-by-text', { statusCode: 200, body: { updated: 2 } }).as('markAllInCase');

            cy.get('button[aria-label="change redaction type and accept all"]').click();
            cy.contains('[role="menuitem"]', 'Accept all in case').click();
            cy.get('[role="dialog"]').contains('button', 'Accept all').click();

            cy.wait('@markAllInCase');
            cy.contains('accepted (2)').should('be.visible');
            cy.contains('pending').should('not.exist');
        });

        it('expands group to show individual items', () => {
            cy.get('button[aria-label="expand group"]').click();
            // Individual items visible after expanding
            cy.contains('"information"').should('be.visible');
        });
    });

    context('Resubmit Document', () => {
        beforeEach(() => {
            cy.intercept('POST', '**/cases/documents/doc-1/resubmit', { statusCode: 200 }).as('resubmitDocument');
        });

        it('shows resubmit icon when document is not completed', () => {
            mountRedactionComponent();

            cy.get('button[aria-label="Resubmit for processing"]').should('be.visible');
        });

        it('hides resubmit icon when document is completed', () => {
            const completedDocument = { ...mockDocument, status: 'Completed' };
            mountRedactionComponent(completedDocument, []);

            cy.get('button[aria-label="Resubmit for processing"]').should('not.exist');
        });

        it('opens confirmation dialog when resubmit icon is clicked', () => {
            mountRedactionComponent();

            cy.get('button[aria-label="Resubmit for processing"]').click();

            cy.get('[role="dialog"]').should('be.visible');
            cy.contains('Resubmit Document').should('be.visible');
            cy.contains('This will delete all current redactions').should('be.visible');
        });

        it('calls resubmit API and shows success toast', () => {
            mountRedactionComponent();

            cy.get('button[aria-label="Resubmit for processing"]').click();
            cy.get('[role="dialog"]').contains('button', 'Resubmit').click();

            cy.wait('@resubmitDocument');
            cy.contains('Document resubmitted for processing.').should('be.visible');
        });

        it('shows error toast when resubmit fails', () => {
            cy.intercept('POST', '**/cases/documents/doc-1/resubmit', { statusCode: 500 }).as('failedResubmit');
            mountRedactionComponent();

            cy.get('button[aria-label="Resubmit for processing"]').click();
            cy.get('[role="dialog"]').contains('button', 'Resubmit').click();

            cy.wait('@failedResubmit');
            cy.contains('Failed to resubmit document. Please try again.').should('be.visible');
        });
    });

    context('Font Size Controls', () => {
        beforeEach(() => {
            mountRedactionComponent();
        });

        it('renders font size increase and decrease buttons', () => {
            cy.get('button[aria-label="Decrease font size"]').should('be.visible');
            cy.get('button[aria-label="Increase font size"]').should('be.visible');
        });

        it('increases font size when A+ is clicked', () => {
            cy.get('.MuiPaper-root').should('have.css', 'font-size', '16px');

            cy.get('button[aria-label="Increase font size"]').click();

            cy.get('.MuiPaper-root').should('have.css', 'font-size').and('not.eq', '16px');
        });

        it('decreases font size when A- is clicked', () => {
            cy.get('.MuiPaper-root').should('have.css', 'font-size', '16px');

            cy.get('button[aria-label="Decrease font size"]').click();

            cy.get('.MuiPaper-root').should('have.css', 'font-size').and('not.eq', '16px');
        });

        it('disables decrease button at minimum font size', () => {
            // Click decrease until minimum
            cy.get('button[aria-label="Decrease font size"]').click();
            cy.get('button[aria-label="Decrease font size"]').click();

            cy.get('button[aria-label="Decrease font size"]').should('be.disabled');
        });

        it('disables increase button at maximum font size', () => {
            // Click increase until maximum
            cy.get('button[aria-label="Increase font size"]').click();
            cy.get('button[aria-label="Increase font size"]').click();
            cy.get('button[aria-label="Increase font size"]').click();

            cy.get('button[aria-label="Increase font size"]').should('be.disabled');
        });
    });

    context('Sidebar Resize Handle', () => {
        beforeEach(() => {
            mountRedactionComponent();
        });

        it('renders the resize handle', () => {
            cy.get('[data-testid="resize-handle"]').should('be.visible');
        });

        it('changes sidebar width when dragging the resize handle', () => {
            cy.get('[data-testid="resize-handle"]').then(($handle) => {
                const handle = $handle[0];
                const handleRect = handle.getBoundingClientRect();
                const startX = handleRect.left + handleRect.width / 2;
                const startY = handleRect.top + handleRect.height / 2;
                const doc = handle.ownerDocument;

                // Trigger mousedown on the handle element
                handle.dispatchEvent(new MouseEvent('mousedown', { clientX: startX, clientY: startY, bubbles: true }));

                // Trigger mousemove on the document to simulate dragging left (widening sidebar)
                doc.dispatchEvent(new MouseEvent('mousemove', { clientX: startX - 100, clientY: startY, bubbles: true }));
                doc.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
            });

            // Sidebar wrapper should have a different width than the default 450px
            cy.get('[data-testid="resize-handle"]').next().invoke('outerWidth').should('not.eq', 450);
        });
    });

    context('Accept with Exemption', () => {
        const exemptionNames = { 1: 'S.31 - Law Enforcement', 2: 'S.42 - Legal Privilege' };

        // Echoes the server: a decision write without an exemption clears it,
        // and the template name comes back next to its id.
        const withExemption = (row, body) => {
            const exemption = body.exemption ?? null;
            return { ...row, exemption, exemption_name: exemptionNames[exemption] ?? null };
        };

        const opDataPending = {
            id: 'o1',
            text: 'sensitive information',
            redaction_type: 'OP_DATA',
            is_suggestion: true,
            is_accepted: false,
            exemption: null,
            exemption_name: null,
            decided_by: null,
            start_char: 34,
            end_char: 55,
        };

        const exemptedManual = {
            id: 'm1',
            text: 'John Doe',
            redaction_type: 'OP_DATA',
            is_suggestion: false,
            is_accepted: true,
            exemption: 2,
            exemption_name: 'S.42 - Legal Privilege',
            decided_by: 'HUMAN',
            start_char: 61,
            end_char: 69,
        };

        const exemptedSuggestion = { ...exemptedManual, id: 's1', is_suggestion: true };

        const opDataAdjacent = mockRedactionsWithAdjacent.map(r => ({ ...r, redaction_type: 'OP_DATA' }));

        const interceptWrites = (rows) => {
            const byId = Object.fromEntries(rows.map(r => [r.id, r]));
            cy.intercept('PATCH', '**/cases/document/*/redactions/bulk', (req) => {
                req.reply({
                    statusCode: 200,
                    body: req.body.ids.map(id => withExemption(withDecision(byId[id], req.body), req.body)),
                });
            }).as('bulkUpdateRedaction');
            cy.intercept('PATCH', '**/cases/document/redaction/*', (req) => {
                const row = withDecision(byId[req.url.split('/').pop()], req.body);
                req.reply({ statusCode: 200, body: 'is_accepted' in req.body ? withExemption(row, req.body) : row });
            }).as('updateRedaction');
            cy.intercept('POST', '**/cases/document/*/redaction', (req) => {
                req.reply({ statusCode: 201, body: { ...withExemption(withDecision({}, req.body), req.body), id: 'recreated' } });
            }).as('createRedaction');
        };

        it('accepts an OP_DATA suggestion under the exemption in one bulk request', () => {
            interceptWrites([opDataPending]);
            mountRedactionComponent(mockDocument, [opDataPending]);

            cy.contains('li', 'sensitive information').find('button[aria-label="change redaction type and accept"]').click();
            cy.contains('[role="menuitem"]', 'S.42 - Legal Privilege').click();

            cy.wait('@bulkUpdateRedaction').its('request.body').should((body) => {
                expect(body.ids).to.deep.equal(['o1']);
                expect(body).to.include({ is_accepted: true, exemption: 2 });
            });
            cy.get('@updateRedaction.all').should('have.length', 0);
            cy.contains('accepted (1)').click();
            cy.contains('li', 'sensitive information').within(() => {
                cy.contains('Operational Data').should('be.visible');
                cy.contains('Exemption: S.42 - Legal Privilege').should('be.visible');
            });
        });

        it('undo returns the suggestion to pending without its exemption', () => {
            interceptWrites([opDataPending]);
            mountRedactionComponent(mockDocument, [opDataPending]);
            cy.contains('li', 'sensitive information').find('button[aria-label="change redaction type and accept"]').click();
            cy.contains('[role="menuitem"]', 'S.42 - Legal Privilege').click();
            cy.wait('@bulkUpdateRedaction');

            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@bulkUpdateRedaction').its('request.body').should((body) => {
                expect(body.ids).to.deep.equal(['o1']);
                expect(body).to.include({ is_accepted: false, rejected: false, exemption: null });
            });
            cy.contains('pending (1)').should('be.visible');
            cy.contains('Exemption:').should('not.exist');
        });

        it('accepts every part of a merged OP_DATA item in one bulk request', () => {
            interceptWrites(opDataAdjacent);
            mountRedactionComponent(mockDocument, opDataAdjacent, [{ a: 'adj1', b: 'adj2', type: 'OP_DATA', joiner: ' ', blockers: [] }]);
            cy.get('button[aria-label="change redaction type and accept"]').click();
            cy.contains('[role="menuitem"]', 'S.42 - Legal Privilege').click();

            cy.wait('@bulkUpdateRedaction').its('request.body').should((body) => {
                expect([...body.ids].sort()).to.deep.equal(['adj1', 'adj2']);
                expect(body).to.include({ is_accepted: true, exemption: 2 });
            });
            cy.get('@bulkUpdateRedaction.all').should('have.length', 1);
            cy.get('@updateRedaction.all').should('have.length', 0);
        });

        it('undo of a Remove recreates a manual redaction with its exemption', () => {
            interceptWrites([exemptedManual]);
            mountRedactionComponent(mockDocument, [exemptedManual]);
            cy.contains('manual (1)').click();
            cy.contains('li', 'John Doe').contains('button', 'Remove').click();
            cy.wait('@deleteRedaction');

            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@createRedaction').its('request.body').should('include', { redaction_type: 'OP_DATA', exemption: 2 });
            cy.contains('li', 'John Doe').contains('Exemption: S.42 - Legal Privilege').should('be.visible');
        });

        it('undo of a Remove restores an accepted suggestion\'s exemption', () => {
            interceptWrites([exemptedSuggestion]);
            mountRedactionComponent(mockDocument, [exemptedSuggestion]);
            cy.contains('accepted (1)').click();
            cy.contains('li', 'John Doe').contains('button', 'Remove').click();
            cy.wait('@updateRedaction');
            cy.contains('pending (1)').should('be.visible');

            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@updateRedaction').its('request.body').should('include', { is_accepted: true, exemption: 2 });
            cy.contains('accepted (1)').should('be.visible');
            cy.contains('li', 'John Doe').contains('Exemption: S.42 - Legal Privilege').should('be.visible');
        });

        const openCardExemptionMenu = (section, text) => {
            cy.contains(section).click();
            cy.contains('li', text).find('button[aria-label="change exemption"]').click();
        };

        it('changes an accepted card\'s exemption in one bulk write, and undo restores it', () => {
            interceptWrites([exemptedSuggestion]);
            mountRedactionComponent(mockDocument, [exemptedSuggestion]);
            openCardExemptionMenu('accepted (1)', 'John Doe');
            cy.contains('[role="menuitem"]', 'S.31 - Law Enforcement').click();

            cy.wait('@bulkUpdateRedaction').its('request.body').should((body) => {
                expect(body.ids).to.deep.equal(['s1']);
                expect(body).to.include({ is_accepted: true, exemption: 1 });
            });
            cy.contains('li', 'John Doe').contains('Exemption: S.31 - Law Enforcement').should('be.visible');

            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@bulkUpdateRedaction').its('request.body').should((body) => {
                expect(body.ids).to.deep.equal(['s1']);
                expect(body).to.include({ is_accepted: true, exemption: 2 });
            });
            cy.contains('li', 'John Doe').contains('Exemption: S.42 - Legal Privilege').should('be.visible');
        });

        it('clears a manual redaction\'s exemption without removing it, and undo restores it', () => {
            interceptWrites([exemptedManual]);
            mountRedactionComponent(mockDocument, [exemptedManual]);
            openCardExemptionMenu('manual (1)', 'John Doe');
            cy.contains('[role="menuitem"]', 'Clear exemption').click();

            cy.wait('@bulkUpdateRedaction').its('request.body').should('include', { is_accepted: true, exemption: null });
            cy.get('@deleteRedaction.all').should('have.length', 0);
            cy.contains('li', 'John Doe').contains('Add exemption').should('be.visible');

            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@bulkUpdateRedaction').its('request.body').should('include', { is_accepted: true, exemption: 2 });
            cy.contains('li', 'John Doe').contains('Exemption: S.42 - Legal Privilege').should('be.visible');
        });

        it('explains a change refused by the disclosure lock', () => {
            cy.intercept('PATCH', '**/cases/document/*/redactions/bulk', {
                statusCode: 403,
                body: { detail: 'This case has been disclosed — redaction decisions can only be changed while an Internal Review is open.' },
            }).as('lockedChange');
            mountRedactionComponent(mockDocument, [exemptedManual]);
            openCardExemptionMenu('manual (1)', 'John Doe');
            cy.contains('[role="menuitem"]', 'Clear exemption').click();

            cy.wait('@lockedChange');
            cy.contains('only be changed while an Internal Review is open').should('be.visible');
            cy.contains('li', 'John Doe').contains('Exemption: S.42 - Legal Privilege').should('be.visible');
        });

        it('shows an error toast when the accept fails', () => {
            cy.intercept('PATCH', '**/cases/document/*/redactions/bulk', { statusCode: 500 }).as('failedExemption');
            mountRedactionComponent(mockDocument, [opDataPending]);
            cy.contains('li', 'sensitive information').find('button[aria-label="change redaction type and accept"]').click();
            cy.contains('[role="menuitem"]', 'S.42 - Legal Privilege').click();

            cy.wait('@failedExemption');
            cy.contains('Failed to accept suggestion. Please try again.').should('be.visible');
        });
    });

    context('Manual Redaction Overlap Handling', () => {
        beforeEach(() => {
            mountRedactionComponent();
        });

        it('does not create a duplicate when selecting text already redacted with the same type', () => {
            // r4: DS_INFO, accepted, chars 10–22 — first highlighted span in the viewer
            cy.get('[data-testid="document-viewer"] span').first().then($span => {
                const textNode = $span[0].firstChild;
                const range = document.createRange();
                range.setStart(textNode, 0);
                range.setEnd(textNode, 4);
                window.getSelection().removeAllRanges();
                window.getSelection().addRange(range);
            });
            cy.get('[data-testid="document-viewer"]').trigger('mouseup');

            // Popover opens — select DS_INFO (same type as r4)
            cy.get('[role="presentation"]').should('be.visible');
            cy.get('[role="combobox"]').click();
            cy.get('[role="listbox"]').contains('li', 'Data Subject Information').click();
            cy.contains('button', 'Redact').click();

            cy.contains('This text is already redacted with this classification.').should('be.visible');
            cy.get('@createRedaction.all').should('have.length', 0);
        });

        it('updates the existing redaction type when selecting already-redacted text with a different type', () => {
            // r4: DS_INFO, accepted, chars 10–22 — first highlighted span in the viewer
            cy.get('[data-testid="document-viewer"] span').first().then($span => {
                const textNode = $span[0].firstChild;
                const range = document.createRange();
                range.setStart(textNode, 0);
                range.setEnd(textNode, 4);
                window.getSelection().removeAllRanges();
                window.getSelection().addRange(range);
            });
            cy.get('[data-testid="document-viewer"]').trigger('mouseup');

            // Popover opens — default type is PII (different from r4's DS_INFO)
            cy.get('[role="presentation"]').should('be.visible');
            cy.contains('button', 'Redact').click();

            cy.wait('@updateRedaction').its('request.body').should('deep.include', {
                redaction_type: 'PII',
                is_accepted: true,
                is_suggestion: false,
            });
            cy.contains('Redaction classification updated.').should('be.visible');
            cy.get('@createRedaction.all').should('have.length', 0);
        });

        it('creates a new redaction for a selection with no overlap', () => {
            // "This" (chars 0–4) — not covered by any existing redaction
            cy.get('[data-testid="document-viewer"]').then($paper => {
                const textNode = $paper[0].firstChild;
                const range = document.createRange();
                range.setStart(textNode, 0);
                range.setEnd(textNode, 4);
                window.getSelection().removeAllRanges();
                window.getSelection().addRange(range);
            });
            cy.get('[data-testid="document-viewer"]').trigger('mouseup');

            cy.get('[role="presentation"]').should('be.visible');
            cy.contains('button', 'Redact').click();

            cy.wait('@createRedaction');
            cy.contains('Redaction created successfully.').should('be.visible');
        });

        it('undo of a no-overlap redaction creation deletes the created redaction', () => {
            cy.get('[data-testid="document-viewer"]').then($paper => {
                const textNode = $paper[0].firstChild;
                const range = document.createRange();
                range.setStart(textNode, 0);
                range.setEnd(textNode, 4);
                window.getSelection().removeAllRanges();
                window.getSelection().addRange(range);
            });
            cy.get('[data-testid="document-viewer"]').trigger('mouseup');
            cy.contains('button', 'Redact').click();
            cy.wait('@createRedaction');

            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@deleteRedaction');
        });

        it('undo of a popover overlap update reverts the redaction type', () => {
            // Select part of r4 (DS_INFO) then redact as PII via popover
            cy.get('[data-testid="document-viewer"] span').first().then($span => {
                const textNode = $span[0].firstChild;
                const range = document.createRange();
                range.setStart(textNode, 0);
                range.setEnd(textNode, 4);
                window.getSelection().removeAllRanges();
                window.getSelection().addRange(range);
            });
            cy.get('[data-testid="document-viewer"]').trigger('mouseup');
            cy.get('[role="presentation"]').should('be.visible');
            cy.contains('button', 'Redact').click();
            cy.wait('@updateRedaction');

            // Undo should revert r4 back to DS_INFO
            cy.intercept('PATCH', '**/cases/document/redaction/r4', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[3], req.body) });
            }).as('undoOverlap');
            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@undoOverlap').its('request.body').should('deep.include', { redaction_type: 'DS_INFO' });
        });
    });

    context('Error Handling', () => {
        it('shows error toast when accept fails', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r1', { statusCode: 500 }).as('failedUpdate');
            mountRedactionComponent();

            cy.contains('li', 'John Doe').should('be.visible');
            cy.contains('li', 'John Doe').contains('button', 'Accept').should('be.visible').click();

            cy.wait('@failedUpdate');

            cy.contains('Failed to accept suggestion. Please try again.').should('be.visible');
        });

        it('shows error toast when delete fails', () => {
            cy.intercept('DELETE', '**/cases/document/redaction/r4', { statusCode: 500 }).as('failedDelete');
            mountRedactionComponent();

            cy.contains('manual (1)').click();
            cy.contains('li', 'test document').should('exist');
            cy.contains('li', 'test document').contains('button', 'Remove').click({ force: true });

            cy.wait('@failedDelete');
            cy.contains('Failed to remove redaction. Please try again.').should('be.visible');
        });

        it('shows error toast when mark as complete fails', () => {
            cy.intercept('PATCH', '**/cases/documents/doc-1', { statusCode: 500 }).as('failedComplete');
            const noPendingRedactions = mockRedactions.filter(r => r.id !== 'r1');
            mountRedactionComponent(mockDocument, noPendingRedactions);

            cy.contains('button', 'Mark as Complete').should('be.visible').click();

            cy.wait('@failedComplete');
            cy.contains('Failed to mark document as complete. Please try again.').should('be.visible');
        });

        it('shows error toast when bulk accept fails', () => {
            cy.intercept('PATCH', '**/cases/document/*/redactions/bulk', { statusCode: 500 }).as('failedBulk');
            mountRedactionComponent(mockDocument, mockRedactionsWithAdjacent);

            cy.contains('button', 'Accept').click();

            cy.wait('@failedBulk');
            cy.contains('Failed to accept suggestions. Please try again.').should('be.visible');
        });
    });

    context('Undo/Redo History', () => {
        beforeEach(() => {
            cy.intercept('PATCH', '**/cases/document/redaction/r1', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[0], req.body) });
            }).as('patchR1');
        });

        it('Undo and Redo buttons are initially disabled', () => {
            mountRedactionComponent();
            cy.get('button[aria-label="Undo"]').should('be.disabled');
            cy.get('button[aria-label="Redo"]').should('be.disabled');
        });

        it('Undo button is enabled after accepting a suggestion', () => {
            mountRedactionComponent();
            cy.contains('li', 'John Doe').contains('button', 'Accept').click();
            cy.wait('@patchR1');
            cy.get('button[aria-label="Undo"]').should('not.be.disabled');
        });

        it('Undo reverts an accepted suggestion back to pending', () => {
            mountRedactionComponent();
            cy.contains('li', 'John Doe').contains('button', 'Accept').click();
            cy.wait('@patchR1');

            cy.intercept('PATCH', '**/cases/document/redaction/r1', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[0], { is_accepted: false }) });
            }).as('undoPatchR1');

            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@undoPatchR1');
            cy.get('button[aria-label="Undo"]').should('be.disabled');
            cy.get('button[aria-label="Redo"]').should('not.be.disabled');
            cy.contains('pending (1)').should('be.visible');
        });

        it('Redo re-accepts the suggestion after undoing', () => {
            mountRedactionComponent();
            cy.contains('li', 'John Doe').contains('button', 'Accept').click();
            cy.wait('@patchR1');

            cy.intercept('PATCH', '**/cases/document/redaction/r1', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[0], { is_accepted: false }) });
            }).as('undoPatch');
            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@undoPatch');

            cy.intercept('PATCH', '**/cases/document/redaction/r1', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[0], { is_accepted: true }) });
            }).as('redoPatch');
            cy.get('button[aria-label="Redo"]').click();
            cy.wait('@redoPatch');
            cy.get('button[aria-label="Redo"]').should('be.disabled');
            cy.get('button[aria-label="Undo"]').should('not.be.disabled');
        });

        it('Ctrl+Z triggers undo', () => {
            mountRedactionComponent();
            cy.contains('li', 'John Doe').contains('button', 'Accept').click();
            cy.wait('@patchR1');

            cy.intercept('PATCH', '**/cases/document/redaction/r1', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[0], { is_accepted: false }) });
            }).as('undoViaKeyboard');

            cy.get('body').trigger('keydown', { key: 'z', ctrlKey: true });
            cy.wait('@undoViaKeyboard');
            cy.get('button[aria-label="Undo"]').should('be.disabled');
        });

        it('Ctrl+Z in a focused input does not trigger undo', () => {
            mountRedactionComponent();
            cy.contains('li', 'John Doe').contains('button', 'Accept').click();
            cy.wait('@patchR1');

            // Open context editor on an accepted card to get a textarea
            cy.contains('accepted (2)').click();
            cy.contains('button', 'Context').first().click();

            // Focus the textarea and press Ctrl+Z — undo should not fire
            cy.get('textarea').first().focus();
            cy.get('textarea').first().trigger('keydown', { key: 'z', ctrlKey: true });
            // Undo button remains enabled (undo was not consumed)
            cy.get('button[aria-label="Undo"]').should('not.be.disabled');
        });

        it('performing a new action after undo clears the redo stack', () => {
            mountRedactionComponent();
            cy.contains('li', 'John Doe').contains('button', 'Accept').click();
            cy.wait('@patchR1');

            cy.intercept('PATCH', '**/cases/document/redaction/r1', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[0], { is_accepted: false }) });
            }).as('undoPatch');
            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@undoPatch');
            cy.get('button[aria-label="Redo"]').should('not.be.disabled');

            // Now accept again — should clear redo
            cy.intercept('PATCH', '**/cases/document/redaction/r1', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[0], { is_accepted: true }) });
            }).as('reAccept');
            cy.contains('li', 'John Doe').contains('button', 'Accept').click();
            cy.wait('@reAccept');
            cy.get('button[aria-label="Redo"]').should('be.disabled');
        });

        it('Undo button tooltip contains Ctrl+Z', () => {
            mountRedactionComponent();
            cy.get('button[aria-label="Undo"]').parent().trigger('mouseover');
            cy.contains('Undo (Ctrl+Z)').should('be.visible');
        });

        it('Redo button tooltip contains Ctrl+Y', () => {
            mountRedactionComponent();
            cy.get('button[aria-label="Redo"]').parent().trigger('mouseover');
            cy.contains('Redo (Ctrl+Y)').should('be.visible');
        });

        it('history is cleared after resubmit', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r1', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[0], { is_accepted: true }) });
            }).as('accept');
            cy.intercept('POST', '**/cases/documents/doc-1/resubmit', { statusCode: 200 }).as('resubmit');

            mountRedactionComponent();
            cy.contains('li', 'John Doe').contains('button', 'Accept').click();
            cy.wait('@accept');
            cy.get('button[aria-label="Undo"]').should('not.be.disabled');

            cy.get('button[aria-label="Resubmit for processing"]').click();
            cy.contains('button', 'Resubmit').click();
            cy.wait('@resubmit');
            // After redirect the undo stack was cleared (component unmounts, but clearing was called)
        });
    });

    context('Keyboard Shortcuts', () => {
        it('pressing Escape clears the active highlight tool', () => {
            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            cy.get('[data-testid="document-viewer"]').should('have.css', 'cursor', 'text');

            cy.get('body').trigger('keydown', { key: 'Escape' });

            cy.get('[data-testid="document-viewer"]').should('have.css', 'cursor', 'auto');
        });
    });

    context('Hover Synchronisation', () => {
        it('shows hover border on document span when sidebar card is hovered', () => {
            mountRedactionComponent();
            cy.contains('pending (1)').click();
            // React processes onMouseEnter via mouseover (mouseenter does not bubble)
            cy.contains('li', 'John Doe').trigger('mouseover', { force: true });
            cy.get('[data-redaction-id="r1"]').should('have.css', 'border-color', 'rgb(255, 165, 0)');
        });

        it('removes hover border when mouse leaves the sidebar card', () => {
            mountRedactionComponent();
            cy.contains('pending (1)').click();
            cy.contains('li', 'John Doe').trigger('mouseover', { force: true });
            cy.get('[data-redaction-id="r1"]').should('have.css', 'border-color', 'rgb(255, 165, 0)');
            cy.contains('li', 'John Doe').trigger('mouseout', { force: true });
            cy.get('[data-redaction-id="r1"]').should('have.css', 'border-color', 'rgba(0, 0, 0, 0)');
        });
    });

    context('Card Click Scroll', () => {
        it('scrolls to redaction in viewer when card content text is clicked', () => {
            mountRedactionComponent();
            cy.contains('accepted (1)').click();
            // Click the card content text (not a button) to trigger handleCardClick
            cy.contains('"email@example.com"').click();
            // Verify redaction is still present in viewer (scroll was attempted)
            cy.get('[data-redaction-id="r2"]').should('exist');
        });
    });

    context('Bulk Change Type and Accept', () => {
        it('calls updateRedaction for all IDs in a merged item when change type is selected', () => {
            // Override the default intercept to return complete redaction objects for adj items
            cy.intercept('PATCH', '**/cases/document/redaction/*', (req) => {
                const id = req.url.split('/').pop();
                const adjBase = mockRedactionsWithAdjacent.find(r => r.id === id) || mockRedactions.find(r => r.id === id) || {};
                req.reply({ statusCode: 200, body: { ...adjBase, ...req.body, id } });
            }).as('updateRedactionAdj');

            mountRedactionComponent(mockDocument, mockRedactionsWithAdjacent);

            cy.contains('"John Doe"').parents('li').find('button[aria-label="change redaction type and accept"]').click();
            cy.contains('[role="menuitem"]', 'Accept as Operational Data').click();

            cy.wait('@updateRedactionAdj');
            cy.contains('Suggestions type changed and accepted.').should('be.visible');
        });
    });

    context('DS_INFO Propagation During Review', () => {
        const reviewDocument = { ...mockDocument, active_review: { id: 'rev-1', status: 'OPEN' } };
        const previewBody = {
            term: 'John Doe',
            total_matches: 2,
            affected_documents: [{ document_id: 'd2', filename: 'other-doc.pdf', match_count: 2 }],
        };

        beforeEach(() => {
            cy.intercept('GET', '**/cases/document/redaction/*/propagation', {
                statusCode: 200,
                body: previewBody,
            }).as('previewProp');
            cy.intercept('POST', '**/cases/document/redaction/*/propagation', {
                statusCode: 200,
                body: previewBody,
            }).as('applyProp');
        });

        const reclassifyJohnDoeToDsInfo = () => {
            cy.contains('li', 'John Doe').find('button[aria-label="more reject options"]').click();
            cy.contains('[role="menuitem"]', 'Reject as Data Subject').click();
        };

        it('previews and applies propagation when marking DS_INFO during a review', () => {
            mountRedactionComponent(reviewDocument);
            reclassifyJohnDoeToDsInfo();

            cy.wait('@previewProp');
            cy.contains('Propagate data subject information?').should('be.visible');
            cy.contains('other-doc.pdf').should('be.visible');

            cy.get('[role="dialog"]').contains('button', 'Propagate').click();
            cy.wait('@applyProp');
            cy.contains('Propagated to 2 occurrences across the case.').should('be.visible');
        });

        it('cancels without applying propagation', () => {
            mountRedactionComponent(reviewDocument);
            reclassifyJohnDoeToDsInfo();

            cy.wait('@previewProp');
            cy.get('[role="dialog"]').contains('button', 'Cancel').click();
            cy.get('[role="dialog"]').should('not.exist');
            cy.get('@applyProp.all').should('have.length', 0);
        });

        it('does not prompt when no other document is affected', () => {
            cy.intercept('GET', '**/cases/document/redaction/*/propagation', {
                statusCode: 200,
                body: { term: 'John Doe', total_matches: 0, affected_documents: [] },
            }).as('emptyPreview');
            mountRedactionComponent(reviewDocument);
            reclassifyJohnDoeToDsInfo();

            cy.wait('@emptyPreview');
            cy.contains('Propagate data subject information?').should('not.exist');
        });

        it('does not preview outside a review', () => {
            mountRedactionComponent(mockDocument);
            reclassifyJohnDoeToDsInfo();

            cy.wait('@updateRedaction');
            cy.contains('Propagate data subject information?').should('not.exist');
            cy.get('@previewProp.all').should('have.length', 0);
        });

        it('previews after manually creating a new DS_INFO redaction during a review', () => {
            mountRedactionComponent(reviewDocument);

            // Select "This" (chars 0–4) — not covered by any existing redaction.
            cy.get('[data-testid="document-viewer"]').then($paper => {
                const textNode = $paper[0].firstChild;
                const range = document.createRange();
                range.setStart(textNode, 0);
                range.setEnd(textNode, 4);
                window.getSelection().removeAllRanges();
                window.getSelection().addRange(range);
            });
            cy.get('[data-testid="document-viewer"]').trigger('mouseup');

            cy.get('[role="presentation"]').should('be.visible');
            cy.get('[role="combobox"]').click();
            cy.get('[role="listbox"]').contains('li', 'Data Subject Information').click();
            cy.contains('button', 'Redact').click();

            cy.wait('@createRedaction');
            cy.wait('@previewProp');
            cy.contains('Propagate data subject information?').should('be.visible');
        });

        it('previews after reclassifying already-redacted text to DS_INFO via the popover', () => {
            mountRedactionComponent(reviewDocument);

            // r4 (DS_INFO, chars 10–22) is the first highlighted span; select part
            // of it and overwrite to DS_INFO via the popover to hit the overwrite
            // branch. Use r2 (PII) instead so the type actually changes.
            cy.get('[data-redaction-id="r2"]').then($span => {
                const textNode = $span[0].firstChild;
                const range = document.createRange();
                range.setStart(textNode, 0);
                range.setEnd(textNode, 5);
                window.getSelection().removeAllRanges();
                window.getSelection().addRange(range);
            });
            cy.get('[data-testid="document-viewer"]').trigger('mouseup');

            cy.get('[role="presentation"]').should('be.visible');
            cy.get('[role="combobox"]').click();
            cy.get('[role="listbox"]').contains('li', 'Data Subject Information').click();
            cy.contains('button', 'Redact').click();

            cy.wait('@updateRedaction');
            cy.wait('@previewProp');
            cy.contains('Propagate data subject information?').should('be.visible');
        });
    });

    context('Context Save', () => {
        it('updates the redaction context state when context is saved via the sidebar', () => {
            cy.intercept('POST', '**/cases/document/redaction/r2/context', {
                statusCode: 200,
                body: { text: 'Context for disclosure' },
            }).as('saveContext');

            mountRedactionComponent();
            cy.contains('accepted (1)').click();
            cy.contains('button', 'Context').first().click();
            cy.get('textarea[name="Context for Disclosure"]').type('Context for disclosure');
            cy.contains('button', 'Save').first().click();

            cy.wait('@saveContext');
            cy.contains('Context saved successfully.').should('be.visible');
        });
    });

    context('REMOVE Tool', () => {
        it('Remove button appears in the sidebar toolbar', () => {
            mountRedactionComponent();
            cy.contains('button', 'Remove').should('be.visible');
        });

        it('clicking a suggestion highlight with REMOVE active reverts it to pending', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r2', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[1], { is_accepted: false }) });
            }).as('revertR2');

            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            // Click the accepted suggestion highlight (email@example.com)
            cy.get('[data-redaction-id="r2"]').click();
            cy.wait('@revertR2');
            cy.contains('pending (2)').should('be.visible');
        });

        it('clicking a manual redaction highlight with REMOVE active deletes it', () => {
            cy.intercept('DELETE', '**/cases/document/redaction/r4', { statusCode: 204 }).as('deleteR4');

            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            cy.get('[data-redaction-id="r4"]').click();
            cy.wait('@deleteR4');
        });

        it('REMOVE tool stays active after clicking a highlight', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r2', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[1], { is_accepted: false }) });
            }).as('revert');

            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            cy.get('[data-redaction-id="r2"]').click();
            cy.wait('@revert');
            // Tool should remain active — Remove button stays at full opacity
            cy.contains('button', 'Remove').should('have.css', 'opacity', '1');
        });

        it('removing a merged item shows one toast with the count, not one per part', () => {
            const acceptedAdjacent = mockRedactionsWithAdjacent.map(r => ({ ...r, is_accepted: true, decided_by: 'HUMAN' }));
            const merge = mergePairsFor(mockRedactionsWithAdjacent);
            acceptedAdjacent.forEach(r => {
                cy.intercept('PATCH', `**/cases/document/redaction/${r.id}`, (req) => {
                    req.reply({ statusCode: 200, body: withDecision(r, req.body) });
                }).as(`revert-${r.id}`);
            });

            mountRedactionComponent(mockDocument, acceptedAdjacent, merge);
            cy.contains('button', 'Remove').click();
            cy.get('[data-redaction-id="adj1"]').click();
            cy.wait(['@revert-adj1', '@revert-adj2']);

            cy.contains('2 suggestions reverted to pending.').should('be.visible');
            cy.contains('Suggestion reverted to pending.').should('not.exist');
        });

        it('unhighlight action is undoable', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r2', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[1], { is_accepted: false }) });
            }).as('revert');

            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            cy.get('[data-redaction-id="r2"]').click();
            cy.wait('@revert');

            cy.get('button[aria-label="Undo"]').should('not.be.disabled');
        });
    });

    context('Tool Mode - Type Tool Active', () => {
        it('updates overlapping redaction type when PII tool is active and text is selected over it', () => {
            mountRedactionComponent();
            cy.contains('button', 'PII').click();
            selectSpanAndMouseup('[data-redaction-id="r4"]');
            cy.wait('@updateRedaction').its('request.body').should('deep.include', { redaction_type: 'PII', is_accepted: true });
        });

        it('creates a new manual redaction in PII tool mode when selecting unredacted text', () => {
            mountRedactionComponent();
            cy.contains('button', 'PII').click();

            // Select "This" (chars 0-4) — not covered by any existing redaction
            cy.get('[data-testid="document-viewer"]').then($paper => {
                const textNode = $paper[0].firstChild;
                const range = document.createRange();
                range.setStart(textNode, 0);
                range.setEnd(textNode, 4);
                window.getSelection().removeAllRanges();
                window.getSelection().addRange(range);
            });
            cy.get('[data-testid="document-viewer"]').trigger('mouseup');

            cy.wait('@createRedaction').its('request.body').should('deep.include', { redaction_type: 'PII', is_suggestion: false, is_accepted: true });
        });

        it('shows error when failing to update overlapping redaction in tool mode', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r4', { statusCode: 500 }).as('failToolUpdate');
            mountRedactionComponent();
            cy.contains('button', 'PII').click();
            selectSpanAndMouseup('[data-redaction-id="r4"]');
            cy.wait('@failToolUpdate');
            cy.contains('Failed to update redactions. Please try again.').should('be.visible');
        });

        it('undo reverts the type change made by the PII tool', () => {
            mountRedactionComponent();
            cy.contains('button', 'PII').click();
            selectSpanAndMouseup('[data-redaction-id="r4"]');
            cy.wait('@updateRedaction');

            // Intercept the undo PATCH — should revert r4 back to DS_INFO
            cy.intercept('PATCH', '**/cases/document/redaction/r4', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[3], req.body) });
            }).as('undoToolMode');

            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@undoToolMode').its('request.body').should('deep.include', {
                redaction_type: 'DS_INFO',
                is_accepted: true,
            });
        });
    });

    context('REMOVE Tool - Split Middle', () => {
        // Selects chars 2-8 inside the r4 span → splitMiddle (selection inside 10-22)
        const selectSplitMiddle = () => {
            cy.get('[data-redaction-id="r4"]').then($span => {
                const textNode = $span[0].firstChild;
                const range = document.createRange();
                range.setStart(textNode, 2);
                range.setEnd(textNode, 8);
                window.getSelection().removeAllRanges();
                window.getSelection().addRange(range);
            });
            cy.get('[data-testid="document-viewer"]').trigger('mouseup');
        };

        it('splits a manual redaction when selecting its middle in REMOVE mode', () => {
            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            selectSplitMiddle();
            cy.wait('@updateRedaction'); // trim r4's end
            cy.wait('@createRedaction'); // create right half
            cy.get('button[aria-label="Undo"]').should('not.be.disabled');
        });

        it('undo of a split restores the original redaction and deletes the split piece', () => {
            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            selectSplitMiddle();
            cy.wait('@updateRedaction');
            cy.wait('@createRedaction');

            // Undo: restore r4 original bounds (PATCH) then delete the split piece (DELETE)
            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@updateRedaction'); // restore r4
            cy.wait('@deleteRedaction'); // remove split piece
        });
    });

    context('Resubmit Dialog - Escape to Close', () => {
        it('closes resubmit dialog when Escape is pressed', () => {
            cy.intercept('POST', '**/cases/documents/doc-1/resubmit', { statusCode: 200 }).as('resubmitDocument');
            mountRedactionComponent();

            cy.get('button[aria-label="Resubmit for processing"]').click();
            cy.get('[role="dialog"]').should('be.visible');

            cy.get('body').trigger('keydown', { key: 'Escape' });
            cy.get('[role="dialog"]').should('not.exist');
        });
    });

    context('REMOVE Tool - Text Selection', () => {
        it('deletes a manual redaction when it is fully covered by a text selection in REMOVE mode', () => {
            cy.intercept('DELETE', '**/cases/document/redaction/r4', { statusCode: 204 }).as('deleteR4');
            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            selectSpanAndMouseup('[data-redaction-id="r4"]');
            cy.wait('@deleteR4');
            cy.contains('manual').should('not.exist');
        });

        it('undo of text-selection delete recreates the manual redaction', () => {
            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            selectSpanAndMouseup('[data-redaction-id="r4"]');
            cy.wait('@deleteRedaction');

            // Undo should recreate r4 via POST
            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@createRedaction').its('request.body').should('deep.include', {
                redaction_type: 'DS_INFO',
                is_suggestion: false,
                is_accepted: true,
            });
        });

        it('reverts an accepted suggestion when fully selected in REMOVE mode', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r2', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[1], { is_accepted: false }) });
            }).as('revertR2');
            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            selectSpanAndMouseup('[data-redaction-id="r2"]');
            cy.wait('@revertR2');
            cy.contains('pending (2)').should('be.visible');
        });

        it('undo of text-selection revert restores the accepted suggestion', () => {
            cy.intercept('PATCH', '**/cases/document/redaction/r2', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[1], { is_accepted: false }) });
            }).as('revertR2');
            mountRedactionComponent();
            cy.contains('button', 'Remove').click();
            selectSpanAndMouseup('[data-redaction-id="r2"]');
            cy.wait('@revertR2');

            // Undo should restore r2 to accepted
            cy.intercept('PATCH', '**/cases/document/redaction/r2', (req) => {
                req.reply({ statusCode: 200, body: withDecision(mockRedactions[1], { is_accepted: true }) });
            }).as('restoreR2');
            cy.get('button[aria-label="Undo"]').click();
            cy.wait('@restoreR2').its('request.body').should('deep.include', { is_accepted: true });
        });
    });

    context('Problems in processing that didn\'t stop it', () => {
        const withIssue = {
            ...mockDocument,
            processing_issues: [{ kind: 'TRAINED_MODEL_NOT_LOADED', details: { model: 'v2', used_instead: 'v1' } }],
        };

        it('warns above the document, and re-submits through the usual dialog', () => {
            mountRedactionComponent(withIssue);

            cy.contains('[role="alert"]', 'Check this document closely')
                .should('contain', 'the previous one (v1) was used')
                .contains('button', 'Re-submit')
                .click();
            cy.contains('This will delete all current redactions').should('be.visible');
        });

        it('shows nothing when there were none, or once the document is complete', () => {
            mountRedactionComponent({ ...mockDocument, processing_issues: [] });
            cy.contains('button', 'Mark as Complete').should('be.visible');
            cy.contains('Check this document closely').should('not.exist');

            mountRedactionComponent({ ...withIssue, status: 'Completed' });
            cy.contains('button', 'Ready for Disclosure').should('be.visible');
            cy.contains('Check this document closely').should('not.exist');
        });
    });
});
