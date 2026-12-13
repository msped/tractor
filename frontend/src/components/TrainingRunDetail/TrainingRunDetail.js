import React from 'react';
import Link from 'next/link';
import {
    Alert,
    Typography,
    Paper,
    Box,
    Table,
    TableBody,
    TableCell,
    TableContainer,
    TableHead,
    TableRow,
    Chip,
} from '@mui/material';
import { DownloadTrainingDocButton } from '@/components/DownloadTrainingDocButton';
import { TrainingRunStatus, trainingRunStatus } from '@/components/TrainingRunStatus';

function formatScore(score) {
    return score ? (score * 100).toFixed(2) + '%' : 'N/A';
}

function formatSource(source) {
    const sourceMap = {
        'training_docs': 'Training Documents',
        'redactions': 'Case Redactions',
        'both': 'Both Sources'
    };
    return sourceMap[source] || String(source || 'Unknown');
}

function formatDate(value) {
    return new Date(value).toLocaleString('en-GB');
}

function formatFinished(run) {
    if (run.finished_at) return formatDate(run.finished_at);
    return run.status === 'running' ? 'In progress' : '—';
}

const Field = ({ label, children }) => (
    <Box>
        <Typography variant="caption" color="text.secondary">{label}</Typography>
        {children}
    </Box>
);

export const TrainingRunDetail = ({ run }) => {
    const hasModel = Boolean(run.model_name);
    const trainingDocs = run.training_documents ?? [];
    const caseDocs = run.case_documents ?? [];

    return (
        <>
            <Paper sx={{ p: 3, mb: 3 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 2 }}>
                    <Typography variant="h5">Training Run Details</Typography>
                    <TrainingRunStatus status={run.status} />
                </Box>

                {run.error && (
                    <Alert
                        severity={trainingRunStatus(run.status).color === 'error' ? 'error' : 'info'}
                        sx={{ mb: 3 }}
                    >
                        {run.error}
                    </Alert>
                )}

                <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 2, mb: 3 }}>
                    {hasModel && (
                        <Field label="Model Name">
                            <Typography sx={{ fontFamily: 'monospace' }}>{run.model_name}</Typography>
                        </Field>
                    )}
                    <Field label="Source">
                        <Box>
                            <Chip label={formatSource(run.source)} size="small" />
                        </Box>
                    </Field>
                    <Field label="Started">
                        <Typography>{formatDate(run.created_at)}</Typography>
                    </Field>
                    <Field label="Finished">
                        <Typography>{formatFinished(run)}</Typography>
                    </Field>
                </Box>

                {hasModel && (
                    <>
                        <Typography variant="h6" sx={{ mb: 1 }}>Performance Scores</Typography>
                        <Box sx={{ display: 'flex', gap: 3 }}>
                            <Field label="F1-Score">
                                <Typography variant="h6">{formatScore(run.f1_score)}</Typography>
                            </Field>
                            <Field label="Precision">
                                <Typography variant="h6">{formatScore(run.precision)}</Typography>
                            </Field>
                            <Field label="Recall">
                                <Typography variant="h6">{formatScore(run.recall)}</Typography>
                            </Field>
                        </Box>
                    </>
                )}
            </Paper>

            {trainingDocs.length > 0 && (
                <Paper sx={{ p: 3, mb: 3 }}>
                    <Typography variant="h6" sx={{ mb: 2 }}>Training Documents</Typography>
                    <TableContainer>
                        <Table size="small">
                            <TableHead>
                                <TableRow>
                                    <TableCell>Document Name</TableCell>
                                    <TableCell>Created At</TableCell>
                                    <TableCell align="right">Actions</TableCell>
                                </TableRow>
                            </TableHead>
                            <TableBody>
                                {trainingDocs.map((doc) => (
                                    <TableRow key={doc.id}>
                                        <TableCell>{doc.name}</TableCell>
                                        <TableCell>{formatDate(doc.created_at)}</TableCell>
                                        <TableCell align="right">
                                            <DownloadTrainingDocButton fileUrl={doc.original_file} filename={doc.name} />
                                        </TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                    </TableContainer>
                </Paper>
            )}

            {caseDocs.length > 0 && (
                <Paper sx={{ p: 3, mb: 3 }}>
                    <Typography variant="h6" sx={{ mb: 2 }}>Case Documents Used</Typography>
                    <TableContainer>
                        <Table size="small">
                            <TableHead>
                                <TableRow>
                                    <TableCell>Document Name</TableCell>
                                    <TableCell>Case</TableCell>
                                </TableRow>
                            </TableHead>
                            <TableBody>
                                {caseDocs.map((doc) => (
                                    <TableRow key={doc.id}>
                                        <TableCell>{doc.filename}</TableCell>
                                        <TableCell>
                                            <Link href={`/cases/${doc.case_id}`} style={{ textDecoration: 'none' }}>
                                                View Case
                                            </Link>
                                        </TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                    </TableContainer>
                </Paper>
            )}

            {trainingDocs.length === 0 && caseDocs.length === 0 && (
                <Paper sx={{ p: 3 }}>
                    <Typography color="text.secondary">
                        No documents recorded for this training run.
                    </Typography>
                </Paper>
            )}
        </>
    );
};
