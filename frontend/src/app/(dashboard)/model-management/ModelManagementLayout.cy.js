import React from 'react';
import { PathnameContext } from 'next/dist/shared/lib/hooks-client-context.shared-runtime';
import Layout from './layout';

const mountLayout = (pathname, isAdmin) => cy.fullMount(
    <PathnameContext.Provider value={pathname}>
        <Layout><p>Page content</p></Layout>
    </PathnameContext.Provider>,
    {
        mockSession: {
            user: { id: '1', name: 'Test User', email: 'test@example.com', isAdmin },
            session: { token: 'fake-token', userId: '1' },
        },
    }
);

describe('Model Management <Layout />', () => {
    it('shows an administrator the page', () => {
        mountLayout('/model-management', true);

        cy.contains('Page content').should('be.visible');
        cy.contains('button', 'Back').should('not.exist');
    });

    it('gives an administrator a Back button on the pages below it', () => {
        mountLayout('/model-management/manual', true);

        cy.contains('Page content').should('be.visible');
        cy.contains('button', 'Back').click();
        cy.get('@router:back').should('have.been.calledOnce');
    });

    ['/model-management', '/model-management/manual', '/model-management/control-set', '/model-management/runs/1'].forEach((pathname) => {
        it(`refuses anyone else on ${pathname}`, () => {
            mountLayout(pathname, false);

            cy.contains('You do not have permission to view this page.').should('be.visible');
            cy.contains('Page content').should('not.exist');
        });
    });
});
