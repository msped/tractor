import React from 'react';
import { DocumentListItem } from './DocumentListItem';
import * as documentService from '@/services/documentService';

describe('<DocumentListItem />', () => {
    const caseId = 'case-123';
    const baseDoc = {
        id: 'doc-456',
        filename: 'test-document.pdf',
        uploaded_at: '2024-01-15T10:30:00Z',
        status: 'Ready for Review',
    };

    const mountOpts = { mockSession: { user: { id: '1', name: 'Test User', email: 'test@example.com' }, session: { token: 'fake-token', userId: '1' } } };

    it('renders document details correctly', () => {
        cy.fullMount(
            <DocumentListItem doc={baseDoc} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={false} />,
            mountOpts
        );

        cy.contains('test-document.pdf').should('be.visible');
        cy.contains('Uploaded: 15/01/2024').should('be.visible');
        cy.contains('Ready for Review').should('be.visible');
    });

    context('Status-based rendering', () => {
        it('shows a "Review" button for "Ready for Review" status', () => {
            cy.fullMount(
                <DocumentListItem doc={baseDoc} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={false} />,
                mountOpts
            );

            cy.contains('a', 'Review')
                .should('be.visible')
                .and('have.attr', 'href', `/cases/${caseId}/document/${baseDoc.id}/review`);
            cy.contains('a', 'Open').should('not.exist');
        });

        it('shows an "Open" button for "Completed" status', () => {
            const completedDoc = { ...baseDoc, status: 'Completed' };
            cy.fullMount(
                <DocumentListItem doc={completedDoc} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={false} />,
                mountOpts
            );

            cy.contains('a', 'Open')
                .should('be.visible')
                .and('have.attr', 'href', `/cases/${caseId}/document/${baseDoc.id}/view`);
            cy.contains('a', 'Review').should('not.exist');
        });

        it('shows a spinner icon for "Processing" status', () => {
            const processingDoc = { ...baseDoc, status: 'Processing' };
            cy.fullMount(
                <DocumentListItem doc={processingDoc} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={false} />,
                mountOpts
            );

            cy.get('[role="progressbar"]').should('be.visible').parent().contains('Processing');
            cy.contains('button', 'Review').should('not.exist');
            cy.contains('button', 'Open').should('not.exist');
        });
    });

    context('Delete functionality', () => {
        it('calls the onDelete prop when the delete button is clicked', () => {
            const onDelete = cy.stub().as('onDeleteStub');
            cy.fullMount(
                <DocumentListItem doc={baseDoc} caseId={caseId} onDelete={onDelete} handleDocumentUpdate={() => {}} isCaseFinalised={false} />,
                mountOpts
            );

            cy.get('button[aria-label="delete"]').click();
            cy.get('@onDeleteStub').should('have.been.calledOnceWith', baseDoc.id);
        });

        it('disables the delete button when the case is finalised', () => {
            cy.fullMount(
                <DocumentListItem doc={baseDoc} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={true} />,
                mountOpts
            );

            cy.get('button[aria-label="delete"]').should('be.disabled');
        });

        it('allows deletion from a finalised case when told it can be', () => {
            cy.fullMount(
                <DocumentListItem doc={baseDoc} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={true} canDelete={true} />,
                mountOpts
            );

            cy.get('button[aria-label="delete"]').should('not.be.disabled');
        });

        it('shows a tooltip on the disabled delete button when case is finalised', () => {
            cy.fullMount(
                <DocumentListItem doc={baseDoc} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={true} />,
                mountOpts
            );

            cy.get('button[aria-label="delete"]').trigger('mouseover', { force: true });
            cy.contains('Cannot delete documents from a finalised case.').should('be.visible');
        });
    });

    context('Polling for status updates', () => {
        beforeEach(() => {
            cy.clock();
        });

        it('polls for status and calls update when status changes from "Processing"', () => {
            const processingDoc = { ...baseDoc, status: 'Processing' };
            const updatedDoc = { ...baseDoc, status: 'Ready for Review' };
            const handleUpdate = cy.stub().as('handleUpdateStub');

            cy.intercept('GET', `/api/cases/documents/${processingDoc.id}`, {status: 200, body: updatedDoc }).as('getDocumentStub');

            cy.fullMount(
                <DocumentListItem
                    doc={processingDoc}
                    caseId={caseId}
                    onDelete={() => {}}
                    handleDocumentUpdate={handleUpdate}
                    isCaseFinalised={false}
                />,
                mountOpts
            );

            cy.contains('Processing').should('be.visible');

            cy.tick(5000);

            cy.get('@handleUpdateStub').should('have.been.calledOnce');
        });

        it('does not poll if status is not "Processing"', () => {
            const handleUpdate = cy.stub().as('handleUpdateStub');
            cy.stub(documentService, 'getDocument').as('getDocumentStub');

            cy.fullMount(
                <DocumentListItem doc={baseDoc} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={handleUpdate} isCaseFinalised={false} />,
                mountOpts
            );

            cy.tick(10000);
            cy.get('@getDocumentStub').should('not.have.been.called');
        });
    });

    context('Cancel processing', () => {
        it('shows a cancel button when status is "Processing"', () => {
            const processingDoc = { ...baseDoc, status: 'Processing' };
            const onCancelProcessing = cy.stub().as('onCancelStub');

            cy.fullMount(
                <DocumentListItem
                    doc={processingDoc}
                    caseId={caseId}
                    onDelete={() => {}}
                    onCancelProcessing={onCancelProcessing}
                    handleDocumentUpdate={() => {}}
                    isCaseFinalised={false}
                />,
                mountOpts
            );

            cy.get('button[aria-label="cancel processing"]')
                .should('be.visible')
                .click();

            cy.get('@onCancelStub').should('have.been.calledOnceWith', processingDoc.id);
        });

        it('does not show a cancel button when status is not "Processing"', () => {
            cy.fullMount(
                <DocumentListItem
                    doc={baseDoc}
                    caseId={caseId}
                    onDelete={() => {}}
                    onCancelProcessing={() => {}}
                    handleDocumentUpdate={() => {}}
                    isCaseFinalised={false}
                />,
                mountOpts
            );

            cy.get('button[aria-label="cancel processing"]').should('not.exist');
        });
    });

    context('Waiting for training', () => {
        const waitingDoc = { ...baseDoc, status: 'Waiting for training' };

        it('shows the status, a cancel button and no resubmit or open buttons', () => {
            const onCancelProcessing = cy.stub().as('onCancelStub');
            cy.fullMount(
                <DocumentListItem
                    doc={waitingDoc}
                    caseId={caseId}
                    onDelete={() => {}}
                    onResubmit={() => {}}
                    onCancelProcessing={onCancelProcessing}
                    handleDocumentUpdate={() => {}}
                    isCaseFinalised={false}
                />,
                mountOpts
            );

            cy.contains('Waiting for training').should('be.visible');
            cy.get('button[aria-label="resubmit"]').should('not.exist');
            cy.contains('a', 'Review').should('not.exist');
            cy.contains('a', 'Open').should('not.exist');

            cy.get('button[aria-label="cancel processing"]').click();
            cy.get('@onCancelStub').should('have.been.calledOnceWith', waitingDoc.id);
        });

        it('keeps polling and updates once training releases it', () => {
            cy.clock();
            const handleUpdate = cy.stub().as('handleUpdateStub');
            cy.intercept('GET', `/api/cases/documents/${waitingDoc.id}`, {
                statusCode: 200,
                body: { ...waitingDoc, status: 'Processing' },
            });

            cy.fullMount(
                <DocumentListItem doc={waitingDoc} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={handleUpdate} isCaseFinalised={false} />,
                mountOpts
            );

            cy.contains('Waiting for training').should('be.visible');
            cy.tick(5000);
            cy.get('@handleUpdateStub').should('have.been.calledOnce');
        });

        it('does not update while it is still waiting', () => {
            cy.clock();
            const handleUpdate = cy.stub().as('handleUpdateStub');
            cy.intercept('GET', `/api/cases/documents/${waitingDoc.id}`, {
                statusCode: 200,
                body: waitingDoc,
            }).as('getDocument');

            cy.fullMount(
                <DocumentListItem doc={waitingDoc} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={handleUpdate} isCaseFinalised={false} />,
                mountOpts
            );

            cy.contains('Waiting for training').should('be.visible');
            cy.tick(5000);
            cy.wait('@getDocument');
            cy.get('@handleUpdateStub').should('not.have.been.called');
        });
    });

    context('Unprocessed status', () => {
        it('shows a resubmit button for "Unprocessed" status', () => {
            const unprocessedDoc = { ...baseDoc, status: 'Unprocessed' };
            const onResubmit = cy.stub().as('onResubmitStub');

            cy.fullMount(
                <DocumentListItem
                    doc={unprocessedDoc}
                    caseId={caseId}
                    onDelete={() => {}}
                    onResubmit={onResubmit}
                    onCancelProcessing={() => {}}
                    handleDocumentUpdate={() => {}}
                    isCaseFinalised={false}
                />,
                mountOpts
            );

            cy.get('button[aria-label="resubmit"]')
                .should('be.visible')
                .click();

            cy.get('@onResubmitStub').should('have.been.calledOnceWith', unprocessedDoc.id);
        });

        it('renders the "Unprocessed" status chip with default color', () => {
            const unprocessedDoc = { ...baseDoc, status: 'Unprocessed' };

            cy.fullMount(
                <DocumentListItem
                    doc={unprocessedDoc}
                    caseId={caseId}
                    onDelete={() => {}}
                    onResubmit={() => {}}
                    onCancelProcessing={() => {}}
                    handleDocumentUpdate={() => {}}
                    isCaseFinalised={false}
                />,
                mountOpts
            );

            cy.contains('Unprocessed').should('be.visible');
        });
    });

    context('Resubmission handling', () => {
        it('shows "Resubmit" button for "Error" status and calls onResubmit when clicked', () => {
            const resubmitDoc = { ...baseDoc, status: 'Error' };
            const onResubmit = cy.stub().as('onResubmitStub');

            cy.fullMount(
                <DocumentListItem doc={resubmitDoc} caseId={caseId} onDelete={() => {}} onResubmit={onResubmit} handleDocumentUpdate={() => {}} isCaseFinalised={false} />,
                mountOpts
            );

            cy.get('button[aria-label="resubmit"]')
                .should('be.visible')
                .click();

            cy.get('@onResubmitStub').should('have.been.calledOnceWith', resubmitDoc.id);
        });

        it('disables the resubmit button when the case is finalised', () => {
            const resubmitDoc = { ...baseDoc, status: 'Error' };
            cy.fullMount(
                <DocumentListItem doc={resubmitDoc} caseId={caseId} onDelete={() => {}} onResubmit={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={true} />,
                mountOpts
            );

            cy.get('button[aria-label="resubmit"]').should('be.disabled');
        });
    });

    context('Problems that didn\'t stop processing', () => {
        const processing_issues = [{ kind: 'TRAINED_MODEL_NOT_LOADED', details: { model: 'v2' } }];
        const mountWith = (doc) => cy.fullMount(
            <DocumentListItem doc={{ ...baseDoc, ...doc }} caseId={caseId} onDelete={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={false} />,
            mountOpts
        );

        it('shows them on a document ready for review', () => {
            mountWith({ processing_issues });
            cy.contains("The trained model couldn't be loaded").should('be.visible');
            // The buttons are laid over the row, so text can run under them.
            cy.contains('a', 'Review').then(([button]) => {
                cy.contains('span', "The trained model couldn't be loaded").should(([line]) => {
                    expect(line.getBoundingClientRect().right).to.be.at.most(button.getBoundingClientRect().left);
                });
            });
        });

        it('stops showing them once the document is complete', () => {
            mountWith({ processing_issues, status: 'Completed' });
            cy.contains('a', 'Open').should('be.visible');
            cy.contains("couldn't be loaded").should('not.exist');
        });
    });

    context('Why a document is in Error', () => {
        const reasons = [
            ['timed_out', 'Processing took longer than the time limit. Re-submit to try again.'],
            ['no_text', 'No text could be read from this file.'],
            ['interrupted', 'Processing stopped before it finished. Re-submit to try again.'],
            ['failed', 'Processing failed. Re-submit to try again.'],
        ];

        reasons.forEach(([reason, message]) => {
            it(`explains "${reason}"`, () => {
                const errorDoc = { ...baseDoc, status: 'Error', processing_error: reason };
                cy.fullMount(
                    <DocumentListItem doc={errorDoc} caseId={caseId} onDelete={() => {}} onResubmit={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={false} />,
                    mountOpts
                );

                cy.contains(message).should('be.visible');
                cy.contains('Uploaded: 15/01/2024').should('be.visible');
            });
        });

        it('shows no reason when there is none', () => {
            const errorDoc = { ...baseDoc, status: 'Error', processing_error: null };
            cy.fullMount(
                <DocumentListItem doc={errorDoc} caseId={caseId} onDelete={() => {}} onResubmit={() => {}} handleDocumentUpdate={() => {}} isCaseFinalised={false} />,
                mountOpts
            );

            cy.contains('Uploaded: 15/01/2024').should('be.visible');
            cy.contains('Re-submit to try again').should('not.exist');
        });
    });
});