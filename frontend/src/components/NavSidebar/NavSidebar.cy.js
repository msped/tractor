import React from 'react';
import { PathnameContext } from 'next/dist/shared/lib/hooks-client-context.shared-runtime';
import { NavSidebar } from './NavSidebar';
import { SidebarProvider, SIDEBAR_WIDTH_EXPANDED, SIDEBAR_WIDTH_COLLAPSED } from '@/contexts/SidebarContext';

const mockUser = {
    id: '1',
    name: 'John Doe',
    email: 'john.doe@example.com',
    image: null,
};

const mountNavSidebar = (pathname = '/cases', { isAdmin = true } = {}) => {
    return cy.fullMount(
        <PathnameContext.Provider value={pathname}>
            <SidebarProvider>
                <NavSidebar />
            </SidebarProvider>
        </PathnameContext.Provider>,
        {
            mockSession: {
                user: { ...mockUser, isAdmin },
                session: { token: 'fake-token', userId: '1' },
            },
        }
    );
};

describe('<NavSidebar />', () => {
    context('Initial Render', () => {
        beforeEach(() => {
            mountNavSidebar('/cases');
        });

        it('renders the sidebar with correct width when expanded', () => {
            cy.get('nav').should('have.css', 'width', `${SIDEBAR_WIDTH_EXPANDED}px`);
        });

        it('renders the logo/brand name with link to cases', () => {
            cy.contains('a', 'Tractor')
                .should('be.visible')
                .and('have.attr', 'href', '/cases');
        });

        it('renders the collapse toggle button', () => {
            cy.get('[data-testid="ChevronLeftIcon"]').should('be.visible');
        });

        it('renders the "New Case" button with correct link', () => {
            cy.contains('New Case')
                .closest('a')
                .should('have.attr', 'href', '/cases/new');
        });

        it('renders all navigation items', () => {
            cy.contains('Cases').should('be.visible');
            cy.contains('Model Management').should('be.visible');
        });

        it('renders the Settings link', () => {
            cy.contains('Settings')
                .closest('a')
                .should('have.attr', 'href', '/settings');
        });
    });

    context('Administrator pages', () => {
        it('shows the administrator pages to an administrator', () => {
            mountNavSidebar('/cases', { isAdmin: true });
            cy.contains('Settings').should('be.visible');
            cy.contains('Model Management').should('be.visible');
            cy.contains('Processing').closest('a').should('have.attr', 'href', '/processing');
            cy.contains('Retention Review').should('be.visible');
        });

        it('hides the administrator pages from anyone else', () => {
            mountNavSidebar('/cases', { isAdmin: false });
            cy.contains('Cases').should('be.visible');
            cy.contains('Settings').should('not.exist');
            cy.contains('Model Management').should('not.exist');
            cy.contains('Processing').should('not.exist');
            cy.contains('Retention Review').should('not.exist');
        });
    });

    context('Navigation Links', () => {
        it('highlights Cases nav item when on /cases path', () => {
            mountNavSidebar('/cases');
            cy.contains('Cases')
                .closest('.MuiListItemButton-root')
                .should('have.class', 'Mui-selected');
        });

        it('highlights Cases nav item when on nested /cases/* path', () => {
            mountNavSidebar('/cases/123');
            cy.contains('Cases')
                .closest('.MuiListItemButton-root')
                .should('have.class', 'Mui-selected');
        });

        it('highlights Model Management nav item when on /model-management path', () => {
            mountNavSidebar('/model-management');
            cy.contains('Model Management')
                .closest('.MuiListItemButton-root')
                .should('have.class', 'Mui-selected');
        });

        it('highlights Settings when on /settings path', () => {
            mountNavSidebar('/settings');
            cy.contains('Settings')
                .closest('.MuiListItemButton-root')
                .should('have.class', 'Mui-selected');
        });

        it('nav items have correct href attributes', () => {
            mountNavSidebar('/cases');
            cy.contains('Cases').closest('a').should('have.attr', 'href', '/cases');
            cy.contains('Model Management').closest('a').should('have.attr', 'href', '/model-management');
        });
    });

    context('Collapse/Expand Functionality', () => {
        beforeEach(() => {
            mountNavSidebar('/cases');
        });

        it('collapses the sidebar when toggle button is clicked', () => {
            cy.get('[data-testid="ChevronLeftIcon"]').parent('button').click();

            cy.get('nav').should('have.css', 'width', `${SIDEBAR_WIDTH_COLLAPSED}px`);
        });

        it('hides the logo text when collapsed', () => {
            cy.get('[data-testid="ChevronLeftIcon"]').parent('button').click();

            cy.contains('Tractor').should('not.exist');
        });

        it('hides nav item text labels when collapsed', () => {
            cy.get('[data-testid="ChevronLeftIcon"]').parent('button').click();

            cy.get('nav').within(() => {
                cy.contains('Cases').should('not.exist');
                cy.contains('Model Management').should('not.exist');
                cy.contains('New Case').should('not.exist');
                cy.contains('Settings').should('not.exist');
            });
        });

        it('shows ChevronRightIcon when collapsed', () => {
            cy.get('[data-testid="ChevronLeftIcon"]').parent('button').click();

            cy.get('[data-testid="ChevronRightIcon"]').should('be.visible');
            cy.get('[data-testid="ChevronLeftIcon"]').should('not.exist');
        });

        it('expands the sidebar when toggle is clicked again', () => {
            // Collapse
            cy.get('[data-testid="ChevronLeftIcon"]').parent('button').click();
            cy.get('nav').should('have.css', 'width', `${SIDEBAR_WIDTH_COLLAPSED}px`);

            // Expand
            cy.get('[data-testid="ChevronRightIcon"]').parent('button').click();
            cy.get('nav').should('have.css', 'width', `${SIDEBAR_WIDTH_EXPANDED}px`);
        });

        it('shows logo text again after expanding', () => {
            // Collapse
            cy.get('[data-testid="ChevronLeftIcon"]').parent('button').click();
            cy.contains('Tractor').should('not.exist');

            // Expand
            cy.get('[data-testid="ChevronRightIcon"]').parent('button').click();
            cy.contains('Tractor').should('be.visible');
        });
    });

    context('Icons', () => {
        beforeEach(() => {
            mountNavSidebar('/cases');
        });

        it('displays correct icons for each nav item', () => {
            cy.get('[data-testid="FolderIcon"]').should('be.visible');
            cy.get('[data-testid="PsychologyIcon"]').should('be.visible');
            cy.get('[data-testid="AddIcon"]').should('be.visible');
            cy.get('[data-testid="SettingsIcon"]').should('be.visible');
        });

        it('icons remain visible when sidebar is collapsed', () => {
            cy.get('[data-testid="ChevronLeftIcon"]').parent('button').click();

            cy.get('[data-testid="FolderIcon"]').should('be.visible');
            cy.get('[data-testid="PsychologyIcon"]').should('be.visible');
            cy.get('[data-testid="AddIcon"]').should('be.visible');
            cy.get('[data-testid="SettingsIcon"]').should('be.visible');
        });
    });

    context('Styling and Layout', () => {
        beforeEach(() => {
            mountNavSidebar('/cases');
        });

        it('sidebar is fixed positioned on the left', () => {
            cy.get('nav')
                .should('have.css', 'position', 'fixed')
                .and('have.css', 'left', '0px')
                .and('have.css', 'top', '0px');
        });

        it('sidebar takes full viewport height', () => {
            cy.window().then((win) => {
                cy.get('nav').should('have.css', 'height', `${win.innerHeight}px`);
            });
        });

        it('New Case button has primary color styling', () => {
            cy.contains('New Case')
                .closest('.MuiListItemButton-root')
                .should('have.css', 'background-color', 'rgb(10, 37, 64)');
        });
    });

    context('User Profile Section', () => {
        beforeEach(() => {
            mountNavSidebar('/cases');
        });

        it('displays user avatar with initials when no image provided', () => {
            cy.get('.MuiAvatar-root')
                .should('be.visible')
                .and('contain.text', 'JD');
        });

        it('displays user name when expanded', () => {
            cy.contains('John Doe').should('be.visible');
        });

        it('displays user email when expanded', () => {
            cy.contains('john.doe@example.com').should('be.visible');
        });

        it('displays logout button when expanded', () => {
            cy.get('[data-testid="LogoutIcon"]').should('be.visible');
        });

        it('hides user name and email when collapsed', () => {
            cy.get('[data-testid="ChevronLeftIcon"]').parent('button').click();

            cy.contains('John Doe').should('not.exist');
            cy.contains('john.doe@example.com').should('not.exist');
        });

        it('shows avatar when collapsed', () => {
            cy.get('[data-testid="ChevronLeftIcon"]').parent('button').click();

            cy.get('.MuiAvatar-root').should('be.visible');
        });

        it('shows logout icon when collapsed', () => {
            cy.get('[data-testid="ChevronLeftIcon"]').parent('button').click();

            cy.get('[data-testid="LogoutIcon"]').should('be.visible');
        });
    });
});
