import React from 'react';
import { CaseInformation } from '@/components/CaseInformation';
import apiClient from '@/api/apiClient';

const mockCaseOpen = {
    id: 1,
    case_reference: '202501',
    status: 'OPEN',
    status_display: 'Open',
    data_subject_name: 'John Doe',
    data_subject_dob: '1990-01-15T00:00:00Z',
    created_at: '2023-10-27T10:00:00Z',
    retention_review_date: '2025-10-27T00:00:00Z',
};

const mockCaseCompleted = {
    ...mockCaseOpen,
    id: 2,
    status: 'COMPLETED',
    status_display: 'Completed',
    is_disclosed: true,
};

const mockSession = {
    access_token: 'test-token',
    expires: '2100-01-01T00:00:00Z',
};


describe('<CaseInformation />', () => {
    let onUpdateSpy;

    beforeEach(() => {
        onUpdateSpy = cy.stub().as('onUpdate');
        cy.stub(apiClient, 'patch').as('updateCase').resolves({ data: {} });
        cy.stub(apiClient, 'delete').as('deleteCase').resolves({});
    });

    it('renders case details correctly', () => {
        cy.fullMount(
            <CaseInformation caseObject={mockCaseOpen} onUpdate={onUpdateSpy} />,
            { mockSession: mockSession }
        );

        cy.contains('Case Details').should('be.visible');
        cy.contains('202501').should('be.visible');
        cy.contains('Open').should('be.visible');
        cy.contains('John Doe').should('be.visible');
        cy.contains('15/01/1990').should('be.visible');
        cy.contains('27/10/2023').should('be.visible');
        cy.contains('27/10/2025').should('be.visible');
    });

    it('shows loading state when caseObject is null', () => {
        cy.fullMount(
            <CaseInformation caseObject={null} onUpdate={onUpdateSpy} />,
            { mockSession: mockSession }
        );
        cy.contains('Loading case information...').should('be.visible');
    });

    it('disables the edit button for finalised cases', () => {
        cy.fullMount(
            <CaseInformation caseObject={mockCaseCompleted} onUpdate={onUpdateSpy} />,
            { mockSession: mockSession }
        );

        cy.get('button[aria-label="settings"]').should('be.disabled');
    });

    context('A finalised case that was never disclosed', () => {
        const openSettings = (caseDetails) => {
            cy.fullMount(
                <CaseInformation
                    caseObject={{ ...mockCaseOpen, status: 'WITHDRAWN', status_display: 'Withdrawn', is_disclosed: false, ...caseDetails }}
                    onUpdate={onUpdateSpy}
                />,
                { mockSession: mockSession }
            );
            cy.get('button[aria-label="settings"]').click();
        };

        it('can be deleted', () => {
            openSettings();

            cy.contains('button', 'Delete Case').click();
            cy.contains('button', /^Delete$/).click();

            cy.get('@deleteCase').should('have.been.calledWith', `/cases/${mockCaseOpen.id}`);
        });

        it('can have its retention date changed, but nothing else', () => {
            openSettings();

            cy.get('input[name="case_reference"]').should('be.disabled');
            cy.get('input[name="data_subject_name"]').should('be.disabled');
            cy.get('input[name="data_subject_dob"]').should('be.disabled');
            cy.get('input[name="retention_review_date"]').type('2099-03-04');
            cy.contains('button', 'Save').click();

            cy.get('@updateCase').should('have.been.calledWith',
                `/cases/${mockCaseOpen.id}`,
                Cypress.sinon.match.has('retention_review_date', '2099-03-04'),
            );
        });

        it('cannot have its retention date changed while it is being exported', () => {
            openSettings({ export_status: 'PROCESSING' });

            cy.get('input[name="retention_review_date"]').should('be.disabled');
            cy.contains('This case is being exported').should('be.visible');
            cy.contains('button', 'Save').should('not.exist');
        });
    });

    context('Editing Case', () => {
        beforeEach(() => {
            cy.fullMount(
                <CaseInformation caseObject={mockCaseOpen} onUpdate={onUpdateSpy} />,
                { mockSession: mockSession }
            );
            cy.get('button[aria-label="settings"]').click();
        });

        it('opens the edit dialog with pre-filled data', () => {
            cy.contains('Edit Case Details').should('be.visible');
            cy.get('input[name="case_reference"]').should('have.value', '202501');
            cy.get('input[name="data_subject_name"]').should('have.value', 'John Doe');
            cy.get('input[name="data_subject_dob"]').should('have.value', '1990-01-15');
            cy.get('input[name="retention_review_date"]').should('have.value', '2025-10-27');
        });

        it('allows updating case details and calls onUpdate', () => {
            cy.get('input[name="case_reference"]').clear().type('202599');
            cy.get('button').contains('Save').click();

            cy.get('@updateCase').should('have.been.calledWith',
                `/cases/${mockCaseOpen.id}`,
                Cypress.sinon.match.has('case_reference', '202599'),
            );

            cy.contains('Case updated.').should('be.visible');
            cy.get('@onUpdate').should('have.been.calledOnce');
            cy.contains('Edit Case Details').should('not.exist');
        });

        it('closes the dialog on cancel', () => {
            cy.get('button').contains('Cancel').click();
            cy.contains('Edit Case Details').should('not.exist');
        });
    });

    context('Deleting Case', () => {
        beforeEach(() => {
            cy.fullMount(
                <CaseInformation caseObject={mockCaseOpen} onUpdate={onUpdateSpy} />,
                { mockSession: mockSession}
            );
            cy.get('button[aria-label="settings"]').click();
            cy.get('button').contains('Delete Case').click();
        });

        it('opens the delete confirmation dialog', () => {
            cy.contains('Confirm Deletion').should('be.visible');
            cy.contains('Are you sure you want to delete this case?').should('be.visible');
            cy.contains('Edit Case Details').should('not.exist');
        });

        it('deletes the case and navigates on confirmation', () => {
            cy.get('button').contains('Delete').click();

            cy.get('@deleteCase').should('have.been.calledWith',
                `/cases/${mockCaseOpen.id}`,
            );

            cy.contains('Case deleted.').should('be.visible');
            cy.get('@router:push').should('have.been.calledWith', '/cases');
        });

        it('cancels deletion and re-opens the edit dialog', () => {
            // The first button is the cancel button in the DialogActions
            cy.get('div[role="dialog"]').find('button').contains('Cancel').click();

            cy.contains('Confirm Deletion').should('not.exist');
            cy.contains('Edit Case Details').should('be.visible');
        });
    });

    context('Retention date of a disclosed case', () => {
        const reason = 'only an administrator can change this date';
        const openSettings = (caseDetails, isAdmin) => {
            cy.fullMount(
                <CaseInformation
                    caseObject={{ ...mockCaseOpen, status: 'UNDER_REVIEW', status_display: 'Under Review', ...caseDetails }}
                    onUpdate={onUpdateSpy}
                />,
                { mockSession: { ...mockSession, user: { id: '1', isAdmin } } }
            );
            cy.get('button[aria-label="settings"]').click();
        };

        it('cannot be changed by other users, who can still edit the rest', () => {
            openSettings({ is_disclosed: true }, false);

            cy.get('input[name="retention_review_date"]').should('be.disabled');
            cy.contains(reason).should('be.visible');
            cy.get('input[name="case_reference"]').clear().type('202599');
            cy.contains('button', 'Save').click();

            cy.get('@updateCase').should('have.been.calledWith',
                `/cases/${mockCaseOpen.id}`,
                Cypress.sinon.match({ case_reference: '202599', retention_review_date: '2025-10-27' }),
            );
        });

        it('can be changed by an administrator', () => {
            openSettings({ is_disclosed: true }, true);

            cy.get('input[name="retention_review_date"]').should('not.be.disabled');
            cy.contains(reason).should('not.exist');
        });

        it('can be changed by anyone if the case was never disclosed', () => {
            openSettings({ status: 'OPEN', is_disclosed: false }, false);

            cy.get('input[name="retention_review_date"]').should('not.be.disabled');
            cy.contains(reason).should('not.exist');
        });
    });

    context('When the case cannot be deleted', () => {
        const refusal = "This case has been disclosed, so it can't be deleted before its retention date, 27 October 2099.";

        beforeEach(() => {
            cy.fullMount(
                <CaseInformation
                    caseObject={{
                        ...mockCaseOpen,
                        status: 'UNDER_REVIEW',
                        status_display: 'Under Review',
                        delete_refusal: refusal,
                    }}
                    onUpdate={onUpdateSpy}
                />,
                { mockSession: mockSession }
            );
            cy.get('button[aria-label="settings"]').click();
        });

        it('disables Delete Case and says why', () => {
            cy.contains('button', 'Delete Case').should('be.disabled');
            cy.contains(refusal).should('be.visible');
        });

        it('still allows the other details to be edited', () => {
            cy.get('input[name="case_reference"]').clear().type('202599');
            cy.contains('button', 'Save').click();

            cy.get('@updateCase').should('have.been.calledWith',
                `/cases/${mockCaseOpen.id}`,
                Cypress.sinon.match.has('case_reference', '202599'),
            );
        });
    });

    it('falls back to router.refresh if onUpdate is not provided', () => {
        cy.fullMount(
            <CaseInformation caseObject={mockCaseOpen} />,
            { mockSession: mockSession}
        );

        cy.get('button[aria-label="settings"]').click();
        cy.get('input[name="case_reference"]').clear().type('NEW-01');
        cy.get('button').contains('Save').click();

        cy.get('@router:refresh').should('have.been.calledOnce');
    });
});