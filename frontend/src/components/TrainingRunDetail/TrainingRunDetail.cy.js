import React from 'react';
import { TrainingRunDetail } from '@/components/TrainingRunDetail';

describe('<TrainingRunDetail />', () => {
    const base = {
        id: 'run-1',
        source: 'both',
        created_at: '2026-12-13T09:00:00Z',
        finished_at: '2026-12-13T09:35:00Z',
        training_documents: [],
        case_documents: [],
    };

    const succeeded = {
        ...base,
        status: 'succeeded',
        error: '',
        model_name: 'model_both_20261213_090000',
        f1_score: 0.9704,
        precision: 0.9808,
        recall: 0.9601,
        training_documents: [
            { id: 't1', name: 'Highlights.docx', created_at: '2026-12-01T10:00:00Z', original_file: '/media/training_docs/highlights.docx' },
        ],
        case_documents: [
            { id: 'c1', filename: 'statement.pdf', case_id: 'case-1' },
        ],
    };

    const failed = {
        ...base,
        status: 'failed',
        error: 'Ran out of memory.',
        model_name: null,
        f1_score: null,
        precision: null,
        recall: null,
        training_documents: [
            { id: 't2', name: 'Collected.docx', created_at: '2026-12-02T10:00:00Z', original_file: '/media/training_docs/collected.docx' },
        ],
    };

    context('A run that succeeded', () => {
        beforeEach(() => {
            cy.fullMount(<TrainingRunDetail run={succeeded} />);
        });

        it('shows its status, model, source and times', () => {
            cy.contains('h5', 'Training Run Details').should('be.visible');
            cy.contains('.MuiChip-root', 'Succeeded').should('have.class', 'MuiChip-colorSuccess');
            cy.contains('model_both_20261213_090000').should('be.visible');
            cy.contains('.MuiChip-root', 'Both Sources').should('be.visible');
            cy.contains('Started').next().should('have.text', new Date(base.created_at).toLocaleString('en-GB'));
            cy.contains('Finished').next().should('have.text', new Date(base.finished_at).toLocaleString('en-GB'));
            cy.get('.MuiAlert-root').should('not.exist');
        });

        it('shows its scores', () => {
            cy.contains('h6', 'Performance Scores').should('be.visible');
            cy.contains('97.04%').should('be.visible');
            cy.contains('98.08%').should('be.visible');
            cy.contains('96.01%').should('be.visible');
        });

        it('lists the documents it used', () => {
            cy.contains('h6', 'Training Documents').should('be.visible');
            cy.contains('td', 'Highlights.docx').should('be.visible');
            cy.contains('h6', 'Case Documents Used').should('be.visible');
            cy.contains('td', 'statement.pdf').should('be.visible');
            cy.contains('a', 'View Case').should('have.attr', 'href', '/cases/case-1');
        });
    });

    context('A run that failed', () => {
        beforeEach(() => {
            cy.fullMount(<TrainingRunDetail run={failed} />);
        });

        it('shows its status and reason as an error', () => {
            cy.contains('.MuiChip-root', 'Failed').should('have.class', 'MuiChip-colorError');
            cy.contains('.MuiAlert-standardError', 'Ran out of memory.').should('be.visible');
        });

        it('shows no model or scores', () => {
            cy.contains('Model Name').should('not.exist');
            cy.contains('Performance Scores').should('not.exist');
            cy.contains('N/A').should('not.exist');
        });

        it('still lists the documents it collected', () => {
            cy.contains('td', 'Collected.docx').should('be.visible');
            cy.contains('No documents recorded').should('not.exist');
        });
    });

    context('A run that was skipped', () => {
        it('shows its reason as information, not an error', () => {
            cy.fullMount(
                <TrainingRunDetail run={{ ...failed, status: 'skipped', error: 'Not enough training data: 3 examples found, 75 needed.' }} />
            );
            cy.contains('.MuiChip-root', 'Skipped').should('have.class', 'MuiChip-colorDefault');
            cy.contains('.MuiAlert-standardInfo', 'Not enough training data: 3 examples found, 75 needed.').should('be.visible');
        });
    });

    context('A run that ended before collecting anything', () => {
        it('says no documents were recorded', () => {
            cy.fullMount(
                <TrainingRunDetail run={{ ...base, status: 'stopped', error: '', model_name: null }} />
            );
            cy.contains('.MuiChip-root', 'Stopped').should('be.visible');
            cy.get('.MuiAlert-root').should('not.exist');
            cy.contains('No documents recorded for this training run.').should('be.visible');
        });
    });

    context('A run still in progress', () => {
        it('says it has not finished', () => {
            cy.fullMount(
                <TrainingRunDetail run={{ ...base, status: 'running', error: '', model_name: null, finished_at: null }} />
            );
            cy.contains('.MuiChip-root', 'Running').should('be.visible');
            cy.contains('Finished').next().should('have.text', 'In progress');
        });
    });
});
