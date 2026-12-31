import React from 'react';
import ControlSetPage from './page';

const mountOpts = {
    mockSession: {
        user: { id: '1', name: 'Test User', email: 'test@example.com', isAdmin: true },
        session: { token: 'fake-token', userId: '1' },
    },
};

const docs = [
    {
        id: 'doc-1',
        name: 'incident-log.docx',
        original_file: '/media/control_docs/incident-log.docx',
        created_at: '2026-12-20T10:00:00Z',
        created_by_username: 'user_one',
        operational_highlights: 44,
        third_party_highlights: 2,
        data_subject_name: 'Dennis Yarrow',
        data_subject_dob: '1800-01-01',
    },
    {
        id: 'doc-2',
        name: 'online-report.docx',
        original_file: '/media/control_docs/online-report.docx',
        created_at: '2026-12-21T12:30:00Z',
        created_by_username: null,
        operational_highlights: 0,
        third_party_highlights: 0,
        data_subject_name: '',
        data_subject_dob: null,
    },
];

const docx = (fileName) => ({ contents: Cypress.Buffer.from(fileName), fileName });

describe('<ControlSetPage />', () => {
    it('lists each document with its highlight counts', () => {
        cy.intercept('GET', '/api/control-docs', docs);
        cy.fullMount(<ControlSetPage />, mountOpts);

        cy.contains('tr', 'incident-log.docx').within(() => {
            cy.contains('td', /^44$/).should('be.visible');
            cy.contains('td', /^2$/).should('be.visible');
            cy.contains('td', 'user_one').should('be.visible');
            cy.contains('No highlights').should('not.exist');
        });
        cy.contains('tr', 'online-report.docx').contains('No highlights').should('be.visible');
        cy.contains('What the control set is for').should('exist');
    });

    it('says when the set is empty', () => {
        cy.intercept('GET', '/api/control-docs', []);
        cy.fullMount(<ControlSetPage />, mountOpts);

        cy.contains('No control documents yet.').should('be.visible');
    });

    it('says when the set cannot be loaded', () => {
        cy.intercept('GET', '/api/control-docs', { statusCode: 500, body: {} });
        cy.fullMount(<ControlSetPage />, mountOpts);

        cy.contains('Failed to load the control set. Please try again.').should('be.visible');
    });

    it('uploads documents and refreshes the list', () => {
        cy.intercept('GET', '/api/control-docs', []);
        cy.intercept('POST', '/api/control-docs', { statusCode: 201 }).as('upload');
        cy.fullMount(<ControlSetPage />, mountOpts);
        cy.contains('No control documents yet.').should('be.visible');
        cy.intercept('GET', '/api/control-docs', docs);

        cy.get('input[type="file"]').selectFile([docx('a.docx'), docx('b.docx')], { force: true });

        cy.wait(['@upload', '@upload']);
        cy.contains('2 document(s) uploaded successfully.').should('be.visible');
        cy.contains('incident-log.docx').should('be.visible');
    });

    it('names each refused file with its reason, and keeps the rest', () => {
        const reason = "The file couldn't be read as a Word file.";
        cy.intercept('GET', '/api/control-docs', docs).as('list');
        cy.intercept('POST', '/api/control-docs', (req) => {
            const refuse = req.body.includes('bad.docx');
            req.reply(refuse ? { statusCode: 400, body: { detail: reason } } : { statusCode: 201 });
        }).as('upload');
        cy.fullMount(<ControlSetPage />, mountOpts);
        cy.wait('@list');

        cy.get('input[type="file"]').selectFile([docx('good.docx'), docx('bad.docx')], { force: true });

        cy.wait('@list');
        cy.contains('1 of 2 document(s) not uploaded.').should('be.visible');
        cy.contains('[role="alert"]', 'bad.docx').should('contain', reason);
        cy.contains('[role="alert"]', 'good.docx').should('not.exist');
    });

    it('downloads the original file', () => {
        cy.intercept('GET', '/api/control-docs', docs);
        cy.intercept('GET', '**/media/control_docs/incident-log.docx', { body: 'bytes' }).as('download');
        cy.fullMount(<ControlSetPage />, mountOpts);
        cy.window().then((win) => {
            cy.stub(win.HTMLAnchorElement.prototype, 'click').as('anchorClick');
        });

        cy.contains('tr', 'incident-log.docx').find('button[aria-label="Download"]').click();

        cy.wait('@download');
        cy.get('@anchorClick').should('have.been.calledOnce');
    });

    context('The data subject', () => {
        const openDialog = (name) => {
            cy.contains('tr', name).find('button[aria-label="Edit Data Subject"]').click();
        };
        const field = (label) => cy.contains('[role="dialog"] label', label).parent().find('input');

        beforeEach(() => {
            cy.intercept('GET', '/api/control-docs', docs).as('list');
            cy.fullMount(<ControlSetPage />, mountOpts);
            cy.wait('@list');
        });

        it('is shown for each document, with a chip on those without one', () => {
            cy.contains('tr', 'incident-log.docx').within(() => {
                cy.contains('Dennis Yarrow').should('be.visible');
                cy.contains('Born 01/01/1800').should('be.visible');
                cy.contains('No data subject').should('not.exist');
            });
            cy.contains('tr', 'online-report.docx').contains('No data subject').should('be.visible');
        });

        it('can be recorded without a date of birth', () => {
            cy.intercept('PATCH', '/api/control-docs/doc-2', { statusCode: 200, body: {} }).as('save');
            openDialog('online-report.docx');

            field('Data Subject Name').type('Nadia Farrow');
            cy.contains('[role="dialog"] button', 'Save').click();

            cy.wait('@save').its('request.body').should('deep.equal', {
                data_subject_name: 'Nadia Farrow',
                data_subject_dob: null,
            });
            cy.wait('@list');
            cy.contains('Data subject saved.').should('be.visible');
            cy.get('[role="dialog"]').should('not.exist');
        });

        it('starts from what was recorded, and can be changed or cleared', () => {
            cy.intercept('PATCH', '/api/control-docs/doc-1', { statusCode: 200, body: {} }).as('save');
            openDialog('incident-log.docx');

            field('Data Subject Name').should('have.value', 'Dennis Yarrow').clear();
            field('Date of Birth').should('have.value', '1800-01-01').type('1979-05-22');
            cy.contains('[role="dialog"] button', 'Save').click();

            cy.wait('@save').its('request.body').should('deep.equal', {
                data_subject_name: '',
                data_subject_dob: '1979-05-22',
            });
        });

        it('keeps what was typed when it cannot be saved', () => {
            cy.intercept('PATCH', '/api/control-docs/doc-2', { statusCode: 500, body: {} });
            openDialog('online-report.docx');

            field('Data Subject Name').type('Nadia Farrow');
            cy.contains('[role="dialog"] button', 'Save').click();

            cy.contains('Failed to save the data subject. Please try again.').should('be.visible');
            field('Data Subject Name').should('have.value', 'Nadia Farrow');
            cy.contains('[role="dialog"] button', 'Save').should('be.enabled');
        });
    });

    context('Deleting', () => {
        beforeEach(() => {
            cy.intercept('GET', '/api/control-docs', docs).as('list');
            cy.intercept('DELETE', '/api/control-docs/doc-1', { statusCode: 204 }).as('delete');
            cy.fullMount(<ControlSetPage />, mountOpts);
            cy.wait('@list');
            cy.contains('tr', 'incident-log.docx').find('button[aria-label="Delete Document"]').click();
        });

        it('asks first, and does nothing when cancelled', () => {
            cy.contains('delete "incident-log.docx" from the control set?').should('be.visible');
            cy.contains('[role="dialog"] button', 'Cancel').click();

            cy.get('[role="dialog"]').should('not.exist');
            cy.get('@delete.all').should('have.length', 0);
        });

        it('deletes the document and refreshes the list', () => {
            cy.contains('[role="dialog"] button', 'Delete').click();

            cy.wait('@delete');
            cy.wait('@list');
            cy.contains('Document deleted successfully.').should('be.visible');
        });

        it('says why a delete failed', () => {
            cy.intercept('DELETE', '/api/control-docs/doc-1', { statusCode: 403, body: { detail: 'Not allowed.' } });
            cy.contains('[role="dialog"] button', 'Delete').click();

            cy.contains('Not allowed.').should('be.visible');
        });
    });
});
