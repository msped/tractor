import React, { useState } from 'react';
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
    Tab,
    Table,
    TableBody,
    TableCell,
    TableContainer,
    TableHead,
    TableRow,
    Tabs,
    Typography,
} from '@mui/material';
import { CONTROL_SCORE_HEADINGS, ControlScoreCells } from '@/components/ControlScore';
import { getModelScore } from '@/services/trainingService';

/** What a set of figures covers, with a chip when they're out of date. */
const FiguresName = ({ children, outOfDate }) => (
    <TableCell>
        {children}
        {outOfDate && <Chip label="Out of date" color="warning" size="small" sx={{ ml: 1 }} />}
    </TableCell>
);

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

const TrainedModelDocuments = ({ documents }) => (
    <Table size="small" aria-label="Trained model, for each document">
        <FigureHeadings first="Document" />
        <TableBody>
            {documents.map((document) => (
                <TableRow key={document.id}>
                    <TableCell sx={{ overflowWrap: 'anywhere' }}>{document.name}</TableCell>
                    <ControlScoreCells figures={document} />
                </TableRow>
            ))}
        </TableBody>
    </Table>
);

const WholeProcessDocuments = ({ documents }) => {
    if (documents.length === 0) {
        return <Typography variant="body2" color="text.secondary">Not scored</Typography>;
    }
    return (
        <Table size="small" aria-label="Whole process, for each document">
            <TableHead>
                <TableRow>
                    <TableCell rowSpan={2}>Document</TableCell>
                    <TableCell colSpan={CONTROL_SCORE_HEADINGS.length}>Operational Data</TableCell>
                    <TableCell colSpan={CONTROL_SCORE_HEADINGS.length}>Third-Party PII</TableCell>
                </TableRow>
                <TableRow>
                    {['operational', 'third_party'].flatMap((kind) => CONTROL_SCORE_HEADINGS.map((heading) => (
                        <TableCell key={`${kind} ${heading}`}>{heading}</TableCell>
                    )))}
                </TableRow>
            </TableHead>
            <TableBody>
                {documents.map(({ id, name, figures }) => (
                    <TableRow key={id}>
                        <TableCell sx={{ overflowWrap: 'anywhere', minWidth: 160 }}>{name}</TableCell>
                        {figures ? (
                            <>
                                <ControlScoreCells figures={figures.operational} />
                                <ControlScoreCells figures={figures.third_party} />
                            </>
                        ) : (
                            <TableCell colSpan={2 * CONTROL_SCORE_HEADINGS.length}>
                                <Typography variant="body2" color="text.secondary">Left out: no data subject recorded</Typography>
                            </TableCell>
                        )}
                    </TableRow>
                ))}
            </TableBody>
        </Table>
    );
};

/**
 * A model's latest figures, on its own and as part of the whole process, then
 * for each control document. Open while `model` is set.
 */
export const ModelScoreDialog = ({ model, onClose }) => {
    const [shownSet, setShownSet] = useState('trained');
    const { data: score, error, isLoading } = useSWR(
        model ? ['model-score', model.id] : null,
        () => getModelScore(model.id)
    );

    return (
        <Dialog open={!!model} onClose={onClose} maxWidth="lg" fullWidth>
            <DialogTitle>Control set figures</DialogTitle>
            <DialogContent>
                <DialogContentText>{model?.name}</DialogContentText>
                {isLoading && <Box sx={{ display: 'flex', justifyContent: 'center', my: 3 }}><CircularProgress /></Box>}
                {error && <Alert severity="error" sx={{ mt: 2 }}>{error.message}</Alert>}
                {score && (
                    <>
                        <DialogContentText variant="body2" sx={{ mb: 2 }}>
                            Scored {new Date(score.scored_at).toLocaleString('en-GB')}
                        </DialogContentText>
                        <Table size="small" aria-label="Whole control set">
                            <FigureHeadings first="Whole control set" />
                            <TableBody>
                                <TableRow>
                                    <FiguresName outOfDate={score.out_of_date}>Trained model: Operational Data</FiguresName>
                                    <ControlScoreCells figures={score} />
                                </TableRow>
                                <TableRow>
                                    <FiguresName outOfDate={score.whole_process.out_of_date}>Whole process: Operational Data</FiguresName>
                                    <ControlScoreCells figures={score.whole_process.figures?.operational} />
                                </TableRow>
                                <TableRow>
                                    <FiguresName outOfDate={score.whole_process.out_of_date}>Whole process: Third-Party PII</FiguresName>
                                    <ControlScoreCells figures={score.whole_process.figures?.third_party} />
                                </TableRow>
                            </TableBody>
                        </Table>
                        <WholeProcessNote wholeProcess={score.whole_process} />
                        <Typography variant="h6" component="h3" sx={{ mt: 4 }}>
                            Each document
                        </Typography>
                        <Tabs value={shownSet} onChange={(_, set) => setShownSet(set)} sx={{ mb: 1 }}>
                            <Tab value="trained" label="Trained model" />
                            <Tab value="whole" label="Whole process" />
                        </Tabs>
                        <TableContainer>
                            {shownSet === 'trained'
                                ? <TrainedModelDocuments documents={score.documents} />
                                : <WholeProcessDocuments documents={score.whole_process.documents} />}
                        </TableContainer>
                    </>
                )}
            </DialogContent>
            <DialogActions>
                <Button onClick={onClose}>Close</Button>
            </DialogActions>
        </Dialog>
    );
};
