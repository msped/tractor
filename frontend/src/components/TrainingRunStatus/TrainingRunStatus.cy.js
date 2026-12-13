import React from 'react';
import { TrainingRunStatus } from '@/components/TrainingRunStatus';

describe('<TrainingRunStatus />', () => {
    it('shows the reason under the chip', () => {
        cy.fullMount(<TrainingRunStatus status="failed" error="Ran out of memory." />);
        cy.contains('.MuiChip-root', 'Failed').should('have.class', 'MuiChip-colorError');
        cy.contains('Ran out of memory.').should('be.visible');
    });

    it('shows only the chip when there is no reason', () => {
        cy.fullMount(<TrainingRunStatus status="succeeded" error="" />);
        cy.contains('.MuiChip-root', 'Succeeded').should('have.class', 'MuiChip-colorSuccess');
        cy.get('.MuiTypography-caption').should('not.exist');
    });

    it('falls back to the raw status for one it does not know', () => {
        cy.fullMount(<TrainingRunStatus status="paused" />);
        cy.contains('.MuiChip-root', 'paused').should('have.class', 'MuiChip-colorDefault');
    });
});
