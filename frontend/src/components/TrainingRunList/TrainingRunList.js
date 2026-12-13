"use client"

import React from 'react';
import { useRouter } from 'next/navigation';
import {
    Paper,
    Table,
    TableBody,
    TableCell,
    TableContainer,
    TableHead,
    TableRow,
    Typography,
    Tooltip,
    Box,
    Chip,
    IconButton
} from '@mui/material';
import HelpOutlineIcon from '@mui/icons-material/HelpOutline';

function formatScore(score) {
    return score ? (score * 100).toFixed(2) + '%' : 'N/A';
}

const NO_MODEL = '—';

// A run that didn't succeed has no model, so it has no scores either.
function runScore(run, field) {
    return run.model_name ? formatScore(run[field]) : NO_MODEL;
}

// Skipped and stopped stay neutral: a quiet system skips scheduled runs every
// week, and a stop is the administrator's own doing.
const STATUSES = {
    running: { label: 'Running', color: 'info' },
    succeeded: { label: 'Succeeded', color: 'success' },
    failed: { label: 'Failed', color: 'error' },
    abandoned: { label: 'Abandoned', color: 'error' },
    skipped: { label: 'Skipped', color: 'default' },
    stopped: { label: 'Stopped', color: 'default' },
};

export const TrainingRunStatus = ({ status, error }) => {
    const { label, color } = STATUSES[status] ?? { label: status, color: 'default' };
    return (
        <Box>
            <Chip label={label} color={color} size="small" />
            {error && (
                <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 0.5, maxWidth: 320 }}>
                    {error}
                </Typography>
            )}
        </Box>
    );
};

const scoreExplanation = (
    <React.Fragment>
        <Typography color="inherit" variant="body2" sx={{ mb: 1 }}>These scores evaluate the model&#39;s performance. Scores closer to 100% are better.</Typography>
        <Box component="ul" sx={{ p: 0, m: 0, pl: 2 }}>
            <Box component="li" sx={{ mb: 0.5, fontSize: '0.8rem' }}><strong>P (Precision):</strong> Of all the redactions the model suggested, what percentage were correct?</Box>
            <Box component="li" sx={{ mb: 0.5, fontSize: '0.8rem' }}><strong>R (Recall):</strong> Of all the redactions that should have been made, what percentage did the model find?</Box>
            <Box component="li" sx={{ mb: 0.5, fontSize: '0.8rem' }}><strong>F1-Score:</strong> A balanced measure of Precision and Recall.</Box>
        </Box>
    </React.Fragment>
);

export const TrainingRunList = ({ runs }) => {
    const router = useRouter();

    const handleRowClick = (runId) => {
        router.push(`/model-management/runs/${runId}`);
    };

    return(
        <Paper sx={{ p: 3 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
                <Typography variant="h6">Training Run History</Typography>
                <Tooltip title={scoreExplanation}>
                    <IconButton size="small" sx={{ ml: 0.5 }}>
                        <HelpOutlineIcon fontSize="small" />
                    </IconButton>
                </Tooltip>
            </Box>
            <TableContainer>
                <Table size="small">
                    <TableHead>
                        <TableRow>
                            <TableCell>Date</TableCell>
                            <TableCell>Status</TableCell>
                            <TableCell>Model Name</TableCell>
                            <TableCell>Source</TableCell>
                            <Tooltip title="F1-Score">
                                <TableCell align="right">F1</TableCell>
                            </Tooltip>
                            <Tooltip title="Precision">
                                <TableCell align="right">P</TableCell>
                            </Tooltip>
                            <Tooltip title="Recall">
                                <TableCell align="right">R</TableCell>
                            </Tooltip>
                        </TableRow>
                    </TableHead>
                    <TableBody>
                        {runs.map((run) => (
                            <TableRow 
                                key={run.id} 
                                hover 
                                onClick={() => handleRowClick(run.id)}
                                sx={{ cursor: 'pointer' }}
                            >
                                <TableCell suppressHydrationWarning>{new Date(run.created_at).toLocaleString()}</TableCell>
                                <TableCell><TrainingRunStatus status={run.status} error={run.error} /></TableCell>
                                <TableCell sx={run.model_name ? { fontFamily: 'monospace', fontSize: '0.8rem' } : undefined}>{run.model_name ?? NO_MODEL}</TableCell>
                                <TableCell>{run.source.replace('_', ' ')}</TableCell>
                                <TableCell align="right">{runScore(run, 'f1_score')}</TableCell>
                                <TableCell align="right">{runScore(run, 'precision')}</TableCell>
                                <TableCell align="right">{runScore(run, 'recall')}</TableCell>
                            </TableRow>
                        ))}
                        {runs.length === 0 && (
                            <TableRow>
                                <TableCell colSpan={7} align="center">
                                    No training runs found.
                                </TableCell>
                            </TableRow>
                        )}
                    </TableBody>
                </Table>
            </TableContainer>
        </Paper>
    );
}