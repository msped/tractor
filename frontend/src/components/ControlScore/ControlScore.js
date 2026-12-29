import React from 'react';
import { TableCell, Typography } from '@mui/material';
import { StatusChip } from '@/components/StatusChip';
import { formatScore } from '@/utils/formatScore';

export const CONTROL_SCORE_HEADINGS = ['Missed', 'Highlights missed', 'Wrongly marked'];

export const isScoring = (score) => ['queued', 'running'].includes(score?.status);

/** What an administrator needs to know before trusting the figures. */
export const ControlScoreStatus = ({ score }) => (
    <>
        {isScoring(score) && <StatusChip label="Scoring…" color="info" />}
        {score.status === 'failed' && (
            <StatusChip label="Scoring failed" color="error" reason={score.error} />
        )}
        {score.figures?.out_of_date && (
            <StatusChip
                label="Out of date"
                color="warning"
                reason="The control set has changed since this model was scored. Score it again to compare it with other models."
            />
        )}
    </>
);

/** A model's three figures, under CONTROL_SCORE_HEADINGS. */
export const ControlScoreCells = ({ figures }) => {
    if (!figures) {
        return (
            <TableCell colSpan={CONTROL_SCORE_HEADINGS.length}>
                <Typography variant="body2" color="text.secondary">Not scored</Typography>
            </TableCell>
        );
    }
    return (
        <>
            <TableCell>{formatScore(figures.missed)}</TableCell>
            <TableCell>{figures.highlights_missed} of {figures.highlights}</TableCell>
            <TableCell>{formatScore(figures.wrongly_marked)}</TableCell>
        </>
    );
};
