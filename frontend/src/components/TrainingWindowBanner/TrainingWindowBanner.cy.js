import React from 'react';
import { TrainingWindowBanner } from './TrainingWindowBanner';

const mountOpts = { mockSession: { user: { id: '1', name: 'Test User', email: 'test@example.com' }, session: { token: 'fake-token', userId: '1' } } };
const message = 'Training is in progress. New documents will be processed when it finishes.';

describe('<TrainingWindowBanner />', () => {
    it('shows while the training window is open', () => {
        cy.intercept('GET', '/api/training-window', { body: { is_open: true } }).as('window');
        cy.fullMount(<TrainingWindowBanner />, mountOpts);

        cy.wait('@window');
        cy.contains('[role="alert"]', message).should('be.visible');
    });

    it('stays hidden while the window is closed, without polling', () => {
        cy.intercept('GET', '/api/training-window', { body: { is_open: false } }).as('window');
        cy.fullMount(<TrainingWindowBanner pollInterval={100} />, mountOpts);

        cy.wait('@window');
        cy.get('[role="alert"]').should('not.exist');
        cy.wait(350);
        cy.get('@window.all').should('have.length', 1);
    });

    it('goes away when training ends', () => {
        cy.intercept('GET', '/api/training-window', { body: { is_open: false } }).as('closed');
        cy.intercept(
            { method: 'GET', url: '/api/training-window', times: 1 },
            { body: { is_open: true } }
        ).as('open');
        cy.fullMount(<TrainingWindowBanner pollInterval={100} />, mountOpts);

        cy.wait('@open');
        cy.contains(message).should('be.visible');
        cy.wait('@closed');
        cy.get('[role="alert"]').should('not.exist');
    });

    it('shows nothing if the check fails', () => {
        cy.intercept('GET', '/api/training-window', { statusCode: 500, body: { detail: 'boom' } }).as('window');
        cy.fullMount(<TrainingWindowBanner />, mountOpts);

        cy.wait('@window');
        cy.get('[role="alert"]').should('not.exist');
    });
});
