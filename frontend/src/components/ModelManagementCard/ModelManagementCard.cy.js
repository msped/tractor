import React from 'react';
import { ModelManagementCard } from './ModelManagementCard';

const mountOpts = { mockSession: { user: { id: '1', name: 'Test User', email: 'test@example.com' }, session: { token: 'fake-token', userId: '1' } } };

const mockModels = [
    {
        id: 'model-1',
        name: 'Redaction Model v1',
        is_active: true,
        created_at: '2024-01-15T10:30:00Z',
        precision: 0.9571,
        recall: 0.7716,
        f1_score: 0.8544,
    },
    {
        id: 'model-2',
        name: 'Redaction Model v2',
        is_active: false,
        created_at: '2024-02-20T14:45:00Z',
        precision: 0.92,
        recall: 0.88,
        f1_score: 0.8996,
    },
    {
        id: 'model-3',
        name: 'Redaction Model v3',
        is_active: false,
        created_at: '2024-03-10T09:00:00Z',
        precision: null,
        recall: null,
        f1_score: null,
    },
];

const mockModels6 = [
    ...mockModels,
    {
        id: 'model-4',
        name: 'Redaction Model v4',
        is_active: false,
        created_at: '2024-04-01T09:00:00Z',
        precision: 0.85,
        recall: 0.80,
        f1_score: 0.82,
    },
    {
        id: 'model-5',
        name: 'Redaction Model v5',
        is_active: false,
        created_at: '2024-05-01T09:00:00Z',
        precision: 0.87,
        recall: 0.83,
        f1_score: 0.85,
    },
    {
        id: 'model-6',
        name: 'Redaction Model v6',
        is_active: false,
        created_at: '2024-06-01T09:00:00Z',
        precision: 0.89,
        recall: 0.85,
        f1_score: 0.87,
    },
];

describe('<ModelManagementCard />', () => {
    context('Loading State', () => {
        it('shows loading spinner while fetching models', () => {
            cy.intercept('GET', '**/models', {
                delay: 200,
                body: mockModels,
            }).as('getModels');

            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.get('[role="progressbar"]').should('be.visible');
            cy.wait('@getModels');
        });
    });

    context('Error State', () => {
        it('shows error alert when fetching models fails', () => {
            cy.intercept('GET', '**/models', {
                statusCode: 500,
                body: { detail: 'Server error' },
            }).as('getModelsFailed');

            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.wait('@getModelsFailed');
            cy.get('[role="alert"]').should('be.visible');
        });
    });

    context('Empty State', () => {
        it('shows message when no models are found', () => {
            cy.intercept('GET', '**/models', { body: [] }).as('getModelsEmpty');

            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.wait('@getModelsEmpty');
            cy.contains('No trained models found.').should('be.visible');
        });
    });

    context('With Models', () => {
        beforeEach(() => {
            cy.intercept('GET', '**/models', { body: mockModels }).as('getModels');
            cy.fullMount(<ModelManagementCard />, mountOpts);
            cy.wait('@getModels');
        });

        it('renders the card with title and description', () => {
            cy.contains('h2', 'Active Redaction Model').should('be.visible');
            cy.contains('Select the trained SpanCat model to use for OPERATIONAL entity detection. GLiNER handles THIRD_PARTY entities automatically.').should('be.visible');
        });

        it('displays all models in the table', () => {
            cy.contains('Redaction Model v1').should('be.visible');
            cy.contains('Redaction Model v2').should('be.visible');
            cy.contains('Redaction Model v3').should('be.visible');
        });

        it('displays table headers', () => {
            cy.get('thead th').should('have.length', 6);
            cy.get('thead').contains('Name').should('be.visible');
            cy.get('thead').contains('Created').should('be.visible');
            cy.get('thead').contains('Precision').should('be.visible');
            cy.get('thead').contains('Recall').should('be.visible');
            cy.get('thead').contains('F1 Score').should('be.visible');
        });

        it('shows "Active" chip for the active model', () => {
            cy.contains('tr', 'Redaction Model v1').within(() => {
                cy.contains('Active').should('be.visible');
            });
        });

        it('does not show "Active" chip for inactive models', () => {
            cy.contains('tr', 'Redaction Model v2').within(() => {
                cy.contains('span', 'Active').should('not.exist');
            });
        });

        it('displays created date for each model', () => {
            cy.get('tbody tr').should('have.length', 3);
            cy.get('tbody tr').each(($row) => {
                cy.wrap($row).find('td').eq(1).should('not.be.empty');
            });
        });

        it('displays scores as percentages', () => {
            cy.contains('tr', 'Redaction Model v1').within(() => {
                cy.get('td').eq(2).should('have.text', '95.71%');
                cy.get('td').eq(3).should('have.text', '77.16%');
                cy.get('td').eq(4).should('have.text', '85.44%');
            });
        });

        it('displays "N/A" for null scores', () => {
            cy.contains('tr', 'Redaction Model v3').within(() => {
                cy.get('td').eq(2).should('have.text', 'N/A');
                cy.get('td').eq(3).should('have.text', 'N/A');
                cy.get('td').eq(4).should('have.text', 'N/A');
            });
        });

        it('disables "Set Active" button for the active model', () => {
            cy.contains('tr', 'Redaction Model v1')
                .contains('button', 'Set Active')
                .should('be.disabled');
        });

        it('enables "Set Active" button for inactive models', () => {
            cy.contains('tr', 'Redaction Model v2')
                .contains('button', 'Set Active')
                .should('not.be.disabled');
        });
    });

    context('Set Active Model', () => {
        beforeEach(() => {
            cy.intercept('GET', '**/models', { body: mockModels }).as('getModels');
            cy.fullMount(<ModelManagementCard />, mountOpts);
            cy.wait('@getModels');
        });

        it('calls setActiveModel API when clicking "Set Active"', () => {
            cy.intercept('POST', '**/models/model-2/set-active', {
                statusCode: 200,
                body: {},
            }).as('setActive');

            cy.contains('tr', 'Redaction Model v2')
                .contains('button', 'Set Active')
                .click();

            cy.wait('@setActive');
        });

        it('shows loading spinner on button while activating', () => {
            cy.intercept('POST', '**/models/model-2/set-active', {
                delay: 200,
                statusCode: 200,
                body: {},
            }).as('setActive');

            cy.contains('tr', 'Redaction Model v2')
                .contains('button', 'Set Active')
                .click();

            cy.contains('tr', 'Redaction Model v2')
                .find('button')
                .find('[role="progressbar"]')
                .should('be.visible');

            cy.wait('@setActive');
        });

        it('shows success toast when model is activated', () => {
            cy.intercept('POST', '**/models/model-2/set-active', {
                statusCode: 200,
                body: {},
            }).as('setActive');

            cy.contains('tr', 'Redaction Model v2')
                .contains('button', 'Set Active')
                .click();

            cy.wait('@setActive');
            cy.contains('Model activated successfully!').should('be.visible');
        });

        it('shows error toast when activation fails', () => {
            cy.intercept('POST', '**/models/model-2/set-active', {
                statusCode: 500,
                body: { detail: 'Failed to set active model.' },
            }).as('setActiveFailed');

            cy.contains('tr', 'Redaction Model v2')
                .contains('button', 'Set Active')
                .click();

            cy.wait('@setActiveFailed');
            cy.contains('Failed to set active model.').should('be.visible');
        });

        it('disables all "Set Active" buttons while one is submitting', () => {
            cy.intercept('POST', '**/models/model-2/set-active', {
                delay: 200,
                statusCode: 200,
                body: {},
            }).as('setActive');

            cy.contains('tr', 'Redaction Model v2')
                .contains('button', 'Set Active')
                .click();

            cy.contains('tr', 'Redaction Model v3')
                .contains('button', 'Set Active')
                .should('be.disabled');

            cy.wait('@setActive');
        });

        it('re-enables delete buttons while one activation is submitting', () => {
            cy.intercept('POST', '**/models/model-2/set-active', {
                delay: 200,
                statusCode: 200,
                body: {},
            }).as('setActive');

            cy.contains('tr', 'Redaction Model v2')
                .contains('button', 'Set Active')
                .click();

            cy.contains('tr', 'Redaction Model v3')
                .find('button[aria-label="delete model"]')
                .should('be.disabled');

            cy.wait('@setActive');
        });

        it('re-enables buttons after activation completes', () => {
            const updatedModels = mockModels.map(m => ({
                ...m,
                is_active: m.id === 'model-2',
            }));

            cy.intercept('POST', '**/models/model-2/set-active', {
                statusCode: 200,
                body: {},
            }).as('setActive');

            cy.intercept('GET', '**/models', { body: updatedModels }).as('getModelsRefresh');

            cy.contains('tr', 'Redaction Model v2')
                .contains('button', 'Set Active')
                .click();

            cy.wait('@setActive');
            cy.wait('@getModelsRefresh');

            cy.contains('tr', 'Redaction Model v2')
                .contains('button', 'Set Active')
                .should('be.disabled');

            cy.contains('tr', 'Redaction Model v3')
                .contains('button', 'Set Active')
                .should('not.be.disabled');
        });
    });

    context('Set Active, when the server asks for confirmation', () => {
        const figures = (overrides) => ({
            missed: 0.3659, highlights_missed: 135, highlights: 1504, wrongly_marked: 0.2363,
            documents: 20, out_of_date: false, ...overrides,
        });
        const askFor = (comparison) => {
            cy.intercept('GET', '**/models', { body: mockModels }).as('getModels');
            cy.intercept('POST', '**/models/model-2/set-active', (req) => {
                req.reply(req.body.confirm
                    ? { statusCode: 200, body: {} }
                    : { statusCode: 409, body: { detail: 'Needs confirming.', comparison } });
            }).as('setActive');
            cy.viewport(1100, 800);
            cy.fullMount(<ModelManagementCard />, mountOpts);
            cy.wait('@getModels');
            cy.contains('tr', 'Redaction Model v2').contains('button', 'Set Active').click();
            cy.wait('@setActive').its('request.body').should('deep.equal', {});
        };
        const worse = {
            model: { name: 'model_training_docs_20260621_173224', figures: figures({ missed: 0.4953, highlights_missed: 175, wrongly_marked: 0.2052 }) },
            active: { name: 'sweep_ceiling40_20261025', figures: figures() },
            worse: ['missed', 'highlights_missed'],
            not_comparable: '',
        };

        it('shows both models and which figures are worse', () => {
            askFor(worse);

            cy.get('[role="dialog"]').within(() => {
                cy.contains('This model does worse on the control set').should('be.visible');
                cy.contains('model_training_docs_20260621_173224').should('be.visible');
                cy.contains('sweep_ceiling40_20261025').should('be.visible');
                cy.contains('tr', /^Missed/).should('contain', '49.53%').and('contain', '36.59%').and('contain', 'Worse');
                cy.contains('tr', 'Highlights missed').should('contain', '175/1504').and('contain', 'Worse');
                cy.contains('tr', 'Marked unnecessarily').should('contain', '20.52%').and('not.contain', 'Worse');
                cy.contains('From 20 document(s) with 1504 highlight(s).').should('be.visible');
            });
        });

        it('says why the models cannot be compared', () => {
            askFor({
                model: { name: 'new', figures: null },
                active: { name: 'old', figures: figures({ out_of_date: true }) },
                worse: [],
                not_comparable: 'Neither model has an up-to-date score.',
            });

            cy.get('[role="dialog"]').within(() => {
                cy.contains("These models can't be compared").should('be.visible');
                cy.contains('Neither model has an up-to-date score.').should('be.visible');
                cy.contains('tr', /^Missed/).should('contain', 'Not scored').and('contain', '36.59%');
                cy.contains('Out of date').should('be.visible');
                cy.contains('Worse').should('not.exist');
            });
        });

        it('activates the model once confirmed', () => {
            askFor(worse);

            cy.get('[role="dialog"]').contains('button', 'Activate anyway').click();

            cy.wait('@setActive').its('request.body').should('deep.equal', { confirm: true });
            cy.contains('Model activated successfully!').should('be.visible');
            cy.get('[role="dialog"]').should('not.exist');
        });

        it('changes nothing when cancelled', () => {
            askFor(worse);

            cy.get('[role="dialog"]').contains('button', 'Cancel').click();

            cy.get('[role="dialog"]').should('not.exist');
            cy.get('@setActive.all').should('have.length', 1);
            cy.contains('Model activated successfully!').should('not.exist');
            cy.contains('tr', 'Redaction Model v2').contains('button', 'Set Active').should('not.be.disabled');
        });
    });

    context('Delete Model', () => {
        beforeEach(() => {
            cy.intercept('GET', '**/models', { body: mockModels }).as('getModels');
            cy.fullMount(<ModelManagementCard />, mountOpts);
            cy.wait('@getModels');
        });

        it('shows confirmation dialog when delete icon is clicked', () => {
            cy.contains('tr', 'Redaction Model v2')
                .find('button[aria-label="delete model"]')
                .click();

            cy.contains('Delete Model').should('be.visible');
            cy.contains('"Redaction Model v2"').should('be.visible');
            cy.contains('button', 'Delete').should('be.visible');
            cy.contains('button', 'Cancel').should('be.visible');
        });

        it('closes the dialog without calling the API when Cancel is clicked', () => {
            cy.intercept('DELETE', '**/models/**').as('deleteRequest');

            cy.contains('tr', 'Redaction Model v2')
                .find('button[aria-label="delete model"]')
                .click();

            cy.contains('button', 'Cancel').click();
            cy.contains('Delete Model').should('not.exist');
            cy.get('@deleteRequest.all').should('have.length', 0);
        });

        it('calls delete API and shows success toast on confirm', () => {
            cy.intercept('DELETE', '**/models/model-2', { statusCode: 204 }).as('deleteRequest');

            cy.contains('tr', 'Redaction Model v2')
                .find('button[aria-label="delete model"]')
                .click();

            cy.get('[role="dialog"]').contains('button', 'Delete').click();

            cy.wait('@deleteRequest');
            cy.contains('Model deleted successfully.').should('be.visible');
        });

        it('shows error toast when model is in use (409)', () => {
            cy.intercept('DELETE', '**/models/model-2', {
                statusCode: 409,
                body: { detail: 'Cannot delete a model that has been used to process documents.' },
            }).as('deleteRequest');

            cy.contains('tr', 'Redaction Model v2')
                .find('button[aria-label="delete model"]')
                .click();

            cy.get('[role="dialog"]').contains('button', 'Delete').click();

            cy.wait('@deleteRequest');
            cy.contains('Cannot delete a model that has been used to process documents.').should('be.visible');
        });

        it('shows error toast when delete fails', () => {
            cy.intercept('DELETE', '**/models/model-2', { statusCode: 500 }).as('deleteRequest');

            cy.contains('tr', 'Redaction Model v2')
                .find('button[aria-label="delete model"]')
                .click();

            cy.get('[role="dialog"]').contains('button', 'Delete').click();

            cy.wait('@deleteRequest');
            cy.contains('Failed to delete model.').should('be.visible');
        });
    });

    context('Show More / Show Less', () => {
        it('shows only 5 models by default when more than 5 exist', () => {
            cy.intercept('GET', '**/models', { body: mockModels6 }).as('getModels6');

            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.wait('@getModels6');
            cy.get('tbody tr').should('have.length', 5);
        });

        it('shows all models after clicking Show more', () => {
            cy.intercept('GET', '**/models', { body: mockModels6 }).as('getModels6');

            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.wait('@getModels6');
            cy.contains('button', 'Show more').click();
            cy.get('tbody tr').should('have.length', 6);
        });

        it('hides extra models after clicking Show less', () => {
            cy.intercept('GET', '**/models', { body: mockModels6 }).as('getModels6');

            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.wait('@getModels6');
            cy.contains('button', 'Show more').click();
            cy.get('tbody tr').should('have.length', 6);
            cy.contains('button', 'Show less').click();
            cy.get('tbody tr').should('have.length', 5);
        });

        it('does not show Show more button when 5 or fewer models exist', () => {
            cy.intercept('GET', '**/models', { body: mockModels }).as('getModels');

            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.wait('@getModels');
            cy.contains('button', 'Show more').should('not.exist');
        });
    });

    context('With a control set', () => {
        const figures = (overrides) => ({
            missed: 0.3659, highlights_missed: 135, highlights: 1504, wrongly_marked: 0.2363,
            documents: 20, scored_at: '2024-04-01T09:00:00Z', out_of_date: false, ...overrides,
        });
        const withScores = (...scores) => mockModels.map((model, i) => ({
            ...model,
            control_score: { status: null, error: '', figures: null, whole_process: scores[i]?.figures ? 'current' : null, ...scores[i] },
        }));
        const mountWith = (...scores) => {
            cy.intercept('GET', '**/models', { body: withScores(...scores) }).as('getModels');
            cy.fullMount(<ModelManagementCard />, mountOpts);
            cy.wait('@getModels');
        };

        it('shows the three figures instead of precision, recall and F1', () => {
            mountWith({ status: 'succeeded', figures: figures() });

            cy.get('thead th').then(($th) => [...$th].map((th) => th.innerText))
                .should('deep.equal', ['Name', 'Created', 'Missed', 'Highlights missed', 'Marked unnecessarily', '']);
            cy.contains('tr', 'Redaction Model v1').within(() => {
                cy.get('td').eq(1).should('have.text', '15/01/2024');
                cy.get('td').eq(2).should('have.text', '36.59%');
                cy.get('td').eq(3).should('have.text', '135/1504');
                cy.get('td').eq(4).should('have.text', '23.63%');
            });
            cy.contains('tr', 'Redaction Model v2').contains('Not scored').should('be.visible');
        });

        it('explains each figure, by what it covers', () => {
            const explains = (selector, name, meaning) => {
                cy.get(selector).contains('span', name).focus();
                cy.get('[role="tooltip"]').should('have.length', 1).and('contain', meaning);
                cy.focused().blur();
                cy.get('[role="tooltip"]').should('not.exist');
            };
            cy.intercept('GET', '**/models/model-1/score', {
                ...figures(),
                documents: [],
                whole_process: {
                    figures: null, error: '', out_of_date: false, left_out: 1,
                    documents: [{ id: 'a', name: 'a.docx', figures: null }],
                },
            });
            mountWith({ status: 'succeeded', figures: figures() });

            explains('thead', 'Marked unnecessarily', "isn't highlighted as Operational Data");
            cy.get('button[aria-label="all figures"]').click();
            explains('[role="dialog"] thead', 'Missed', "wasn't picked up");
            cy.contains('[role="tab"]', 'Whole process').click();
            explains('table[aria-label="Whole process, for each document"]', 'Marked unnecessarily', "Suggesting the wrong type doesn't count");
        });

        it('shows N/A when there is nothing to take a share of', () => {
            mountWith({ status: 'succeeded', figures: figures({ missed: null, wrongly_marked: null }) });

            cy.contains('tr', 'Redaction Model v1').within(() => {
                cy.get('td').eq(2).should('have.text', 'N/A');
                cy.get('td').eq(4).should('have.text', 'N/A');
            });
        });

        it('offers no score when the figures are up to date', () => {
            mountWith({ status: 'succeeded', figures: figures() });

            cy.contains('tr', 'Redaction Model v1').within(() => {
                cy.contains('36.59%').should('be.visible');
                cy.contains('button', 'Score').should('not.exist');
                cy.contains('button', 'Set Active').should('be.visible');
            });
        });

        it('marks a score from an earlier control set as out of date, to score again', () => {
            mountWith({ status: 'succeeded', figures: figures({ out_of_date: true }) });

            cy.contains('tr', 'Redaction Model v1').within(() => {
                cy.contains('Out of date').should('be.visible');
                cy.contains('button', 'Score again').should('not.be.disabled');
            });
        });

        it('offers to score again when only the whole process needs it', () => {
            const scored = { status: 'succeeded', figures: figures() };
            mountWith({ ...scored, whole_process: 'out_of_date' }, { ...scored, whole_process: 'missing' }, {
                ...scored, status: 'running', whole_process: 'missing',
            });

            cy.contains('tr', 'Redaction Model v1').within(() => {
                cy.contains('Whole process out of date').should('be.visible');
                cy.contains('button', 'Score again').should('not.be.disabled');
            });
            cy.contains('tr', 'Redaction Model v2').within(() => {
                cy.contains('Whole process not scored').should('be.visible');
                cy.contains('button', 'Score again').should('not.be.disabled');
            });
            cy.contains('tr', 'Redaction Model v3').within(() => {
                cy.contains('button', 'Scoring…').should('be.disabled');
                cy.contains('Whole process not scored').should('not.exist');
            });
            cy.contains('button', 'Score all (2)').should('be.visible');
        });

        it('shows why scoring failed, and offers to try again', () => {
            mountWith({ status: 'failed', error: 'Ran out of memory.' });

            cy.contains('tr', 'Redaction Model v1').within(() => {
                cy.contains('Scoring failed').should('be.visible');
                cy.contains('button', 'Score').should('not.be.disabled');
                cy.get('button[aria-label="Why: Ran out of memory."]').trigger('mouseover');
            });
            cy.get('[role="tooltip"]').should('contain', 'Ran out of memory.');
        });

        it('keeps every row the same height, whatever its score', () => {
            const outOfDate = { status: 'succeeded', figures: figures({ out_of_date: true }) };
            const scores = [
                outOfDate,
                { ...outOfDate, status: 'running' },
                { ...outOfDate, status: 'failed', error: 'Ran out of memory.' },
                { status: 'succeeded', figures: figures() },
                { status: 'running' },
                { status: 'succeeded', figures: figures(), whole_process: 'out_of_date' },
            ];
            cy.viewport(1100, 800);
            cy.intercept('GET', '**/models', scores.map((score, i) => ({
                ...mockModels[0],
                id: `model-${i}`,
                name: `model_training_docs_20261019_17335${i}`,
                is_active: i === 0,
                control_score: { error: '', figures: null, whole_process: 'current', ...score },
            })));
            cy.fullMount(<ModelManagementCard />, mountOpts);
            cy.contains('button', 'Show more').click();

            cy.get('tbody tr').should('have.length', scores.length).then(($rows) => {
                const heights = [...$rows].map((row) => Math.round(row.getBoundingClientRect().height));
                expect(new Set(heights).size, heights.join(', ')).to.equal(1);
            });
        });

        it('scores a model without moving the table, then shows its figures', () => {
            const name = 'model_training_docs_20261019_173356';
            const listing = (score) => withScores({}, score).map((model, i) => (i === 1 ? { ...model, name } : model));
            const height = () => cy.contains('tr', name).then(($row) => $row[0].getBoundingClientRect().height);
            cy.viewport(1280, 800);
            let score = {};
            cy.intercept('GET', '**/models', (req) => req.reply(listing(score)));
            cy.intercept('POST', '**/models/model-2/score', (req) => {
                score = { status: 'running' };
                req.reply({ statusCode: 202, body: {} });
            });
            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.contains('tr', name).contains('button', 'Score').should('be.visible');
            height().then((before) => {
                cy.contains('tr', name).contains('button', 'Score').click();
                cy.contains('tr', name).contains('button', 'Scoring…').should('be.disabled');
                // Only the model being scored is busy.
                cy.contains('tr', name).contains('button', 'Set Active').should('not.be.disabled');
                cy.contains('tr', 'Redaction Model v3').contains('button', 'Score').should('not.be.disabled');
                height().should('equal', before);
                cy.then(() => { score = { status: 'succeeded', figures: figures() }; });
                cy.contains('tr', name).contains('36.59%', { timeout: 8000 }).should('be.visible');
                cy.contains('tr', name).contains('button', /Scor/).should('not.exist');
                height().should('equal', before);
            });
        });

        const third = { missed: 0.58, highlights_missed: 1, highlights: 159, wrongly_marked: 0.18 };
        const wholeProcess = (overrides) => ({
            figures: {
                operational: { missed: 0.305, highlights_missed: 73, highlights: 1504, wrongly_marked: 0.2 },
                third_party: third,
            },
            error: '', documents: [], out_of_date: false, left_out: 0, ...overrides,
        });
        const openFigures = (whole) => {
            cy.intercept('GET', '**/models/model-1/score', {
                ...figures(), documents: [], whole_process: whole,
            });
            mountWith({ status: 'succeeded', figures: figures() });
            cy.get('button[aria-label="all figures"]').click();
        };
        const rows = (table) => cy.get(`table[aria-label="${table}"] tbody tr`)
            .then(($rows) => [...$rows].map((row) => [...row.cells].map((cell) => cell.innerText)));

        it('shows the trained model and the whole process side by side', () => {
            openFigures(wholeProcess());

            rows('Whole control set').should('deep.equal', [
                ['Trained model: Operational Data', '36.59%', '135/1504', '23.63%'],
                ['Whole process: Operational Data', '30.50%', '73/1504', '20.00%'],
                ['Whole process: Third-Party PII', '58.00%', '1/159', '18.00%'],
            ]);
            cy.contains("doesn't include the contextual AI").should('be.visible');
            cy.contains('left out').should('not.exist');
        });

        it('marks only the figures that are out of date', () => {
            openFigures(wholeProcess({ out_of_date: true }));

            rows('Whole control set').then((shown) => shown.map(([name]) => name.includes('Out of date')))
                .should('deep.equal', [false, true, true]);
        });

        it('says how many documents the whole process left out', () => {
            openFigures(wholeProcess({ left_out: 3 }));

            cy.contains('3 document(s) left out of it for having no data subject.').should('be.visible');
        });

        it("shows the whole process's figures for each document", () => {
            openFigures(wholeProcess({
                left_out: 1,
                documents: [
                    {
                        id: 'a',
                        name: 'control-oel-07.docx',
                        figures: {
                            operational: { missed: 0.4, highlights_missed: 5, highlights: 80, wrongly_marked: 0.1 },
                            third_party: { missed: null, highlights_missed: 0, highlights: 0, wrongly_marked: 1 },
                        },
                    },
                    { id: 'b', name: 'control-oel-02.docx', figures: null },
                ],
            }));

            cy.contains('[role="tab"]', 'Whole process').click();

            cy.get('table[aria-label="Trained model, for each document"]').should('not.exist');
            rows('Whole process, for each document').should('deep.equal', [
                ['control-oel-07.docx', '40.00%', '5/80', '10.00%', 'N/A', '0/0', '100.00%'],
                ['control-oel-02.docx', 'Left out: no data subject recorded'],
            ]);
        });

        it('says why the whole process has no figures', () => {
            openFigures(wholeProcess({ figures: null, error: 'Ran out of memory.' }));

            rows('Whole control set').its(1).should('deep.equal', ['Whole process: Operational Data', 'Not scored']);
            cy.contains("The whole process couldn't be scored. Ran out of memory.").should('be.visible');
        });

        it('says when the whole process has yet to be scored', () => {
            openFigures(wholeProcess({ figures: null }));

            cy.contains("It hasn't been scored yet.").should('be.visible');
            cy.contains('[role="tab"]', 'Whole process').click();
            cy.get('table[aria-label="Whole process, for each document"]').should('not.exist');
        });

        it("shows a model's figures for each document", () => {
            const long = 'model_training_docs_20261019_173356';
            cy.viewport(1100, 800);
            cy.intercept('GET', '**/models', withScores(
                { status: 'succeeded', figures: figures({ out_of_date: true }) },
            ).map((model) => ({ ...model, name: model.id === 'model-1' ? long : model.name })));
            cy.intercept('GET', '**/models/model-1/score', {
                ...figures({ out_of_date: true }),
                scored_at: '2026-12-29T22:35:00Z',
                documents: [
                    { id: 'a', name: 'control-oel-07.docx', missed: 0.4812, highlights_missed: 12, highlights: 80, wrongly_marked: 0.31 },
                    { id: 'b', name: 'control-oel-02.docx', missed: null, highlights_missed: 0, highlights: 0, wrongly_marked: 1 },
                ],
                whole_process: wholeProcess(),
            });
            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.contains('tr', 'Redaction Model v2').find('button[aria-label="all figures"]').should('not.exist');
            cy.contains('tr', long).find('button[aria-label="all figures"]').click();

            cy.get('[role="dialog"]').within(() => {
                cy.contains(long).should('be.visible');
                cy.contains('Scored 29/12/2026').should('be.visible');
                cy.contains('Out of date').should('be.visible');
                cy.get('table[aria-label="Trained model, for each document"] tbody tr').then(($rows) => [...$rows].map((row) => [...row.cells].map((cell) => cell.innerText)))
                    .should('deep.equal', [
                        ['control-oel-07.docx', '48.12%', '12/80', '31.00%'],
                        ['control-oel-02.docx', 'N/A', '0/0', '100.00%'],
                    ]);
            });
            cy.contains('button', 'Close').click();
            cy.get('[role="dialog"]').should('not.exist');
        });

        it("says so when a model's figures can't be fetched", () => {
            mountWith({ status: 'succeeded', figures: figures() });
            cy.intercept('GET', '**/models/model-1/score', { statusCode: 500 });

            cy.get('button[aria-label="all figures"]').click();

            cy.get('[role="dialog"]').contains("Failed to fetch the model's figures.").should('be.visible');
        });

        it('scores every model that needs it with one click', () => {
            const scored = { status: 'succeeded', figures: figures() };
            const outOfDate = { status: 'succeeded', figures: figures({ out_of_date: true }) };
            let scores = [scored, outOfDate, {}];
            cy.intercept('GET', '**/models', (req) => req.reply(withScores(...scores)));
            cy.intercept('POST', '**/models/score', (req) => {
                scores = [scored, { ...outOfDate, status: 'queued' }, { status: 'queued' }];
                req.reply({ statusCode: 202, body: { queued: 2 } });
            }).as('scoreAll');
            cy.viewport(1100, 800);
            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.contains('button', 'Score all (2)').should('be.visible');
            cy.get('table').then(($table) => {
                const { top } = $table[0].getBoundingClientRect();
                cy.contains('button', 'Score all (2)').click();
                cy.wait('@scoreAll');

                cy.contains('button', 'Score all').should('not.exist');
                cy.get('tbody').find('button:contains("Scoring…")').should('have.length', 2);
                cy.get('table').should(($after) => {
                    expect($after[0].getBoundingClientRect().top).to.equal(top);
                });
            });
        });

        it('counts models hidden behind Show more, and leaves out any being scored', () => {
            const models = mockModels6.map((model, i) => ({
                ...model,
                control_score: { status: i === 0 ? 'running' : null, error: '', figures: null },
            }));
            cy.intercept('GET', '**/models', models);
            cy.fullMount(<ModelManagementCard />, mountOpts);

            cy.contains('button', 'Score all (5)').should('be.visible');
        });

        it('has no Score all button for a single model', () => {
            const scored = { status: 'succeeded', figures: figures() };
            mountWith(scored, scored, {});

            cy.contains('tr', 'Redaction Model v3').contains('button', 'Score').should('be.visible');
            cy.contains('button', 'Score all').should('not.exist');
        });

        it('says why a score was refused', () => {
            mountWith();
            const detail = 'A training run is in progress. Score the model once it finishes.';
            cy.intercept('POST', '**/models/model-1/score', { statusCode: 409, body: { detail } });

            cy.contains('tr', 'Redaction Model v1').contains('button', 'Score').click();

            cy.contains(detail).should('be.visible');
        });
    });

    it('has no Score button without a control set', () => {
        cy.intercept('GET', '**/models', { body: mockModels.map((model) => ({ ...model, control_score: null })) });
        cy.fullMount(<ModelManagementCard />, mountOpts);

        cy.get('thead').contains('Precision').should('be.visible');
        cy.contains('button', /^Score$/).should('not.exist');
    });
});
