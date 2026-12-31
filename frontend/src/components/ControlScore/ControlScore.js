import React from 'react';
import { Button, TableCell, Typography } from '@mui/material';
import { StatusChip } from '@/components/StatusChip';
import { formatScore } from '@/utils/formatScore';

export const CONTROL_SCORE_HEADINGS = ['Missed', 'Highlights missed', 'Wrongly marked'];

export const isScoring = (score) => ['queued', 'running'].includes(score?.status);

const needsTrainedModelScore = (score) => !score.figures || score.figures.out_of_date;

/** Whether scoring would tell us anything new, about the model or the whole process. */
const needsScore = (score) => needsTrainedModelScore(score) || score.whole_process !== 'current';

const WHOLE_PROCESS_CHIPS = {
    out_of_date: {
        label: 'Whole process out of date',
        reason: "A data subject, a custom recognizer or the GLiNER model has changed since the whole process was scored. The figures in this row aren't affected.",
    },
    missing: {
        label: 'Whole process not scored',
        reason: "The figures in this row are up to date, but there are none for the whole process. Score this model again to add them.",
    },
};

/** Whether a model should be scored, and isn't being already. */
export const isScoreNeeded = (score) => !!score && needsScore(score) && !isScoring(score);

/** What an administrator needs to know before trusting the figures. */
export const ControlScoreStatus = ({ score }) => {
    if (!needsScore(score)) return null;
    // Scoring it is already putting this right.
    if (!needsTrainedModelScore(score)) {
        return isScoring(score) ? null : <StatusChip color="warning" {...WHOLE_PROCESS_CHIPS[score.whole_process]} />;
    }
    if (score.status === 'failed') {
        return <StatusChip label="Scoring failed" color="error" reason={score.error} />;
    }
    if (!score.figures) return null;
    return (
        <StatusChip
            label="Out of date"
            color="warning"
            reason="The control set has changed since this model was scored. Score it again to compare it with other models."
        />
    );
};

/** Scores a model. Goes away once both sets of its figures are up to date. */
export const ScoreButton = ({ score, isRequesting, onClick }) => {
    const scoring = isRequesting || isScoring(score);
    if (!scoring && !needsScore(score)) return null;
    return (
        <Button
            variant="outlined"
            size="small"
            onClick={onClick}
            loading={scoring}
            loadingPosition="start"
            sx={{ minWidth: 110, whiteSpace: 'nowrap' }}
        >
            {scoring ? 'Scoring…' : score.figures ? 'Score again' : 'Score'}
        </Button>
    );
};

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
