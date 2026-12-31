import React from 'react';
import Layout from './layout';

const mountLayout = (isAdmin) => cy.fullMount(
    <Layout><p>Page content</p></Layout>,
    {
        mockSession: {
            user: { id: '1', name: 'Test User', email: 'test@example.com', isAdmin },
            session: { token: 'fake-token', userId: '1' },
        },
    }
);

describe('Processing <Layout />', () => {
    it('shows an administrator the page', () => {
        mountLayout(true);

        cy.contains('Page content').should('be.visible');
    });

    it('refuses anyone else', () => {
        mountLayout(false);

        cy.contains('You do not have permission to view this page.').should('be.visible');
        cy.contains('Page content').should('not.exist');
    });
});
