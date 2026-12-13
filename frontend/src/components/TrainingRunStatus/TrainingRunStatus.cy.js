import React from 'react';
import { TrainingRunStatus } from '@/components/TrainingRunStatus';

describe('<TrainingRunStatus />', () => {
    it('keeps the reason behind an info icon until hovered', () => {
        cy.fullMount(<TrainingRunStatus status="failed" error="Ran out of memory." />);
        cy.contains('.MuiChip-root', 'Failed').should('have.class', 'MuiChip-colorError');
        cy.get('[role="tooltip"]').should('not.exist');

        cy.get('button[aria-label="Why: Ran out of memory."]').trigger('mouseover');

        cy.contains('[role="tooltip"]', 'Ran out of memory.').should('be.visible');
    });

    it('shows the reason when the icon has keyboard focus', () => {
        cy.fullMount(<TrainingRunStatus status="failed" error="Ran out of memory." />);

        cy.get('button[aria-label="Why: Ran out of memory."]').focus();

        cy.contains('[role="tooltip"]', 'Ran out of memory.').should('be.visible');
    });

    it('stops a click on the icon reaching what it sits in', () => {
        const onRowClick = cy.stub().as('rowClick');
        cy.fullMount(
            <div onClick={onRowClick}>
                <TrainingRunStatus status="failed" error="Ran out of memory." />
            </div>
        );

        cy.get('button[aria-label="Why: Ran out of memory."]').click();

        cy.get('@rowClick').should('not.have.been.called');
    });

    it('shows only the chip when there is no reason', () => {
        cy.fullMount(<TrainingRunStatus status="succeeded" error="" />);
        cy.contains('.MuiChip-root', 'Succeeded').should('have.class', 'MuiChip-colorSuccess');
        cy.get('button').should('not.exist');
    });

    it('falls back to the raw status for one it does not know', () => {
        cy.fullMount(<TrainingRunStatus status="paused" />);
        cy.contains('.MuiChip-root', 'paused').should('have.class', 'MuiChip-colorDefault');
    });
});
