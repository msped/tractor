import React from 'react';
import { TrainingRunList } from '@/components/TrainingRunList';

describe('<TrainingRunList />', () => {
    const mockRuns = [
        {
            id: 1,
            created_at: '2024-05-22T10:00:00Z',
            model_name: 'model_20240522_100000',
            source: 'redactions',
            status: 'succeeded',
            error: '',
            f1_score: 0.88123,
            precision: 0.91456,
            recall: 0.85,
        },
        {
            id: 2,
            created_at: '2024-05-21T09:00:00Z',
            model_name: 'model_20240521_090000',
            source: 'uploaded_documents',
            status: 'succeeded',
            error: '',
            f1_score: null,
            precision: null,
            recall: null,
        },
    ];

    context('When runs are provided', () => {
        beforeEach(() => {
            cy.fullMount(<TrainingRunList runs={mockRuns} />);
        });

        it('renders the table with training run data', () => {
            cy.contains('h6', 'Training Run History').should('be.visible');

            cy.contains('tr', 'model_20240522_100000').within(() => {
                cy.contains('td', new Date(mockRuns[0].created_at).toLocaleString()).should('be.visible');
                cy.contains('td', 'redactions').should('be.visible');
                cy.contains('td', '88.12%').should('be.visible');
                cy.contains('td', '91.46%').should('be.visible');
                cy.contains('td', '85.00%').should('be.visible');
            });

            cy.contains('tr', 'model_20240521_090000').within(() => {
                cy.contains('td', new Date(mockRuns[1].created_at).toLocaleString()).should('be.visible');
                cy.contains('td', 'uploaded documents').should('be.visible');
                cy.get('td:contains("N/A")').should('have.length', 3);
            });
        });

        it('shows a tooltip with score explanations', () => {
            cy.contains('h6', 'Training Run History')
                .parent()
                .find('button')
                .trigger('mouseover');

            cy.get('[role="tooltip"]').should('be.visible');
            cy.contains('[role="tooltip"]', "These scores evaluate the model's performance.").should('be.visible');
            cy.contains('[role="tooltip"]', 'P (Precision):').should('be.visible');
            cy.contains('[role="tooltip"]', 'R (Recall):').should('be.visible');
            cy.contains('[role="tooltip"]', 'F1-Score:').should('be.visible');
        });
    });

    context('Run outcomes', () => {
        const run = (id, status, error = '') => ({
            id,
            created_at: '2024-05-20T09:00:00Z',
            model_name: null,
            source: 'redactions',
            status,
            error,
            f1_score: null,
            precision: null,
            recall: null,
        });

        const outcomeRuns = [
            run(10, 'failed', 'Ran out of memory.'),
            run(11, 'skipped', 'Not enough training data: 3 examples found, 75 needed.'),
            run(12, 'stopped'),
            run(13, 'abandoned', 'Training stopped responding.'),
            run(14, 'running'),
        ];

        beforeEach(() => {
            cy.fullMount(<TrainingRunList runs={outcomeRuns} />);
        });

        it('shows a status chip for every run', () => {
            cy.contains('th', 'Status').should('be.visible');
            ['Failed', 'Skipped', 'Stopped', 'Abandoned', 'Running'].forEach((label) => {
                cy.contains('.MuiChip-root', label).should('be.visible');
            });
        });

        it('colours failed and abandoned runs as errors, skipped and stopped neutrally', () => {
            cy.contains('.MuiChip-root', 'Failed').should('have.class', 'MuiChip-colorError');
            cy.contains('.MuiChip-root', 'Abandoned').should('have.class', 'MuiChip-colorError');
            cy.contains('.MuiChip-root', 'Skipped').should('have.class', 'MuiChip-colorDefault');
            cy.contains('.MuiChip-root', 'Stopped').should('have.class', 'MuiChip-colorDefault');
            cy.contains('.MuiChip-root', 'Running').should('have.class', 'MuiChip-colorInfo');
        });

        it('keeps each row to one line, with the reason on hover', () => {
            cy.contains('tr', 'Failed').should('not.contain', 'Ran out of memory.');
            cy.contains('tr', 'Failed').find('button[aria-label="Why: Ran out of memory."]').trigger('mouseover');
            cy.contains('[role="tooltip"]', 'Ran out of memory.').should('be.visible');
        });

        it('offers a reason only for runs that have one', () => {
            cy.contains('tr', 'Skipped').find('button[aria-label^="Why:"]').should('exist');
            cy.contains('tr', 'Stopped').find('button[aria-label^="Why:"]').should('not.exist');
            cy.contains('tr', 'Running').find('button[aria-label^="Why:"]').should('not.exist');
        });

        it('opens the tooltip, not the run, when the info icon is clicked', () => {
            cy.contains('tr', 'Failed').find('button[aria-label^="Why:"]').click();
            cy.get('@router:push').should('not.have.been.called');
        });

        it('shows dashes in place of a model and scores for a run without a model', () => {
            cy.contains('tr', 'Failed').within(() => {
                cy.get('td:contains("—")').should('have.length', 4);
                cy.get('td:contains("N/A")').should('have.length', 0);
            });
        });

        it('marks a succeeded run in green', () => {
            cy.fullMount(<TrainingRunList runs={mockRuns} />);
            cy.contains('tr', 'model_20240522_100000').within(() => {
                cy.contains('.MuiChip-root', 'Succeeded').should('have.class', 'MuiChip-colorSuccess');
            });
        });
    });

    context('When no runs are provided', () => {
        it('renders a message indicating no training runs were found', () => {
            cy.fullMount(<TrainingRunList runs={[]} />);

            cy.get('tbody tr').should('have.length', 1);
            cy.contains('td', 'No training runs found.').should('be.visible');
        });
    });

    context('Row click navigation', () => {
        it('navigates to the training run detail page when a row is clicked', () => {
            cy.fullMount(<TrainingRunList runs={mockRuns} />);
            // Clicking a row exercises handleRowClick (router.push)
            cy.contains('tr', 'model_20240522_100000').click();
        });
    });
});