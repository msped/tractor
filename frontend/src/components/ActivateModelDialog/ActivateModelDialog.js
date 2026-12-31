import React from 'react';
import { Box, Chip, Table, TableBody, TableCell, TableHead, TableRow, Typography } from '@mui/material';
import { ConfirmationDialog } from '@/components/ConfirmationDialog';
import { FigureName } from '@/components/ControlScore';
import { formatScore } from '@/utils/formatScore';

const ROWS = [
    { key: 'missed', format: (figures) => formatScore(figures.missed) },
    {
        key: 'highlights_missed',
        format: (figures) => `${figures.highlights_missed} of ${figures.highlights}`,
    },
    { key: 'wrongly_marked', format: (figures) => formatScore(figures.wrongly_marked) },
];

const ModelHeading = ({ role, model }) => (
    <TableCell sx={{ verticalAlign: 'top' }}>
        {role}
        <Typography variant="caption" component="div" color="text.secondary" sx={{ overflowWrap: 'anywhere' }}>
            {model.name}
        </Typography>
        {model.figures?.out_of_date && <Chip label="Out of date" color="warning" size="small" />}
    </TableCell>
);

/**
 * Shows both models' figures before one that does worse than the active model,
 * or can't be compared with it, is activated. `comparison` is what the server
 * sent with its 409.
 */
export const ActivateModelDialog = ({ comparison, onClose, onConfirm, loading }) => {
    if (!comparison) return null;
    const { model, active, worse, not_comparable: notComparable } = comparison;

    return (
        <ConfirmationDialog
            open
            onClose={onClose}
            onConfirm={onConfirm}
            loading={loading}
            title={notComparable ? "These models can't be compared" : 'This model does worse on the control set'}
            description={notComparable
                ? `${notComparable} You can still activate this one.`
                : 'It does worse than the active model on the figures marked below. Lower is better.'}
            confirmLabel="Activate anyway"
            confirmColor="warning"
        >
            <Table size="small" sx={{ mt: 2 }}>
                <TableHead>
                    <TableRow>
                        <TableCell />
                        <ModelHeading role="This model" model={model} />
                        <ModelHeading role="Active model" model={active} />
                    </TableRow>
                </TableHead>
                <TableBody>
                    {ROWS.map(({ key, format }) => (
                        <TableRow key={key}>
                            <TableCell component="th" scope="row"><FigureName figure={key} of="trained" /></TableCell>
                            <TableCell>
                                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, whiteSpace: 'nowrap' }}>
                                    {model.figures ? format(model.figures) : 'Not scored'}
                                    {worse.includes(key) && <Chip label="Worse" color="error" size="small" />}
                                </Box>
                            </TableCell>
                            <TableCell>{active.figures ? format(active.figures) : 'Not scored'}</TableCell>
                        </TableRow>
                    ))}
                </TableBody>
            </Table>
            {!notComparable && (
                <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
                    {`From ${model.figures.documents} document(s) with ${model.figures.highlights} highlight(s). With a small control set, a small difference may not mean much.`}
                </Typography>
            )}
        </ConfirmationDialog>
    );
};
