import React, { useState } from 'react';
import { CaseExportManager } from './CaseExportManager';

describe('<CaseExportManager />', () => {
    const CaseDataWrapper = ({ initialData }) => {
        const [caseData, setCaseData] = useState(initialData);
        React.useEffect(() => {
            window.updateCaseData = setCaseData;
            return () => {
                delete window.updateCaseData;
            };
        }, []);

        return <CaseExportManager caseData={caseData} onUpdate={() => {}} />;
    };

    // baseCaseData has a final status so the export flow is visible by default
    const baseCaseData = {
        id: 'case-123',
        status: 'COMPLETED',
        export_status: 'NONE',
        export_file: null,
    };

    const mountOptions = {
        mockSession: {
            user: { id: '1', name: 'Test User', email: 'test@example.com' },
            session: { token: 'fake-token', userId: '1' },
        },
    };

    context('when case is under an Internal Review', () => {
        it('hides the Complete Case button and its status menu', () => {
            const testCaseData = {
                ...baseCaseData,
                status: 'UNDER_REVIEW',
                documents: [{ id: 'doc-1', status: 'Completed' }],
            };
            cy.fullMount(<CaseExportManager caseData={testCaseData} onUpdate={() => {}} />, mountOptions);

            cy.contains('button', 'Complete Case').should('not.exist');
            cy.get('[data-testid="ArrowDropDownIcon"]').should('not.exist');
            cy.contains('button', 'Generate Disclosure Package').should('not.exist');
        });
    });

    context('when case is not locked (OPEN/IN_PROGRESS)', () => {
        it('shows a disabled Complete Case button when documents are incomplete', () => {
            const testCaseData = {
                ...baseCaseData,
                status: 'OPEN',
                documents: [{ id: 'doc-1', status: 'In Review' }],
            };
            cy.fullMount(<CaseExportManager caseData={testCaseData} onUpdate={() => {}} />, mountOptions);

            cy.contains('button', 'Complete Case').should('be.disabled');
        });

        it('shows an enabled Complete Case button when all documents are completed', () => {
            const testCaseData = {
                ...baseCaseData,
                status: 'OPEN',
                documents: [{ id: 'doc-1', status: 'Completed' }],
            };
            cy.fullMount(<CaseExportManager caseData={testCaseData} onUpdate={() => {}} />, mountOptions);

            cy.contains('button', 'Complete Case').should('be.enabled');
        });

        it('calls updateCase with COMPLETED and onUpdate when Complete Case is clicked', () => {
            const onUpdateSpy = cy.spy().as('onUpdateSpy');
            cy.intercept('PATCH', `**/cases/${baseCaseData.id}`, {
                statusCode: 200,
                body: { status: 'COMPLETED' },
            }).as('patchCase');

            const testCaseData = {
                ...baseCaseData,
                status: 'OPEN',
                documents: [{ id: 'doc-1', status: 'Completed' }],
            };
            cy.fullMount(<CaseExportManager caseData={testCaseData} onUpdate={onUpdateSpy} />, mountOptions);

            cy.contains('button', 'Complete Case').click();
            cy.wait('@patchCase');
            cy.get('@onUpdateSpy').should('have.been.calledOnce');
        });

        it('shows Mark as Closed and Mark as Withdrawn in the dropdown', () => {
            const testCaseData = {
                ...baseCaseData,
                status: 'IN_PROGRESS',
                documents: [{ id: 'doc-1', status: 'Completed' }],
            };
            cy.fullMount(<CaseExportManager caseData={testCaseData} onUpdate={() => {}} />, mountOptions);

            cy.get('[data-testid="ArrowDropDownIcon"]').closest('button').click();
            cy.contains('li', 'Mark as Closed').should('be.visible');
            cy.contains('li', 'Mark as Withdrawn').should('be.visible');
        });

        it('calls updateCase with CLOSED when Mark as Closed is clicked', () => {
            const onUpdateSpy = cy.spy().as('onUpdateSpy');
            cy.intercept('PATCH', `**/cases/${baseCaseData.id}`, {
                statusCode: 200,
                body: { status: 'CLOSED' },
            }).as('patchCase');

            const testCaseData = {
                ...baseCaseData,
                status: 'OPEN',
                documents: [{ id: 'doc-1', status: 'Completed' }],
            };
            cy.fullMount(<CaseExportManager caseData={testCaseData} onUpdate={onUpdateSpy} />, mountOptions);

            cy.get('[data-testid="ArrowDropDownIcon"]').closest('button').click();
            cy.contains('li', 'Mark as Closed').click();
            cy.wait('@patchCase');
            cy.get('@onUpdateSpy').should('have.been.calledOnce');
        });
    });

    context('when case is locked and export status is NONE', () => {
        it('calls the API and onUpdate when Generate Disclosure Package is clicked', () => {
            const onUpdateSpy = cy.spy().as('onUpdateSpy');
            cy.intercept('POST', `**/cases/${baseCaseData.id}/export`, {
                statusCode: 200,
                body: { case_id: baseCaseData.id, export_status: 'PROCESSING' },
            }).as('postExport');
            const testCaseData = { ...baseCaseData, documents: [{ id: 'doc-1', status: 'Completed' }] };
            cy.fullMount(
                <CaseExportManager caseData={testCaseData} onUpdate={onUpdateSpy} />,
                mountOptions
            );

            cy.contains('button', 'Generate Disclosure Package').should('be.visible').and('be.enabled').click();
            cy.wait('@postExport');
            cy.get('@onUpdateSpy').should('have.been.calledOnce');
        });

        it('shows an error toast if the API call fails', () => {
            cy.intercept('POST', `**/cases/${baseCaseData.id}/export`, { statusCode: 500 }).as('postExportError');
            const testCaseData = { ...baseCaseData, documents: [{ id: 'doc-1', status: 'Completed' }] };
            cy.fullMount(
                <CaseExportManager caseData={testCaseData} onUpdate={() => {}} />,
                mountOptions
            );

            cy.contains('button', 'Generate Disclosure Package').click();
            cy.wait('@postExportError');
            cy.contains('Failed to start export process.').should('be.visible');
            cy.contains('button', 'Generate Disclosure Package').should('be.enabled');
        });
    });

    context('when the export is refused', () => {
        it('shows the reason and lets the user try again', () => {
            const reason = "This case's retention date, 4 March 2020, isn't in the future, so the case can't be disclosed. Correct the date in the case's settings first.";
            cy.intercept('POST', `**/cases/${baseCaseData.id}/export`, {
                statusCode: 400,
                body: { detail: reason },
            }).as('postExport');
            const testCaseData = { ...baseCaseData, documents: [{ id: 'doc-1', status: 'Completed' }] };
            cy.fullMount(<CaseExportManager caseData={testCaseData} onUpdate={() => {}} />, mountOptions);

            cy.contains('button', 'Generate Disclosure Package').click();
            cy.wait('@postExport');
            cy.contains(reason).should('be.visible');
            cy.contains('button', 'Generate Disclosure Package').should('be.enabled');
        });
    });

    context('when case is locked and export status is PROCESSING', () => {
        it('renders the disabled processing button', () => {
            const processingCase = { ...baseCaseData, export_status: 'PROCESSING' };
            cy.fullMount(<CaseExportManager caseData={processingCase} />, mountOptions);

            cy.contains('button', 'Generating Package...').should('be.disabled');
            cy.get('[role="progressbar"]').should('be.visible');
        });
    });

    context('when case is locked and export status is COMPLETED', () => {
        const completedCase = {
            ...baseCaseData,
            export_status: 'COMPLETED',
            export_file: '/media/exports/case-123/package.zip',
        };

        it('downloads the package through the API client on click', () => {
            cy.intercept('GET', '**/media/exports/case-123/package.zip', {
                statusCode: 200,
                body: 'zip-bytes',
            }).as('downloadPackage');

            cy.fullMount(<CaseExportManager caseData={completedCase} />, mountOptions);

            // Stub the programmatic anchor click so the browser doesn't write
            // the file into cypress/downloads.
            cy.window().then((win) => {
                cy.stub(win.HTMLAnchorElement.prototype, 'click').as('anchorClick');
            });

            cy.contains('button', 'Download Package').should('be.visible').click();
            cy.wait('@downloadPackage');
            cy.get('@anchorClick').should('have.been.calledOnce');
        });

        it('downloads a same-origin absolute URL through the API client', () => {
            // A full URL on the app's own host is still local media: the media
            // view needs the Authorization header only the API client sends.
            cy.intercept('GET', '**/media/exports/case-123/package.zip', {
                statusCode: 200,
                body: 'zip-bytes',
            }).as('downloadPackage');

            cy.window().then((win) => {
                const absoluteCase = {
                    ...completedCase,
                    export_file: `${win.location.origin}/media/exports/case-123/package.zip`,
                };
                cy.fullMount(<CaseExportManager caseData={absoluteCase} />, mountOptions);
            });

            cy.window().then((win) => {
                cy.stub(win.HTMLAnchorElement.prototype, 'click').as('anchorClick');
            });

            cy.contains('button', 'Download Package').should('be.visible').click();
            cy.wait('@downloadPackage');
            cy.get('@anchorClick').should('have.been.calledOnce')
                .its('firstCall.thisValue.href').should('match', /^blob:/);
        });

        it('shows an error toast when the download fails', () => {
            cy.intercept('GET', '**/media/exports/case-123/package.zip', {
                statusCode: 401,
            }).as('downloadPackage');

            cy.fullMount(<CaseExportManager caseData={completedCase} />, mountOptions);

            cy.contains('button', 'Download Package').click();
            cy.wait('@downloadPackage');
            cy.contains('Failed to download the export package.').should('be.visible');
        });
    });

    context('when case is locked and export status is ERROR', () => {
        it('renders a retry button that re-triggers the export directly', () => {
            cy.intercept('POST', `**/cases/${baseCaseData.id}/export`, { statusCode: 200, body: {} }).as('postExport');
            const errorCase = { ...baseCaseData, export_status: 'ERROR', documents: [{ id: 'doc-1', status: 'Completed' }] };
            cy.fullMount(<CaseExportManager caseData={errorCase} />, mountOptions);

            cy.contains('button', 'Retry Export').should('be.visible').click();
            cy.wait('@postExport');
        });
    });

    context('State Transitions and Toasts', () => {
        it('shows a success toast when status changes from PROCESSING to COMPLETED', () => {
            const processingCase = { ...baseCaseData, export_status: 'PROCESSING' };
            const completedCase = { ...baseCaseData, export_status: 'COMPLETED', export_file: '/downloads/case-123.zip' };

            cy.fullMount(<CaseDataWrapper initialData={processingCase} />, mountOptions);

            cy.window().invoke('updateCaseData', completedCase);
            cy.contains('Export package is ready for download.').should('be.visible');
        });

        it('shows an error toast when status changes from PROCESSING to ERROR', () => {
            const processingCase = { ...baseCaseData, export_status: 'PROCESSING' };
            const errorCase = { ...baseCaseData, export_status: 'ERROR' };

            cy.fullMount(<CaseDataWrapper initialData={processingCase} />, mountOptions);
            cy.window().invoke('updateCaseData', errorCase);
            cy.contains('There was an error generating the export.').should('be.visible');
        });
    });
});
