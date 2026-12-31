import React from 'react';
import { Box, Button, TableCell, Tooltip, Typography } from '@mui/material';
import { StatusChip } from '@/components/StatusChip';
import { formatScore } from '@/utils/formatScore';

const FIGURES = [
    { key: 'missed', label: 'Missed' },
    { key: 'highlights_missed', label: 'Highlights missed' },
    { key: 'wrongly_marked', label: 'Marked unnecessarily' },
];

export const FIGURE_COUNT = FIGURES.length;

/** What each figure means, for the figures in `of`. */
const FIGURE_MEANINGS = {
    trained: {
        missed: "How much of the highlighted Operational Data the model didn't mark. Lower is better.",
        highlights_missed: 'How many of the highlights the model marked nothing in. Lower is better.',
        wrongly_marked: "How much of what the model marked isn't highlighted as Operational Data. Lower is better.",
    },
    whole: {
        missed: "How much of the highlighted text Tractor doesn't suggest for redaction, so it could be disclosed by mistake. Lower is better.",
        highlights_missed: 'How many of the highlights Tractor suggests nothing in. Lower is better.',
        wrongly_marked: "How much of what Tractor suggests isn't highlighted in either colour, so a reviewer would have to reject it. Suggesting the wrong type doesn't count, because it would be redacted either way. Lower is better.",
    },
    both: {
        missed: "How much of the highlighted text wasn't picked up. It should be redacted, so it could be disclosed by mistake. Lower is better.",
        highlights_missed: 'How many of the highlights had nothing picked up in them. Lower is better.',
        wrongly_marked: "How much of what was picked up isn't highlighted. It doesn't need redacting, so it's extra work for reviewers. Lower is better.",
    },
};

/** A figure's name, which explains itself on hover, focus or a tap. */
export const FigureName = ({ figure, of }) => (
    <Tooltip title={FIGURE_MEANINGS[of][figure]} describeChild enterTouchDelay={0}>
        <Box
            component="span"
            tabIndex={0}
            sx={{ textDecoration: 'underline dotted', textUnderlineOffset: 4, cursor: 'help' }}
        >
            {FIGURES.find(({ key }) => key === figure).label}
        </Box>
    </Tooltip>
);

/** The headings above ControlScoreCells. `of` is 'trained', 'whole' or 'both'. */
export const ControlScoreHeadings = ({ of }) => FIGURES.map(({ key }) => (
    <TableCell key={key}><FigureName figure={key} of={of} /></TableCell>
));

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
        reason: "The trained model's figures are up to date, but the whole process hasn't been scored. Score this model again to add its figures.",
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

/** A model's three figures, under ControlScoreHeadings. */
export const ControlScoreCells = ({ figures }) => {
    if (!figures) {
        return (
            <TableCell colSpan={FIGURE_COUNT}>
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
