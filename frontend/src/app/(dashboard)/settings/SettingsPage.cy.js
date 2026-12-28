import React from 'react';
import SettingsPage from './page';

const mountOpts = (isAdmin) => ({
    mockSession: {
        user: { id: '1', name: 'Test User', email: 'test@example.com', isAdmin },
        session: { token: 'fake-token', userId: '1' },
    },
});

describe('<SettingsPage />', () => {
    beforeEach(() => {
        cy.intercept('GET', '**/cases/settings/export', { body: { header_text: '', footer_text: '', watermark_text: '', font_family: 'arial' } }).as('getExport');
        cy.intercept('GET', '**/cases/settings/review-workflow', { body: { auto_accept_enabled: false } }).as('getReviewWorkflow');
        cy.intercept('GET', '**/cases/settings/retention', {
            body: { auto_case_deletion_enabled: true, retention_warning_days: 30, past: [], upcoming: [] },
        }).as('getRetention');
        cy.intercept('GET', '**/cases/exemptions', { body: [] }).as('getExemptions');
        cy.intercept('GET', '**/model-management/custom-recognizers', { body: [] }).as('getRecognizers');
        cy.intercept('GET', '**/account/api-keys', { body: [] }).as('getKeys');
        cy.intercept('GET', '**/llm-prompt-settings', {
            body: { system_prompt: 'prompt', default_system_prompt: 'prompt', ollama_enabled: true },
        }).as('getPrompt');
    });

    it('shows an administrator the settings cards', () => {
        cy.fullMount(<SettingsPage />, mountOpts(true));

        cy.contains('h2', 'Exemption Templates').should('exist');
        cy.contains('h2', 'Document Export Settings').should('exist');
        cy.contains('h2', 'Custom Recognizers').should('exist');
        cy.contains('h2', 'API Keys').should('exist');
        cy.contains('You do not have permission to view this page.').should('not.exist');
    });

    it('refuses anyone else, without requesting any settings', () => {
        cy.fullMount(<SettingsPage />, mountOpts(false));

        cy.contains('You do not have permission to view this page.').should('be.visible');
        cy.get('h2').should('not.exist');
        ['getExport', 'getReviewWorkflow', 'getRetention', 'getExemptions', 'getRecognizers', 'getKeys', 'getPrompt'].forEach((alias) => {
            cy.get(`@${alias}.all`).should('have.length', 0);
        });
    });
});
