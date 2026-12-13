import React from 'react';
import { TrainingStatusBanner } from './TrainingStatusBanner';

const mountOpts = { mockSession: { user: { id: '1', name: 'Test User', email: 'test@example.com' }, session: { token: 'fake-token', userId: '1' } } };

describe('<TrainingStatusBanner />', () => {
    context('when training is not running', () => {
        it('renders nothing and does not poll', () => {
            cy.intercept('GET', '/api/model-management/status', cy.spy().as('statusSpy'));
            cy.fullMount(<TrainingStatusBanner initialIsRunning={false} pollInterval={100} />, mountOpts);
            cy.get('[role="alert"]').should('not.exist');
            // Idle page must not poll the status endpoint at all.
            cy.wait(350);
            cy.get('@statusSpy').should('not.have.been.called');
        });
    });

    context('when training is running', () => {
        it('shows an info alert with a progress bar', () => {
            cy.intercept('GET', '/api/model-management/status', { body: { is_running: true } });
            cy.fullMount(<TrainingStatusBanner initialIsRunning={true} />, mountOpts);
            cy.get('[role="alert"]').should('be.visible');
            cy.contains('Training is in progress').should('be.visible');
            cy.get('[role="progressbar"]').should('be.visible');
        });

        it('offers a stop control', () => {
            cy.intercept('GET', '/api/model-management/status', { body: { is_running: true } });
            cy.fullMount(<TrainingStatusBanner initialIsRunning={true} />, mountOpts);
            cy.contains('button', 'Stop training').should('be.enabled');
        });

        it('requests a stop and reports that no model will be saved', () => {
            cy.intercept('GET', '/api/model-management/status', { body: { is_running: true } });
            cy.intercept('POST', '/api/model-management/training/stop', {
                body: { status: 'stop requested', dequeued: 0 },
            }).as('stop');
            cy.fullMount(<TrainingStatusBanner initialIsRunning={true} />, mountOpts);

            cy.contains('button', 'Stop training').click();

            cy.wait('@stop');
            // The banner stays up — the run is still unwinding — but says so,
            // and the control is disabled so it cannot be asked twice.
            cy.contains('Stopping training').should('be.visible');
            cy.contains('button', 'Stopping').should('be.disabled');
        });

        it('reflects a stop already requested elsewhere', () => {
            cy.intercept('GET', '/api/model-management/status', {
                body: { is_running: true, stop_requested: true },
            }).as('status');
            cy.fullMount(<TrainingStatusBanner initialIsRunning={true} pollInterval={100} />, mountOpts);

            cy.wait('@status');
            cy.contains('button', 'Stopping').should('be.disabled');
        });

        it('keeps the banner usable when the stop request fails', () => {
            cy.intercept('GET', '/api/model-management/status', { body: { is_running: true } });
            cy.intercept('POST', '/api/model-management/training/stop', {
                statusCode: 500,
                body: { detail: 'boom' },
            }).as('stopFails');
            cy.fullMount(<TrainingStatusBanner initialIsRunning={true} />, mountOpts);

            cy.contains('button', 'Stop training').click();

            cy.wait('@stopFails');
            cy.contains('button', 'Stop training').should('be.enabled');
        });
    });

    context('when the run is waiting for documents to finish', () => {
        it('says how many it is waiting for, as soon as the page loads', () => {
            cy.intercept('GET', '/api/model-management/status', {
                body: { is_running: true, waiting_for_documents: 2 },
            }).as('status');
            cy.fullMount(<TrainingStatusBanner initialIsRunning={true} />, mountOpts);

            cy.wait('@status');
            cy.contains('Waiting for 2 documents to finish processing before training starts.').should('be.visible');
            cy.contains('button', 'Stop training').should('be.enabled');
        });

        it('uses the singular for one document', () => {
            cy.intercept('GET', '/api/model-management/status', {
                body: { is_running: true, waiting_for_documents: 1 },
            }).as('status');
            cy.fullMount(<TrainingStatusBanner initialIsRunning={true} />, mountOpts);

            cy.wait('@status');
            cy.contains('Waiting for 1 document to finish processing').should('be.visible');
        });

        it('goes back to the usual message once training starts', () => {
            cy.intercept('GET', '/api/model-management/status', {
                body: { is_running: true, waiting_for_documents: 0 },
            });
            cy.intercept(
                { method: 'GET', url: '/api/model-management/status', times: 1 },
                { body: { is_running: true, waiting_for_documents: 1 } }
            ).as('waiting');
            cy.fullMount(<TrainingStatusBanner initialIsRunning={true} pollInterval={100} />, mountOpts);

            cy.wait('@waiting');
            cy.contains('Training is in progress').should('be.visible');
            cy.contains('Waiting for').should('not.exist');
        });
    });

    context('when training transitions from running to complete', () => {
        it('calls router.refresh() and hides the banner', () => {
            cy.intercept('GET', '/api/model-management/status', { body: { is_running: false } }).as('secondStatus');
            cy.intercept(
                { method: 'GET', url: '/api/model-management/status', times: 1 },
                { body: { is_running: true } }
            ).as('firstStatus');
            cy.fullMount(<TrainingStatusBanner initialIsRunning={true} pollInterval={100} />, mountOpts);
            cy.wait('@firstStatus');
            cy.get('[role="progressbar"]').should('be.visible');
            cy.wait('@secondStatus');
            cy.get('@router:refresh').should('have.been.calledOnce');
            cy.get('[role="alert"]').should('not.exist');
        });
    });
    context('when the watched run ends', () => {
        const oldRun = { id: 'old', status: 'succeeded', error: '' };

        // Running on the first poll, then ended with *latest* as the newest run.
        const endWith = (latest, { initialLatestRun = oldRun } = {}) => {
            cy.intercept('GET', '/api/model-management/status', {
                body: { is_running: false, latest_run: latest },
            }).as('ended');
            cy.intercept(
                { method: 'GET', url: '/api/model-management/status', times: 1 },
                { body: { is_running: true, latest_run: initialLatestRun } }
            ).as('running');
            cy.fullMount(
                <TrainingStatusBanner initialIsRunning={true} initialLatestRun={initialLatestRun} pollInterval={100} />,
                mountOpts
            );
            cy.wait('@running');
            cy.wait('@ended');
            cy.get('@router:refresh').should('have.been.calledOnce');
        };

        // A toast renders a moment after the refresh, so give one the chance
        // to appear before asserting there isn't one.
        const expectNoToast = () => {
            cy.wait(300);
            cy.get('[role="status"]').should('not.exist');
        };

        it('toasts the reason when the run failed', () => {
            endWith({ id: 'new', status: 'failed', error: 'Ran out of memory.' });
            // The same element expectNoToast looks for.
            cy.contains('[role="status"]', 'Training failed: Ran out of memory.').should('be.visible');
        });

        it('toasts when the run was abandoned', () => {
            endWith({ id: 'new', status: 'abandoned', error: 'Training stopped responding.' });
            cy.contains('Training was abandoned: Training stopped responding.').should('be.visible');
        });

        it('toasts when the run it was watching was already in progress and then failed', () => {
            endWith(
                { id: 'live', status: 'failed', error: 'The server ran out of disk space.' },
                { initialLatestRun: { id: 'live', status: 'running', error: '' } }
            );
            cy.contains('Training failed: The server ran out of disk space.').should('be.visible');
        });

        it('toasts when there were no runs before this one', () => {
            endWith({ id: 'first', status: 'failed', error: 'Ran out of memory.' }, { initialLatestRun: null });
            cy.contains('Training failed: Ran out of memory.').should('be.visible');
        });

        ['succeeded', 'skipped', 'stopped'].forEach((status) => {
            it(`does not toast when the run ${status}`, () => {
                endWith({ id: 'new', status, error: status === 'skipped' ? 'Not enough training data.' : '' });
                expectNoToast();
            });
        });

        it('does not toast an older failure when the queued run was stopped before it started', () => {
            const olderFailure = { id: 'older', status: 'failed', error: 'Ran out of memory.' };
            endWith(olderFailure, { initialLatestRun: olderFailure });
            expectNoToast();
        });

        it('does not toast while the ended run is still waiting to be marked abandoned', () => {
            endWith(
                { id: 'live', status: 'running', error: '' },
                { initialLatestRun: { id: 'live', status: 'running', error: '' } }
            );
            expectNoToast();
        });

        it('does not toast a run that ended before the banner first looked', () => {
            cy.intercept('GET', '/api/model-management/status', {
                body: { is_running: false, latest_run: { id: 'new', status: 'failed', error: 'Ran out of memory.' } },
            }).as('ended');
            cy.fullMount(<TrainingStatusBanner initialIsRunning={true} pollInterval={100} />, mountOpts);
            cy.wait('@ended');
            cy.get('@router:refresh').should('have.been.calledOnce');
            expectNoToast();
        });
    });
});
