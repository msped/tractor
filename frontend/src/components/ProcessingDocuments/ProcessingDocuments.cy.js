import React from 'react';
import { ProcessingDocuments } from './ProcessingDocuments';

const mountOpts = { mockSession: { user: { id: '1', name: 'Test User', email: 'test@example.com', isAdmin: true }, session: { token: 'fake-token', userId: '1' } } };

const IN_PROGRESS = '/api/cases/documents/processing';
const ENDED = '/api/cases/documents/processing/ended*';
// Every time below is relative to this, the time the page thinks it is.
const NOW = Date.UTC(2026, 11, 31, 12, 0, 0);

const secondsAgo = (seconds) => (seconds === null ? null : new Date(NOW - seconds * 1000).toISOString());

const makeDoc = (filename, state, { queued = null, started = null, finished = null, error = null, issues = [] } = {}) => ({
    id: `id-${filename}`,
    filename,
    case_id: 'case-1',
    case_reference: '202612',
    state,
    processing_queued_at: secondsAgo(queued),
    processing_started_at: secondsAgo(started),
    processing_finished_at: secondsAgo(finished),
    processing_error: error,
    processing_issues: issues,
});

const endedBody = (results, count = results.length) => ({ count, next: null, previous: null, results });

const interceptLists = (inProgress, ended, count) => {
    cy.intercept('GET', IN_PROGRESS, { body: inProgress }).as('inProgress');
    cy.intercept('GET', ENDED, { body: endedBody(ended, count) }).as('ended');
};

const row = (filename) => cy.contains('tr', filename);

// Stops only Date, so requests and refreshes still run.
const mountPage = (props) => {
    cy.clock(NOW, ['Date']);
    cy.fullMount(<ProcessingDocuments {...props} />, mountOpts);
};

describe('<ProcessingDocuments />', () => {
    context('Now', () => {
        it('tells running, queued and waiting documents apart, with their times so far', () => {
            interceptLists([
                makeDoc('running.pdf', 'running', { queued: 200, started: 80 }),
                makeDoc('queued.pdf', 'queued', { queued: 45 }),
                makeDoc('held.pdf', 'waiting', { queued: 3900 }),
            ], []);
            mountPage();

            row('running.pdf').should('contain', 'Running').find('td').then((cells) => {
                expect(cells.eq(3)).to.have.text('2m 0s');
                expect(cells.eq(4)).to.have.text('1m 20s');
            });
            row('queued.pdf').should('contain', 'Queued').find('td').then((cells) => {
                expect(cells.eq(3)).to.have.text('45s');
                expect(cells.eq(4)).to.have.text('—');
            });
            row('held.pdf').should('contain', 'Waiting for training').find('td').then((cells) => {
                expect(cells.eq(3)).to.have.text('1h 5m');
                expect(cells.eq(4)).to.have.text('—');
            });
        });

        it('counts a running document\'s time up between refreshes', () => {
            interceptLists([makeDoc('running.pdf', 'running', { queued: 20, started: 10 })], []);
            mountPage({ pollInterval: 60000 });
            row('running.pdf').find('td').eq(4).should('have.text', '10s');

            cy.clock().then((clock) => clock.setSystemTime(NOW + 5000));

            row('running.pdf').find('td').eq(4).should('have.text', '15s');
            cy.get('@inProgress.all').should('have.length', 1);
        });

        it('says when nothing is being processed or has finished', () => {
            interceptLists([], []);
            mountPage();

            cy.contains('Nothing is being processed.').should('be.visible');
            cy.contains('No documents have finished processing.').should('be.visible');
        });
    });

    context('Finished', () => {
        it('shows the wait and the time taken', () => {
            interceptLists([], [makeDoc('done.pdf', 'finished', { queued: 600, started: 500, finished: 300 })]);
            mountPage();

            row('done.pdf').should('contain', 'Finished').find('td').then((cells) => {
                expect(cells.eq(4)).to.have.text('1m 40s');
                expect(cells.eq(5)).to.have.text('3m 20s');
            });
        });

        it('shows a dash for a wait that was never recorded', () => {
            interceptLists([], [makeDoc('old.pdf', 'finished', { started: 500, finished: 300 })]);
            mountPage();

            row('old.pdf').find('td').then((cells) => {
                expect(cells.eq(4)).to.have.text('—');
                expect(cells.eq(5)).to.have.text('3m 20s');
            });
        });

        it('shows a dash for the time an interrupted document took', () => {
            interceptLists([], [makeDoc('killed.pdf', 'error', { queued: 600, started: 500, finished: 300, error: 'interrupted' })]);
            mountPage();

            row('killed.pdf').find('td').then((cells) => {
                expect(cells.eq(4)).to.have.text('1m 40s');
                expect(cells.eq(5)).to.have.text('—');
            });
        });

        [
            ['timed_out', 'Processing took longer than the time limit. Re-submit to try again.'],
            ['no_text', 'No text could be read from this file.'],
            ['interrupted', 'Processing stopped before it finished. Re-submit to try again.'],
            ['failed', 'Processing failed. Re-submit to try again.'],
        ].forEach(([error, message]) => {
            it(`explains "${error}"`, () => {
                interceptLists([], [makeDoc('bad.pdf', 'error', { queued: 9, started: 8, finished: 7, error })]);
                mountPage();

                row('bad.pdf').should('contain', 'Error').and('contain', message);
            });
        });

        it('shows a problem that didn\'t stop a document finishing', () => {
            const issues = [{ kind: 'TRAINED_MODEL_NOT_LOADED', details: { model: 'v2' } }];
            interceptLists([], [
                makeDoc('partial.pdf', 'finished', { queued: 9, started: 8, finished: 7, issues }),
                makeDoc('fine.pdf', 'finished', { queued: 9, started: 8, finished: 7 }),
            ]);
            mountPage();

            row('partial.pdf').should('contain', 'Finished').and('contain', "The trained model couldn't be loaded");
            row('fine.pdf').should('not.contain', "couldn't be loaded");
        });

        it('can show only errors, and goes back to the first page to do it', () => {
            interceptLists([], [makeDoc('done.pdf', 'finished', { queued: 9, started: 8, finished: 7 })], 60);
            mountPage();
            cy.wait('@ended').its('request.query').should('deep.equal', { page: '1' });
            cy.get('[aria-label="Go to next page"]').click();
            cy.wait('@ended').its('request.query').should('deep.equal', { page: '2' });

            cy.intercept('GET', ENDED, { body: endedBody([]) }).as('errors');
            cy.contains('button', 'Errors').click();

            cy.wait('@errors').its('request.query').should('deep.equal', { page: '1', state: 'error' });
            cy.contains('No documents are in Error.').should('be.visible');
        });

        it('goes back to the first page when the one asked for has gone', () => {
            cy.intercept('GET', IN_PROGRESS, { body: [] });
            cy.intercept('GET', ENDED, (req) => {
                if (req.query.page === '2') req.reply({ statusCode: 404, body: { detail: 'Invalid page.' } });
                else req.reply(endedBody([makeDoc('done.pdf', 'finished', { queued: 9, started: 8, finished: 7 })], 26));
            });
            mountPage();

            cy.get('[aria-label="Go to next page"]').click();

            cy.contains('1–25 of 26').should('be.visible');
            row('done.pdf').should('be.visible');
            cy.get('[role="alert"]').should('not.exist');
        });
    });

    it('links each document to its case, and offers no way to change it', () => {
        interceptLists(
            [makeDoc('running.pdf', 'running', { queued: 9, started: 8 })],
            [makeDoc('bad.pdf', 'error', { queued: 9, started: 8, finished: 7, error: 'failed' })]
        );
        mountPage();

        ['running.pdf', 'bad.pdf'].forEach((filename) => {
            row(filename).contains('a', '202612').should('have.attr', 'href', '/cases/case-1');
            row(filename).find('button').should('not.exist');
        });
    });

    context('Refreshing', () => {
        it('moves a document that finishes to Finished, then stops refreshing', () => {
            let calls = 0;
            cy.intercept('GET', IN_PROGRESS, (req) => {
                calls += 1;
                req.reply(calls === 1 ? [makeDoc('doc.pdf', 'running', { queued: 9, started: 8 })] : []);
            }).as('inProgress');
            cy.intercept('GET', ENDED, (req) => {
                req.reply(endedBody(calls === 1 ? [] : [makeDoc('doc.pdf', 'finished', { queued: 9, started: 8, finished: 0 })]));
            });
            mountPage({ pollInterval: 300 });
            cy.get('table').eq(0).should('contain', 'doc.pdf');

            cy.get('table').eq(1).should('contain', 'doc.pdf');
            cy.get('table').eq(0).should('contain', 'Nothing is being processed.');

            cy.wait(900);
            cy.get('@inProgress.all').should('have.length', 2);
        });

        it('makes one request when nothing is in progress', () => {
            interceptLists([], []);
            mountPage({ pollInterval: 100 });
            cy.contains('Nothing is being processed.').should('be.visible');

            cy.wait(400);

            cy.get('@inProgress.all').should('have.length', 1);
            cy.get('@ended.all').should('have.length', 1);
        });

        it('keeps what it has and says so when a refresh fails', () => {
            let calls = 0;
            cy.intercept('GET', IN_PROGRESS, (req) => {
                calls += 1;
                if (calls === 1) req.reply([makeDoc('doc.pdf', 'running', { queued: 9, started: 8 })]);
                else req.reply({ statusCode: 500, body: {} });
            });
            cy.intercept('GET', ENDED, { body: endedBody([]) });
            mountPage({ pollInterval: 100 });

            cy.contains('[role="alert"]', 'may be out of date').should('be.visible');
            row('doc.pdf').should('be.visible');
        });
    });

    it('says when the lists can\'t be loaded', () => {
        cy.intercept('GET', IN_PROGRESS, { statusCode: 500, body: {} });
        mountPage();

        cy.contains('[role="alert"]', 'Failed to load what is being processed.').should('be.visible');
        cy.get('table').should('not.exist');
    });
});
