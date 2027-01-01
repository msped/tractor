"use client"

import React, { useEffect, useState } from 'react';
import NextLink from 'next/link';
import useSWR from 'swr';
import {
    Alert,
    Box,
    CircularProgress,
    Link,
    Paper,
    Stack,
    Table,
    TableBody,
    TableCell,
    TableContainer,
    TableHead,
    TablePagination,
    TableRow,
    ToggleButton,
    ToggleButtonGroup,
    Typography,
} from '@mui/material';
import { ProcessingIssueLines } from '@/components/ProcessingIssues';
import { StatusChip } from '@/components/StatusChip';
import { getProcessingEnded, getProcessingInProgress } from '@/services/processingService';
import { formatDuration } from '@/utils/formatDuration';
import { PROCESSING_ERROR_MESSAGES } from '@/utils/processingErrors';

const STATES = {
    running: { label: 'Running', color: 'primary' },
    queued: { label: 'Queued', color: 'default' },
    waiting: { label: 'Waiting for training', color: 'info' },
    finished: { label: 'Finished', color: 'success' },
    error: { label: 'Error', color: 'error' },
};

const UNKNOWN = '—';

// The API's page size for finished documents.
const PAGE_SIZE = 25;

/** The time between two of a document's times, or a dash if either is missing. */
function timeBetween(from, to) {
    if (!from || !to) return UNKNOWN;
    return formatDuration(new Date(to) - new Date(from));
}

function timeTaken(doc) {
    // An interrupted run's finish time is when the failure was noticed, not
    // when the run stopped.
    if (doc.processing_error === 'interrupted') return UNKNOWN;
    return timeBetween(doc.processing_started_at, doc.processing_finished_at);
}

/** The time now, kept up to date each second while *ticking*. */
function useNow(ticking) {
    const [now, setNow] = useState(() => Date.now());
    useEffect(() => {
        if (!ticking) return;
        const intervalId = setInterval(() => setNow(Date.now()), 1000);
        return () => clearInterval(intervalId);
    }, [ticking]);
    return now;
}

const DocumentCells = ({ doc }) => {
    const { label, color } = STATES[doc.state];
    const reason = PROCESSING_ERROR_MESSAGES[doc.processing_error];
    return (
        <>
            <TableCell sx={{ overflowWrap: 'anywhere' }}>
                {doc.filename}
                {reason && (
                    <Typography variant="body2" color="error">{reason}</Typography>
                )}
                {doc.state === 'finished' && <ProcessingIssueLines issues={doc.processing_issues} />}
            </TableCell>
            <TableCell>
                <Link component={NextLink} href={`/cases/${doc.case_id}`}>{doc.case_reference}</Link>
            </TableCell>
            <TableCell><StatusChip label={label} color={color} /></TableCell>
        </>
    );
};

const EmptyRow = ({ colSpan, children }) => (
    <TableRow>
        <TableCell colSpan={colSpan} align="center">{children}</TableCell>
    </TableRow>
);

const InProgressTable = ({ documents }) => {
    const now = useNow(documents.length > 0);
    return (
        <TableContainer>
            <Table size="small" aria-labelledby="processing-now">
                <TableHead>
                    <TableRow>
                        <TableCell>Document</TableCell>
                        <TableCell>Case</TableCell>
                        <TableCell>Status</TableCell>
                        <TableCell align="right">Wait</TableCell>
                        <TableCell align="right">Running for</TableCell>
                    </TableRow>
                </TableHead>
                <TableBody>
                    {documents.map((doc) => (
                        <TableRow key={doc.id}>
                            <DocumentCells doc={doc} />
                            <TableCell align="right">
                                {timeBetween(doc.processing_queued_at, doc.processing_started_at ?? now)}
                            </TableCell>
                            <TableCell align="right">
                                {timeBetween(doc.processing_started_at, now)}
                            </TableCell>
                        </TableRow>
                    ))}
                    {documents.length === 0 && (
                        <EmptyRow colSpan={5}>Nothing is being processed.</EmptyRow>
                    )}
                </TableBody>
            </Table>
        </TableContainer>
    );
};

const FinishedTable = ({ documents, emptyMessage }) => (
    <TableContainer>
        <Table size="small" aria-labelledby="processing-finished">
            <TableHead>
                <TableRow>
                    <TableCell>Document</TableCell>
                    <TableCell>Case</TableCell>
                    <TableCell>Status</TableCell>
                    <TableCell>Finished at</TableCell>
                    <TableCell align="right">Wait</TableCell>
                    <TableCell align="right">Time taken</TableCell>
                </TableRow>
            </TableHead>
            <TableBody>
                {documents.map((doc) => (
                    <TableRow key={doc.id}>
                        <DocumentCells doc={doc} />
                        <TableCell>{new Date(doc.processing_finished_at).toLocaleString('en-GB')}</TableCell>
                        <TableCell align="right">
                            {timeBetween(doc.processing_queued_at, doc.processing_started_at)}
                        </TableCell>
                        <TableCell align="right">{timeTaken(doc)}</TableCell>
                    </TableRow>
                ))}
                {documents.length === 0 && (
                    <EmptyRow colSpan={6}>{emptyMessage}</EmptyRow>
                )}
            </TableBody>
        </Table>
    </TableContainer>
);

/**
 * What the workers are doing across every case, and how each document's
 * latest run ended. View only: a document is cancelled or re-submitted on
 * its case page.
 */
export const ProcessingDocuments = ({ pollInterval = 5000 }) => {
    const [page, setPage] = useState(0);
    const [errorsOnly, setErrorsOnly] = useState(false);

    const { data, error, isLoading } = useSWR(
        ['processing-documents', page, errorsOnly],
        async () => {
            // One after the other, in this order. A document that finishes in
            // between is then in the second list; asked for together, it could
            // be in neither, and with nothing in progress the page would stop
            // refreshing without it.
            const inProgress = await getProcessingInProgress();
            const ended = await getProcessingEnded({
                page: page + 1,
                state: errorsOnly ? 'error' : null,
            });
            return { inProgress, ended };
        },
        {
            keepPreviousData: true,
            refreshInterval: (latest) => (latest?.inProgress.length === 0 ? 0 : pollInterval),
            onError: (err) => {
                // The page asked for has gone: its documents were re-submitted
                // or their case was deleted.
                if (err.status === 404 && page > 0) {
                    setPage(0);
                    return;
                }
                // The alert below says so; a toast on every refresh wouldn't help.
                console.error('Failed to load what is being processed:', err);
            },
        }
    );

    const handleFilterChange = (_event, value) => {
        // Null when the button already selected is clicked.
        if (value === null) return;
        setErrorsOnly(value === 'error');
        setPage(0);
    };

    return (
        <Stack spacing={2}>
            <Box>
                <Typography variant="h5" component="h1" sx={{ mb: 1 }}>Processing</Typography>
                <Typography variant="body2" color="text.secondary">
                    Documents being processed across every case, and how each one&#39;s latest run ended. To cancel or re-submit a document, open its case.
                </Typography>
            </Box>

            {error && (
                <Alert severity="error">
                    {data
                        ? 'This page couldn’t be updated, so it may be out of date. Refresh it to try again.'
                        : 'Failed to load what is being processed. Refresh the page to try again.'}
                </Alert>
            )}

            {isLoading && !data && (
                <Box sx={{ display: 'flex', justifyContent: 'center', py: 5 }}>
                    <CircularProgress aria-label="Loading" />
                </Box>
            )}

            {data && (
                <>
                    <Paper sx={{ p: 3 }}>
                        <Typography id="processing-now" variant="h6" component="h2" sx={{ mb: 2 }}>Now</Typography>
                        <InProgressTable documents={data.inProgress} />
                    </Paper>
                    <Paper sx={{ p: 3 }}>
                        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
                            <Typography id="processing-finished" variant="h6" component="h2">Finished</Typography>
                            <ToggleButtonGroup
                                exclusive
                                size="small"
                                aria-label="Show"
                                value={errorsOnly ? 'error' : 'all'}
                                onChange={handleFilterChange}
                            >
                                <ToggleButton value="all">All</ToggleButton>
                                <ToggleButton value="error">Errors</ToggleButton>
                            </ToggleButtonGroup>
                        </Box>
                        <FinishedTable
                            documents={data.ended.results}
                            emptyMessage={errorsOnly ? 'No documents are in Error.' : 'No documents have finished processing.'}
                        />
                        <TablePagination
                            component="div"
                            count={data.ended.count}
                            page={Math.min(page, Math.max(0, Math.ceil(data.ended.count / PAGE_SIZE) - 1))}
                            onPageChange={(_event, newPage) => setPage(newPage)}
                            rowsPerPage={PAGE_SIZE}
                            rowsPerPageOptions={[PAGE_SIZE]}
                        />
                    </Paper>
                </>
            )}
        </Stack>
    );
};
