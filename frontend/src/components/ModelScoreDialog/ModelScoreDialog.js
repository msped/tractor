import React from 'react';
import useSWR from 'swr';
import {
    Alert,
    Box,
    Button,
    Chip,
    CircularProgress,
    Dialog,
    DialogActions,
    DialogContent,
    DialogContentText,
    DialogTitle,
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableRow,
} from '@mui/material';
import { CONTROL_SCORE_HEADINGS, ControlScoreCells } from '@/components/ControlScore';
import { getModelScore } from '@/services/trainingService';

/** A model's latest figures for each control document. Open while `model` is set. */
export const ModelScoreDialog = ({ model, onClose }) => {
    const { data: score, error, isLoading } = useSWR(
        model ? ['model-score', model.id] : null,
        () => getModelScore(model.id)
    );

    return (
        <Dialog open={!!model} onClose={onClose} maxWidth="md" fullWidth>
            <DialogTitle>Figures for each control document</DialogTitle>
            <DialogContent>
                <DialogContentText>{model?.name}</DialogContentText>
                {isLoading && <Box sx={{ display: 'flex', justifyContent: 'center', my: 3 }}><CircularProgress /></Box>}
                {error && <Alert severity="error" sx={{ mt: 2 }}>{error.message}</Alert>}
                {score && (
                    <>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
                            <DialogContentText variant="body2">
                                Scored {new Date(score.scored_at).toLocaleString('en-GB')}
                            </DialogContentText>
                            {score.out_of_date && <Chip label="Out of date" color="warning" size="small" />}
                        </Box>
                        <Table size="small">
                            <TableHead>
                                <TableRow>
                                    <TableCell>Document</TableCell>
                                    {CONTROL_SCORE_HEADINGS.map((heading) => (
                                        <TableCell key={heading}>{heading}</TableCell>
                                    ))}
                                </TableRow>
                            </TableHead>
                            <TableBody>
                                {score.documents.map((document) => (
                                    <TableRow key={document.id}>
                                        <TableCell sx={{ overflowWrap: 'anywhere' }}>{document.name}</TableCell>
                                        <ControlScoreCells figures={document} />
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                    </>
                )}
            </DialogContent>
            <DialogActions>
                <Button onClick={onClose}>Close</Button>
            </DialogActions>
        </Dialog>
    );
};
