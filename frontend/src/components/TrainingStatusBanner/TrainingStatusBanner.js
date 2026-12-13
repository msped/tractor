"use client"

import React, { useEffect, useRef, useState } from 'react';
import { Alert, LinearProgress, Typography, Box, Button } from '@mui/material';
import { useRouter } from 'next/navigation';
import { getTrainingStatus, stopTraining } from '@/services/trainingService';
import toast from 'react-hot-toast';
import { toastError } from '@/api/toastError';

// Outcomes worth interrupting for. A skipped run's history row says enough,
// and a stop was the administrator's own doing.
const TOAST_OUTCOMES = ['failed', 'abandoned'];

// Whether *latest* is the run this banner was watching, rather than an older
// one: a queued run stopped before it started never gets a row, so the latest
// row is then whatever ran before. It is the watched run if it is newer than
// the latest run when watching began, or was that run and still in progress.
function isWatchedRun(latest, baseline) {
    if (!latest) return false;
    if (!baseline) return true;
    if (latest.id !== baseline.id) return true;
    return baseline.status === 'running';
}

export const TrainingStatusBanner = ({ initialIsRunning = false, initialLatestRun, pollInterval = 10000 }) => {
    const router = useRouter();
    // The latest run when watching began. Undefined until known: from the
    // page's own status request, or else this banner's first poll.
    const baselineRun = useRef(initialLatestRun);
    const [isRunning, setIsRunning] = useState(initialIsRunning);
    const [stopRequested, setStopRequested] = useState(false);
    const [stopping, setStopping] = useState(false);
    // Documents the run is letting finish before it starts training.
    const [waitingFor, setWaitingFor] = useState(0);

    // Only poll while a run is actually in progress. The initial state comes
    // from the server (page load), so an idle page makes no status requests;
    // polling exists solely to detect when the in-progress run finishes.
    useEffect(() => {
        if (!isRunning) return;

        let active = true;
        const checkStatus = async () => {
            try {
                const { is_running, stop_requested, waiting_for_documents, latest_run } = await getTrainingStatus();
                if (!active) return;
                setStopRequested(Boolean(stop_requested));
                setWaitingFor(waiting_for_documents ?? 0);
                if (baselineRun.current === undefined) {
                    baselineRun.current = latest_run ?? null;
                    if (!is_running) {
                        // Ended before the banner first looked: nothing it
                        // watched, so nothing to announce.
                        setIsRunning(false);
                        router.refresh();
                        return;
                    }
                }
                if (!is_running) {
                    setIsRunning(false);
                    if (isWatchedRun(latest_run, baselineRun.current) && TOAST_OUTCOMES.includes(latest_run.status)) {
                        toast.error(`Training ${latest_run.status === 'abandoned' ? 'was abandoned' : 'failed'}: ${latest_run.error}`);
                    }
                    router.refresh();
                }
            } catch (error) {
                console.error('Failed to poll training status:', error);
            }
        };

        // Once straight away, so a run waiting for documents says so on load.
        checkStatus();
        const intervalId = setInterval(checkStatus, pollInterval);
        return () => {
            active = false;
            clearInterval(intervalId);
        };
    }, [isRunning, router, pollInterval]);

    const handleStop = async () => {
        setStopping(true);
        try {
            await stopTraining();
            setStopRequested(true);
            toast.success('Stop requested. The run will finish shortly and no model will be saved.');
        } catch (error) {
            toastError(error, 'Failed to stop training. Please try again.');
        } finally {
            setStopping(false);
        }
    };

    if (!isRunning) return null;

    return (
        <Box sx={{ mb: 3 }}>
            <Alert
                severity="info"
                icon={false}
                sx={{ display: 'block' }}
                action={
                    <Button
                        color="error"
                        size="small"
                        variant="outlined"
                        onClick={handleStop}
                        loading={stopping}
                        disabled={stopRequested}
                    >
                        {stopRequested ? 'Stopping…' : 'Stop training'}
                    </Button>
                }
            >
                <Typography variant="body2" sx={{ mb: 1 }}>
                    {stopRequested
                        ? 'Stopping training. The run is finishing its current step; no model will be saved.'
                        : waitingFor > 0
                            ? `Waiting for ${waitingFor} ${waitingFor === 1 ? 'document' : 'documents'} to finish processing before training starts.`
                            : 'Training is in progress. This page will update automatically when complete.'}
                </Typography>
                <LinearProgress />
            </Alert>
        </Box>
    );
};
