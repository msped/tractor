import React from 'react';
import { ProcessingIssueLines, ProcessingIssuesAlert } from './ProcessingIssues';

const issue = (kind, details = {}) => ({ kind, details });
const noModel = issue('TRAINED_MODEL_NOT_LOADED', { model: 'v2' });
const overLimit = issue('PDF_READ_AS_TEXT', { reason: 'over_page_limit' });

// [what happened, the issue, what it says, whether it offers Re-submit]
const MESSAGES = [
    ['no trained model', noModel, "The trained model couldn't be loaded", true],
    ['the previous trained model', issue('TRAINED_MODEL_NOT_LOADED', { model: 'v2', used_instead: 'v1' }), 'the previous one (v1) was used', true],
    ['some sections lost', issue('CONTEXTUAL_AI_INCOMPLETE', { lost: 3, total: 12 }), "didn't check 3 of this document's 12 sections", true],
    ['every section lost', issue('CONTEXTUAL_AI_INCOMPLETE', { lost: 2, total: 2 }), "The contextual AI didn't check this document", true],
    ['the contextual AI failing', issue('CONTEXTUAL_AI_INCOMPLETE'), "The contextual AI didn't check this document", true],
    ['a PDF over the page limit', overLimit, 'too long for its layout to be read', false],
    ['a layout that failed', issue('PDF_READ_AS_TEXT', { reason: 'layout_failed' }), "This PDF's layout couldn't be read", true],
    ['text missing from a layout', issue('PDF_READ_AS_TEXT', { reason: 'text_missing' }), "Some text was missing from this PDF's layout", false],
];

describe('<ProcessingIssuesAlert />', () => {
    MESSAGES.forEach(([name, one, message, offersResubmit]) => {
        it(`explains ${name}`, () => {
            cy.fullMount(<ProcessingIssuesAlert issues={[one]} onResubmit={() => {}} />);

            cy.contains('li', message).should('be.visible');
            cy.contains('button', 'Re-submit').should(offersResubmit ? 'be.visible' : 'not.exist');
        });
    });

    it('lists several, and offers Re-submit if it could help with any', () => {
        const onResubmit = cy.stub().as('onResubmit');
        cy.fullMount(<ProcessingIssuesAlert issues={[overLimit, noModel]} onResubmit={onResubmit} />);

        cy.get('li').should('have.length', 2);
        cy.contains('button', 'Re-submit').click();
        cy.get('@onResubmit').should('have.been.calledOnce');
    });

    [['there are none', []], ['they aren\'t given', undefined], ['it doesn\'t know the kind', [issue('SOMETHING_NEW')]]].forEach(([name, issues]) => {
        it(`shows nothing when ${name}`, () => {
            cy.fullMount(<div data-testid="here"><ProcessingIssuesAlert issues={issues} /></div>);
            cy.get('[data-testid="here"]').should('be.empty');
        });
    });
});

describe('<ProcessingIssueLines />', () => {
    it('gives each problem its own line', () => {
        cy.fullMount(<ProcessingIssueLines issues={[overLimit, noModel]} />);

        cy.contains('too long for its layout to be read').should('be.visible');
        cy.contains("The trained model couldn't be loaded").should('be.visible');
    });
});
