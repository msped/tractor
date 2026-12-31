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
    Typography,
} from '@mui/material';
import { CONTROL_SCORE_HEADINGS, ControlScoreCells } from '@/components/ControlScore';
import { getModelScore } from '@/services/trainingService';

const FigureHeadings = ({ first }) => (
    <TableHead>
        <TableRow>
            <TableCell>{first}</TableCell>
            {CONTROL_SCORE_HEADINGS.map((heading) => (
                <TableCell key={heading}>{heading}</TableCell>
            ))}
        </TableRow>
    </TableHead>
);

/** What the whole process's figures leave out, or why there aren't any. */
const WholeProcessNote = ({ wholeProcess: { figures, error, left_out: leftOut } }) => {
    if (error) {
        return <Alert severity="warning" sx={{ mt: 2 }}>{`The whole process couldn't be scored. ${error}`}</Alert>;
    }
    return (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
            {'The whole process is every detector together, with this model as one of them. It doesn\'t include the contextual AI. '}
            {!figures && leftOut === 0 && 'It hasn\'t been scored yet.'}
            {leftOut > 0 && `${leftOut} document(s) left out of it for having no data subject.`}
        </Typography>
    );
};

/**
 * A model's latest figures, on its own and as part of the whole process, then
 * for each control document. Open while `model` is set.
 */
export const ModelScoreDialog = ({ model, onClose }) => {
    const { data: score, error, isLoading } = useSWR(
        model ? ['model-score', model.id] : null,
        () => getModelScore(model.id)
    );

    return (
        <Dialog open={!!model} onClose={onClose} maxWidth="md" fullWidth>
            <DialogTitle>Control set figures</DialogTitle>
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
                        <Table size="small" aria-label="Whole control set">
                            <FigureHeadings first="Whole control set" />
                            <TableBody>
                                <TableRow>
                                    <TableCell>Trained model: Operational Data</TableCell>
                                    <ControlScoreCells figures={score} />
                                </TableRow>
                                <TableRow>
                                    <TableCell>Whole process: Operational Data</TableCell>
                                    <ControlScoreCells figures={score.whole_process.figures?.operational} />
                                </TableRow>
                                <TableRow>
                                    <TableCell>Whole process: Third-Party PII</TableCell>
                                    <ControlScoreCells figures={score.whole_process.figures?.third_party} />
                                </TableRow>
                            </TableBody>
                        </Table>
                        <WholeProcessNote wholeProcess={score.whole_process} />
                        <Typography variant="h6" component="h3" sx={{ mt: 4, mb: 1 }}>
                            Trained model, for each document
                        </Typography>
                        <Table size="small" aria-label="Trained model, for each document">
                            <FigureHeadings first="Document" />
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
